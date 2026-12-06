"""Storage per project, server status, project deletion and clean-up of unused files.

Rows: every table with a ``project_id`` column is counted per project; bytes are the
sum of ``pg_column_size`` of its rows (compressed size of the data, without indexes).
Files: revision assets, tileset files and history blobs live in the content-addressed
store (twin_api.storage). One file can serve several revisions and projects, so a
project's file bytes count each file once, and a file is removed only when no row of
any project names it any more.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Text, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from ..db import blobs, metadata, projects, receipts, revision_assets
from ..storage import LocalStorage

_HEX = re.compile(r"[0-9a-f]{64}")

# Which part of a project each table holds, for the admin page.
GROUPS: dict[str, str] = {
    "project_jobs": "jobs",
    "revisions": "revisions",
    "revision_layers": "map",
    "features": "map",
    "revision_numbers": "numbers",
    "revision_comparisons": "numbers",
    "receipts": "receipts",
    "revision_city_parts": "city",
    "revision_assets": "files",
    "blobs": "history",
    "feature_versions": "history",
    "trees": "history",
    "tree_entries": "history",
    "commits": "history",
    "commit_parents": "history",
    "commit_changes": "history",
    "refs": "history",
    "ref_log": "history",
}

PROJECT_TABLES = [t.name for t in metadata.sorted_tables if "project_id" in t.c]
BUSY = ("locating", "importing")
# Unreferenced files younger than this stay: an import may have stored them and not
# yet written the rows that name them.
GC_GRACE_SECONDS = 6 * 3600


class ProjectBusy(Exception):
    pass


class UnknownProject(Exception):
    pass


@dataclass
class TableUsage:
    table: str
    group: str
    rows: int
    bytes: int


@dataclass
class ProjectUsage:
    id: str
    name: str
    status: str
    current_revision: int | None
    created_at: Any
    updated_at: Any
    revisions: int = 0
    commits: int = 0
    tables: list[TableUsage] = field(default_factory=list)
    row_bytes: int = 0
    files: int = 0
    file_bytes: int = 0
    shared_file_bytes: int = 0  # bytes of files another project also uses
    last_job: dict[str, Any] | None = None

    @property
    def total_bytes(self) -> int:
        return self.row_bytes + self.file_bytes


@dataclass
class GcResult:
    removed_files: int = 0
    freed_bytes: int = 0
    kept_files: int = 0


# --- file references -----------------------------------------------------------------

def _keys_in(value: Any) -> set[str]:
    return set(_HEX.findall(value)) if isinstance(value, str) else set()


def project_files(connection: Connection) -> dict[str, dict[str, int]]:
    """{project_id: {storage_key: bytes}} of every stored file a row names."""
    found: dict[str, dict[str, int]] = {}
    for row in connection.execute(select(revision_assets.c.project_id, revision_assets.c.storage_key,
                                         revision_assets.c.bytes, revision_assets.c.meta)).mappings():
        files = found.setdefault(row["project_id"], {})
        listed = (row["meta"] or {}).get("files")
        if isinstance(listed, dict):  # a tileset: every file of the folder
            for record in listed.values():
                if isinstance(record, dict) and _HEX.fullmatch(str(record.get("sha256", ""))):
                    files[record["sha256"]] = int(record.get("bytes") or 0)
        if row["storage_key"] not in files:
            files[row["storage_key"]] = 0 if isinstance(listed, dict) else int(row["bytes"] or 0)
    for row in connection.execute(select(blobs.c.project_id, blobs.c.storage_key, blobs.c.bytes)
                                  .where(blobs.c.storage_key.is_not(None))).mappings():
        # A history blob of an asset names the same file; a tileset blob counts the whole folder.
        found.setdefault(row["project_id"], {}).setdefault(row["storage_key"], int(row["bytes"] or 0))
    return found


def referenced_keys(connection: Connection) -> set[str]:
    """Every storage key any row names. Generous on purpose: any SHA-256 that appears in
    an asset row, its meta, a history blob or a receipt's file list keeps its file."""
    keys: set[str] = set()
    for files in project_files(connection).values():
        keys |= files.keys()
    for row in connection.execute(select(revision_assets.c.storage_key, revision_assets.c.sha256,
                                         revision_assets.c.meta.cast(Text))):
        keys |= {row[0], row[1]} | _keys_in(row[2])
    for (files,) in connection.execute(select(receipts.c.files.cast(Text))):
        keys |= _keys_in(files)
    return keys


# --- measuring -----------------------------------------------------------------------

def project_usage(connection: Connection) -> list[ProjectUsage]:
    """Rows, bytes, files, revisions, commits and the latest job of every project."""
    found = {
        row["id"]: ProjectUsage(id=row["id"], name=row["name"], status=row["status"],
                                current_revision=row["current_revision"],
                                created_at=row["created_at"], updated_at=row["updated_at"])
        for row in connection.execute(
            select(projects.c.id, projects.c.name, projects.c.status, projects.c.current_revision,
                   projects.c.created_at, projects.c.updated_at).order_by(projects.c.created_at)
        ).mappings()
    }
    for table in PROJECT_TABLES:
        # Table names come from twin_api.db, never from a request.
        rows = connection.execute(text(
            f'SELECT project_id, count(*), coalesce(sum(pg_column_size(x.*)), 0)::bigint '
            f'FROM "{table}" AS x GROUP BY project_id'
        ))
        for project_id, count, size in rows:
            usage = found.get(project_id)
            if usage is None:
                continue
            usage.tables.append(TableUsage(table=table, group=GROUPS.get(table, "other"),
                                           rows=int(count), bytes=int(size)))
            usage.row_bytes += int(size)
            if table == "revisions":
                usage.revisions = int(count)
            elif table == "commits":
                usage.commits = int(count)

    files = project_files(connection)
    owners: dict[str, int] = {}
    for keys in files.values():
        for key in keys:
            owners[key] = owners.get(key, 0) + 1
    for project_id, keys in files.items():
        usage = found.get(project_id)
        if usage is None:
            continue
        usage.files = len(keys)
        usage.file_bytes = sum(keys.values())
        usage.shared_file_bytes = sum(size for key, size in keys.items() if owners[key] > 1)

    latest = connection.execute(text(
        "SELECT DISTINCT ON (project_id) project_id, kind, state, step, message, updated_at "
        "FROM project_jobs ORDER BY project_id, created_at DESC"
    )).mappings()
    for row in latest:
        if row["project_id"] in found:
            found[row["project_id"]].last_job = {k: row[k] for k in ("kind", "state", "step", "message", "updated_at")}
    for usage in found.values():
        usage.tables.sort(key=lambda t: -t.bytes)
    return list(found.values())


def database_status(connection: Connection) -> dict[str, Any]:
    size = connection.scalar(text("SELECT pg_database_size(current_database())"))
    tables = connection.execute(text(
        "SELECT c.relname AS name, pg_total_relation_size(c.oid) AS bytes, "
        "CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END AS rows_estimate "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
        "ORDER BY pg_total_relation_size(c.oid) DESC LIMIT 12"
    )).mappings()
    return {"bytes": int(size or 0), "tables": [dict(t) for t in tables]}


def queue_status(connection: Connection) -> dict[str, Any]:
    """Procrastinate jobs by status and workers with a heartbeat in the last minute."""
    try:
        with connection.begin_nested():
            counts = dict(connection.execute(text(
                "SELECT status::text, count(*) FROM procrastinate_jobs GROUP BY status"
            )).all())
            workers = connection.scalar(text(
                "SELECT count(*) FROM procrastinate_workers WHERE last_heartbeat > now() - interval '1 minute'"
            ))
    except SQLAlchemyError:
        return {"available": False, "jobs": {}, "workers_alive": None}
    return {"available": True, "jobs": {k: int(v) for k, v in counts.items()}, "workers_alive": int(workers or 0)}


def last_pangeai_call(connection: Connection) -> str | None:
    return connection.scalar(text("SELECT max(ts_utc) FROM receipts WHERE source = 'pangeai'"))


def _stored_files(root: Path):
    """(key, path, stat) of every file in the store's <2 hex>/<64 hex> layout."""
    if not root.is_dir():
        return
    for prefix in os.scandir(root):
        if not (prefix.is_dir(follow_symlinks=False) and re.fullmatch(r"[0-9a-f]{2}", prefix.name)):
            continue
        for entry in os.scandir(prefix.path):
            if entry.is_file(follow_symlinks=False) and _HEX.fullmatch(entry.name) and entry.name[:2] == prefix.name:
                yield entry.name, Path(entry.path), entry.stat(follow_symlinks=False)


def store_status(storage: LocalStorage, referenced: set[str]) -> dict[str, Any]:
    files = size = unused = unused_bytes = 0
    for key, _, stat in _stored_files(storage.root):
        files += 1
        size += stat.st_size
        if key not in referenced:
            unused += 1
            unused_bytes += stat.st_size
    return {"files": files, "bytes": size, "unused_files": unused, "unused_bytes": unused_bytes,
            "disk": disk_status(storage)}


def disk_status(storage: LocalStorage) -> dict[str, int] | None:
    probe = storage.root if storage.root.exists() else storage.root.parent
    try:
        total, used, free = shutil.disk_usage(probe)
    except OSError:
        return None
    return {"total": total, "used": used, "free": free}


# --- changing ------------------------------------------------------------------------

def _remove(storage: LocalStorage, keys, result: GcResult) -> None:
    for key in keys:
        path = storage.path(key)
        try:
            size = path.stat().st_size
            path.unlink()
        except FileNotFoundError:
            continue
        result.removed_files += 1
        result.freed_bytes += size


def _refuse_if_busy(connection: Connection) -> None:
    busy = connection.scalar(select(projects.c.id).where(projects.c.status.in_(BUSY)).limit(1))
    if busy is not None:
        raise ProjectBusy(f"Project {busy} is importing; try again when it is done")


def delete_project(engine: Engine, storage: LocalStorage, project_id: str) -> GcResult:
    """Delete a project with every row that names it, then the stored files only it used.

    The revision-history triggers let the cascade through because the project row is
    gone first (alembic 0007). Refused while the project itself imports. While another
    project imports, its import may be storing one of these files again, so the files
    stay and a later clean-up removes them. The call log keeps its PangeAI calls.
    """
    with engine.begin() as connection:
        row = connection.execute(select(projects.c.status).where(projects.c.id == project_id)
                                 .with_for_update()).first()
        if row is None:
            raise UnknownProject(project_id)
        if row.status in BUSY:
            raise ProjectBusy(f"Project is {row.status}")
        own = set(project_files(connection).get(project_id, {}))
        connection.execute(projects.delete().where(projects.c.id == project_id))
        still_used = referenced_keys(connection)
        others_busy = connection.scalar(
            select(projects.c.id).where(projects.c.status.in_(BUSY)).limit(1)) is not None
    result = GcResult()
    unused = sorted(own - still_used)
    if others_busy:
        result.kept_files = len(unused)
    else:
        _remove(storage, unused, result)
    return result


def collect_garbage(engine: Engine, storage: LocalStorage, grace_seconds: int = GC_GRACE_SECONDS) -> GcResult:
    """Remove stored files that no row names and that are older than the grace period."""
    with engine.connect() as connection:
        _refuse_if_busy(connection)
        referenced = referenced_keys(connection)
    result = GcResult()
    cutoff = time.time() - grace_seconds
    unused = []
    for key, _, stat in _stored_files(storage.root):
        if key in referenced:
            continue
        if stat.st_mtime > cutoff:
            result.kept_files += 1
        else:
            unused.append(key)
    _remove(storage, unused, result)
    return result

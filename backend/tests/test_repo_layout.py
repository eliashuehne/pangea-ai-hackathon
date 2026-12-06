"""Guardrails for the repo layout and the docs that describe it.

They fail when a PR adds a new top-level folder or a new script in scripts/,
or when a doc links to or names a repo path that does not exist. To add a
top-level folder or a script on purpose, add it to the lists below in the same
PR and say why in the PR description (AGENTS.md: analysis code goes into
backend/twin_api/, not into scripts/ or a new folder).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Top-level folders. plan/, systems/, features/ and network/ hold outputs of the
# Valencia modules; pangeai-video/ holds the submission film / demoreel project.
# Do not add more output folders at the top level.
ROOT_FOLDERS = {
    "backend", "contracts", "data", "docs", "features", "network", "pangeai-video",
    "plan", "requests", "scripts", "systems", "web",
}
# Files in scripts/: the call-log hook and one-off repo tools. grid_stats.py and
# network_check.py stay as entry points because register receipts name them.
# fetch_osm_services.py (#114) is a one-off Overpass download; its job overlaps
# twin_api/opendata/osm.py and should move there. record/ (#184) is the film
# recorder that steps the page clock frame by frame (Node, one-off film tool).
SCRIPTS = {
    "bonus", "call_stats.py", "calllog.py", "catalog.py", "fetch_osm_services.py",
    "grid_stats.py", "network_check.py", "record", "screening_table.py", "workboard.py",
}
# Folders that are git-ignored or created by tools, never committed.
IGNORED = {"node_modules", "__pycache__"}
# Paths docs name on purpose that are never committed (local secrets).
NOT_COMMITTED = {"web/.env"}

DOCS = [
    "AGENTS.md", "ARCHITECTURE.md", "README.md", "CLAUDE.md",
    "backend/twin_api/AGENTS.md", "web/AGENTS.md", "contracts/AGENTS.md",
    *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "docs").rglob("*.md")),
]
# Docs whose `code` paths are checked too (the hand-written architecture docs).
PATH_DOCS = [
    "AGENTS.md", "ARCHITECTURE.md", "docs/decisions.md",
    "backend/twin_api/AGENTS.md", "web/AGENTS.md", "contracts/AGENTS.md",
]

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CODE = re.compile(r"`([^`\s]+)`")
TOP = ("backend/", "web/", "contracts/", "data/", "docs/", "scripts/", ".github/")


def _tracked() -> list[str] | None:
    """Tracked files (plus new files staged for commit), or None outside a git checkout.

    Untracked local folders (a checkout of another branch, tool output) do not count."""
    try:
        out = subprocess.run(["git", "ls-files", "--cached"], cwd=ROOT, capture_output=True,
                             text=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return out.splitlines()


def _entries(folder: str) -> set[str]:
    """Names directly under folder ("" for the repo root): folders only at the root."""
    tracked = _tracked()
    prefix = f"{folder}/" if folder else ""
    if tracked is None:
        names = {p.name for p in (ROOT / folder).iterdir() if folder or p.is_dir()}
    else:
        names = set()
        for path in tracked:
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix):].split("/")
            if folder or len(rest) > 1:
                names.add(rest[0])
    return {n for n in names if not n.startswith(".")} - IGNORED


def test_no_new_top_level_folders():
    extra = _entries("") - ROOT_FOLDERS
    assert not extra, (
        f"new top-level folders {sorted(extra)}: put code in backend/twin_api/ or web/, "
        "data in data/; or add the folder to ROOT_FOLDERS with a reason in the PR"
    )


def test_no_new_scripts():
    extra = _entries("scripts") - SCRIPTS
    assert not extra, (
        f"new files in scripts/ {sorted(extra)}: analysis goes into a module under "
        "backend/twin_api/ (run with uv run python -m twin_api.<module>)"
    )


def _links(doc: str):
    text = (ROOT / doc).read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    for target in LINK.findall(text):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
            continue
        yield target.split("#", 1)[0]


@pytest.mark.parametrize("doc", DOCS)
def test_doc_links_exist(doc):
    base = (ROOT / doc).parent
    missing = [t for t in _links(doc) if t and not (base / t).exists()]
    assert not missing, f"{doc} links to paths that do not exist: {missing}"


def _code_paths(doc: str):
    text = (ROOT / doc).read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    for token in CODE.findall(text):
        token = token.rstrip(".,:;)")
        if token in NOT_COMMITTED or not token.startswith(TOP) or re.search(r"[<>*{}$]|\.\.\.", token):
            continue
        yield token.split("#", 1)[0]


@pytest.mark.parametrize("doc", PATH_DOCS)
def test_doc_code_paths_exist(doc):
    base = (ROOT / doc).parent
    missing = [t for t in _code_paths(doc) if not (ROOT / t).exists() and not (base / t).exists()]
    assert not missing, f"{doc} names repo paths that do not exist: {missing}"

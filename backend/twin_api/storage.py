"""Content-addressed file storage for revision assets (export_grid GeoTIFFs).

A file is stored under the SHA-256 of its bytes, so the same export imported twice
is kept once and a stored file never changes. ``TWIN_ASSET_ROOT`` sets the folder;
the default is ``<repo>/.assets``. Compose puts it on the persistent ``assets``
volume. Standard library only.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .paths import REPO_ROOT

_KEY = re.compile(r"^[0-9a-f]{64}$")
_CHUNK = 1 << 20


@dataclass(frozen=True)
class StoredFile:
    key: str  # the SHA-256 of the bytes, hex
    bytes: int
    sha256: str


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path(self, key: str) -> Path:
        if not _KEY.match(key):
            raise ValueError("storage key must be a SHA-256 hex digest")
        return self.root / key[:2] / key

    def put(self, source: Path) -> StoredFile:
        sha, size = sha256_file(source)
        target = self.path(sha)
        if not (target.is_file() and target.stat().st_size == size):
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".put-")
            try:
                with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
                    shutil.copyfileobj(src, out, _CHUNK)
                os.replace(tmp, target)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        return StoredFile(key=sha, bytes=size, sha256=sha)


def default_storage() -> LocalStorage:
    return LocalStorage(Path(os.environ.get("TWIN_ASSET_ROOT") or REPO_ROOT / ".assets"))

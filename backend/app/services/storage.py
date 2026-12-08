"""Private local file storage (development MVP).

- Files live under settings.private_storage_dir (default backend/storage), which is
  never mounted as a static folder: files are returned only through authenticated,
  permission-checked API endpoints.
- Keys are built by the server from database ids (never from user input), and every
  path is checked to stay inside the storage root.
- Writes are atomic (temp file, then rename), so a crash never leaves half a file.
- A cloud object store (S3 / R2) can replace this module later with the same functions.
"""

import os
import uuid
from pathlib import Path

from app.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[2]


def root() -> Path:
    configured = Path(get_settings().private_storage_dir)
    base = configured if configured.is_absolute() else BACKEND_DIR / configured
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


def _path(key: str) -> Path:
    base = root()
    path = (base / key).resolve()
    if base not in path.parents:
        raise ValueError("Invalid storage key")
    return path


def save_bytes(key: str, data: bytes) -> None:
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def read_bytes(key: str) -> bytes:
    return _path(key).read_bytes()


def exists(key: str) -> bool:
    return _path(key).is_file()


def file_path(key: str) -> Path:
    return _path(key)


def delete(key: str) -> None:
    path = _path(key)
    if path.is_file():
        path.unlink()

"""File-system helpers: private permissions and crash-safe writes.

Everything this app writes (plans, transcripts, call reports, session history) can hold account
details, so new files and folders are readable only by the owner (files 0600, folders 0700).
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable


def restrict_new_files() -> None:
    """Make every file and folder this process creates private to the current user."""
    os.umask(0o077)


def lock_down(folders: Iterable[Path]) -> None:
    """Tighten permissions on folders (and their files) saved before permissions were enforced."""
    for folder in folders:
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            os.chmod(folder, 0o700)
            for f in folder.iterdir():
                if f.is_file() and not f.is_symlink():
                    os.chmod(f, 0o600)
        except OSError:
            pass


def atomic_write_text(path: Path, text: str) -> None:
    """Write `text` to `path` so readers see either the old file or the new one, never half of it.

    Each write uses its own temporary file, so concurrent writers can't trip over each other.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o600)
        _replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _replace(src: str, dst: Path, attempts: int = 10) -> None:
    """os.replace, retried briefly: on Windows it fails while another thread is reading `dst`."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05)


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2))


def read_json(path: Path, default: Any = None) -> Any:
    """Parsed JSON from `path`, or `default` if it's missing or unreadable."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return default


def is_file_in(path: Path, folder: Path) -> bool:
    """True if `path` is a regular file directly inside `folder` (guards deletes and reads)."""
    try:
        return path.resolve().parent == folder.resolve() and path.is_file()
    except OSError:
        return False

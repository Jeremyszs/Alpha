"""Folder allowlist, path resolution and the undo stack."""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import settings

KNOWN_FOLDERS = {
    "desktop": "Desktop", "documents": "Documents", "docs": "Documents",
    "downloads": "Downloads", "download": "Downloads", "pictures": "Pictures",
    "photos": "Pictures", "music": "Music", "videos": "Videos", "home": "",
}


def resolve(path: str) -> Path:
    """Turn 'downloads', '~/x', '%USERPROFILE%\\x' or a relative name into an absolute path."""
    raw = os.path.expandvars(path.strip().strip('"'))
    key = raw.lower().rstrip("\\/")
    if key in KNOWN_FOLDERS:
        return Path.home() / KNOWN_FOLDERS[key]
    first, _, rest = raw.replace("\\", "/").partition("/")
    if first.lower() in KNOWN_FOLDERS and rest:
        return Path.home() / KNOWN_FOLDERS[first.lower()] / rest
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path.home() / p
    return p.resolve()


def is_allowed(p: Path) -> bool:
    p = p.resolve()
    return any(p == root.resolve() or root.resolve() in p.parents for root in settings.allowlist)


def ensure_allowed(p: Path) -> Path:
    if not is_allowed(p):
        roots = ", ".join(str(r) for r in settings.allowlist)
        raise PermissionError(
            f"{p} is outside the approved folders ({roots}). "
            "Tell the user; they can add it to DESKAI_ALLOWLIST in .env.")
    return p


@dataclass
class UndoEntry:
    label: str
    fn: Callable[[], str]


UNDO: deque[UndoEntry] = deque(maxlen=30)


def push_undo(label: str, fn: Callable[[], str]) -> None:
    UNDO.append(UndoEntry(label, fn))


def pop_undo() -> str:
    if not UNDO:
        return "Nothing to undo."
    entry = UNDO.pop()
    return f"Undid: {entry.label}. {entry.fn()}"

"""Folder allowlist, sensitive paths, path resolution and the undo stack."""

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

RISKY_EXT = frozenset({
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".lnk", ".url", ".hta", ".msi", ".scr", ".reg", ".cpl", ".msc", ".pif",
    ".py", ".pyw", ".jar", ".application", ".appref-ms", ".psm1", ".ws",
})

_PRIVATE_PARTS = frozenset({
    ".env", "mcp.json", ".ssh", ".aws", "browser-pairing.json", "browser-pairing.tmp", "user data", "firefox",
    "chrome-profile", "chrome_profile", "browser-profile", "browser_profile",
    "chrome profile", "chromium profile", "browser profile",
    "opera stable", "opera gx stable",
})


def resolve(path: str, *, canonical: bool = True) -> Path:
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
    return p.resolve() if canonical else p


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


def has_risky_extension(path: Path) -> bool:
    # Windows may ignore trailing dots/spaces or address an alternate stream of the file.
    name = path.name.split(":", 1)[0].rstrip(" .").casefold()
    return Path(name).suffix in RISKY_EXT or name in RISKY_EXT


def readable_text_path(path: str) -> Path:
    def check(p: Path) -> None:
        if str(p).startswith(("\\\\.\\", "\\\\?\\")):
            raise PermissionError("Reading Windows device or extended paths is not allowed.")
        parts = p.parts[1:] if p.anchor else p.parts
        if any(":" in part for part in parts):
            raise PermissionError("Reading alternate data streams is not allowed.")
        if os.name == "nt" and any(os.path.isreserved(part) for part in parts if part != ".."):
            raise PermissionError("Reading reserved Windows paths is not allowed.")
        names = {part.rstrip(" .").casefold() for part in parts}
        if names & _PRIVATE_PARTS or any(name.startswith(".env.") for name in names):
            raise PermissionError("Reading files in sensitive locations is not allowed.")

    raw = resolve(path, canonical=False)
    check(raw)
    target = ensure_allowed(raw.resolve(strict=True))
    check(target)
    if not target.is_file():
        raise FileNotFoundError(f"{target} is not a regular file.")
    return target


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

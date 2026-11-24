"""Folder allowlist, sensitive paths, path resolution and the undo stack."""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import config as _config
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


def is_private_part(name: str) -> bool:
    cleaned = name.rstrip(" .").casefold()
    return cleaned in _PRIVATE_PARTS or cleaned.startswith(".env.")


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
        if any(is_private_part(part) for part in parts):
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
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


UNDO: deque[UndoEntry] = deque(maxlen=30)
_UNDO_LOCK = threading.Lock()


def push_undo(label: str, fn: Callable[[], str]) -> str:
    entry = UndoEntry(label, fn)
    with _UNDO_LOCK:
        UNDO.append(entry)
    return entry.id


def has_undo(undo_id: str | None) -> bool:
    if not undo_id:
        return False
    with _UNDO_LOCK:
        return any(e.id == undo_id for e in UNDO)


def pop_undo() -> str:
    with _UNDO_LOCK:
        if not UNDO:
            return "Nothing to undo."
        entry = UNDO.pop()
    return f"Undid: {entry.label}. {entry.fn()}"


def undo_by_id(undo_id: str) -> tuple[bool, str]:
    """Execute and remove a specific undo entry by its unique id."""
    entry: UndoEntry | None = None
    with _UNDO_LOCK:
        for item in UNDO:
            if item.id == undo_id:
                entry = item
                UNDO.remove(item)
                break
    if entry is None:
        return False, "That action can no longer be undone."
    try:
        detail = entry.fn()
    except Exception as exc:  # noqa: BLE001
        return False, f"Could not undo {entry.label}: {exc}"
    return True, f"Undid: {entry.label}. {detail}"


# -- Activity history persistence --------------------------------------------

HISTORY_FILE = getattr(_config, "DATA_DIR", Path.home() / ".deskai") / "history.jsonl"
HISTORY_MAX = 50
_HISTORY_LOCK = threading.Lock()


def _read_history_raw(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("id"):
                entries.append(obj)
    except OSError:
        return []
    return entries


def _write_history_raw(path: Path, entries: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = entries[-HISTORY_MAX:]
    payload = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in trimmed)
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def record_history(
    command: str,
    summary: str,
    actions: list[dict[str, Any]],
    *,
    undo_id: str | None = None,
    undo_label: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Append a completed command to history.jsonl, keeping the last HISTORY_MAX entries."""
    target = path or HISTORY_FILE
    entry: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "command": command[:500],
        "summary": summary[:500],
        "actions": [
            {
                "tool": str(a.get("tool", ""))[:80],
                "label": str(a.get("label", ""))[:160],
                "result": str(a.get("result", ""))[:240],
            }
            for a in actions[:40]
        ],
    }
    if undo_id:
        entry["undo_id"] = undo_id
        if undo_label:
            entry["undo_label"] = undo_label[:160]
        entry["undone"] = False
    with _HISTORY_LOCK:
        entries = _read_history_raw(target)
        entries.append(entry)
        try:
            _write_history_raw(target, entries)
        except OSError:
            pass
    return entry


def load_history(limit: int = HISTORY_MAX, *, path: Path | None = None) -> list[dict[str, Any]]:
    """Return recent commands newest-first, annotated with live `can_undo` availability."""
    target = path or HISTORY_FILE
    with _HISTORY_LOCK:
        entries = _read_history_raw(target)
    recent = entries[-max(1, min(limit, HISTORY_MAX)):]
    out: list[dict[str, Any]] = []
    for item in reversed(recent):
        copy = dict(item)
        uid = copy.get("undo_id")
        copy["can_undo"] = bool(uid and not copy.get("undone") and has_undo(str(uid)))
        out.append(copy)
    return out


def mark_history_undone(undo_id: str, *, path: Path | None = None) -> bool:
    """Mark the history entry matching `undo_id` as undone."""
    if not undo_id:
        return False
    target = path or HISTORY_FILE
    changed = False
    with _HISTORY_LOCK:
        entries = _read_history_raw(target)
        for item in entries:
            if item.get("undo_id") == undo_id and not item.get("undone"):
                item["undone"] = True
                changed = True
        if changed:
            try:
                _write_history_raw(target, entries)
            except OSError:
                return False
    return changed

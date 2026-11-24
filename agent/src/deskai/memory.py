"""Personal memory & aliases: atomic JSON persistence at ~/.deskai/memory.json.

Each entry has the shape:
  {
    "id": "a1b2c3d4e5f6",
    "key": "work folder",
    "value": "C:\\Users\\you\\Projects\\acme",
    "category": "alias",
    "updated_at": "2026-11-24T12:00:00+00:00"
  }
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config as _config

log = logging.getLogger("deskai.memory")

_DATA_DIR: Path = getattr(_config, "DATA_DIR", Path.home() / ".deskai")
MEMORY_FILE: Path = getattr(_config, "MEMORY_FILE", _DATA_DIR / "memory.json")

MAX_MEMORIES = 100
MAX_KEY_LEN = 120
MAX_VALUE_LEN = 500
MAX_CATEGORY_LEN = 32
VALID_CATEGORIES = ("general", "alias", "preference", "path", "contact", "app")

_LOCK = threading.RLock()
_CATEGORY_RE = re.compile(r"[^a-z0-9_-]+")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _collapse(text: str) -> str:
    return " ".join((text or "").split())


def normalize_category(category: str | None) -> str:
    raw = _CATEGORY_RE.sub("-", (category or "").strip().lower()).strip("-_")
    if not raw:
        return "general"
    return raw[:MAX_CATEGORY_LEN]


def _normalize_entry(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    key = _collapse(str(raw.get("key") or ""))[:MAX_KEY_LEN]
    value = str(raw.get("value") or "").strip()[:MAX_VALUE_LEN]
    if not key or not value:
        return None
    entry_id = str(raw.get("id") or "").strip() or uuid.uuid4().hex[:12]
    category = normalize_category(str(raw.get("category") or "general"))
    updated_at = str(raw.get("updated_at") or "").strip() or _now_iso()
    return {
        "id": entry_id,
        "key": key,
        "value": value,
        "category": category,
        "updated_at": updated_at,
    }


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(staging, path)


def _read_raw(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("failed reading memory file %s: %s", path, exc)
        return []
    raw_items = data.get("items", []) if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return []
    seen_ids: set[str] = set()
    items: list[dict[str, str]] = []
    for raw in raw_items:
        entry = _normalize_entry(raw)
        if entry is None:
            continue
        if entry["id"] in seen_ids:
            entry["id"] = uuid.uuid4().hex[:12]
        seen_ids.add(entry["id"])
        items.append(entry)
    return items[:MAX_MEMORIES]


def _sort_entries(items: list[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(items, key=lambda e: (e["category"].lower(), e["key"].lower(), e["id"]))


def _write_entries(path: Path, items: list[dict[str, str]]) -> None:
    _atomic_write_json(path, {"version": 1, "items": _sort_entries(items)})


def list_memories(
    *,
    category: str = "",
    query: str = "",
    path: Path | None = None,
) -> list[dict[str, str]]:
    """Return memories deterministically sorted by (category, key, id)."""
    target = path or MEMORY_FILE
    with _LOCK:
        items = _sort_entries(_read_raw(target))
    cat = normalize_category(category) if (category or "").strip() else ""
    q = (query or "").strip().lower()
    if cat:
        items = [e for e in items if e["category"] == cat]
    if q:
        items = [
            e for e in items
            if q in e["key"].lower() or q in e["value"].lower() or q in e["category"].lower()
        ]
    return items


def save_memory(
    key: str,
    value: str,
    category: str = "general",
    *,
    entry_id: str | None = None,
    path: Path | None = None,
) -> dict[str, str]:
    """Create or update a personal memory entry and persist atomically."""
    clean_key = _collapse(key)[:MAX_KEY_LEN]
    clean_value = (value or "").strip()[:MAX_VALUE_LEN]
    if not clean_key:
        raise ValueError("Memory key is required.")
    if not clean_value:
        raise ValueError("Memory value is required.")
    clean_cat = normalize_category(category)
    clean_id = (entry_id or "").strip() or None
    now = _now_iso()

    target = path or MEMORY_FILE
    with _LOCK:
        items = _read_raw(target)
        key_fold = clean_key.casefold()

        if clean_id is not None:
            idx = next((i for i, e in enumerate(items) if e["id"] == clean_id), None)
            if idx is None:
                raise KeyError(f"No memory found with id '{clean_id}'.")
            conflict = next(
                (e for e in items if e["id"] != clean_id and e["key"].casefold() == key_fold),
                None,
            )
            if conflict is not None:
                raise ValueError(f"A memory for '{clean_key}' already exists.")
            updated = {
                "id": clean_id,
                "key": clean_key,
                "value": clean_value,
                "category": clean_cat,
                "updated_at": now,
            }
            items[idx] = updated
            saved = updated
        else:
            existing_idx = next((i for i, e in enumerate(items) if e["key"].casefold() == key_fold), None)
            if existing_idx is not None:
                saved = {
                    "id": items[existing_idx]["id"],
                    "key": clean_key,
                    "value": clean_value,
                    "category": clean_cat,
                    "updated_at": now,
                }
                items[existing_idx] = saved
            else:
                saved = {
                    "id": uuid.uuid4().hex[:12],
                    "key": clean_key,
                    "value": clean_value,
                    "category": clean_cat,
                    "updated_at": now,
                }
                items.append(saved)
                if len(items) > MAX_MEMORIES:
                    # Evict the oldest updated_at entries first to stay cleanly capped.
                    items.sort(key=lambda e: (e["updated_at"], e["id"]))
                    items = items[-MAX_MEMORIES:]

        _write_entries(target, items)
        return dict(saved)


def delete_memory(identifier: str, *, path: Path | None = None) -> dict[str, str]:
    """Delete a memory by exact id or case-insensitive key."""
    ident = (identifier or "").strip()
    if not ident:
        raise ValueError("Memory id or key is required.")
    target = path or MEMORY_FILE
    with _LOCK:
        items = _read_raw(target)
        idx = next((i for i, e in enumerate(items) if e["id"] == ident), None)
        if idx is None:
            ident_fold = _collapse(ident).casefold()
            idx = next((i for i, e in enumerate(items) if e["key"].casefold() == ident_fold), None)
        if idx is None:
            raise KeyError(f"No memory found matching '{ident}'.")
        removed = items.pop(idx)
        _write_entries(target, items)
        return dict(removed)


def memory_block(*, path: Path | None = None) -> str:
    """Compact deterministic listing for injection into prompt.py's static prefix."""
    items = list_memories(path=path)
    if not items:
        return "(none yet)"
    lines = []
    for item in items:
        val = _collapse(item["value"])
        lines.append(f"- [{item['category']}] {item['key']}: {val}")
    return "\n".join(lines)

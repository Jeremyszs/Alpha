"""Saved custom model endpoints persisted in ~/.deskai/endpoints.json.

Each saved endpoint stores:
  - id: unique slug identifier
  - name: human-friendly label (e.g. "OpenRouter Sonnet", "Local Qwen")
  - base_url: OpenAI-compatible base URL (http:// or https://)
  - model: target model ID to test and use
  - api_key: stored encrypted via Windows DPAPI when available (fallback plain
    only on non-Windows systems where DPAPI is unavailable)

Security notes:
  - `list_endpoints()` returns metadata only (`has_api_key`, `api_key_masked`),
    never raw secrets.
  - `get_endpoint_resolved(id)` decrypts the API key for local backend probing
    or when the user explicitly loads the endpoint into Settings.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import config as _config
from .vault import dpapi_available, dpapi_protect, dpapi_unprotect

log = logging.getLogger("deskai.endpoints")

ENDPOINTS_FILE: Path = getattr(_config, "ENDPOINTS_FILE", Path.home() / ".deskai" / "endpoints.json")
MAX_ENDPOINTS = 50

_LOCK = threading.RLock()
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_DPAPI_ENTROPY = b"deskai-saved-endpoints-v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", (name or "").strip().lower()).strip("-")
    return slug[:40]


def mask_api_key(api_key: str) -> str:
    key = (api_key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "••••"
    return f"{key[:4]}…{key[-4:]}"


def _validate_base_url(base_url: str) -> str:
    raw = (base_url or "").strip()
    if not raw:
        raise ValueError("Endpoint URL is required.")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Endpoint URL must start with http:// or https://.")
    return raw


def _encrypt_key(api_key: str) -> tuple[str, str]:
    """Return (dpapi_b64, plain_fallback). Uses DPAPI on Windows."""
    clean = (api_key or "").strip()
    if not clean:
        return "", ""
    if dpapi_available():
        try:
            blob = dpapi_protect(clean.encode("utf-8"), entropy=_DPAPI_ENTROPY)
            return base64.b64encode(blob).decode("ascii"), ""
        except Exception as exc:  # noqa: BLE001
            log.warning("DPAPI protect failed for saved endpoint key: %s", exc)
    return "", clean


def _decrypt_key(record: dict[str, Any]) -> str:
    enc = str(record.get("api_key_dpapi") or "").strip()
    if enc:
        if not dpapi_available():
            return ""
        try:
            raw = base64.b64decode(enc.encode("ascii"))
            return dpapi_unprotect(raw, entropy=_DPAPI_ENTROPY).decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            log.warning("DPAPI unprotect failed for saved endpoint '%s': %s", record.get("id", ""), exc)
            return ""
    return str(record.get("api_key") or "").strip()


def _opt_cost(value: Any, label: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a valid number.") from None
    if num < 0:
        raise ValueError(f"{label} cannot be negative.")
    return round(num, 6)


def _to_public(record: dict[str, Any]) -> dict[str, Any]:
    key = _decrypt_key(record)
    return {
        "id": str(record.get("id") or ""),
        "name": str(record.get("name") or ""),
        "base_url": str(record.get("base_url") or ""),
        "model": str(record.get("model") or ""),
        "has_api_key": bool(key),
        "api_key_masked": mask_api_key(key),
        "input_cost_per_1m": record.get("input_cost_per_1m"),
        "output_cost_per_1m": record.get("output_cost_per_1m"),
        "created_at": str(record.get("created_at") or ""),
        "updated_at": str(record.get("updated_at") or ""),
    }


def _load_raw(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or ENDPOINTS_FILE
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Could not read %s: %s", target, exc)
        return []
    items = data.get("endpoints") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        eid = _slugify(str(item.get("id") or item.get("name") or ""))
        name = str(item.get("name") or "").strip()
        base_url = str(item.get("base_url") or "").strip()
        model = str(item.get("model") or "").strip()
        if not eid or not name or not base_url or eid in seen:
            continue
        seen.add(eid)
        rec: dict[str, Any] = {
            "id": eid,
            "name": name,
            "base_url": base_url,
            "model": model,
            "created_at": str(item.get("created_at") or ""),
            "updated_at": str(item.get("updated_at") or ""),
        }
        if item.get("api_key_dpapi"):
            rec["api_key_dpapi"] = str(item["api_key_dpapi"])
        elif item.get("api_key"):
            rec["api_key"] = str(item["api_key"])
        for cost_key in ("input_cost_per_1m", "output_cost_per_1m"):
            if item.get(cost_key) is not None:
                try:
                    val = float(item[cost_key])
                    if val >= 0:
                        rec[cost_key] = round(val, 6)
                except (TypeError, ValueError):
                    pass
        out.append(rec)
    return out


def _write_raw(records: list[dict[str, Any]], path: Path | None = None) -> None:
    target = path or ENDPOINTS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "endpoints": records}
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def list_endpoints(*, path: Path | None = None) -> list[dict[str, Any]]:
    """Return all saved endpoints with masked API key metadata."""
    with _LOCK:
        return [_to_public(r) for r in _load_raw(path)]


def get_endpoint_resolved(endpoint_id: str, *, path: Path | None = None) -> dict[str, Any] | None:
    """Return a saved endpoint including its decrypted API key, or None if not found."""
    target_id = _slugify(endpoint_id)
    if not target_id:
        return None
    with _LOCK:
        for rec in _load_raw(path):
            if rec["id"] == target_id:
                return _resolve_record(rec)
    return None


def save_endpoint(
    payload: dict[str, Any],
    *,
    old_id: str = "",
    path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a saved custom endpoint."""
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("Endpoint name is required.")
    if len(name) > 80:
        raise ValueError("Endpoint name must be 80 characters or fewer.")

    base_url = _validate_base_url(str(payload.get("base_url") or ""))
    model = str(payload.get("model") or "").strip()
    if not model:
        raise ValueError("Model ID is required.")
    in_cost = _opt_cost(payload.get("input_cost_per_1m"), "Input cost per 1M tokens")
    out_cost = _opt_cost(payload.get("output_cost_per_1m"), "Output cost per 1M tokens")

    keep_existing_key = bool(payload.get("keep_api_key", False))
    raw_key = payload.get("api_key")
    has_key_arg = raw_key is not None
    clean_key = str(raw_key or "").strip() if has_key_arg else ""

    with _LOCK:
        records = _load_raw(path)
        prev_id = _slugify(old_id) if old_id else ""
        existing_idx: int | None = None
        existing_rec: dict[str, Any] | None = None

        if prev_id:
            for i, rec in enumerate(records):
                if rec["id"] == prev_id:
                    existing_idx = i
                    existing_rec = rec
                    break

        new_id = _slugify(str(payload.get("id") or "") or name)
        if not new_id:
            raise ValueError("Endpoint name must contain at least one letter or number.")

        # If creating a new endpoint whose slug collides, disambiguate unless updating same id.
        if existing_idx is None:
            used_ids = {r["id"] for r in records}
            if new_id in used_ids:
                base_slug = new_id[:36]
                n = 2
                while f"{base_slug}-{n}" in used_ids:
                    n += 1
                new_id = f"{base_slug}-{n}"
            if len(records) >= MAX_ENDPOINTS:
                raise ValueError(f"You can save at most {MAX_ENDPOINTS} endpoints.")
        else:
            # Check rename collision with another record
            for i, rec in enumerate(records):
                if i != existing_idx and rec["id"] == new_id:
                    raise ValueError(f"Another saved endpoint is already named '{rec['name']}'.")

        now = _now_iso()
        record: dict[str, Any] = {
            "id": new_id,
            "name": name,
            "base_url": base_url,
            "model": model,
            "created_at": existing_rec.get("created_at", now) if existing_rec else now,
            "updated_at": now,
        }
        if in_cost is not None:
            record["input_cost_per_1m"] = in_cost
        if out_cost is not None:
            record["output_cost_per_1m"] = out_cost

        if keep_existing_key and not clean_key and existing_rec is not None:
            if existing_rec.get("api_key_dpapi"):
                record["api_key_dpapi"] = existing_rec["api_key_dpapi"]
            elif existing_rec.get("api_key"):
                record["api_key"] = existing_rec["api_key"]
        else:
            dpapi_b64, plain = _encrypt_key(clean_key)
            if dpapi_b64:
                record["api_key_dpapi"] = dpapi_b64
            elif plain:
                record["api_key"] = plain

        if existing_idx is not None:
            records[existing_idx] = record
        else:
            records.append(record)

        _write_raw(records, path)
        return _to_public(record)


def delete_endpoint(endpoint_id: str, *, path: Path | None = None) -> bool:
    """Delete a saved endpoint by ID. Returns True if removed."""
    target_id = _slugify(endpoint_id)
    if not target_id:
        return False
    with _LOCK:
        records = _load_raw(path)
        kept = [r for r in records if r["id"] != target_id]
        if len(kept) == len(records):
            return False
        _write_raw(kept, path)
        return True


def _resolve_record(rec: dict[str, Any]) -> dict[str, Any]:
    key = _decrypt_key(rec)
    return {
        "id": rec["id"],
        "name": rec["name"],
        "base_url": rec["base_url"],
        "model": rec["model"],
        "api_key": key,
        "has_api_key": bool(key),
        "api_key_masked": mask_api_key(key),
        "input_cost_per_1m": rec.get("input_cost_per_1m"),
        "output_cost_per_1m": rec.get("output_cost_per_1m"),
        "created_at": rec.get("created_at", ""),
        "updated_at": rec.get("updated_at", ""),
    }


def find_endpoint(identifier: str, *, path: Path | None = None) -> dict[str, Any] | None:
    """Resolve a saved endpoint by ID, name, model ID, or unique prefix/substring."""
    raw = (identifier or "").strip()
    if not raw:
        return None
    slug = _slugify(raw)
    low = raw.casefold()
    with _LOCK:
        records = _load_raw(path)
        for rec in records:
            if slug and rec["id"] == slug:
                return _resolve_record(rec)
        for rec in records:
            if rec["name"].casefold() == low:
                return _resolve_record(rec)
        for rec in records:
            if rec["model"].casefold() == low:
                return _resolve_record(rec)
        prefix_matches = [
            rec for rec in records
            if rec["name"].casefold().startswith(low) or rec["model"].casefold().startswith(low)
        ]
        if len(prefix_matches) == 1:
            return _resolve_record(prefix_matches[0])
        sub_matches = [
            rec for rec in records
            if low in rec["name"].casefold() or low in rec["model"].casefold()
        ]
        if len(sub_matches) == 1:
            return _resolve_record(sub_matches[0])
    return None


_SLASH_MODEL_RE = re.compile(r"^\s*/models?\b(.*)$", re.I)
_VOICE_MODEL_TO_RE = re.compile(
    r"^\s*(?:please\s+)?(?:switch|change|set)\s+(?:the\s+|my\s+)?model\s+to\s+(.+?)\s*[.!?]*$",
    re.I,
)
_VOICE_USE_MODEL_RE = re.compile(
    r"^\s*(?:please\s+)?use\s+(?:the\s+)?model\s+(.+?)\s*[.!?]*$",
    re.I,
)
_VOICE_SWITCH_MODEL_SUFFIX_RE = re.compile(
    r"^\s*(?:please\s+)?(?:switch|change|set|use)\s+(?:to\s+)?(?:the\s+)?(.+?)\s+model\s*[.!?]*$",
    re.I,
)


def parse_model_command(text: str) -> tuple[bool, str]:
    """Check if text is '/model <name>' (or bare '/model') or an explicit voice model switch.

    Returns ``(matched, target_name)``. When ``matched`` is True and ``target_name``
    is empty (e.g. bare ``/model``), the caller should list saved endpoints.
    """
    raw = (text or "").strip()
    if not raw:
        return False, ""
    m = _SLASH_MODEL_RE.match(raw)
    if m:
        return True, m.group(1).strip()
    for pat in (_VOICE_MODEL_TO_RE, _VOICE_USE_MODEL_RE, _VOICE_SWITCH_MODEL_SUFFIX_RE):
        m = pat.match(raw)
        if m:
            target = m.group(1).strip().strip("\"'")
            if target:
                return True, target
    return False, ""

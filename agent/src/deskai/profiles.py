"""Switchable assistant profiles / modes persisted in ~/.deskai/profiles.json.

Each profile can override:
- persona (personality instructions appended in the system prompt)
- base_url / model (LLM endpoint and model ID)
- voice (cloud TTS voice when cloud_tts is enabled, or Piper voice locally)
- allowlist (optional subset of the user's base approved folders; never expands)

The active profile ID is persisted across restarts and applied live to settings,
brain.client, and TTS without restarting the Python agent.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config as _config
from .config import settings
from .safety import is_private_part, resolve as resolve_path

log = logging.getLogger("deskai.profiles")

PROFILES_FILE: Path = getattr(_config, "PROFILES_FILE", Path.home() / ".deskai" / "profiles.json")
MAX_PROFILES = 20

_LOCK = threading.RLock()
_SLUG_RE = re.compile(r"[^a-z0-9]+")

# Snapshot of the original .env-backed settings captured before any profile override.
_BASE_SETTINGS: dict[str, Any] | None = None

BUILTIN_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "id": "default",
        "name": "Default",
        "description": "Everyday desktop assistant using your base .env settings.",
        "builtin": True,
        "persona": "",
        "endpoint_id": "",
        "base_url": "",
        "model": "",
        "voice": "",
        "allowlist": [],
    },
    {
        "id": "coding",
        "name": "Coding",
        "description": "Concise, technical assistant tailored for software development.",
        "builtin": True,
        "persona": "Direct, technical, and concise. Prefer keyboard shortcuts, terminal commands, and exact error details.",
        "endpoint_id": "",
        "base_url": "",
        "model": "",
        "voice": "",
        "allowlist": [],
    },
    {
        "id": "research",
        "name": "Research",
        "description": "Thorough, structured assistant for reading, summarizing, and comparing information.",
        "builtin": True,
        "persona": "Thorough, analytical, and clear. Summarize key facts accurately and cite page or document titles.",
        "endpoint_id": "",
        "base_url": "",
        "model": "",
        "voice": "",
        "allowlist": [],
    },
)

_SLASH_MODE_RE = re.compile(r"^\s*/(?:mode|profile)\b(.*)$", re.I)
_VOICE_SWITCH_RE = re.compile(
    r"^\s*(?:please\s+)?(?:switch|change|set|go|activate|use|enter)\s+"
    r"(?:to\s+)?(?:the\s+)?(.+?)\s+(?:mode|profile)\s*[.!?]*$",
    re.I,
)
_VOICE_SWITCH_ALT_RE = re.compile(
    r"^\s*(?:please\s+)?(?:switch|change|set)\s+(?:my\s+)?(?:mode|profile)\s+to\s+(.+?)\s*[.!?]*$",
    re.I,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", (name or "").strip().lower()).strip("-")
    return slug[:40]


def capture_base_settings(*, force: bool = False) -> dict[str, Any]:
    """Capture the baseline .env settings once before profile overrides mutate them."""
    global _BASE_SETTINGS
    with _LOCK:
        if _BASE_SETTINGS is None or force:
            _BASE_SETTINGS = {
                "persona": str(getattr(settings, "persona", "") or ""),
                "base_url": str(getattr(settings, "base_url", "") or ""),
                "api_key": str(getattr(settings, "api_key", "") or ""),
                "model": str(getattr(settings, "model", "") or ""),
                "tts_voice": str(getattr(settings, "tts_voice", "") or ""),
                "piper_voice": str(getattr(settings, "piper_voice", "") or ""),
                "allowlist": [Path(p) for p in getattr(settings, "allowlist", [])],
            }
        return copy.deepcopy(_BASE_SETTINGS)


def reset_base_settings() -> None:
    """Reset the captured baseline (primarily for tests)."""
    global _BASE_SETTINGS
    with _LOCK:
        _BASE_SETTINGS = None


def update_base_model(*, base_url: str | None = None, api_key: str | None = None, model: str | None = None) -> None:
    """Sync the captured baseline endpoint/model after a live model hot-swap."""
    with _LOCK:
        if _BASE_SETTINGS is None:
            return
        if base_url is not None:
            _BASE_SETTINGS["base_url"] = str(base_url)
        if api_key is not None:
            _BASE_SETTINGS["api_key"] = str(api_key)
        if model is not None:
            _BASE_SETTINGS["model"] = str(model)


def _is_within_base_allowlist(candidate: Path, base_roots: list[Path]) -> bool:
    try:
        resolved = candidate.resolve()
    except OSError:
        return False
    parts = resolved.parts[1:] if resolved.anchor else resolved.parts
    if any(is_private_part(part) for part in parts):
        return False
    for root in base_roots:
        try:
            r = root.resolve()
        except OSError:
            continue
        if resolved == r or r in resolved.parents:
            return True
    return False


def _validate_allowlist_subset(raw_paths: list[str], base_roots: list[Path], *, strict: bool) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_paths:
        text = str(raw or "").strip()
        if not text:
            continue
        resolved = resolve_path(text, canonical=True)
        if not _is_within_base_allowlist(resolved, base_roots):
            if strict:
                raise ValueError(
                    f"Folder '{text}' is outside your base approved folders. "
                    "Profile folders can only narrow your base allowlist."
                )
            continue
        key = str(resolved).casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(str(resolved))
    return cleaned


def _normalize_profile(raw: dict[str, Any], *, builtin_ids: set[str] | None = None) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()[:60]
    pid = _slugify(str(raw.get("id") or name))
    if not pid:
        return None
    if not name:
        name = pid.replace("-", " ").title()
    raw_allow = raw.get("allowlist")
    if isinstance(raw_allow, str):
        allow_list = [p.strip() for p in re.split(r"[;\n]+", raw_allow) if p.strip()]
    elif isinstance(raw_allow, list):
        allow_list = [str(p).strip() for p in raw_allow if str(p).strip()]
    else:
        allow_list = []
    b_ids = builtin_ids if builtin_ids is not None else {p["id"] for p in BUILTIN_PROFILES}
    return {
        "id": pid,
        "name": name,
        "description": str(raw.get("description") or "").strip()[:240],
        "builtin": bool(raw.get("builtin", pid in b_ids)) or pid == "default",
        "persona": str(raw.get("persona") or "").strip()[:1200],
        "endpoint_id": _slugify(str(raw.get("endpoint_id") or "")),
        "base_url": str(raw.get("base_url") or "").strip()[:300],
        "model": str(raw.get("model") or "").strip()[:160],
        "voice": str(raw.get("voice") or "").strip()[:120],
        "allowlist": allow_list,
        "updated_at": str(raw.get("updated_at") or _now_iso()),
    }


def _default_store() -> dict[str, Any]:
    now = _now_iso()
    return {
        "active": "default",
        "profiles": [{**copy.deepcopy(p), "updated_at": now} for p in BUILTIN_PROFILES],
    }


def _write_store(store: dict[str, Any]) -> None:
    PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROFILES_FILE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(store, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, PROFILES_FILE)


def load_store() -> dict[str, Any]:
    """Load ~/.deskai/profiles.json, seeding built-in profiles if absent."""
    with _LOCK:
        if not PROFILES_FILE.exists():
            store = _default_store()
            try:
                _write_store(store)
            except OSError as exc:
                log.warning("could not seed profiles.json: %s", exc)
            return store
        try:
            raw = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("invalid profiles.json (%s); resetting to defaults", exc)
            return _default_store()
        if not isinstance(raw, dict):
            return _default_store()
        items_raw = raw.get("profiles")
        if not isinstance(items_raw, list):
            return _default_store()
        seen: set[str] = set()
        profiles: list[dict[str, Any]] = []
        for item in items_raw:
            norm = _normalize_profile(item)
            if norm and norm["id"] not in seen:
                seen.add(norm["id"])
                profiles.append(norm)
        # Ensure built-in default always exists.
        if "default" not in seen:
            profiles.insert(0, {**copy.deepcopy(BUILTIN_PROFILES[0]), "updated_at": _now_iso()})
            seen.add("default")
        active = _slugify(str(raw.get("active") or "default"))
        if active not in seen:
            active = "default"
        return {"active": active, "profiles": profiles}


def list_profiles() -> tuple[str, list[dict[str, Any]]]:
    store = load_store()
    return store["active"], store["profiles"]


def find_profile(identifier: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"\s+(?:mode|profile)$", "", (identifier or "").strip(), flags=re.I).strip()
    if not cleaned:
        return None
    slug = _slugify(cleaned)
    low = cleaned.casefold()
    _, profiles = list_profiles()
    for p in profiles:
        if p["id"] == slug or p["name"].casefold() == low:
            return p
    return None


def get_active_profile() -> dict[str, Any]:
    active_id, profiles = list_profiles()
    for p in profiles:
        if p["id"] == active_id:
            return p
    return profiles[0]


def apply_active_profile(tts_speaker: Any | None = None) -> dict[str, Any]:
    """Apply the persisted active profile overrides live to settings, brain, and TTS."""
    with _LOCK:
        base = capture_base_settings()
        profile = get_active_profile()

        prev_base_url = settings.base_url
        prev_api_key = getattr(settings, "api_key", "")
        prev_tts_voice = settings.tts_voice
        prev_piper_voice = settings.piper_voice

        settings.persona = profile["persona"] or base["persona"]
        ep_id = str(profile.get("endpoint_id") or "").strip()
        resolved_ep = None
        if ep_id:
            try:
                from . import endpoints as endpoints_mod
                resolved_ep = endpoints_mod.get_endpoint_resolved(ep_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not resolve endpoint '%s' for profile %s: %s", ep_id, profile["id"], exc)

        if resolved_ep:
            settings.base_url = resolved_ep["base_url"] or base["base_url"]
            settings.api_key = resolved_ep["api_key"]
            settings.model = resolved_ep["model"] or base["model"]
        else:
            settings.base_url = profile["base_url"] or base["base_url"]
            settings.api_key = base.get("api_key", settings.api_key)
            settings.model = profile["model"] or base["model"]

        voice_override = profile.get("voice") or ""
        if settings.cloud_tts:
            settings.tts_voice = voice_override or base["tts_voice"]
            settings.piper_voice = base["piper_voice"]
        else:
            settings.tts_voice = base["tts_voice"]
            settings.piper_voice = voice_override or base["piper_voice"]

        raw_subset = profile.get("allowlist") or []
        if raw_subset:
            valid_subset = _validate_allowlist_subset(raw_subset, base["allowlist"], strict=False)
            settings.allowlist = [Path(p) for p in valid_subset] if valid_subset else list(base["allowlist"])
        else:
            settings.allowlist = list(base["allowlist"])

        if settings.base_url != prev_base_url or settings.api_key != prev_api_key:
            try:
                from . import brain
                brain.reconfigure_client(base_url=settings.base_url, api_key=settings.api_key)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not reconfigure brain client for profile %s: %s", profile["id"], exc)

        voice_changed = (settings.tts_voice != prev_tts_voice) or (settings.piper_voice != prev_piper_voice)
        if voice_changed and tts_speaker is not None and hasattr(tts_speaker, "apply_voice_change"):
            try:
                tts_speaker.apply_voice_change()
            except Exception as exc:  # noqa: BLE001
                log.warning("could not apply voice change for profile %s: %s", profile["id"], exc)

        log.info(
            "active profile=%s (model=%s, base_url=%s, voice=%s, folders=%d)",
            profile["id"],
            settings.model,
            settings.base_url,
            settings.tts_voice if settings.cloud_tts else settings.piper_voice,
            len(settings.allowlist),
        )
        return profile


def set_active_profile(identifier: str, *, tts_speaker: Any | None = None) -> dict[str, Any]:
    """Switch to a profile by id or name, persist it, and apply overrides immediately."""
    with _LOCK:
        store = load_store()
        target = find_profile(identifier)
        if target is None:
            names = ", ".join(p["name"] for p in store["profiles"])
            raise KeyError(f"Unknown profile '{identifier}'. Available profiles: {names}.")
        store["active"] = target["id"]
        _write_store(store)
        return apply_active_profile(tts_speaker=tts_speaker)


def save_profile(
    data: dict[str, Any],
    *,
    old_id: str | None = None,
    tts_speaker: Any | None = None,
) -> dict[str, Any]:
    """Create or update a profile in ~/.deskai/profiles.json."""
    with _LOCK:
        base = capture_base_settings()
        store = load_store()
        profiles = store["profiles"]

        name = str(data.get("name") or "").strip()[:60]
        if not name:
            raise ValueError("Profile name is required.")

        base_url = str(data.get("base_url") or "").strip()[:300]
        if base_url and not (base_url.startswith("http://") or base_url.startswith("https://")):
            raise ValueError("Endpoint override must start with http:// or https://.")

        raw_allow = data.get("allowlist")
        if isinstance(raw_allow, str):
            raw_list = [p.strip() for p in re.split(r"[;\n]+", raw_allow) if p.strip()]
        elif isinstance(raw_allow, list):
            raw_list = [str(p).strip() for p in raw_allow if str(p).strip()]
        else:
            raw_list = []
        valid_allow = _validate_allowlist_subset(raw_list, base["allowlist"], strict=True)

        old_slug = _slugify(old_id) if old_id else ""
        existing_idx = next((i for i, p in enumerate(profiles) if p["id"] == old_slug), None) if old_slug else None

        if existing_idx is not None and profiles[existing_idx].get("builtin"):
            # Built-in profiles keep their stable ID (default, coding, research).
            pid = profiles[existing_idx]["id"]
            is_builtin = True
        else:
            pid = _slugify(str(data.get("id") or name))
            if not pid:
                raise ValueError("Profile name must contain letters or numbers.")
            if existing_idx is None:
                existing_idx = next((i for i, p in enumerate(profiles) if p["id"] == pid), None)
            is_builtin = bool(profiles[existing_idx].get("builtin")) if existing_idx is not None else False

        if existing_idx is None and len(profiles) >= MAX_PROFILES:
            raise ValueError(f"Maximum of {MAX_PROFILES} profiles reached.")

        if existing_idx is not None and old_slug and pid != old_slug:
            if any(p["id"] == pid for p in profiles):
                raise ValueError(f"A profile with id '{pid}' already exists.")

        entry = {
            "id": pid,
            "name": name,
            "description": str(data.get("description") or "").strip()[:240],
            "builtin": is_builtin,
            "persona": str(data.get("persona") or "").strip()[:1200],
            "endpoint_id": _slugify(str(data.get("endpoint_id") or "")),
            "base_url": base_url,
            "model": str(data.get("model") or "").strip()[:160],
            "voice": str(data.get("voice") or "").strip()[:120],
            "allowlist": valid_allow,
            "updated_at": _now_iso(),
        }

        if existing_idx is not None:
            profiles[existing_idx] = entry
            if store["active"] == old_slug:
                store["active"] = pid
        else:
            profiles.append(entry)

        _write_store(store)
        if store["active"] == pid:
            apply_active_profile(tts_speaker=tts_speaker)
        return entry


def delete_profile(identifier: str, *, tts_speaker: Any | None = None) -> dict[str, Any]:
    """Delete a custom profile. Built-in 'default' cannot be deleted."""
    with _LOCK:
        store = load_store()
        target = find_profile(identifier)
        if target is None:
            raise KeyError(f"Profile '{identifier}' not found.")
        if target["id"] == "default":
            raise ValueError("The Default profile cannot be deleted.")
        store["profiles"] = [p for p in store["profiles"] if p["id"] != target["id"]]
        was_active = store["active"] == target["id"]
        if was_active:
            store["active"] = "default"
        _write_store(store)
        if was_active:
            apply_active_profile(tts_speaker=tts_speaker)
        return target


def parse_mode_command(text: str) -> tuple[bool, str]:
    """Check if text is a Spotlight '/mode <name>' or voice 'switch to <name> mode' command.

    Returns ``(matched, target_name)``. When ``matched`` is True and ``target_name``
    is empty (e.g. bare ``/mode``), the caller should list available profiles.
    """
    raw = (text or "").strip()
    if not raw:
        return False, ""
    m = _SLASH_MODE_RE.match(raw)
    if m:
        return True, m.group(1).strip()
    m = _VOICE_SWITCH_RE.match(raw)
    if m:
        return True, m.group(1).strip()
    m = _VOICE_SWITCH_ALT_RE.match(raw)
    if m:
        return True, m.group(1).strip()
    return False, ""

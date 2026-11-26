"""Folder allowlist, sensitive paths, path resolution and the undo stack."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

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
    ".env", "mcp.json", "ws.json", "approvals.json", "approvals.tmp", ".ssh", ".aws",
    "vault.bin", "vault.bin.tmp", "vault-config.json", "vault-config.tmp",
    "profiles.json", "profiles.tmp",
    "endpoints.json", "endpoints.json.tmp",
    "browser-pairing.json", "browser-pairing.tmp", "user data", "firefox",
    "chrome-profile", "chrome_profile", "browser-profile", "browser_profile",
    "chrome profile", "chromium profile", "browser profile",
    "opera stable", "opera gx stable",
})


APPROVALS_FILE = getattr(_config, "DATA_DIR", Path.home() / ".deskai") / "approvals.json"
_approval_lock = threading.RLock()


@dataclass(frozen=True)
class ApprovalScope:
    scope: str
    target: str


def domain_approval(url: str) -> ApprovalScope | None:
    """Bind permission to an exact HTTP(S) origin, never a suffix or wildcard."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme not in {"http", "https"} or not host or parsed.username is not None
                or "\\" in parsed.netloc or any(c.isspace() for c in parsed.netloc) or not url.isprintable()):
            return None
        host = f"[{host}]" if ":" in host else host.encode("idna").decode("ascii")
        default_port = 443 if parsed.scheme == "https" else 80
        origin = f"{parsed.scheme}://{host}"
        if port is not None and port != default_port:
            origin += f":{port}"
        return ApprovalScope("domain", f"Type without submitting on {origin}")
    except (ValueError, UnicodeError):
        return None


def list_approvals() -> list[dict[str, str]]:
    with _approval_lock:
        try:
            items = json.loads(APPROVALS_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        if not isinstance(items, list) or any(
            not isinstance(item, dict)
            or any(not isinstance(item.get(key), str) or not item[key]
                   for key in ("id", "scope", "target", "created_at"))
            or item["scope"] not in {"tool", "domain", "workflow"}
            for item in items
        ):
            raise ValueError("Invalid standing approvals file.")
        return items


def _write_approvals(items: list[dict[str, str]]) -> None:
    tmp = APPROVALS_FILE.with_suffix(".tmp")
    file = tmp.open("x", encoding="utf-8")
    try:
        with file:
            json.dump(items, file, ensure_ascii=False, indent=2)
        os.replace(tmp, APPROVALS_FILE)
    finally:
        tmp.unlink(missing_ok=True)


def has_approval(rule: ApprovalScope) -> bool:
    try:
        return any((item["scope"], item["target"]) == (rule.scope, rule.target) for item in list_approvals())
    except (OSError, ValueError):
        return False


def grant_approval(rule: ApprovalScope) -> list[dict[str, str]]:
    with _approval_lock:
        items = list_approvals()
        if not any((item["scope"], item["target"]) == (rule.scope, rule.target) for item in items):
            items.append({"id": uuid.uuid4().hex, "scope": rule.scope, "target": rule.target,
                          "created_at": datetime.now(timezone.utc).isoformat()})
            _write_approvals(items)
        return items


def revoke_approval(approval_id: str | None = None) -> list[dict[str, str]]:
    with _approval_lock:
        items = [item for item in list_approvals() if item["id"] != approval_id] if approval_id else []
        _write_approvals(items)
        return items


def protect_approvals(path: Path, *, subtree: bool = False) -> Path:
    for reserved in (APPROVALS_FILE, APPROVALS_FILE.with_suffix(".tmp")):
        if path == reserved or (subtree and path in reserved.parents):
            raise PermissionError("Standing approvals can only be changed in Settings or a confirmation.")
    return path


def resolve(path: str, *, canonical: bool = True) -> Path:
    """Turn 'downloads', '~/x', '%USERPROFILE%\\x' or a relative name into an absolute path."""
    raw = os.path.expandvars(path.strip().strip('"'))
    key = raw.lower().rstrip("\\/")
    if key in KNOWN_FOLDERS:
        p = Path.home() / KNOWN_FOLDERS[key]
        return p.resolve() if canonical else p
    first, _, rest = raw.replace("\\", "/").partition("/")
    rest_clean = rest.lstrip("/")
    if first.lower() in KNOWN_FOLDERS and rest_clean:
        p = Path.home() / KNOWN_FOLDERS[first.lower()] / rest_clean
        return p.resolve() if canonical else p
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
    return protect_approvals(p)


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
    try:
        detail = entry.fn()
    except Exception as exc:  # noqa: BLE001
        return f"Could not undo {entry.label}: {exc}"
    return f"Undid: {entry.label}. {detail}"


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
        "command": redact_secrets(command)[:500],
        "summary": redact_secrets(summary)[:500],
        "actions": [
            {
                "tool": str(a.get("tool", ""))[:80],
                "label": redact_secrets(str(a.get("label", "")))[:160],
                "result": redact_secrets(str(a.get("result", "")))[:240],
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


# -- Outbound secret & PII redaction -----------------------------------------

REDACTED = "[REDACTED]"

_SECRET_KEY_RE = re.compile(
    r"(?:^|_)(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASS|AUTH|CREDENTIAL|COOKIE|PRIVATE|BEARER)(?:$|_)",
    re.I,
)
_TRIVIAL_ENV_VALUES = frozenset({"", "0", "1", "true", "false", "yes", "no", "none", "null", "off", "on"})

_BEARER_RE = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{8,}")
_API_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    # OpenAI / Anthropic / Stripe-style sk-* keys
    re.compile(r"\bsk-(?:proj-|ant-|live-|test-|svcacct-)?[A-Za-z0-9_\-]{12,}\b"),
    # Google API keys (AIza...)
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    # GitHub personal access / OAuth / fine-grained tokens
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    # Slack tokens (xoxb-, xoxp-, xoxa-, xoxr-, xoxs-)
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    # AWS access key IDs
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")

_ENV_SECRET_CACHE_LOCK = threading.Lock()
_ENV_SECRET_CACHE_SIG: tuple[tuple[str, float | None, int | None], ...] = ()
_ENV_SECRET_CACHE_VALS: tuple[str, ...] = ()


def is_secret_env_key(key: str) -> bool:
    """Return True if an environment variable name holds a secret or credential."""
    return bool(_SECRET_KEY_RE.search(key.strip()))


def _parse_dotenv_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, _, v = s.partition("=")
        k = k.strip()
        if k.startswith("export "):
            k = k[7:].strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in {"'", '"'}:
            v = v[1:-1]
        if k:
            values[k] = v
    return values


def _dotenv_paths() -> list[Path]:
    paths: list[Path] = []
    for attr in ("ROOT_DIR", "AGENT_DIR"):
        base = getattr(_config, attr, None)
        if isinstance(base, Path):
            p = base / ".env"
            if p not in paths:
                paths.append(p)
    return paths


def collect_env_secrets(*, env_paths: Iterable[Path] | None = None) -> list[str]:
    """Collect secret values loaded from settings and .env files for redaction."""
    secrets_found: set[str] = set()
    for attr in ("api_key", "stt_api_key", "tts_api_key", "ws_token"):
        val = str(getattr(settings, attr, "") or "").strip()
        if len(val) >= 6 and val.lower() not in _TRIVIAL_ENV_VALUES:
            secrets_found.add(val)

    paths = list(env_paths) if env_paths is not None else _dotenv_paths()
    if env_paths is None:
        sig_items: list[tuple[str, float | None, int | None]] = []
        for p in paths:
            try:
                st = p.stat()
                sig_items.append((str(p), st.st_mtime, st.st_size))
            except OSError:
                sig_items.append((str(p), None, None))
        sig = tuple(sig_items)
        with _ENV_SECRET_CACHE_LOCK:
            global _ENV_SECRET_CACHE_SIG, _ENV_SECRET_CACHE_VALS
            if sig != _ENV_SECRET_CACHE_SIG:
                cached: set[str] = set()
                for p in paths:
                    for k, v in _parse_dotenv_file(p).items():
                        v_clean = v.strip()
                        if is_secret_env_key(k) and len(v_clean) >= 6 and v_clean.lower() not in _TRIVIAL_ENV_VALUES:
                            cached.add(v_clean)
                _ENV_SECRET_CACHE_SIG = sig
                _ENV_SECRET_CACHE_VALS = tuple(sorted(cached, key=len, reverse=True))
            secrets_found.update(_ENV_SECRET_CACHE_VALS)
    else:
        for p in paths:
            for k, v in _parse_dotenv_file(p).items():
                v_clean = v.strip()
                if is_secret_env_key(k) and len(v_clean) >= 6 and v_clean.lower() not in _TRIVIAL_ENV_VALUES:
                    secrets_found.add(v_clean)

    return sorted(secrets_found, key=len, reverse=True)


def _luhn_valid(digits: str) -> bool:
    """Validate a 13-19 digit string with the Luhn checksum."""
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    if len(set(digits)) <= 1:
        return False
    total = 0
    parity = len(digits) % 2
    for idx, ch in enumerate(digits):
        d = ord(ch) - 48
        if idx % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (total % 10) == 0


def _redact_card_match(match: re.Match[str]) -> str:
    raw = match.group(0)
    digits = re.sub(r"[ -]", "", raw)
    if _luhn_valid(digits):
        return REDACTED
    return raw


def redact_secrets(
    text: str,
    known_secrets: Iterable[str] | None = None,
    *,
    include_env: bool = True,
) -> str:
    """Scrub API keys, Bearer tokens, Luhn-valid card numbers, and known .env secrets."""
    if not text:
        return text

    out = text
    secret_values: set[str] = set()
    if include_env:
        secret_values.update(collect_env_secrets())
    if known_secrets is not None:
        for item in known_secrets:
            if isinstance(item, str):
                s = item.strip()
                if len(s) >= 4:
                    secret_values.add(s)

    for secret in sorted(secret_values, key=len, reverse=True):
        if secret in out:
            out = out.replace(secret, REDACTED)

    out = _BEARER_RE.sub(rf"\1{REDACTED}", out)
    for pattern in _API_KEY_PATTERNS:
        out = pattern.sub(REDACTED, out)
    out = _CARD_CANDIDATE_RE.sub(_redact_card_match, out)
    return out


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts secrets before records reach deskai.log or stdout."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        scrubbed = redact_secrets(rendered)
        if scrubbed != rendered:
            record.msg = scrubbed
            record.args = ()
        return True

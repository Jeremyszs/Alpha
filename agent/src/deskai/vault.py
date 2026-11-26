"""Secret Vault & Password Manager connectors.

Detects installed password manager CLIs:
  - 1Password (`op`)
  - Bitwarden (`bw`)
  - Proton Pass (`pass-cli`)
and provides an optional Windows DPAPI-encrypted local vault (`~/.deskai/vault.bin`).

Security contract:
  - Resolved secret values are returned ONLY to the local `fill_secret` injector
    and MUST NEVER be logged, serialized over the UI WebSocket, or returned to the LLM.
  - `list_local_entries()` returns metadata only (name, username, url, updated_at).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
from typing import Any

from . import config as _config
from .safety import redact_secrets

log = logging.getLogger("deskai.vault")

_DATA_DIR: Path = getattr(_config, "DATA_DIR", Path.home() / ".deskai")
VAULT_BIN_FILE: Path = getattr(_config, "VAULT_BIN_FILE", _DATA_DIR / "vault.bin")
VAULT_CONFIG_FILE: Path = getattr(_config, "VAULT_CONFIG_FILE", _DATA_DIR / "vault-config.json")

_LOCK = threading.RLock()
_DPAPI_ENTROPY = b"deskai-local-vault-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CLI_TIMEOUT = 15.0

PROVIDER_SPECS: tuple[dict[str, str], ...] = (
    {
        "id": "local_dpapi",
        "name": "Local Vault (Windows DPAPI)",
        "cli": "",
        "description": "Encrypted locally to your Windows user account (~/.deskai/vault.bin).",
    },
    {
        "id": "1password",
        "name": "1Password",
        "cli": "op",
        "description": "Resolves items via the 1Password CLI (`op`).",
    },
    {
        "id": "bitwarden",
        "name": "Bitwarden",
        "cli": "bw",
        "description": "Resolves items via the Bitwarden CLI (`bw`).",
    },
    {
        "id": "proton_pass",
        "name": "Proton Pass",
        "cli": "pass-cli",
        "description": "Resolves items via the Proton Pass CLI (`pass-cli`).",
    },
)
VALID_PROVIDERS = frozenset(spec["id"] for spec in PROVIDER_SPECS)


# ------------------------------------------------------------------ Windows DPAPI


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, Any]:
    buf = ctypes.create_string_buffer(data, len(data)) if data else None
    ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)) if buf is not None else None
    return _DATA_BLOB(len(data), ptr), buf


def dpapi_available() -> bool:
    return os.name == "nt" and hasattr(ctypes, "windll") and hasattr(ctypes.windll, "crypt32")


def dpapi_protect(plaintext: bytes, *, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Encrypt bytes using Windows DPAPI (CurrentUser scope, UI forbidden)."""
    if not dpapi_available():
        raise RuntimeError("Windows DPAPI is only available on Windows.")
    in_blob, _in_buf = _make_blob(plaintext)
    ent_blob, _ent_buf = _make_blob(entropy)
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "Deskai Local Vault",
        ctypes.byref(ent_blob) if entropy else None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def dpapi_unprotect(ciphertext: bytes, *, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Decrypt bytes previously encrypted by `dpapi_protect`."""
    if not dpapi_available():
        raise RuntimeError("Windows DPAPI is only available on Windows.")
    in_blob, _in_buf = _make_blob(ciphertext)
    ent_blob, _ent_buf = _make_blob(entropy)
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob) if entropy else None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


# ------------------------------------------------------------------ config


def _load_config() -> dict[str, Any]:
    with _LOCK:
        if not VAULT_CONFIG_FILE.is_file():
            return {"enabled": {"local_dpapi": True, "1password": True, "bitwarden": True, "proton_pass": True}}
        try:
            data = json.loads(VAULT_CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"enabled": {"local_dpapi": True, "1password": True, "bitwarden": True, "proton_pass": True}}
        if not isinstance(data, dict):
            return {"enabled": {"local_dpapi": True, "1password": True, "bitwarden": True, "proton_pass": True}}
        enabled = data.get("enabled")
        if not isinstance(enabled, dict):
            enabled = {}
        return {
            "enabled": {
                pid: bool(enabled.get(pid, True))
                for pid in VALID_PROVIDERS
            }
        }


def _save_config(cfg: dict[str, Any]) -> None:
    with _LOCK:
        VAULT_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = VAULT_CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.replace(tmp, VAULT_CONFIG_FILE)
        finally:
            tmp.unlink(missing_ok=True)


def set_provider_enabled(provider_id: str, enabled: bool) -> dict[str, Any]:
    pid = (provider_id or "").strip().lower()
    if pid not in VALID_PROVIDERS:
        raise ValueError(f"Unknown vault provider: {provider_id!r}")
    cfg = _load_config()
    cfg["enabled"][pid] = bool(enabled)
    _save_config(cfg)
    for item in detect_providers():
        if item["id"] == pid:
            return item
    raise RuntimeError(f"Provider {pid!r} not found.")


# ------------------------------------------------------------------ local DPAPI vault


def _norm_key(name: str) -> str:
    return " ".join((name or "").strip().split()).casefold()


def _read_local_store() -> dict[str, dict[str, str]]:
    with _LOCK:
        if not VAULT_BIN_FILE.is_file():
            return {}
        raw = VAULT_BIN_FILE.read_bytes()
        if not raw:
            return {}
        plaintext = dpapi_unprotect(raw)
        parsed = json.loads(plaintext.decode("utf-8"))
        entries = parsed.get("entries") if isinstance(parsed, dict) else None
        if not isinstance(entries, dict):
            return {}
        out: dict[str, dict[str, str]] = {}
        for k, v in entries.items():
            if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("name"), str):
                out[k] = {
                    "name": str(v.get("name") or "").strip(),
                    "username": str(v.get("username") or "").strip(),
                    "secret": str(v.get("secret") or ""),
                    "url": str(v.get("url") or "").strip(),
                    "notes": str(v.get("notes") or "").strip(),
                    "updated_at": str(v.get("updated_at") or ""),
                }
        return out


def _write_local_store(entries: dict[str, dict[str, str]]) -> None:
    with _LOCK:
        VAULT_BIN_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "entries": entries}, ensure_ascii=False).encode("utf-8")
        encrypted = dpapi_protect(payload)
        tmp = VAULT_BIN_FILE.with_suffix(".bin.tmp")
        tmp.write_bytes(encrypted)
        try:
            os.replace(tmp, VAULT_BIN_FILE)
        finally:
            tmp.unlink(missing_ok=True)


def list_local_entries() -> list[dict[str, Any]]:
    """Return metadata for local DPAPI vault entries. NEVER returns secret values."""
    if not dpapi_available():
        return []
    try:
        entries = _read_local_store()
    except Exception:  # noqa: BLE001
        log.warning("Could not read local DPAPI vault", exc_info=True)
        return []
    rows = [
        {
            "name": item["name"],
            "username": item["username"],
            "url": item["url"],
            "updated_at": item["updated_at"],
            "has_secret": bool(item["secret"]),
        }
        for item in entries.values()
    ]
    rows.sort(key=lambda r: r["name"].casefold())
    return rows


def save_local_entry(
    name: str,
    secret: str,
    *,
    username: str = "",
    url: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Encrypt and store a credential in the Windows DPAPI local vault."""
    clean_name = " ".join((name or "").strip().split())
    if not clean_name:
        raise ValueError("Entry name is required.")
    if len(clean_name) > 120:
        raise ValueError("Entry name must be 120 characters or fewer.")
    if not isinstance(secret, str) or not secret:
        raise ValueError("Secret value cannot be empty.")
    with _LOCK:
        entries = _read_local_store()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        key = _norm_key(clean_name)
        entries[key] = {
            "name": clean_name,
            "username": (username or "").strip()[:200],
            "secret": secret,
            "url": (url or "").strip()[:300],
            "notes": (notes or "").strip()[:500],
            "updated_at": now,
        }
        _write_local_store(entries)
        return {
            "name": clean_name,
            "username": entries[key]["username"],
            "url": entries[key]["url"],
            "updated_at": now,
            "has_secret": True,
        }


def delete_local_entry(name: str) -> str:
    """Remove an entry from the Windows DPAPI local vault."""
    key = _norm_key(name)
    if not key:
        raise ValueError("Entry name is required.")
    with _LOCK:
        entries = _read_local_store()
        removed = entries.pop(key, None)
        if removed is None:
            raise LookupError(f"No local vault entry named '{name}'.")
        _write_local_store(entries)
        return removed["name"]


def _resolve_local(entry_name: str, field: str) -> str | None:
    if not dpapi_available() or not VAULT_BIN_FILE.is_file():
        return None
    entries = _read_local_store()
    key = _norm_key(entry_name)
    hit = entries.get(key)
    if hit is None:
        return None
    if field == "username":
        val = hit.get("username", "")
        if not val:
            raise LookupError(f"Local vault entry '{hit['name']}' has no username saved.")
        return val
    val = hit.get("secret", "")
    if not val:
        raise LookupError(f"Local vault entry '{hit['name']}' has no secret saved.")
    return val


# ------------------------------------------------------------------ CLI detection & resolution


def detect_providers() -> list[dict[str, Any]]:
    """Detect installed password manager CLIs and local DPAPI vault availability."""
    cfg = _load_config()
    enabled_map = cfg.get("enabled", {})
    out: list[dict[str, Any]] = []
    local_count: int | None = None
    if dpapi_available():
        local_count = len(list_local_entries())

    for spec in PROVIDER_SPECS:
        pid = spec["id"]
        cli = spec["cli"]
        enabled = bool(enabled_map.get(pid, True))
        if pid == "local_dpapi":
            installed = dpapi_available()
            path = str(VAULT_BIN_FILE) if installed else ""
            detail = (
                f"{local_count} saved {'entry' if local_count == 1 else 'entries'}"
                if installed and local_count is not None
                else "Unavailable on this OS"
            )
            entry_count = local_count
        else:
            found = shutil.which(cli) or ""
            installed = bool(found)
            path = found
            detail = f"Found `{cli}` CLI" if installed else f"`{cli}` not found on PATH"
            entry_count = None
        out.append({
            "id": pid,
            "name": spec["name"],
            "cli": cli,
            "description": spec["description"],
            "installed": installed,
            "path": path,
            "enabled": enabled,
            "ready": installed and enabled,
            "entry_count": entry_count,
            "detail": detail,
        })
    return out


def _run_cli(argv: list[str], provider_name: str) -> str:
    try:
        proc = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_CLI_TIMEOUT,
            creationflags=_NO_WINDOW,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"{provider_name} CLI is not installed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{provider_name} CLI timed out (it may be waiting for unlock or biometric approval).") from exc

    if proc.returncode != 0:
        err = redact_secrets((proc.stderr or proc.stdout or "").strip())[:200]
        raise LookupError(f"{provider_name} could not resolve the entry{': ' + err if err else '.'}")
    val = proc.stdout.rstrip("\r\n")
    if not val:
        raise LookupError(f"{provider_name} returned an empty value for that entry.")
    return val


def _resolve_1password(exe: str, entry_name: str, field: str) -> str:
    if entry_name.startswith("op://"):
        return _run_cli([exe, "read", entry_name], "1Password")
    op_field = "username" if field == "username" else "password"
    return _run_cli([exe, "item", "get", entry_name, "--fields", op_field, "--reveal"], "1Password")


def _resolve_bitwarden(exe: str, entry_name: str, field: str) -> str:
    bw_kind = "username" if field == "username" else "password"
    return _run_cli([exe, "get", bw_kind, entry_name], "Bitwarden")


def _resolve_proton_pass(exe: str, entry_name: str, field: str) -> str:
    if entry_name.startswith("pass://"):
        return _run_cli([exe, "item", "view", entry_name], "Proton Pass")
    p_field = "username" if field == "username" else "password"
    return _run_cli([exe, "item", "view", "--title", entry_name, "--field", p_field], "Proton Pass")


def resolve_secret(
    entry_name: str,
    *,
    provider: str = "",
    field: str = "password",
) -> tuple[str, str]:
    """Resolve a credential locally and return `(provider_id, secret_value)`.

    The returned secret value MUST ONLY be injected locally and NEVER logged
    or returned to the LLM.
    """
    clean_entry = (entry_name or "").strip()
    if not clean_entry:
        raise ValueError("entry_name is required.")
    clean_field = (field or "password").strip().lower()
    if clean_field not in {"password", "username"}:
        raise ValueError("field must be 'password' or 'username'.")

    providers = {p["id"]: p for p in detect_providers()}
    requested = (provider or "").strip().lower()
    if requested:
        if requested not in providers:
            raise ValueError(f"Unknown vault provider '{provider}'.")
        order = [requested]
    else:
        # Infer provider from URI prefix when present
        if clean_entry.startswith("op://"):
            order = ["1password"]
        elif clean_entry.startswith("pass://"):
            order = ["proton_pass"]
        else:
            order = ["local_dpapi", "1password", "bitwarden", "proton_pass"]

    errors: list[str] = []
    ready_any = False

    for pid in order:
        info = providers[pid]
        if not info["installed"]:
            if requested:
                raise RuntimeError(f"{info['name']} is not installed.")
            continue
        if not info["enabled"]:
            if requested:
                raise PermissionError(f"{info['name']} is disabled in Settings -> Privacy & Safety.")
            continue
        ready_any = True
        if pid == "local_dpapi":
            try:
                val = _resolve_local(clean_entry, clean_field)
            except LookupError as exc:
                errors.append(str(exc))
                continue
            if val is not None:
                return pid, val
            if requested:
                raise LookupError(f"No local vault entry named '{clean_entry}'.")
            continue
        try:
            if pid == "1password":
                return pid, _resolve_1password(info["path"], clean_entry, clean_field)
            if pid == "bitwarden":
                return pid, _resolve_bitwarden(info["path"], clean_entry, clean_field)
            if pid == "proton_pass":
                return pid, _resolve_proton_pass(info["path"], clean_entry, clean_field)
        except (LookupError, RuntimeError) as exc:
            errors.append(str(exc))

    if not ready_any:
        raise RuntimeError(
            "No secret vault provider is enabled and available. "
            "Enable the Local Vault or install 1Password (op), Bitwarden (bw), or Proton Pass (pass-cli) in Settings -> Privacy & Safety."
        )
    detail = f" ({errors[-1]})" if errors else ""
    raise LookupError(f"Could not find '{clean_entry}' in any enabled vault provider.{detail}")

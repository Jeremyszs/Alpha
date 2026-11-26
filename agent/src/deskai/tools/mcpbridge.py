"""Reuse existing MCP servers as extra tools, with CRUD config and live probing.

mcp.json at the project root:
{
  "servers": {
    "fs": {
      "transport": "stdio",
      "enabled": true,
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me/Documents"],
      "env": {},
      "safe_tools": ["read_file", "list_directory"]
    },
    "remote": {
      "transport": "http",
      "enabled": true,
      "url": "https://mcp.example.com/mcp",
      "headers": {"Authorization": "Bearer ..."},
      "safe_tools": []
    }
  }
}

Tools not listed in safe_tools ask for confirmation before running.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
from contextlib import AsyncExitStack
from typing import Any
from urllib.parse import urlsplit

from ..config import MCP_CONFIG
from .base import REGISTRY, Result, Tool, register, unregister_prefix

log = logging.getLogger("deskai.mcp")

VALID_TRANSPORTS = frozenset({"stdio", "http", "sse"})
CONNECT_TIMEOUT = 20.0
PROBE_TIMEOUT = 15.0

_config_lock = threading.RLock()
_stack: AsyncExitStack | None = None
_server_states: dict[str, dict[str, Any]] = {}


def _text(result: Any) -> str:
    parts = []
    for c in getattr(result, "content", []) or []:
        parts.append(getattr(c, "text", None) or f"[{getattr(c, 'type', 'content')}]")
    return "\n".join(parts)[:8000]


def _safe_tool_name(server: str, tool_name: str, used: set[str]) -> str:
    raw = re.sub(r"[^a-zA-Z0-9_-]+", "_", f"mcp_{server}_{tool_name}").strip("_")
    base = (raw or "mcp_tool")[:64]
    name = base
    n = 2
    while name in used:
        suffix = f"_{n}"
        name = f"{base[:64 - len(suffix)]}{suffix}"
        n += 1
    used.add(name)
    return name


def _risk_check(server: str, tool_name: str, safe: bool):
    if safe:
        return None
    return lambda args, n=tool_name, s=server: f"Run {n} from {s}?"


def validate_server_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        raise ValueError("Server name is required.")
    if len(cleaned) > 64:
        raise ValueError("Server name must be 64 characters or fewer.")
    if any(ord(ch) < 32 or ch in "/\\:*?\"<>|" for ch in cleaned):
        raise ValueError("Server name contains invalid characters.")
    return cleaned


def _clean_str_map(raw: Any, label: str) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be a JSON object of key/value strings.")
    out: dict[str, str] = {}
    for k, v in raw.items():
        key = str(k).strip()
        if not key:
            continue
        out[key] = "" if v is None else str(v)
    return out


def _clean_str_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [s for s in raw.splitlines() if s.strip()]
    if not isinstance(raw, list):
        raise ValueError("Arguments must be a list of strings.")
    return [str(x) for x in raw if str(x) != ""]


def _clean_safe_tools(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, (list, set, tuple)):
        return []
    seen: set[str] = set()
    for item in raw:
        name = str(item or "").strip()
        if name:
            seen.add(name)
    return sorted(seen)


def normalize_server_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a single MCP server configuration dict."""
    if not isinstance(spec, dict):
        raise ValueError("Server configuration must be an object.")

    raw_transport = str(spec.get("transport") or "").strip().lower()
    if not raw_transport:
        if str(spec.get("url") or "").strip():
            raw_transport = "http"
        else:
            raw_transport = "stdio"
    if raw_transport not in VALID_TRANSPORTS:
        raise ValueError(f"Unsupported transport '{raw_transport}'. Use stdio, http, or sse.")

    enabled = bool(spec.get("enabled", True))
    safe_tools = _clean_safe_tools(spec.get("safe_tools"))

    if raw_transport == "stdio":
        command = str(spec.get("command") or "").strip()
        if not command:
            raise ValueError("Command is required for local stdio servers.")
        args = _clean_str_list(spec.get("args"))
        env = _clean_str_map(spec.get("env"), "Environment variables")
        out: dict[str, Any] = {
            "transport": "stdio",
            "enabled": enabled,
            "command": command,
            "args": args,
            "safe_tools": safe_tools,
        }
        if env:
            out["env"] = env
        return out

    url = str(spec.get("url") or "").strip()
    if not url:
        raise ValueError("URL is required for remote HTTP/SSE servers.")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not url.isprintable():
        raise ValueError("URL must be a valid http:// or https:// address.")
    headers = _clean_str_map(spec.get("headers"), "Headers")
    out = {
        "transport": raw_transport,
        "enabled": enabled,
        "url": url,
        "safe_tools": safe_tools,
    }
    if headers:
        out["headers"] = headers
    return out


def _read_raw_config() -> dict[str, Any]:
    if not MCP_CONFIG.exists():
        return {"servers": {}}
    try:
        raw = json.loads(MCP_CONFIG.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        log.warning("could not parse %s: %s", MCP_CONFIG, exc)
        return {"servers": {}}
    if not isinstance(raw, dict):
        return {"servers": {}}
    servers = raw.get("servers")
    if not isinstance(servers, dict):
        raw["servers"] = {}
    return raw


def load_config() -> dict[str, Any]:
    """Read mcp.json and return normalized {'servers': {name: spec}}."""
    with _config_lock:
        raw = _read_raw_config()
        servers_in = raw.get("servers", {})
        servers_out: dict[str, dict[str, Any]] = {}
        for name, spec in servers_in.items():
            if not isinstance(name, str) or not isinstance(spec, dict):
                continue
            try:
                clean_name = validate_server_name(name)
                servers_out[clean_name] = normalize_server_spec(spec)
            except ValueError as exc:
                log.warning("skipping invalid mcp server '%s': %s", name, exc)
        return {"servers": servers_out}


def save_config(data: dict[str, Any]) -> None:
    """Atomically write mcp.json via a sibling temp file + os.replace."""
    with _config_lock:
        raw = _read_raw_config()
        servers_in = data.get("servers", {}) if isinstance(data, dict) else {}
        if not isinstance(servers_in, dict):
            raise ValueError("Config 'servers' must be a dict.")
        clean_servers: dict[str, dict[str, Any]] = {}
        for name, spec in servers_in.items():
            clean_name = validate_server_name(name)
            clean_servers[clean_name] = normalize_server_spec(spec)
        raw["servers"] = clean_servers

        MCP_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        tmp = MCP_CONFIG.with_suffix(".json.tmp")
        try:
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(raw, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, MCP_CONFIG)
        finally:
            tmp.unlink(missing_ok=True)


def upsert_server(
    name: str,
    spec: dict[str, Any],
    *,
    old_name: str | None = None,
) -> dict[str, Any]:
    """Create or update an MCP server entry in mcp.json (supports rename via old_name)."""
    with _config_lock:
        clean_name = validate_server_name(name)
        cfg = load_config()
        servers = cfg["servers"]

        old_key = validate_server_name(old_name) if old_name and old_name.strip() else None
        existing = servers.get(old_key) if old_key else servers.get(clean_name)

        if old_key and old_key != clean_name and clean_name in servers:
            raise ValueError(f"An MCP server named '{clean_name}' already exists.")

        merged = dict(spec)
        if "safe_tools" not in merged and existing is not None:
            merged["safe_tools"] = list(existing.get("safe_tools", []))
        normalized = normalize_server_spec(merged)

        if old_key and old_key != clean_name:
            servers.pop(old_key, None)
            prev_state = _server_states.pop(old_key, None)
            if prev_state is not None:
                _server_states[clean_name] = prev_state

        servers[clean_name] = normalized
        save_config(cfg)
        return {"name": clean_name, **normalized}


def delete_server(name: str) -> str:
    """Remove an MCP server from mcp.json."""
    with _config_lock:
        clean_name = validate_server_name(name)
        cfg = load_config()
        if clean_name not in cfg["servers"]:
            raise KeyError(f"No MCP server named '{clean_name}'.")
        del cfg["servers"][clean_name]
        _server_states.pop(clean_name, None)
        save_config(cfg)
        return f"Removed MCP server '{clean_name}'."


def set_server_enabled(name: str, enabled: bool) -> dict[str, Any]:
    """Enable or disable an MCP server in mcp.json."""
    with _config_lock:
        clean_name = validate_server_name(name)
        cfg = load_config()
        if clean_name not in cfg["servers"]:
            raise KeyError(f"No MCP server named '{clean_name}'.")
        cfg["servers"][clean_name]["enabled"] = bool(enabled)
        save_config(cfg)
        return {"name": clean_name, **cfg["servers"][clean_name]}


def set_tool_safe(server_name: str, tool_name: str, safe: bool) -> dict[str, Any]:
    """Toggle per-tool safe flag in mcp.json and update any live registered Tool.risk."""
    with _config_lock:
        clean_server = validate_server_name(server_name)
        clean_tool = str(tool_name or "").strip()
        if not clean_tool:
            raise ValueError("Tool name is required.")
        cfg = load_config()
        if clean_server not in cfg["servers"]:
            raise KeyError(f"No MCP server named '{clean_server}'.")
        spec = cfg["servers"][clean_server]
        safe_set = set(spec.get("safe_tools", []))
        if safe:
            safe_set.add(clean_tool)
        else:
            safe_set.discard(clean_tool)
        spec["safe_tools"] = sorted(safe_set)
        save_config(cfg)

        state = _server_states.get(clean_server)
        if state:
            for item in state.get("tools", []):
                if item.get("name") == clean_tool:
                    item["safe"] = bool(safe)
                    reg_name = item.get("registered_name")
                    if reg_name and reg_name in REGISTRY:
                        REGISTRY[reg_name].risk = _risk_check(clean_server, clean_tool, bool(safe))

        return {"server": clean_server, "tool": clean_tool, "safe": bool(safe)}


def list_servers() -> list[dict[str, Any]]:
    """Return configured MCP servers merged with their latest live status and tools."""
    cfg = load_config()
    items: list[dict[str, Any]] = []
    for name in sorted(cfg["servers"].keys(), key=str.lower):
        spec = cfg["servers"][name]
        safe_set = set(spec.get("safe_tools", []))
        enabled = bool(spec.get("enabled", True))
        state = _server_states.get(name, {})

        if not enabled:
            status = "disabled"
            error = ""
        else:
            status = str(state.get("status") or "disconnected")
            error = str(state.get("error") or "")

        tools_out: list[dict[str, Any]] = []
        for t in state.get("tools", []):
            t_name = str(t.get("name") or "")
            if not t_name:
                continue
            tools_out.append({
                "name": t_name,
                "registered_name": str(t.get("registered_name") or ""),
                "description": str(t.get("description") or ""),
                "safe": t_name in safe_set,
            })

        items.append({
            "name": name,
            "transport": spec["transport"],
            "enabled": enabled,
            "command": spec.get("command", ""),
            "args": list(spec.get("args", [])),
            "env": dict(spec.get("env", {})),
            "url": spec.get("url", ""),
            "headers": dict(spec.get("headers", {})),
            "safe_tools": list(spec.get("safe_tools", [])),
            "status": status,
            "error": error,
            "tools": tools_out,
            "tool_count": len(tools_out),
        })
    return items


async def _open_session(spec: dict[str, Any], stack: AsyncExitStack) -> Any:
    """Open an initialized MCP ClientSession for stdio, http, or sse transports."""
    from mcp import ClientSession

    transport = spec.get("transport", "stdio")
    if transport == "stdio":
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=spec["command"],
            args=spec.get("args", []),
            env=spec.get("env") or None,
        )
        read, write = await stack.enter_async_context(stdio_client(params))
    elif transport == "sse":
        from mcp.client.sse import sse_client

        read, write = await stack.enter_async_context(
            sse_client(spec["url"], headers=spec.get("headers") or None)
        )
    elif transport == "http":
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        headers = spec.get("headers") or None
        if headers:
            client = await stack.enter_async_context(create_mcp_http_client(headers=headers))
            read, write = await stack.enter_async_context(
                streamable_http_client(spec["url"], http_client=client)
            )
        else:
            read, write = await stack.enter_async_context(streamable_http_client(spec["url"]))
    else:
        raise ValueError(f"Unsupported transport: {transport}")

    session = await stack.enter_async_context(ClientSession(read, write))
    await session.initialize()
    return session


async def probe_server(
    name_or_spec: str | dict[str, Any],
    *,
    timeout: float = PROBE_TIMEOUT,
) -> dict[str, Any]:
    """Probe a saved MCP server (by name) or unsaved spec dict and list its tools."""
    saved_name: str | None = None
    if isinstance(name_or_spec, str):
        saved_name = validate_server_name(name_or_spec)
        cfg = load_config()
        if saved_name not in cfg["servers"]:
            return {
                "ok": False,
                "name": saved_name,
                "status": "error",
                "error": f"No MCP server named '{saved_name}'.",
                "tools": [],
                "tool_count": 0,
            }
        spec = cfg["servers"][saved_name]
    else:
        try:
            spec = normalize_server_spec(name_or_spec)
        except ValueError as exc:
            return {
                "ok": False,
                "name": str(name_or_spec.get("name") or ""),
                "status": "error",
                "error": str(exc),
                "tools": [],
                "tool_count": 0,
            }
        raw_name = str(name_or_spec.get("name") or "").strip()
        saved_name = raw_name or None

    safe_set = set(spec.get("safe_tools", []))
    probe_stack = AsyncExitStack()
    try:
        async def _run():
            session = await _open_session(spec, probe_stack)
            return await session.list_tools()

        listed = await asyncio.wait_for(_run(), timeout=timeout)
        tools_list = [
            {
                "name": t.name,
                "description": (t.description or "")[:300],
                "safe": t.name in safe_set,
            }
            for t in (getattr(listed, "tools", None) or [])
        ]
        if saved_name:
            prev = _server_states.get(saved_name, {})
            prev_reg = {
                str(t.get("name")): str(t.get("registered_name") or "")
                for t in prev.get("tools", [])
            }
            enriched = [
                {**t, "registered_name": prev_reg.get(t["name"], "")}
                for t in tools_list
            ]
            _server_states[saved_name] = {
                "status": "disabled" if not spec.get("enabled", True) else "connected",
                "error": "",
                "tools": enriched,
            }
        return {
            "ok": True,
            "name": saved_name or "",
            "status": "connected",
            "error": "",
            "tools": tools_list,
            "tool_count": len(tools_list),
        }
    except asyncio.TimeoutError:
        err = f"Timed out after {int(timeout)}s connecting to MCP server."
        if saved_name and spec.get("enabled", True):
            _server_states[saved_name] = {
                "status": "error",
                "error": err,
                "tools": _server_states.get(saved_name, {}).get("tools", []),
            }
        return {
            "ok": False,
            "name": saved_name or "",
            "status": "error",
            "error": err,
            "tools": [],
            "tool_count": 0,
        }
    except Exception as exc:  # noqa: BLE001
        err = str(exc) or type(exc).__name__
        if saved_name and spec.get("enabled", True):
            _server_states[saved_name] = {
                "status": "error",
                "error": err,
                "tools": _server_states.get(saved_name, {}).get("tools", []),
            }
        return {
            "ok": False,
            "name": saved_name or "",
            "status": "error",
            "error": err,
            "tools": [],
            "tool_count": 0,
        }
    finally:
        try:
            await probe_stack.aclose()
        except Exception:  # noqa: BLE001
            pass


async def start() -> int:
    """Connect every enabled configured server and register its tools. Returns the tool count."""
    global _stack
    await stop()
    cfg = load_config().get("servers", {})
    if not cfg:
        return 0

    _stack = AsyncExitStack()
    used_names: set[str] = set()
    count = 0
    for name, spec in cfg.items():
        if not spec.get("enabled", True):
            _server_states[name] = {
                "status": "disabled",
                "error": "",
                "tools": _server_states.get(name, {}).get("tools", []),
            }
            continue
        server_stack = AsyncExitStack()
        try:
            session = await asyncio.wait_for(_open_session(spec, server_stack), timeout=CONNECT_TIMEOUT)
            listed = await asyncio.wait_for(session.list_tools(), timeout=CONNECT_TIMEOUT)
            _stack.push_async_callback(server_stack.pop_all().aclose)
        except Exception as exc:  # noqa: BLE001
            err = str(exc) or type(exc).__name__
            log.warning("mcp server %s failed: %s", name, err)
            _server_states[name] = {"status": "error", "error": err, "tools": []}
            try:
                await server_stack.aclose()
            except Exception:  # noqa: BLE001
                pass
            continue
        safe = set(spec.get("safe_tools", []))
        discovered: list[dict[str, Any]] = []
        for t in (getattr(listed, "tools", None) or []):
            count += 1
            reg_name = _safe_tool_name(name, t.name, used_names)
            is_safe = t.name in safe
            register(_wrap(name, reg_name, session, t, is_safe))
            discovered.append({
                "name": t.name,
                "registered_name": reg_name,
                "description": (t.description or "")[:300],
                "safe": is_safe,
            })
        _server_states[name] = {
            "status": "connected",
            "error": "",
            "tools": discovered,
        }
        log.info("mcp %s: %d tools", name, len(discovered))
    return count


async def reload() -> list[dict[str, Any]]:
    """Reconnect all enabled MCP servers from mcp.json and return updated server views."""
    await start()
    return list_servers()


def _wrap(server: str, reg_name: str, session: Any, t: Any, safe: bool) -> Tool:
    async def call(**args: Any) -> Result:
        res = await session.call_tool(t.name, args)
        return Result(_text(res), untrusted=True)

    schema = getattr(t, "inputSchema", None) or {"type": "object", "properties": {}}
    return Tool(
        name=reg_name,
        description=f"[{server}] {t.description or t.name}"[:900],
        params=schema.get("properties", {}),
        required=schema.get("required", []),
        fn=call,
        rung=1,
        risk=_risk_check(server, t.name, safe),
        group="mcp",
    )


async def stop() -> None:
    global _stack
    unregister_prefix("mcp_")
    for state in _server_states.values():
        if state.get("status") == "connected":
            state["status"] = "disconnected"
    if _stack is not None:
        stack, _stack = _stack, None
        await stack.aclose()

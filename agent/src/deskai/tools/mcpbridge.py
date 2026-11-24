"""Reuse existing MCP servers as extra tools.

mcp.json at the project root:
{
  "servers": {
    "fs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me/Documents"],
           "safe_tools": ["read_file", "list_directory"]}
  }
}
Tools not listed in safe_tools ask for a yes before running.
"""

from __future__ import annotations

import json
import logging
from contextlib import AsyncExitStack
from typing import Any

from ..config import MCP_CONFIG
from .base import Result, Tool, register

log = logging.getLogger("deskai.mcp")
_stack: AsyncExitStack | None = None


def _text(result: Any) -> str:
    parts = []
    for c in getattr(result, "content", []) or []:
        parts.append(getattr(c, "text", None) or f"[{getattr(c, 'type', 'content')}]")
    return "\n".join(parts)[:8000]


async def start() -> int:
    """Connect every configured server and register its tools. Returns the tool count."""
    global _stack
    if not MCP_CONFIG.exists():
        return 0
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cfg = json.loads(MCP_CONFIG.read_text("utf-8")).get("servers", {})
    _stack = AsyncExitStack()
    count = 0
    for name, spec in cfg.items():
        try:
            params = StdioServerParameters(command=spec["command"], args=spec.get("args", []),
                                           env=spec.get("env"))
            read, write = await _stack.enter_async_context(stdio_client(params))
            session = await _stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
        except Exception as exc:  # noqa: BLE001
            log.warning("mcp server %s failed: %s", name, exc)
            continue
        safe = set(spec.get("safe_tools", []))
        for t in listed.tools:
            count += 1
            register(_wrap(name, session, t, t.name in safe))
        log.info("mcp %s: %d tools", name, len(listed.tools))
    return count


def _wrap(server: str, session: Any, t: Any, safe: bool) -> Tool:
    async def call(**args: Any) -> Result:
        res = await session.call_tool(t.name, args)
        return Result(_text(res), untrusted=True)

    schema = t.inputSchema or {"type": "object", "properties": {}}
    return Tool(
        name=f"mcp_{server}_{t.name}"[:64],
        description=f"[{server}] {t.description or t.name}"[:900],
        params=schema.get("properties", {}),
        required=schema.get("required", []),
        fn=call,
        rung=1,
        risk=None if safe else (lambda args, n=t.name, s=server: f"Run {n} from {s}?"),
        group="mcp",
    )


async def stop() -> None:
    if _stack is not None:
        await _stack.aclose()

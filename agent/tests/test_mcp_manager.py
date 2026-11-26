"""Unit tests for Phase 15: Visual MCP Server Manager (CRUD, live probe, safe flags, bus)."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from deskai.agent import Agent
from deskai.bus import bus
from deskai.tools import mcpbridge
from deskai.tools.base import REGISTRY, unregister_prefix


class _FakeSession:
    def __init__(self, tools: list[SimpleNamespace], *, fail_call: bool = False) -> None:
        self._tools = tools
        self._fail_call = fail_call

    async def list_tools(self) -> SimpleNamespace:
        return SimpleNamespace(tools=self._tools)

    async def call_tool(self, name: str, args: dict) -> SimpleNamespace:
        if self._fail_call:
            raise RuntimeError("boom")
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=f"ok:{name}:{args}")])


class TestMcpConfigCrud(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = Path(self._tmp.name) / "mcp.json"
        self._orig_cfg = mcpbridge.MCP_CONFIG
        mcpbridge.MCP_CONFIG = self._cfg_path
        mcpbridge._server_states.clear()

    def tearDown(self) -> None:
        mcpbridge._server_states.clear()
        mcpbridge.MCP_CONFIG = self._orig_cfg
        self._tmp.cleanup()

    def test_upsert_stdio_and_remote_servers_atomically(self) -> None:
        self._cfg_path.write_text(json.dumps({"note": "keep-me", "servers": {}}), encoding="utf-8")

        mcpbridge.upsert_server(
            "fs",
            {
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Docs"],
                "env": {"NODE_ENV": "production"},
            },
        )
        mcpbridge.upsert_server(
            "remote-docs",
            {
                "transport": "http",
                "url": "https://mcp.example.com/mcp",
                "headers": {"Authorization": "Bearer tok"},
                "enabled": False,
            },
        )

        raw = json.loads(self._cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["note"], "keep-me")
        self.assertIn("fs", raw["servers"])
        self.assertEqual(raw["servers"]["fs"]["command"], "npx")
        self.assertEqual(raw["servers"]["fs"]["safe_tools"], [])
        self.assertTrue(raw["servers"]["fs"]["enabled"])
        self.assertEqual(raw["servers"]["remote-docs"]["transport"], "http")
        self.assertFalse(raw["servers"]["remote-docs"]["enabled"])
        self.assertFalse(self._cfg_path.with_suffix(".json.tmp").exists())

    def test_validation_rejects_bad_names_and_urls(self) -> None:
        with self.assertRaises(ValueError):
            mcpbridge.upsert_server("", {"command": "npx"})
        with self.assertRaises(ValueError):
            mcpbridge.upsert_server("bad/name", {"command": "npx"})
        with self.assertRaises(ValueError):
            mcpbridge.upsert_server("empty-cmd", {"transport": "stdio", "command": ""})
        with self.assertRaises(ValueError):
            mcpbridge.upsert_server("bad-url", {"transport": "http", "url": "file:///etc/passwd"})
        with self.assertRaises(ValueError):
            mcpbridge.upsert_server("bad-transport", {"transport": "ftp", "url": "https://example.com"})

    def test_rename_preserves_safe_tools_and_delete_removes(self) -> None:
        mcpbridge.upsert_server(
            "alpha",
            {"transport": "stdio", "command": "python", "args": ["-m", "srv"], "safe_tools": ["read_item"]},
        )
        mcpbridge.upsert_server(
            "beta",
            {"transport": "stdio", "command": "python", "args": ["-m", "srv2"]},
            old_name="alpha",
        )
        cfg = mcpbridge.load_config()["servers"]
        self.assertNotIn("alpha", cfg)
        self.assertEqual(cfg["beta"]["safe_tools"], ["read_item"])

        mcpbridge.set_server_enabled("beta", False)
        self.assertFalse(mcpbridge.load_config()["servers"]["beta"]["enabled"])

        msg = mcpbridge.delete_server("beta")
        self.assertIn("beta", msg)
        self.assertEqual(mcpbridge.load_config()["servers"], {})


class TestMcpRuntimeAndProbe(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = Path(self._tmp.name) / "mcp.json"
        self._orig_cfg = mcpbridge.MCP_CONFIG
        mcpbridge.MCP_CONFIG = self._cfg_path
        mcpbridge._server_states.clear()
        unregister_prefix("mcp_")

    async def asyncTearDown(self) -> None:
        await mcpbridge.stop()
        mcpbridge._server_states.clear()
        mcpbridge.MCP_CONFIG = self._orig_cfg
        self._tmp.cleanup()

    async def test_start_respects_enabled_error_and_safe_tools_default(self) -> None:
        mcpbridge.upsert_server(
            "local_ok",
            {"transport": "stdio", "command": "python", "args": ["srv.py"], "safe_tools": ["read_note"]},
        )
        mcpbridge.upsert_server(
            "remote_err",
            {"transport": "sse", "url": "https://broken.example.com/sse"},
        )
        mcpbridge.upsert_server(
            "paused",
            {"transport": "http", "url": "https://paused.example.com/mcp", "enabled": False},
        )

        fake_tools = [
            SimpleNamespace(name="read_note", description="Read a note", inputSchema={"type": "object", "properties": {}}),
            SimpleNamespace(name="delete_note", description="Delete a note", inputSchema={"type": "object", "properties": {}}),
        ]

        async def fake_open(spec, stack):
            if spec.get("url") == "https://broken.example.com/sse":
                raise ConnectionError("connection refused")
            return _FakeSession(fake_tools)

        with patch.object(mcpbridge, "_open_session", side_effect=fake_open):
            count = await mcpbridge.start()

        self.assertEqual(count, 2)
        servers = {s["name"]: s for s in mcpbridge.list_servers()}
        self.assertEqual(servers["local_ok"]["status"], "connected")
        self.assertEqual(servers["local_ok"]["tool_count"], 2)
        self.assertEqual(servers["remote_err"]["status"], "error")
        self.assertIn("connection refused", servers["remote_err"]["error"])
        self.assertEqual(servers["paused"]["status"], "disabled")

        # read_note was marked safe; delete_note must require confirmation by default.
        read_tool = REGISTRY["mcp_local_ok_read_note"]
        del_tool = REGISTRY["mcp_local_ok_delete_note"]
        self.assertIsNone(read_tool.risk)
        self.assertIsNotNone(del_tool.risk)
        self.assertIn("delete_note", del_tool.risk({}))

        # Untrusted wrapping is enforced on MCP tool results.
        res = await read_tool.fn()
        self.assertTrue(res.untrusted)

        # Toggling safe flag updates both mcp.json and live REGISTRY.risk immediately.
        mcpbridge.set_tool_safe("local_ok", "delete_note", True)
        self.assertIsNone(REGISTRY["mcp_local_ok_delete_note"].risk)
        self.assertIn("delete_note", mcpbridge.load_config()["servers"]["local_ok"]["safe_tools"])

        mcpbridge.set_tool_safe("local_ok", "delete_note", False)
        self.assertIsNotNone(REGISTRY["mcp_local_ok_delete_note"].risk)
        self.assertNotIn("delete_note", mcpbridge.load_config()["servers"]["local_ok"]["safe_tools"])

    async def test_probe_saved_and_draft_servers(self) -> None:
        mcpbridge.upsert_server(
            "docs",
            {"transport": "http", "url": "https://docs.example.com/mcp", "enabled": False},
        )
        fake_tools = [
            SimpleNamespace(name="search_docs", description="Search documentation", inputSchema={}),
        ]

        async def fake_open(spec, stack):
            if "fail" in spec.get("url", ""):
                raise RuntimeError("401 unauthorized")
            return _FakeSession(fake_tools)

        with patch.object(mcpbridge, "_open_session", side_effect=fake_open):
            saved_res = await mcpbridge.probe_server("docs")
            draft_err = await mcpbridge.probe_server({"transport": "http", "url": "https://fail.example.com/mcp"})

        self.assertTrue(saved_res["ok"])
        self.assertEqual(saved_res["tool_count"], 1)
        self.assertEqual(saved_res["tools"][0]["name"], "search_docs")
        self.assertFalse(saved_res["tools"][0]["safe"])

        # Disabled server stays disabled in list_servers() while keeping discovered tools cached.
        docs_view = mcpbridge.list_servers()[0]
        self.assertEqual(docs_view["status"], "disabled")
        self.assertEqual(docs_view["tool_count"], 1)

        self.assertFalse(draft_err["ok"])
        self.assertIn("401 unauthorized", draft_err["error"])


class TestMcpBusHandlers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = Path(self._tmp.name) / "mcp.json"
        self._orig_cfg = mcpbridge.MCP_CONFIG
        mcpbridge.MCP_CONFIG = self._cfg_path
        mcpbridge._server_states.clear()
        unregister_prefix("mcp_")

    async def asyncTearDown(self) -> None:
        await mcpbridge.stop()
        mcpbridge._server_states.clear()
        mcpbridge.MCP_CONFIG = self._orig_cfg
        self._tmp.cleanup()

    async def test_agent_on_ui_mcp_crud_and_probe(self) -> None:
        agent = Agent.__new__(Agent)
        emitted: list[tuple[str, dict]] = []

        def capture_emit(kind: str, **payload):
            emitted.append((kind, payload))

        fake_tools = [
            SimpleNamespace(name="list_issues", description="List issues", inputSchema={}),
        ]

        with (
            patch.object(bus, "emit", side_effect=capture_emit),
            patch.object(mcpbridge, "_open_session", new=AsyncMock(return_value=_FakeSession(fake_tools))),
        ):
            await agent.on_ui({
                "type": "mcp_save_server",
                "name": "github",
                "server": {"transport": "http", "url": "https://mcp.github.example/mcp"},
            })
            self.assertTrue(any(k == "mcp_result" and p.get("ok") and p.get("action") == "save" for k, p in emitted))
            self.assertTrue(any(k == "mcp_servers" and len(p.get("items", [])) == 1 for k, p in emitted))

            emitted.clear()
            await agent.on_ui({"type": "mcp_set_tool_safe", "server": "github", "tool": "list_issues", "safe": True})
            self.assertTrue(any(k == "mcp_result" and p.get("ok") and p.get("action") == "set_tool_safe" for k, p in emitted))
            self.assertIn("list_issues", mcpbridge.load_config()["servers"]["github"]["safe_tools"])

            emitted.clear()
            await agent.on_ui({"type": "mcp_probe", "name": "github"})
            self.assertTrue(any(k == "mcp_probe_result" and p.get("ok") and p.get("tool_count") == 1 for k, p in emitted))

            emitted.clear()
            await agent.on_ui({"type": "mcp_toggle_server", "name": "github", "enabled": False})
            self.assertFalse(mcpbridge.load_config()["servers"]["github"]["enabled"])

            emitted.clear()
            await agent.on_ui({"type": "mcp_delete_server", "name": "github"})
            self.assertEqual(mcpbridge.load_config()["servers"], {})
            self.assertTrue(any(k == "mcp_result" and p.get("ok") and p.get("action") == "delete" for k, p in emitted))


if __name__ == "__main__":
    unittest.main()

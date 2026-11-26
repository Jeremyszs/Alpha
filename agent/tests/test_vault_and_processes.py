"""Unit tests for Phase 18: Secret Vault Connectors & Background Process Manager."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from deskai import safety, vault  # noqa: E402
from deskai.agent import Agent  # noqa: E402
from deskai.processes import ProcessRegistry, registry as global_registry  # noqa: E402
from deskai.tools import REGISTRY, select_tools  # noqa: E402
from deskai.tools import browser, desktop, system as system_tools, vault as vault_tools, watcher as watcher_tools  # noqa: E402


class VaultTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._orig_bin = vault.VAULT_BIN_FILE
        self._orig_cfg = vault.VAULT_CONFIG_FILE
        vault.VAULT_BIN_FILE = root / "vault.bin"
        vault.VAULT_CONFIG_FILE = root / "vault-config.json"

    def tearDown(self) -> None:
        vault.VAULT_BIN_FILE = self._orig_bin
        vault.VAULT_CONFIG_FILE = self._orig_cfg
        self._tmp.cleanup()

    def test_dpapi_local_vault_roundtrip_and_no_plaintext_on_disk(self) -> None:
        if not vault.dpapi_available():
            self.skipTest("Windows DPAPI is only available on Windows")

        secret_val = "SuperSecret-Phase18-Pass!9921"
        saved = vault.save_local_entry(
            "GitHub Work",
            secret_val,
            username="dev@example.com",
            url="https://github.com",
        )
        self.assertEqual(saved["name"], "GitHub Work")
        self.assertNotIn("secret", saved)
        self.assertTrue(saved["has_secret"])

        raw_bytes = vault.VAULT_BIN_FILE.read_bytes()
        self.assertGreater(len(raw_bytes), 0)
        self.assertNotIn(secret_val.encode("utf-8"), raw_bytes)
        self.assertNotIn(b"GitHub Work", raw_bytes)

        entries = vault.list_local_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["name"], "GitHub Work")
        self.assertEqual(entries[0]["username"], "dev@example.com")
        self.assertNotIn("secret", entries[0])
        self.assertNotIn(secret_val, json.dumps(entries))

        provider, resolved = vault.resolve_secret("github work", field="password")
        self.assertEqual(provider, "local_dpapi")
        self.assertEqual(resolved, secret_val)

        provider_u, resolved_u = vault.resolve_secret("GitHub Work", field="username")
        self.assertEqual(provider_u, "local_dpapi")
        self.assertEqual(resolved_u, "dev@example.com")

        removed = vault.delete_local_entry("GitHub Work")
        self.assertEqual(removed, "GitHub Work")
        self.assertEqual(vault.list_local_entries(), [])

    def test_detect_providers_and_enable_disable(self) -> None:
        fake_which = lambda cli: f"C:\\Tools\\{cli}.exe" if cli in {"op", "pass-cli"} else None
        with patch.object(vault.shutil, "which", side_effect=fake_which):
            providers = {p["id"]: p for p in vault.detect_providers()}
            self.assertTrue(providers["1password"]["installed"])
            self.assertTrue(providers["1password"]["ready"])
            self.assertFalse(providers["bitwarden"]["installed"])
            self.assertFalse(providers["bitwarden"]["ready"])
            self.assertTrue(providers["proton_pass"]["installed"])
            self.assertTrue(providers["proton_pass"]["ready"])

            updated = vault.set_provider_enabled("1password", False)
            self.assertFalse(updated["enabled"])
            self.assertFalse(updated["ready"])

            with self.assertRaises(PermissionError):
                vault.resolve_secret("My Login", provider="1password")

    def test_cli_provider_resolution_1password_bitwarden_proton(self) -> None:
        fake_which = lambda cli: f"C:\\Tools\\{cli}.exe"
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            self.assertFalse(kwargs.get("shell", False))
            res = MagicMock()
            res.returncode = 0
            res.stderr = ""
            res.stdout = "resolved-cli-secret\n"
            return res

        with patch.object(vault.shutil, "which", side_effect=fake_which), \
                patch.object(vault.subprocess, "run", side_effect=fake_run):
            pid, val = vault.resolve_secret("op://Private/GitHub/password")
            self.assertEqual(pid, "1password")
            self.assertEqual(val, "resolved-cli-secret")
            self.assertEqual(calls[-1], ["C:\\Tools\\op.exe", "read", "op://Private/GitHub/password"])

            pid, val = vault.resolve_secret("Acme VPN", provider="bitwarden", field="password")
            self.assertEqual(pid, "bitwarden")
            self.assertEqual(val, "resolved-cli-secret")
            self.assertEqual(calls[-1], ["C:\\Tools\\bw.exe", "get", "password", "Acme VPN"])

            pid, val = vault.resolve_secret("pass://Personal/Mail/password")
            self.assertEqual(pid, "proton_pass")
            self.assertEqual(val, "resolved-cli-secret")
            self.assertEqual(calls[-1], ["C:\\Tools\\pass-cli.exe", "item", "view", "pass://Personal/Mail/password"])

    def test_vault_files_are_private_in_safety(self) -> None:
        self.assertTrue(safety.is_private_part("vault.bin"))
        self.assertTrue(safety.is_private_part("vault.bin.tmp"))
        self.assertTrue(safety.is_private_part("vault-config.json"))


class FillSecretToolTests(unittest.IsolatedAsyncioTestCase):
    def test_fill_secret_confirmation_gate_and_routing(self) -> None:
        tool_obj = REGISTRY.get("fill_secret")
        self.assertIsNotNone(tool_obj)
        assert tool_obj is not None
        self.assertEqual(tool_obj.group, "vault")
        self.assertIsNotNone(tool_obj.risk)
        q = tool_obj.risk({"entry_name": "GitHub", "target": "chrome:Password"})
        self.assertIsNotNone(q)
        self.assertIn("GitHub", q)

        selected = [t.name for t in select_tools("fill my GitHub password", "", [], True, step=0)]
        self.assertIn("fill_secret", selected)

        unrelated = [t.name for t in select_tools("turn volume up", "", [], True, step=0)]
        self.assertNotIn("fill_secret", unrelated)

    async def test_fill_secret_never_eligible_for_standing_approval(self) -> None:
        agent = object.__new__(Agent)
        scope = await agent._standing_scope("fill_secret", {"entry_name": "GitHub", "target": "focused"})
        self.assertIsNone(scope)

    async def test_fill_secret_desktop_injection_never_leaks_secret(self) -> None:
        secret_val = "TopSecretDesktopPass#42"
        typed: list[str] = []
        with patch.object(vault, "resolve_secret", return_value=("local_dpapi", secret_val)), \
                patch.object(desktop.kb, "type", side_effect=lambda s: typed.append(s)), \
                patch.object(desktop, "press_combo") as mock_press:
            res = await vault_tools.fill_secret(entry_name="Stripe", target="focused", submit=True)
        self.assertEqual(typed, [secret_val])
        mock_press.assert_called_once_with("enter")
        self.assertNotIn(secret_val, res.text)
        self.assertIn("Stripe", res.text)
        self.assertIn("local_dpapi", res.text)

    async def test_fill_secret_chrome_injection_blocks_captcha_and_never_leaks(self) -> None:
        secret_val = "TopSecretChromePass#99"
        inspected_ok = {
            "ticket": "t-123",
            "label": "Password",
            "type": "password",
            "origin": "https://example.com",
            "url": "https://example.com/login",
            "challenge": {"detected": True, "kind": "login", "provider": "login", "reason": "Password login"},
        }
        with patch.object(vault, "resolve_secret", return_value=("1password", secret_val)), \
                patch.object(browser, "_inspect", new=AsyncMock(return_value=inspected_ok)), \
                patch.object(browser.bridge, "call", new=AsyncMock(return_value={"ok": True})) as mock_call:
            res = await vault_tools.fill_secret(entry_name="Example", target="chrome:Password", submit=False)
        mock_call.assert_awaited_once_with("type", ticket="t-123", text=secret_val, submit=False)
        self.assertNotIn(secret_val, res.text)
        self.assertIn("example.com", res.text)

        # CAPTCHA must still block injection
        inspected_captcha = {
            "ticket": "t-456",
            "label": "Password",
            "type": "password",
            "origin": "https://example.com",
            "challenge": {"detected": True, "kind": "captcha", "provider": "turnstile", "reason": "Cloudflare Turnstile"},
        }
        with patch.object(vault, "resolve_secret", return_value=("1password", secret_val)), \
                patch.object(browser, "_inspect", new=AsyncMock(return_value=inspected_captcha)), \
                patch.object(browser, "_notify_challenge", new=AsyncMock(return_value="Paused for CAPTCHA")), \
                patch.object(browser.bridge, "call", new=AsyncMock()) as mock_call2:
            res2 = await vault_tools.fill_secret(entry_name="Example", target="3")
        mock_call2.assert_not_awaited()
        self.assertIn("CAPTCHA", res2.text)
        self.assertNotIn(secret_val, res2.text)

    async def test_fill_secret_error_scrubs_secret(self) -> None:
        secret_val = "LeakTestPassword!7788"
        with patch.object(vault, "resolve_secret", return_value=("local_dpapi", secret_val)), \
                patch.object(desktop.kb, "type", side_effect=OSError(f"Failed typing {secret_val}")):
            with self.assertRaises(RuntimeError) as ctx:
                await vault_tools.fill_secret(entry_name="Bank", target="focused")
        self.assertNotIn(secret_val, str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))


class ProcessRegistryTests(unittest.IsolatedAsyncioTestCase):
    def test_registry_lifecycle_tail_redaction_and_stop(self) -> None:
        reg = ProcessRegistry(emit_updates=False)
        stopped_flag = []
        proc = reg.register(
            "shell",
            "PowerShell: build",
            detail="npm run build",
            pid=4242,
            stop_fn=lambda: stopped_flag.append(True),
        )
        reg.append_output(proc.id, "line 1\ntoken=sk-live-secret1234567890abcdef")

        items = reg.list_processes()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "running")
        self.assertTrue(items[0]["can_stop"])
        self.assertEqual(items[0]["pid"], 4242)
        self.assertIn("[REDACTED]", items[0]["tail"][1])
        self.assertNotIn("sk-live-secret1234567890abcdef", items[0]["tail"][1])

        ok, msg = reg.stop(proc.id)
        self.assertTrue(ok)
        self.assertEqual(stopped_flag, [True])
        self.assertIn("Stopped", msg)

        items_after = reg.list_processes()
        self.assertEqual(items_after[0]["status"], "stopped")
        self.assertFalse(items_after[0]["can_stop"])

        cleared = reg.clear_finished()
        self.assertEqual(cleared, 1)
        self.assertEqual(reg.list_processes(), [])

    def test_run_powershell_foreground_and_background_registration(self) -> None:
        reg = ProcessRegistry(emit_updates=False)

        class FakePopen:
            def __init__(self, lines: list[str], rc: int = 0) -> None:
                self.pid = 9876
                self.stdout = iter(lines)
                self._rc = rc
                self.terminated = False

            def poll(self):
                return None if not self.terminated else -1

            def wait(self, timeout=None):
                return self._rc

            def terminate(self):
                self.terminated = True

            def kill(self):
                self.terminated = True

        with patch.object(system_tools, "process_registry", reg), \
                patch.object(system_tools.subprocess, "Popen", return_value=FakePopen(["hello\n", "world\n"], rc=0)):
            res = system_tools.run_powershell("Write-Output hello")
        self.assertIn("exit 0", res.text)
        self.assertIn("hello", res.text)
        listed = reg.list_processes()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["kind"], "shell")
        self.assertEqual(listed[0]["status"], "completed")
        self.assertEqual(listed[0]["returncode"], 0)

        with patch.object(system_tools, "process_registry", reg), \
                patch.object(system_tools.subprocess, "Popen", return_value=FakePopen(["bg line\n"], rc=0)):
            bg_res = system_tools.run_powershell("Start-Sleep 1", background=True)
        self.assertIn("Started background PowerShell process", bg_res.text)
        time.sleep(0.05)
        self.assertEqual(len(reg.list_processes()), 2)

    async def test_watcher_registers_and_stops_via_process_registry(self) -> None:
        reg = ProcessRegistry(emit_updates=False)
        ww = watcher_tools.WindowWatcher()
        with patch.object(watcher_tools, "process_registry", reg), \
                patch.object(watcher_tools, "_resolve_target_window", return_value=(12345, "Build Terminal")), \
                patch.object(watcher_tools, "_is_window_open", return_value=True), \
                patch.object(watcher_tools, "_collect_window_text_com", return_value="building..."):
            job = ww.start_watch("Build Terminal", "Build succeeded", mode="text_match", poll_seconds=5.0)
            await asyncio.sleep(0.02)
            procs = reg.list_processes(active_only=True)
            self.assertEqual(len(procs), 1)
            self.assertEqual(procs[0]["id"], f"watch-{job.id}")
            self.assertEqual(procs[0]["kind"], "watcher")

            ok, _ = reg.stop(f"watch-{job.id}")
            self.assertTrue(ok)
            await asyncio.sleep(0.02)
            self.assertFalse(ww.active)
            self.assertEqual(reg.list_processes(active_only=True), [])

    async def test_agent_bus_vault_and_process_handlers(self) -> None:
        if not vault.dpapi_available():
            self.skipTest("Windows DPAPI is only available on Windows")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            orig_bin, orig_cfg = vault.VAULT_BIN_FILE, vault.VAULT_CONFIG_FILE
            vault.VAULT_BIN_FILE = root / "vault.bin"
            vault.VAULT_CONFIG_FILE = root / "vault-config.json"
            reg = ProcessRegistry(emit_updates=False)
            emitted: list[tuple[str, dict]] = []
            agent = object.__new__(Agent)
            try:
                with patch("deskai.agent.bus") as mock_bus, \
                        patch("deskai.agent.process_registry", reg):
                    mock_bus.emit.side_effect = lambda t, **kw: emitted.append((t, kw))

                    await agent.on_ui({
                        "type": "vault_save_entry",
                        "name": "Portal",
                        "username": "alice",
                        "secret": "UltraSecretValue!8899",
                    })
                    serialized = json.dumps(emitted)
                    self.assertNotIn("UltraSecretValue!8899", serialized)
                    self.assertTrue(any(t == "vault_status" for t, _ in emitted))
                    self.assertTrue(any(t == "vault_result" and kw.get("ok") for t, kw in emitted))

                    emitted.clear()
                    proc = reg.register("shell", "Long Job", stop_fn=lambda: None)
                    await agent.on_ui({"type": "get_processes"})
                    self.assertEqual(emitted[-1][0], "processes")
                    self.assertEqual(len(emitted[-1][1]["items"]), 1)

                    await agent.on_ui({"type": "stop_process", "id": proc.id})
                    self.assertTrue(any(t == "process_result" and kw.get("ok") for t, kw in emitted))

                    await agent.on_ui({"type": "clear_processes"})
                    self.assertEqual(reg.list_processes(), [])
            finally:
                vault.VAULT_BIN_FILE = orig_bin
                vault.VAULT_CONFIG_FILE = orig_cfg


if __name__ == "__main__":
    unittest.main()

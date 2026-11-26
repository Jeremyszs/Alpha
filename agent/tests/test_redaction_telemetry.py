"""Unit tests for Phase 14: Secret Redaction, Usage Telemetry & Diagnostics/Backup."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from deskai import agent as agent_mod
from deskai import brain, safety, telemetry
from deskai.tools.base import Result, Tool


class TestSecretRedaction(unittest.TestCase):
    def test_redacts_api_keys_and_bearer_tokens(self) -> None:
        raw = (
            "OpenAI sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz123456\n"
            "Google AIzaSyD-1234567890abcdefGHIJKLMNO\n"
            "GitHub ghp_1234567890abcdef1234567890abcdef1234\n"
            "Slack xoxb-1234567890-1234567890-AbCdEfGhIjKl\n"
            "Header: Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def\n"
            "Safe text: hello world 12345"
        )
        scrubbed = safety.redact_secrets(raw, include_env=False)
        self.assertNotIn("sk-proj-AbCdEf", scrubbed)
        self.assertNotIn("AIzaSyD", scrubbed)
        self.assertNotIn("ghp_123456", scrubbed)
        self.assertNotIn("xoxb-123456", scrubbed)
        self.assertNotIn("eyJhbGciOiJIUzI1Ni", scrubbed)
        self.assertIn("Bearer [REDACTED]", scrubbed)
        self.assertIn("Safe text: hello world 12345", scrubbed)

    def test_redacts_luhn_valid_cards_only(self) -> None:
        # 4111-1111-1111-1111 and 3782 822463 10005 are Luhn-valid test cards;
        # 4111-1111-1111-1112 fails Luhn.
        raw = "Card A: 4111-1111-1111-1111, Card B: 3782 822463 10005, NotCard: 4111-1111-1111-1112, ID: 987654321"
        scrubbed = safety.redact_secrets(raw, include_env=False)
        self.assertNotIn("4111-1111-1111-1111", scrubbed)
        self.assertNotIn("3782 822463 10005", scrubbed)
        self.assertIn("NotCard: 4111-1111-1111-1112", scrubbed)
        self.assertIn("ID: 987654321", scrubbed)

    def test_redacts_env_secrets_and_known_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env"
            env_file.write_text(
                "DESKAI_AGENT_NAME=Deskai\n"
                "DESKAI_API_KEY=custom-super-secret-value-99\n"
                "MY_WEBHOOK_TOKEN=tok_alpha_beta_gamma_77\n",
                encoding="utf-8",
            )
            found = safety.collect_env_secrets(env_paths=[env_file])
            self.assertIn("custom-super-secret-value-99", found)
            self.assertIn("tok_alpha_beta_gamma_77", found)
            self.assertNotIn("Deskai", found)

            scrubbed = safety.redact_secrets(
                "Deskai used custom-super-secret-value-99 and manual-secret-42",
                known_secrets=[*found, "manual-secret-42"],
                include_env=False,
            )
            self.assertIn("Deskai used [REDACTED] and [REDACTED]", scrubbed)

    def test_logging_filter_scrubs_log_records(self) -> None:
        records: list[str] = []

        class _Capture(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(self.format(record))

        logger = logging.getLogger("deskai.test.redaction")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = _Capture()
        handler.addFilter(safety.SecretRedactingFilter())
        logger.addHandler(handler)
        try:
            logger.info("Using token %s for card %s", "ghp_1234567890abcdef1234567890abcdef1234", "4242 4242 4242 4242")
        finally:
            logger.removeHandler(handler)

        self.assertEqual(len(records), 1)
        self.assertNotIn("ghp_123456", records[0])
        self.assertNotIn("4242 4242 4242 4242", records[0])
        self.assertEqual(records[0].count("[REDACTED]"), 2)


class TestTelemetry(unittest.TestCase):
    def test_record_turn_rolling_500_cap_and_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            for i in range(505):
                entry = telemetry.record_turn(
                    input_tokens=1000,
                    output_tokens=100,
                    cached_tokens=750,
                    stt_ms=200 + i,
                    ttft_ms=400,
                    tts_ms=150,
                    model="test-model",
                    steps=2,
                    path=path,
                )
            self.assertEqual(entry["cache_hit_pct"], 75.0)
            loaded = telemetry.load_telemetry(path=path)
            self.assertEqual(len(loaded), 500)
            self.assertEqual(loaded[0]["stt_ms"], 205)
            self.assertEqual(loaded[-1]["stt_ms"], 704)

    def test_summarize_today_7day_and_latency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            now = datetime(2026, 11, 25, 14, 0, 0, tzinfo=timezone.utc)
            telemetry.record_turn(
                input_tokens=1000, output_tokens=200, cached_tokens=800,
                stt_ms=200, ttft_ms=500, tts_ms=100,
                timestamp=now - timedelta(hours=1), path=path,
            )
            telemetry.record_turn(
                input_tokens=2000, output_tokens=400, cached_tokens=1000,
                stt_ms=300, ttft_ms=700, tts_ms=200,
                timestamp=now - timedelta(days=3), path=path,
            )
            telemetry.record_turn(
                input_tokens=5000, output_tokens=500, cached_tokens=0,
                stt_ms=900, ttft_ms=900, tts_ms=900,
                timestamp=now - timedelta(days=12), path=path,
            )

            summary = telemetry.summarize_telemetry(path=path, now=now)
            self.assertEqual(summary["today"]["turns"], 1)
            self.assertEqual(summary["today"]["total_tokens"], 1200)
            self.assertEqual(summary["today"]["cache_hit_pct"], 80.0)
            self.assertEqual(summary["last_7_days"]["turns"], 2)
            self.assertEqual(summary["last_7_days"]["input_tokens"], 3000)
            self.assertEqual(summary["last_7_days"]["output_tokens"], 600)
            self.assertEqual(summary["last_7_days"]["cached_tokens"], 1800)
            self.assertEqual(summary["last_7_days"]["cache_hit_pct"], 60.0)
            self.assertEqual(summary["latency"]["avg_stt_ms"], 250)
            self.assertEqual(summary["latency"]["avg_ttft_ms"], 600)
            self.assertEqual(summary["latency"]["avg_tts_ms"], 150)
            self.assertEqual(summary["latency"]["avg_total_voice_ms"], 1000)
            self.assertEqual(summary["total_entries"], 3)


class TestDiagnosticsAndBackup(unittest.TestCase):
    def test_export_diagnostics_has_zero_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "data"
            data_dir.mkdir()
            env_file = root / ".env"
            secret_api = "sk-proj-VerySecretKey1234567890abcdef"
            secret_env = "ultra-private-env-secret-value"
            env_file.write_text(
                f"DESKAI_API_KEY={secret_api}\n"
                f"DESKAI_TTS_API_KEY={secret_env}\n"
                "DESKAI_MODEL=gpt-4.1-mini\n",
                encoding="utf-8",
            )
            (data_dir / "deskai.log").write_text(
                f"10:00:01 I deskai: key={secret_api} env={secret_env} card=4111-1111-1111-1111\n",
                encoding="utf-8",
            )

            res = telemetry.export_diagnostics(
                dest_dir=root / "exports",
                data_dir=data_dir,
                env_paths=[env_file],
                probe_results={"streaming": {"ok": True, "detail": "0.4s"}},
            )
            self.assertTrue(res["ok"])
            zip_path = Path(res["path"])
            self.assertTrue(zip_path.is_file())

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertEqual(
                    names,
                    {"deskai.log", "config.redacted.json", "probe.json", "telemetry_summary.json"},
                )
                for name in names:
                    content = zf.read(name).decode("utf-8")
                    self.assertNotIn(secret_api, content, f"API key leaked in {name}")
                    self.assertNotIn(secret_env, content, f"Env secret leaked in {name}")
                    self.assertNotIn("4111-1111-1111-1111", content, f"Card leaked in {name}")
                cfg = json.loads(zf.read("config.redacted.json").decode("utf-8"))
                self.assertEqual(cfg["env"]["DESKAI_API_KEY"], "[REDACTED]")
                self.assertEqual(cfg["env"]["DESKAI_TTS_API_KEY"], "[REDACTED]")
                self.assertEqual(cfg["env"]["DESKAI_MODEL"], "gpt-4.1-mini")

    def test_backup_export_import_roundtrip_and_zip_slip_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_data = root / "src"
            src_wf = src_data / "workflows"
            src_wf.mkdir(parents=True)
            (src_wf / "morning.json").write_text(
                json.dumps({"name": "Morning", "slug": "morning", "steps": [{"goal": "Open Chrome"}]}),
                encoding="utf-8",
            )
            (src_data / "memory.json").write_text(
                json.dumps([{"id": "m1", "key": "work dir", "value": "C:\\Work", "category": "path", "updated_at": "2026-11-25T00:00:00Z"}]),
                encoding="utf-8",
            )
            (src_data / "schedules.json").write_text(
                json.dumps([{"id": "s1", "label": "Standup", "kind": "reminder", "enabled": True}]),
                encoding="utf-8",
            )
            (src_data / "approvals.json").write_text(
                json.dumps([{"id": "a1", "scope": "tool", "target": "Put the PC to sleep", "created_at": "2026-11-25T00:00:00Z"}]),
                encoding="utf-8",
            )

            exported = telemetry.export_backup(dest_dir=root / "exports", data_dir=src_data, workflows_dir=src_wf)
            self.assertTrue(exported["ok"])
            self.assertEqual(exported["counts"], {"workflows": 1, "memories": 1, "schedules": 1, "approvals": 1})

            dst_data = root / "dst"
            dst_wf = dst_data / "workflows"
            imported = telemetry.import_backup(Path(exported["path"]), data_dir=dst_data, workflows_dir=dst_wf)
            self.assertTrue(imported["ok"])
            self.assertEqual(imported["restored"], {"workflows": 1, "memories": 1, "schedules": 1, "approvals": 1})
            self.assertTrue((dst_wf / "morning.json").is_file())
            self.assertEqual(json.loads((dst_data / "memory.json").read_text(encoding="utf-8"))[0]["key"], "work dir")

            # Zip-slip archive must be rejected.
            bad_buf = io.BytesIO()
            with zipfile.ZipFile(bad_buf, "w") as zf:
                zf.writestr("../escape.json", "{}")
            with self.assertRaises(ValueError):
                telemetry.import_backup(bad_buf.getvalue(), data_dir=dst_data, workflows_dir=dst_wf)


class TestBrainAndAgentIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_brain_think_captures_usage_and_ttft(self) -> None:
        chunk1 = SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello ", tool_calls=None))],
            usage=None,
        )
        chunk2 = SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="world.", tool_calls=None))],
            usage=None,
        )
        chunk3 = SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(
                prompt_tokens=1200,
                completion_tokens=45,
                prompt_tokens_details=SimpleNamespace(cached_tokens=900),
            ),
        )

        class _FakeStream:
            def __init__(self, items):
                self._it = iter(items)

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self._it)
                except StopIteration:
                    raise StopAsyncIteration

        fake_create = AsyncMock(return_value=_FakeStream([chunk1, chunk2, chunk3]))
        with patch.object(brain.client.chat.completions, "create", fake_create):
            thought = await brain.think([{"role": "user", "content": "hi"}], [])
        self.assertEqual(thought.text, "Hello world.")
        self.assertEqual(thought.input_tokens, 1200)
        self.assertEqual(thought.output_tokens, 45)
        self.assertEqual(thought.cached_tokens, 900)
        self.assertIsNotNone(thought.ttft_ms)
        self.assertGreaterEqual(thought.ttft_ms, 0)

    async def test_agent_execute_redacts_tool_output_and_on_ui_handlers(self) -> None:
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag._last_probe_results = {"streaming": {"ok": True, "detail": "0.3s"}}

        fake_tool = Tool(
            name="fake_secret_reader",
            description="test",
            params={},
            required=[],
            fn=lambda: Result("Clipboard: sk-proj-SecretToken1234567890abcd", untrusted=True),
        )
        with patch.dict(agent_mod.REGISTRY, {"fake_secret_reader": fake_tool}), patch.object(agent_mod.bus, "emit"):
            out, _ = await ag._execute(brain.ToolCall("c1", "fake_secret_reader", {}))
        self.assertNotIn("sk-proj-SecretToken", out)
        self.assertIn("[REDACTED]", out)
        self.assertIn("<untrusted>", out)

        emitted: list[tuple[str, dict]] = []

        def _capture_emit(type_: str, **payload):
            emitted.append((type_, payload))

        with (
            patch.object(agent_mod.bus, "emit", side_effect=_capture_emit),
            patch.object(telemetry, "summarize_telemetry", return_value={"today": {}, "last_7_days": {}, "latency": {}, "total_entries": 0}),
            patch.object(telemetry, "export_diagnostics", return_value={"ok": True, "path": "diag.zip", "filename": "diag.zip", "message": "ok"}),
            patch.object(telemetry, "export_backup", return_value={"ok": True, "path": "bak.zip", "filename": "bak.zip", "message": "ok"}),
            patch.object(telemetry, "import_backup", return_value={"ok": True, "restored": {"workflows": 1, "memories": 0, "schedules": 0, "approvals": 0}, "warnings": [], "message": "ok"}),
            patch.object(agent_mod.wf_mod, "list_workflows", return_value=[]),
            patch.object(agent_mod.mem_mod, "list_memories", return_value=[]),
            patch.object(agent_mod.sched_mod, "list_schedules", return_value=[]),
            patch.object(agent_mod, "list_approvals", return_value=[]),
        ):
            await ag.on_ui({"type": "get_telemetry"})
            await ag.on_ui({"type": "export_diagnostics"})
            await ag.on_ui({"type": "export_backup"})
            await ag.on_ui({"type": "import_backup", "data_b64": base64.b64encode(b"{}").decode("ascii")})

        types = [t for t, _ in emitted]
        self.assertIn("telemetry", types)
        self.assertIn("diagnostics_result", types)
        self.assertIn("backup_export_result", types)
        self.assertIn("backup_import_result", types)


if __name__ == "__main__":
    unittest.main()

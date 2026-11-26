"""Tests for Phase 21: live model hot-swap, Spotlight /model, and voice model switch."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai import brain, endpoints, profiles
from deskai.agent import Agent
from deskai.config import settings


def _snapshot_settings() -> dict[str, object]:
    return {
        "base_url": settings.base_url,
        "api_key": settings.api_key,
        "model": settings.model,
        "vision": settings.vision,
        "tool_mode": settings.tool_mode,
        "client": brain.client,
    }


def _restore_settings(snap: dict[str, object]) -> None:
    settings.base_url = str(snap["base_url"])
    settings.api_key = str(snap["api_key"])
    settings.model = str(snap["model"])
    settings.vision = bool(snap["vision"])
    settings.tool_mode = str(snap["tool_mode"])
    brain.client = snap["client"]  # type: ignore[assignment]
    profiles.reset_base_settings()


class LiveModelBrainTests(unittest.TestCase):
    def setUp(self) -> None:
        self._snap = _snapshot_settings()
        profiles.reset_base_settings()

    def tearDown(self) -> None:
        _restore_settings(self._snap)

    def test_apply_model_live_reconfigures_client_and_settings(self) -> None:
        profiles.capture_base_settings(force=True)
        with patch("deskai.brain.AsyncOpenAI") as ctor:
            fake_client = MagicMock()
            ctor.return_value = fake_client

            res = brain.apply_model_live(
                base_url="https://openrouter.ai/api/v1",
                api_key="sk-or-test-9999",
                model="anthropic/claude-sonnet-4",
                vision=False,
                tool_mode="json",
            )

        ctor.assert_called_once_with(
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-test-9999",
            timeout=60,
            max_retries=0,
        )
        self.assertIs(brain.client, fake_client)
        self.assertEqual(settings.base_url, "https://openrouter.ai/api/v1")
        self.assertEqual(settings.api_key, "sk-or-test-9999")
        self.assertEqual(settings.model, "anthropic/claude-sonnet-4")
        self.assertFalse(settings.vision)
        self.assertEqual(settings.tool_mode, "json")
        self.assertEqual(res["tool_mode"], "json")
        self.assertFalse(res["vision"])

        # Updating base model keeps profiles baseline in sync
        profiles.update_base_model(base_url=res["base_url"], model=res["model"])
        base = profiles.capture_base_settings()
        self.assertEqual(base["base_url"], "https://openrouter.ai/api/v1")
        self.assertEqual(base["model"], "anthropic/claude-sonnet-4")

    def test_apply_model_live_validates_inputs(self) -> None:
        with self.assertRaises(ValueError):
            brain.apply_model_live(base_url="ftp://bad.example.com")
        with self.assertRaises(ValueError):
            brain.apply_model_live(model="   ")
        with self.assertRaises(ValueError):
            brain.apply_model_live(tool_mode="xml")


class ModelCommandAndLookupTests(unittest.TestCase):
    def test_parse_model_command(self) -> None:
        self.assertEqual(endpoints.parse_model_command("/model"), (True, ""))
        self.assertEqual(endpoints.parse_model_command("/models"), (True, ""))
        self.assertEqual(endpoints.parse_model_command("  /model Local Qwen "), (True, "Local Qwen"))
        self.assertEqual(endpoints.parse_model_command("switch model to OpenRouter Sonnet."), (True, "OpenRouter Sonnet"))
        self.assertEqual(endpoints.parse_model_command("please change the model to gpt-4.1-mini!"), (True, "gpt-4.1-mini"))
        self.assertEqual(endpoints.parse_model_command("use model claude"), (True, "claude"))
        self.assertEqual(endpoints.parse_model_command("switch to local qwen model"), (True, "local qwen"))

        self.assertEqual(endpoints.parse_model_command("switch to coding mode"), (False, ""))
        self.assertEqual(endpoints.parse_model_command("open notepad"), (False, ""))
        self.assertEqual(endpoints.parse_model_command("what model are you using?"), (False, ""))

    def test_find_endpoint_matches_id_name_model_and_unique_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            endpoints.save_endpoint(
                {
                    "name": "OpenRouter Sonnet",
                    "base_url": "https://openrouter.ai/api/v1",
                    "api_key": "sk-or-1111",
                    "model": "anthropic/claude-sonnet-4",
                },
                path=ep_file,
            )
            endpoints.save_endpoint(
                {
                    "name": "Local Qwen",
                    "base_url": "http://localhost:11434/v1",
                    "api_key": "",
                    "model": "qwen2.5:14b",
                },
                path=ep_file,
            )

            by_id = endpoints.find_endpoint("openrouter-sonnet", path=ep_file)
            self.assertIsNotNone(by_id)
            self.assertEqual(by_id["api_key"], "sk-or-1111")

            by_name = endpoints.find_endpoint("local qwen", path=ep_file)
            self.assertIsNotNone(by_name)
            self.assertEqual(by_name["model"], "qwen2.5:14b")

            by_model = endpoints.find_endpoint("qwen2.5:14b", path=ep_file)
            self.assertIsNotNone(by_model)
            self.assertEqual(by_model["id"], "local-qwen")

            by_prefix = endpoints.find_endpoint("openrouter", path=ep_file)
            self.assertIsNotNone(by_prefix)
            self.assertEqual(by_prefix["id"], "openrouter-sonnet")

            self.assertIsNone(endpoints.find_endpoint("missing", path=ep_file))


class AgentLiveModelSwitchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._snap = _snapshot_settings()
        profiles.reset_base_settings()

    def tearDown(self) -> None:
        _restore_settings(self._snap)

    async def test_on_ui_set_model_live_direct_and_by_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            endpoints.save_endpoint(
                {
                    "name": "Fast GPT",
                    "base_url": "https://api.openai.com/v1",
                    "api_key": "sk-openai-5678",
                    "model": "gpt-4.1-mini",
                },
                path=ep_file,
            )

            agent = Agent.__new__(Agent)
            agent.tts = MagicMock()
            agent.task = None

            emitted: list[tuple[str, dict]] = []
            with (
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch("deskai.brain.AsyncOpenAI", return_value=MagicMock()),
                patch("deskai.agent.bus.emit", side_effect=lambda k, **kw: emitted.append((k, kw))),
            ):
                await agent.on_ui({
                    "type": "set_model_live",
                    "vision": False,
                    "tool_mode": "json",
                })
                self.assertFalse(settings.vision)
                self.assertEqual(settings.tool_mode, "json")
                self.assertEqual(emitted[-1][0], "model_live_result")
                self.assertTrue(emitted[-1][1]["ok"])

                await agent.on_ui({
                    "type": "set_model_live",
                    "endpoint_id": "fast-gpt",
                })
                self.assertEqual(settings.base_url, "https://api.openai.com/v1")
                self.assertEqual(settings.api_key, "sk-openai-5678")
                self.assertEqual(settings.model, "gpt-4.1-mini")
                self.assertEqual(emitted[-1][1]["endpoint_id"], "fast-gpt")
                self.assertEqual(emitted[-1][1]["endpoint_name"], "Fast GPT")

                await agent.on_ui({
                    "type": "set_model_live",
                    "endpoint_id": "does-not-exist",
                })
                self.assertFalse(emitted[-1][1]["ok"])

    async def test_start_command_spotlight_and_voice_model_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            endpoints.save_endpoint(
                {
                    "name": "Local Qwen",
                    "base_url": "http://localhost:11434/v1",
                    "api_key": "",
                    "model": "qwen2.5:14b",
                },
                path=ep_file,
            )

            agent = Agent.__new__(Agent)
            agent.tts = MagicMock()
            agent.task = None
            agent._task_kind = "idle"
            agent._command_queue = None
            agent._steer_queue = None

            emitted: list[tuple[str, dict]] = []
            with (
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch("deskai.brain.AsyncOpenAI", return_value=MagicMock()),
                patch("deskai.brain.think") as think_mock,
                patch("deskai.agent.bus.emit", side_effect=lambda k, **kw: emitted.append((k, kw))),
                patch("deskai.agent.bus.notification") as notif_mock,
                patch("deskai.agent.bus.caption") as caption_mock,
                patch("deskai.agent.bus.state") as state_mock,
            ):
                # Bare /model lists saved endpoints
                res_list = await agent.start_command("/model")
                self.assertEqual(res_list, "model_list")
                think_mock.assert_not_called()
                self.assertIn("Local Qwen", notif_mock.call_args.args[1])

                # /model <name> switches live
                res_switch = await agent.start_command("/model Local Qwen")
                self.assertEqual(res_switch, "model_switched")
                self.assertEqual(settings.model, "qwen2.5:14b")
                self.assertEqual(settings.base_url, "http://localhost:11434/v1")
                think_mock.assert_not_called()
                agent.tts.say.assert_called()
                caption_mock.assert_called()
                state_mock.assert_called_with("idle")
                self.assertTrue(any(k == "model_live_result" and kw["endpoint_id"] == "local-qwen" for k, kw in emitted))

                # Voice switch phrase works identically
                settings.model = "other-model"
                res_voice = await agent.start_command("switch model to qwen2.5:14b")
                self.assertEqual(res_voice, "model_switched")
                self.assertEqual(settings.model, "qwen2.5:14b")
                think_mock.assert_not_called()

                # Unknown endpoint reports cleanly without LLM
                res_unknown = await agent.start_command("/model nonexistent")
                self.assertEqual(res_unknown, "model_unknown")
                think_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()

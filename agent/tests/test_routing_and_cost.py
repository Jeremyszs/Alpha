"""Tests for Phase 23: smart/vision model routing and per-model cost telemetry."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai import brain, endpoints, telemetry
from deskai.agent import Agent
from deskai.config import settings


def _snapshot_settings() -> dict[str, object]:
    return {
        "base_url": settings.base_url,
        "api_key": settings.api_key,
        "model": settings.model,
        "vision_model": settings.vision_model,
        "vision_endpoint_id": settings.vision_endpoint_id,
        "fallback_endpoint_id": settings.fallback_endpoint_id,
        "client": brain.client,
    }


def _restore_settings(snap: dict[str, object]) -> None:
    settings.base_url = str(snap["base_url"])
    settings.api_key = str(snap["api_key"])
    settings.model = str(snap["model"])
    settings.vision_model = str(snap["vision_model"])
    settings.vision_endpoint_id = str(snap["vision_endpoint_id"])
    settings.fallback_endpoint_id = str(snap["fallback_endpoint_id"])
    brain.client = snap["client"]  # type: ignore[assignment]


class VisionAndHeavyRoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._snap = _snapshot_settings()
        settings.base_url = "https://fast.example.com/v1"
        settings.api_key = "sk-fast"
        settings.model = "fast-mini"
        settings.vision_model = ""
        settings.vision_endpoint_id = ""
        settings.fallback_endpoint_id = ""

    def tearDown(self) -> None:
        _restore_settings(self._snap)

    async def test_routes_vision_and_heavy_turns_to_vision_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            endpoints.save_endpoint(
                {
                    "name": "Heavy Sonnet",
                    "base_url": "https://heavy.example.com/v1",
                    "api_key": "sk-heavy-1234",
                    "model": "claude-sonnet-4",
                },
                path=ep_file,
            )
            settings.vision_endpoint_id = "heavy-sonnet"

            async def _stream_reply(text: str):
                yield SimpleNamespace(
                    choices=[SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=[]))],
                    usage=None,
                )

            primary_client = MagicMock()
            primary_client.chat.completions.create = AsyncMock(
                side_effect=lambda **kw: _stream_reply("fast reply")
            )
            brain.client = primary_client

            heavy_client = MagicMock()
            heavy_client.chat.completions.create = AsyncMock(
                side_effect=lambda **kw: _stream_reply("heavy reply")
            )
            heavy_client.close = AsyncMock()

            with (
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch("deskai.brain.AsyncOpenAI", return_value=heavy_client) as ctor,
            ):
                # 1. Simple text turn stays on primary fast model
                t_fast = await brain.think([{"role": "user", "content": "open notepad"}], [], heavy=False)
                self.assertEqual(t_fast.text, "fast reply")
                self.assertEqual(t_fast.used_model, "fast-mini")
                self.assertEqual(t_fast.used_endpoint_id, "")
                ctor.assert_not_called()

                # 2. Image turn routes to vision_endpoint_id
                vision_msgs = [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "describe"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
                    ],
                }]
                t_vis = await brain.think(vision_msgs, [], heavy=False)
                self.assertEqual(t_vis.text, "heavy reply")
                self.assertEqual(t_vis.used_model, "claude-sonnet-4")
                self.assertEqual(t_vis.used_endpoint_id, "heavy-sonnet")
                self.assertEqual(ctor.call_args.kwargs["base_url"], "https://heavy.example.com/v1")
                heavy_client.close.assert_awaited_once()

                # 3. Heavy multi-step turn routes to vision_endpoint_id even without images
                t_heavy = await brain.think([{"role": "user", "content": "step 3"}], [], heavy=True)
                self.assertEqual(t_heavy.used_model, "claude-sonnet-4")
                self.assertEqual(t_heavy.used_endpoint_id, "heavy-sonnet")

    async def test_routes_to_vision_model_on_primary_when_no_endpoint_id(self) -> None:
        settings.vision_model = "gpt-4o-vision"

        async def _stream_reply():
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="ok", tool_calls=[]))],
                usage=None,
            )

        seen_models: list[str] = []

        async def _create(**kw):
            seen_models.append(kw["model"])
            return _stream_reply()

        primary_client = MagicMock()
        primary_client.chat.completions.create = AsyncMock(side_effect=_create)
        brain.client = primary_client

        t = await brain.think(
            [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]}],
            [],
        )
        self.assertEqual(seen_models, ["gpt-4o-vision"])
        self.assertEqual(t.used_model, "gpt-4o-vision")


class EndpointPricingAndCostTelemetryTests(unittest.TestCase):
    def test_endpoint_pricing_persistence_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            saved = endpoints.save_endpoint(
                {
                    "name": "Priced Model",
                    "base_url": "https://api.example.com/v1",
                    "api_key": "sk-1234",
                    "model": "gpt-4.1-mini",
                    "input_cost_per_1m": 0.4,
                    "output_cost_per_1m": 1.6,
                },
                path=ep_file,
            )
            self.assertEqual(saved["input_cost_per_1m"], 0.4)
            self.assertEqual(saved["output_cost_per_1m"], 1.6)

            resolved = endpoints.get_endpoint_resolved("priced-model", path=ep_file)
            self.assertEqual(resolved["input_cost_per_1m"], 0.4)
            self.assertEqual(resolved["output_cost_per_1m"], 1.6)

            with self.assertRaises(ValueError):
                endpoints.save_endpoint(
                    {
                        "name": "Bad Cost",
                        "base_url": "https://api.example.com/v1",
                        "model": "gpt-4.1",
                        "input_cost_per_1m": -1,
                    },
                    path=ep_file,
                )

    def test_per_model_telemetry_and_estimated_cost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            tel_file = Path(tmp) / "telemetry.jsonl"
            now = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)

            endpoints.save_endpoint(
                {
                    "name": "Fast Mini",
                    "base_url": "https://api.example.com/v1",
                    "api_key": "sk-1",
                    "model": "gpt-4.1-mini",
                    "input_cost_per_1m": 1.0,
                    "output_cost_per_1m": 2.0,
                },
                path=ep_file,
            )

            telemetry.record_turn(
                input_tokens=500_000,
                output_tokens=250_000,
                cached_tokens=100_000,
                model="gpt-4.1-mini",
                endpoint_id="fast-mini",
                timestamp=now,
                path=tel_file,
            )
            telemetry.record_turn(
                input_tokens=10_000,
                output_tokens=5_000,
                cached_tokens=0,
                model="local-qwen",
                endpoint_id="",
                timestamp=now,
                path=tel_file,
            )

            with patch.object(endpoints, "ENDPOINTS_FILE", ep_file):
                summary = telemetry.summarize_telemetry(path=tel_file, now=now)

            # 0.5M * $1 + 0.25M * $2 = $1.00
            self.assertEqual(summary["today"]["estimated_cost_usd"], 1.0)
            self.assertEqual(summary["last_7_days"]["estimated_cost_usd"], 1.0)

            by_model = {row["model"]: row for row in summary["by_model"]}
            self.assertIn("gpt-4.1-mini", by_model)
            self.assertEqual(by_model["gpt-4.1-mini"]["turns"], 1)
            self.assertEqual(by_model["gpt-4.1-mini"]["estimated_cost_usd"], 1.0)
            self.assertEqual(by_model["gpt-4.1-mini"]["cache_hit_pct"], 20.0)

            self.assertIn("local-qwen", by_model)
            self.assertIsNone(by_model["local-qwen"]["estimated_cost_usd"])


class AgentRoutingBusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._snap = _snapshot_settings()

    def tearDown(self) -> None:
        _restore_settings(self._snap)

    async def test_on_ui_set_model_live_updates_vision_routing(self) -> None:
        agent = Agent.__new__(Agent)
        agent.tts = MagicMock()
        agent.task = None
        emitted: list[tuple[str, dict]] = []
        with patch("deskai.agent.bus.emit", side_effect=lambda k, **kw: emitted.append((k, kw))):
            await agent.on_ui({
                "type": "set_model_live",
                "vision_endpoint_id": "heavy-sonnet",
                "vision_model": "gpt-4o",
            })
        self.assertEqual(settings.vision_endpoint_id, "heavy-sonnet")
        self.assertEqual(settings.vision_model, "gpt-4o")
        self.assertEqual(emitted[-1][1]["vision_endpoint_id"], "heavy-sonnet")
        self.assertEqual(emitted[-1][1]["vision_model"], "gpt-4o")


if __name__ == "__main__":
    unittest.main()

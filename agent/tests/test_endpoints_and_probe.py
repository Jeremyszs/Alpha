"""Tests for saved custom model endpoints and model-ID-aware probing."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai import endpoints, probe


class FakeApiError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class SavedEndpointsTests(unittest.TestCase):
    def test_crud_and_masked_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"

            created = endpoints.save_endpoint(
                {
                    "name": "OpenRouter Sonnet",
                    "base_url": "https://openrouter.ai/api/v1",
                    "api_key": "sk-or-v1-secret-1234",
                    "model": "anthropic/claude-sonnet-4",
                },
                path=ep_file,
            )
            self.assertEqual(created["id"], "openrouter-sonnet")
            self.assertTrue(created["has_api_key"])
            self.assertEqual(created["api_key_masked"], "sk-o…1234")
            self.assertNotIn("api_key", created)

            listed = endpoints.list_endpoints(path=ep_file)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["model"], "anthropic/claude-sonnet-4")
            self.assertNotIn("api_key", listed[0])

            resolved = endpoints.get_endpoint_resolved("openrouter-sonnet", path=ep_file)
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved["api_key"], "sk-or-v1-secret-1234")

            # Editing without supplying a new key preserves the saved key when keep_api_key=True
            updated = endpoints.save_endpoint(
                {
                    "name": "OpenRouter Sonnet",
                    "base_url": "https://openrouter.ai/api/v1",
                    "api_key": "",
                    "keep_api_key": True,
                    "model": "anthropic/claude-opus-4",
                },
                old_id="openrouter-sonnet",
                path=ep_file,
            )
            self.assertEqual(updated["model"], "anthropic/claude-opus-4")
            self.assertTrue(updated["has_api_key"])
            resolved2 = endpoints.get_endpoint_resolved("openrouter-sonnet", path=ep_file)
            self.assertEqual(resolved2["api_key"], "sk-or-v1-secret-1234")

            # On Windows DPAPI should avoid storing plaintext key in endpoints.json
            if endpoints.dpapi_available():
                raw_text = ep_file.read_text(encoding="utf-8")
                self.assertNotIn("sk-or-v1-secret-1234", raw_text)
                raw_json = json.loads(raw_text)
                self.assertTrue(raw_json["endpoints"][0].get("api_key_dpapi"))

            # Deleting removes it cleanly
            self.assertTrue(endpoints.delete_endpoint("openrouter-sonnet", path=ep_file))
            self.assertFalse(endpoints.delete_endpoint("openrouter-sonnet", path=ep_file))
            self.assertEqual(endpoints.list_endpoints(path=ep_file), [])

    def test_validation_rejects_missing_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            with self.assertRaises(ValueError):
                endpoints.save_endpoint({"name": "", "base_url": "https://api.openai.com/v1", "model": "gpt-4.1"}, path=ep_file)
            with self.assertRaises(ValueError):
                endpoints.save_endpoint({"name": "Bad URL", "base_url": "ftp://example.com", "model": "gpt-4.1"}, path=ep_file)
            with self.assertRaises(ValueError):
                endpoints.save_endpoint({"name": "No Model", "base_url": "https://api.openai.com/v1", "model": ""}, path=ep_file)


class ModelIdProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_check_all_requires_model_id_and_valid_url(self) -> None:
        missing_model = await probe.check_all(base_url="https://api.openai.com/v1", api_key="sk-test", model="")
        self.assertFalse(missing_model["model"]["ok"])
        self.assertIn("Model ID is required", missing_model["model"]["detail"])
        self.assertFalse(missing_model["streaming"]["ok"])

        bad_url = await probe.check_all(base_url="not-a-url", api_key="sk-test", model="gpt-4.1-mini")
        self.assertFalse(bad_url["model"]["ok"])
        self.assertIn("http:// or https://", bad_url["model"]["detail"])

    async def test_check_all_tests_exact_model_id_across_all_checks(self) -> None:
        seen_models: list[str] = []

        async def fake_create(**kwargs):
            seen_models.append(kwargs["model"])
            if kwargs.get("stream"):
                async def _gen():
                    yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="ready"))])
                return _gen()
            if kwargs.get("tools"):
                tc = SimpleNamespace(function=SimpleNamespace(name="open_app"))
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[tc], content=""))])
            msg = kwargs["messages"][0]["content"]
            if isinstance(msg, list):
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="red"))])
            return SimpleNamespace(
                model=kwargs["model"],
                choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))],
            )

        fake_client = MagicMock()
        fake_client.chat.completions.create = AsyncMock(side_effect=fake_create)
        fake_client.close = AsyncMock()

        with patch("deskai.probe.AsyncOpenAI", return_value=fake_client) as ctor:
            results = await probe.check_all(
                base_url="https://custom.example.com/v1",
                api_key="sk-custom",
                model="my-custom-model-v2",
            )

        ctor.assert_called_once()
        self.assertEqual(ctor.call_args.kwargs["base_url"], "https://custom.example.com/v1")
        self.assertEqual(ctor.call_args.kwargs["api_key"], "sk-custom")
        self.assertEqual(seen_models, ["my-custom-model-v2"] * 4)
        self.assertTrue(results["model"]["ok"])
        self.assertIn("my-custom-model-v2", results["model"]["detail"])
        self.assertTrue(results["streaming"]["ok"])
        self.assertTrue(results["tool calling"]["ok"])
        self.assertTrue(results["vision"]["ok"])
        fake_client.close.assert_awaited_once()

    async def test_check_all_short_circuits_on_model_not_found(self) -> None:
        fake_client = MagicMock()
        fake_client.chat.completions.create = AsyncMock(
            side_effect=FakeApiError("The model `bad-model-id` does not exist", 404)
        )
        fake_client.close = AsyncMock()

        with patch("deskai.probe.AsyncOpenAI", return_value=fake_client):
            results = await probe.check_all(
                base_url="https://api.openai.com/v1",
                api_key="sk-valid-key",
                model="bad-model-id",
            )

        self.assertFalse(results["model"]["ok"])
        self.assertIn("not found", results["model"]["detail"].lower())
        self.assertEqual(fake_client.chat.completions.create.await_count, 1)
        self.assertIn("skipped", results["streaming"]["detail"])
        self.assertIn("skipped", results["tool calling"]["detail"])
        self.assertIn("skipped", results["vision"]["detail"])
        fake_client.close.assert_awaited_once()


class AgentEndpointsBusTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_handles_saved_endpoints_and_per_endpoint_probe(self) -> None:
        from deskai import agent as agent_mod

        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        emitted: list[tuple[str, dict]] = []

        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            fake_probe_res = {
                "model": {"ok": True, "detail": "qwen2.5 (0.21s)"},
                "streaming": {"ok": True, "detail": "first token 0.18s"},
                "tool calling": {"ok": True, "detail": ""},
                "vision": {"ok": False, "detail": "not supported"},
            }
            with (
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch.object(agent_mod.bus, "emit", side_effect=lambda t, **kw: emitted.append((t, kw))),
                patch("deskai.probe.check_all", AsyncMock(return_value=fake_probe_res)) as mock_check,
            ):
                await ag.on_ui({
                    "type": "save_endpoint",
                    "endpoint": {
                        "name": "Local Qwen",
                        "base_url": "http://localhost:11434/v1",
                        "api_key": "sk-local-1234",
                        "model": "qwen2.5",
                    },
                })
                await ag.on_ui({"type": "probe", "endpoint_id": "local-qwen"})
                await ag.on_ui({"type": "use_endpoint", "id": "local-qwen"})
                await ag.on_ui({"type": "delete_endpoint", "id": "local-qwen"})

        types = [t for t, _ in emitted]
        self.assertIn("endpoints", types)
        self.assertIn("endpoint_result", types)
        self.assertIn("probe_result", types)
        self.assertIn("endpoint_loaded", types)

        mock_check.assert_awaited_once_with(
            base_url="http://localhost:11434/v1",
            api_key="sk-local-1234",
            model="qwen2.5",
        )
        probe_payload = dict(next(kw for t, kw in emitted if t == "probe_result"))
        self.assertEqual(probe_payload["endpoint_id"], "local-qwen")
        self.assertEqual(probe_payload["model"], "qwen2.5")

        loaded_payload = dict(next(kw for t, kw in emitted if t == "endpoint_loaded"))
        self.assertEqual(loaded_payload["endpoint"]["api_key"], "sk-local-1234")


if __name__ == "__main__":
    unittest.main()

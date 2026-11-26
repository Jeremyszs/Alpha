"""Tests for Phase 22: profile-linked endpoints, automatic fallback, and Cloud TTS/STT probes."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai import brain, endpoints, probe, profiles
from deskai.agent import Agent
from deskai.config import settings


class FakeApiError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def _snapshot_settings() -> dict[str, object]:
    return {
        "base_url": settings.base_url,
        "api_key": settings.api_key,
        "model": settings.model,
        "fallback_endpoint_id": settings.fallback_endpoint_id,
        "persona": settings.persona,
        "tts_voice": settings.tts_voice,
        "piper_voice": settings.piper_voice,
        "allowlist": list(settings.allowlist),
        "model_timeout": settings.model_timeout,
        "client": brain.client,
    }


def _restore_settings(snap: dict[str, object]) -> None:
    settings.base_url = str(snap["base_url"])
    settings.api_key = str(snap["api_key"])
    settings.model = str(snap["model"])
    settings.fallback_endpoint_id = str(snap["fallback_endpoint_id"])
    settings.persona = str(snap["persona"])
    settings.tts_voice = str(snap["tts_voice"])
    settings.piper_voice = str(snap["piper_voice"])
    settings.allowlist = list(snap["allowlist"])  # type: ignore[arg-type]
    settings.model_timeout = float(snap["model_timeout"])  # type: ignore[arg-type]
    brain.client = snap["client"]  # type: ignore[assignment]
    profiles.reset_base_settings()


class ProfileEndpointBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._snap = _snapshot_settings()
        settings.base_url = "https://base.example.com/v1"
        settings.api_key = "sk-base-1111"
        settings.model = "base-model"
        profiles.reset_base_settings()

    def tearDown(self) -> None:
        _restore_settings(self._snap)

    def test_profile_inherits_saved_endpoint_and_restores_base_on_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prof_file = Path(tmp) / "profiles.json"
            ep_file = Path(tmp) / "endpoints.json"

            endpoints.save_endpoint(
                {
                    "name": "OpenRouter Opus",
                    "base_url": "https://openrouter.ai/api/v1",
                    "api_key": "sk-or-secret-9999",
                    "model": "anthropic/claude-opus-4",
                },
                path=ep_file,
            )

            with (
                patch.object(profiles, "PROFILES_FILE", prof_file),
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch("deskai.brain.reconfigure_client") as reconf,
            ):
                saved = profiles.save_profile({
                    "name": "Deep Work",
                    "endpoint_id": "openrouter-opus",
                })
                self.assertEqual(saved["endpoint_id"], "openrouter-opus")

                profiles.set_active_profile("deep-work")
                self.assertEqual(settings.base_url, "https://openrouter.ai/api/v1")
                self.assertEqual(settings.api_key, "sk-or-secret-9999")
                self.assertEqual(settings.model, "anthropic/claude-opus-4")
                reconf.assert_called_with(
                    base_url="https://openrouter.ai/api/v1",
                    api_key="sk-or-secret-9999",
                )

                # Switching back to Default restores base .env endpoint, key, and model
                profiles.set_active_profile("default")
                self.assertEqual(settings.base_url, "https://base.example.com/v1")
                self.assertEqual(settings.api_key, "sk-base-1111")
                self.assertEqual(settings.model, "base-model")
                reconf.assert_called_with(
                    base_url="https://base.example.com/v1",
                    api_key="sk-base-1111",
                )


class AutomaticFallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._snap = _snapshot_settings()
        settings.base_url = "https://primary.example.com/v1"
        settings.api_key = "sk-primary"
        settings.model = "primary-model"
        settings.model_timeout = 0.2

    def tearDown(self) -> None:
        _restore_settings(self._snap)

    async def test_fallback_on_429_and_timeout_with_notice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_file = Path(tmp) / "endpoints.json"
            endpoints.save_endpoint(
                {
                    "name": "Backup GPT",
                    "base_url": "https://backup.example.com/v1",
                    "api_key": "sk-backup-4321",
                    "model": "gpt-4.1-mini",
                },
                path=ep_file,
            )
            settings.fallback_endpoint_id = "backup-gpt"

            primary_client = MagicMock()
            primary_client.chat.completions.create = AsyncMock(
                side_effect=FakeApiError("Rate limit exceeded", 429)
            )
            brain.client = primary_client

            async def _fb_stream():
                yield SimpleNamespace(
                    choices=[SimpleNamespace(delta=SimpleNamespace(content="Recovered from fallback.", tool_calls=[]))],
                    usage=None,
                )

            fb_client = MagicMock()
            fb_client.chat.completions.create = AsyncMock(return_value=_fb_stream())
            fb_client.close = AsyncMock()

            with (
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch("deskai.brain.AsyncOpenAI", return_value=fb_client) as ctor,
                patch("deskai.bus.bus.notification") as notif_mock,
                patch("deskai.bus.bus.caption") as caption_mock,
            ):
                thought = await brain.think([{"role": "user", "content": "hi"}], [])

            self.assertEqual(thought.text, "Recovered from fallback.")
            self.assertEqual(primary_client.chat.completions.create.await_count, 2)
            ctor.assert_called_once()
            self.assertEqual(ctor.call_args.kwargs["base_url"], "https://backup.example.com/v1")
            self.assertEqual(ctor.call_args.kwargs["api_key"], "sk-backup-4321")
            fb_client.close.assert_awaited_once()
            notif_mock.assert_called_once()
            caption_mock.assert_called_once()

            # Also verify timeout failover
            primary_client.chat.completions.create = AsyncMock(side_effect=asyncio.TimeoutError())
            fb_client.chat.completions.create = AsyncMock(return_value=_fb_stream())
            with (
                patch.object(endpoints, "ENDPOINTS_FILE", ep_file),
                patch("deskai.brain.AsyncOpenAI", return_value=fb_client),
                patch("deskai.bus.bus.notification"),
                patch("deskai.bus.bus.caption"),
            ):
                thought2 = await brain.think([{"role": "user", "content": "hi"}], [])
            self.assertEqual(thought2.text, "Recovered from fallback.")

    async def test_non_retryable_401_does_not_fail_over(self) -> None:
        settings.fallback_endpoint_id = "backup-gpt"
        primary_client = MagicMock()
        primary_client.chat.completions.create = AsyncMock(
            side_effect=FakeApiError("Unauthorized", 401)
        )
        brain.client = primary_client

        with patch("deskai.brain.AsyncOpenAI") as ctor:
            with self.assertRaises(FakeApiError):
                await brain.think([{"role": "user", "content": "hi"}], [])
        ctor.assert_not_called()
        self.assertEqual(primary_client.chat.completions.create.await_count, 1)


class CloudAudioProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_tts_validation_mp3_detection_and_success(self) -> None:
        missing = await probe.probe_tts(base_url="", api_key="", model="tts-1", voice="alloy")
        self.assertFalse(missing["ok"])
        self.assertIn("URL is required", missing["detail"])

        mp3_client = MagicMock()
        mp3_client.audio.speech.create = AsyncMock(return_value=SimpleNamespace(content=b"ID3\x03\x00"))
        mp3_client.close = AsyncMock()
        with patch("deskai.probe.AsyncOpenAI", return_value=mp3_client):
            mp3_res = await probe.probe_tts(
                base_url="https://api.example.com/v1",
                api_key="sk-tts",
                model="tts-1",
                voice="alloy",
                response_format="pcm",
            )
        self.assertFalse(mp3_res["ok"])
        self.assertIn("MP3", mp3_res["detail"])
        mp3_client.close.assert_awaited_once()

        ok_client = MagicMock()
        ok_client.audio.speech.create = AsyncMock(return_value=SimpleNamespace(content=b"\x01\x02" * 512))
        ok_client.close = AsyncMock()
        with patch("deskai.probe.AsyncOpenAI", return_value=ok_client):
            ok_res = await probe.probe_tts(
                base_url="https://api.example.com/v1",
                api_key="sk-tts",
                model="tts-1",
                voice="Kore",
                response_format="pcm",
            )
        self.assertTrue(ok_res["ok"])
        self.assertIn("tts-1", ok_res["detail"])
        self.assertIn("Kore", ok_res["detail"])

    async def test_probe_stt_validation_auth_error_and_success(self) -> None:
        missing = await probe.probe_stt(base_url="https://api.example.com/v1", api_key="", model="")
        self.assertFalse(missing["ok"])
        self.assertIn("model ID is required", missing["detail"])

        err_client = MagicMock()
        err_client.audio.transcriptions.create = AsyncMock(side_effect=FakeApiError("Invalid API key", 401))
        err_client.close = AsyncMock()
        with patch("deskai.probe.AsyncOpenAI", return_value=err_client):
            err_res = await probe.probe_stt(
                base_url="https://api.example.com/v1",
                api_key="bad-key",
                model="gpt-4o-transcribe",
            )
        self.assertFalse(err_res["ok"])
        self.assertIn("Auth failed", err_res["detail"])
        err_client.close.assert_awaited_once()

        ok_client = MagicMock()
        ok_client.audio.transcriptions.create = AsyncMock(return_value=SimpleNamespace(text=""))
        ok_client.close = AsyncMock()
        with patch("deskai.probe.AsyncOpenAI", return_value=ok_client):
            ok_res = await probe.probe_stt(
                base_url="https://api.example.com/v1",
                api_key="sk-stt",
                model="gpt-4o-transcribe",
            )
        self.assertTrue(ok_res["ok"])
        self.assertIn("gpt-4o-transcribe", ok_res["detail"])

    async def test_agent_on_ui_probe_tts_stt_and_fallback_live(self) -> None:
        agent = Agent.__new__(Agent)
        agent.tts = MagicMock()
        agent.task = None

        emitted: list[tuple[str, dict]] = []
        with (
            patch("deskai.probe.probe_tts", AsyncMock(return_value={"ok": True, "detail": "ok", "base_url": "https://tts", "model": "tts-1", "voice": "alloy"})),
            patch("deskai.probe.probe_stt", AsyncMock(return_value={"ok": True, "detail": "ok", "base_url": "https://stt", "model": "whisper-1"})),
            patch("deskai.agent.bus.emit", side_effect=lambda k, **kw: emitted.append((k, kw))),
        ):
            await agent.on_ui({"type": "probe_tts", "base_url": "https://tts", "model": "tts-1", "voice": "alloy"})
            self.assertEqual(emitted[-1][0], "tts_probe_result")
            self.assertTrue(emitted[-1][1]["ok"])

            await agent.on_ui({"type": "probe_stt", "base_url": "https://stt", "model": "whisper-1"})
            self.assertEqual(emitted[-1][0], "stt_probe_result")
            self.assertTrue(emitted[-1][1]["ok"])

            await agent.on_ui({"type": "set_model_live", "fallback_endpoint_id": "backup-gpt"})
            self.assertEqual(settings.fallback_endpoint_id, "backup-gpt")
            self.assertEqual(emitted[-1][0], "model_live_result")
            self.assertEqual(emitted[-1][1]["fallback_endpoint_id"], "backup-gpt")


if __name__ == "__main__":
    unittest.main()

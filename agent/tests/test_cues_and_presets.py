"""Tests for Phase 13: Sound Cues, Model Presets & Local Detection, and Display Awake."""

from __future__ import annotations

import asyncio
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai.audio.cues import CUE_NAMES, SAMPLE_RATE, SoundCues, synthesize_cue
from deskai.awake import AWAKE_FLAGS, DisplayAwakeGuard, IDLE_FLAGS
from deskai import probe


class SoundCuesTests(unittest.TestCase):
    def test_all_cues_under_100ms_and_normalized(self) -> None:
        for name in CUE_NAMES:
            buf = synthesize_cue(name)
            self.assertEqual(buf.dtype, np.float32)
            self.assertEqual(buf.ndim, 1)
            duration_s = len(buf) / SAMPLE_RATE
            self.assertGreater(duration_s, 0.02, f"{name} too short")
            self.assertLess(duration_s, 0.10, f"{name} must be <100ms")
            self.assertGreater(float(np.max(np.abs(buf))), 0.1)
            self.assertLessEqual(float(np.max(np.abs(buf))), 1.0001)

    def test_mode_filtering_and_force_preview(self) -> None:
        played: list[tuple[int, int]] = []
        done_ev = threading.Event()

        def fake_player(samples: np.ndarray, sr: int, cancel: threading.Event) -> None:
            played.append((len(samples), sr))
            done_ev.set()

        sc = SoundCues(mode="minimal", volume=0.4, player=fake_player)
        self.assertFalse(sc.play("listen_start"))
        self.assertFalse(sc.play("done"))
        self.assertTrue(sc.play("confirm"))
        self.assertTrue(done_ev.wait(1.0))
        self.assertEqual(len(played), 1)

        sc.set_config(mode="off")
        self.assertFalse(sc.play("confirm"))
        self.assertFalse(sc.play("panic"))
        done_ev.clear()
        self.assertTrue(sc.play("listen_start", force=True))
        self.assertTrue(done_ev.wait(1.0))
        self.assertEqual(len(played), 2)

        sc.set_config(mode="subtle", volume=0.0)
        self.assertFalse(sc.play("listen_start"))

    def test_stop_cancels_inflight_cue(self) -> None:
        started = threading.Event()
        cancelled = threading.Event()

        def blocking_player(samples: np.ndarray, sr: int, cancel: threading.Event) -> None:
            started.set()
            if cancel.wait(2.0):
                cancelled.set()

        sc = SoundCues(mode="subtle", volume=0.5, player=blocking_player)
        self.assertTrue(sc.play("confirm"))
        self.assertTrue(started.wait(1.0))
        sc.stop()
        self.assertTrue(cancelled.wait(1.0))


class ModelPresetsTests(unittest.IsolatedAsyncioTestCase):
    def test_presets_cover_required_cloud_and_local_providers(self) -> None:
        by_id = {p["id"]: p for p in probe.MODEL_PRESETS}
        for required in ("openai", "gemini", "anthropic", "xai", "deepseek", "openrouter", "ollama", "lmstudio"):
            self.assertIn(required, by_id)
        self.assertEqual(by_id["ollama"]["base_url"], "http://localhost:11434/v1")
        self.assertEqual(by_id["lmstudio"]["base_url"], "http://localhost:1234/v1")
        self.assertTrue(by_id["ollama"]["local"])
        self.assertTrue(by_id["lmstudio"]["local"])

    async def test_list_models_parses_openai_payload_and_errors(self) -> None:
        bad = await probe.list_models("ftp://invalid.local/v1")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["models"], [])

        captured: dict[str, object] = {}

        def fake_fetch(url: str, headers: dict[str, str], timeout: float):
            captured["url"] = url
            captured["headers"] = headers
            return 200, b'{"data": [{"id": "gpt-4.1-mini"}, {"id": "gpt-4.1"}, {"id": "gpt-4.1-mini"}]}'

        with patch("deskai.probe._fetch_models_sync", side_effect=fake_fetch):
            res = await probe.list_models("https://api.openai.com/v1/", "sk-test-key")

        self.assertTrue(res["ok"])
        self.assertEqual(res["models"], ["gpt-4.1", "gpt-4.1-mini"])
        self.assertEqual(captured["url"], "https://api.openai.com/v1/models")
        self.assertEqual(captured["headers"].get("Authorization"), "Bearer sk-test-key")

    async def test_detect_local_providers_probes_ollama_and_lmstudio(self) -> None:
        async def fake_list(base_url: str, api_key: str = "", *, timeout: float = 4.0):
            if "11434" in base_url:
                return {"ok": True, "base_url": base_url, "models": ["llama3.2", "qwen2.5"], "error": ""}
            return {"ok": False, "base_url": base_url, "models": [], "error": "Connection refused"}

        with patch("deskai.probe.list_models", side_effect=fake_list):
            local = await probe.detect_local_providers()

        by_id = {item["id"]: item for item in local}
        self.assertTrue(by_id["ollama"]["available"])
        self.assertEqual(by_id["ollama"]["models"], ["llama3.2", "qwen2.5"])
        self.assertFalse(by_id["lmstudio"]["available"])
        self.assertEqual(by_id["lmstudio"]["models"], [])


class DisplayAwakeGuardTests(unittest.TestCase):
    def test_lease_refcount_and_hold_context_manager(self) -> None:
        calls: list[int] = []
        guard = DisplayAwakeGuard(setter=lambda flags: (calls.append(flags) or 1))

        self.assertFalse(guard.active)
        self.assertTrue(guard.acquire("command"))
        self.assertEqual(calls, [AWAKE_FLAGS])
        # Second lease does not re-call OS
        self.assertFalse(guard.acquire("watcher"))
        self.assertEqual(calls, [AWAKE_FLAGS])
        # Releasing first lease keeps awake until second lease releases
        self.assertFalse(guard.release("command"))
        self.assertTrue(guard.active)
        self.assertEqual(calls, [AWAKE_FLAGS])
        self.assertTrue(guard.release("watcher"))
        self.assertFalse(guard.active)
        self.assertEqual(calls, [AWAKE_FLAGS, IDLE_FLAGS])

        # Context manager releases even when an exception is raised
        with self.assertRaises(RuntimeError):
            with guard.hold("command"):
                self.assertTrue(guard.active)
                raise RuntimeError("boom")
        self.assertFalse(guard.active)
        self.assertEqual(calls, [AWAKE_FLAGS, IDLE_FLAGS, AWAKE_FLAGS, IDLE_FLAGS])

    def test_release_all_clears_multiple_leases(self) -> None:
        calls: list[int] = []
        guard = DisplayAwakeGuard(setter=lambda flags: (calls.append(flags) or 1))
        guard.acquire("command")
        guard.acquire("workflow_recording")
        self.assertTrue(guard.release_all())
        self.assertFalse(guard.active)
        self.assertEqual(guard.reasons, frozenset())
        self.assertEqual(calls, [AWAKE_FLAGS, IDLE_FLAGS])
        # Second release_all is a no-op
        self.assertFalse(guard.release_all())
        self.assertEqual(calls, [AWAKE_FLAGS, IDLE_FLAGS])


class AgentBusPhase13Tests(unittest.IsolatedAsyncioTestCase):
    async def test_on_ui_providers_models_and_cues(self) -> None:
        from deskai import agent as agent_mod

        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        emitted: list[tuple[str, dict]] = []
        fake_cues = MagicMock()
        fake_cues.mode = "minimal"
        fake_cues.volume = 0.6

        with (
            patch.object(agent_mod.bus, "emit", side_effect=lambda t, **kw: emitted.append((t, kw))),
            patch.object(agent_mod, "sound_cues", fake_cues),
            patch("deskai.probe.detect_local_providers", AsyncMock(return_value=[{"id": "ollama", "available": True, "models": ["llama3.2"]}])),
            patch("deskai.probe.list_models", AsyncMock(return_value={"ok": True, "base_url": "http://localhost:11434/v1", "models": ["llama3.2"], "error": ""})),
        ):
            await ag.on_ui({"type": "detect_providers"})
            await ag.on_ui({"type": "list_models", "base_url": "http://localhost:11434/v1"})
            await ag.on_ui({"type": "preview_cue", "cue": "done", "volume": 0.5, "mode": "subtle"})
            await ag.on_ui({"type": "set_sound_cues", "mode": "minimal", "volume": 0.6})

        self.assertEqual(emitted[0][0], "providers")
        self.assertEqual(emitted[0][1]["local"][0]["id"], "ollama")
        self.assertEqual(emitted[1][0], "models")
        self.assertTrue(emitted[1][1]["ok"])
        self.assertEqual(emitted[1][1]["models"], ["llama3.2"])
        fake_cues.play.assert_called_once_with("done", volume=0.5, mode="subtle", force=True)
        fake_cues.set_config.assert_called_once_with(mode="minimal", volume=0.6)

    def test_panic_stops_cues_plays_panic_and_releases_display_awake(self) -> None:
        from deskai import agent as agent_mod

        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.task = None
        ag.confirm_future = None
        ag.listening = False
        ag.hands_free = False
        ag._streaming_caption = False
        ag.tts = MagicMock()
        ag.recorder = MagicMock(recording=False)

        fake_cues = MagicMock()
        fake_awake = MagicMock()

        with (
            patch.object(agent_mod, "sound_cues", fake_cues),
            patch.object(agent_mod, "display_awake", fake_awake),
            patch.object(agent_mod, "release_all"),
            patch.object(agent_mod, "clear_marks"),
            patch.object(agent_mod.bus, "emit"),
            patch.object(agent_mod.bus, "caption"),
            patch.object(agent_mod.bus, "progress"),
            patch.object(agent_mod.bus, "state"),
            patch.object(agent_mod.window_watcher, "stop_all"),
        ):
            ag.panic()

        fake_cues.stop.assert_called_once()
        fake_cues.play.assert_called_once_with("panic")
        fake_awake.release_all.assert_called_once()


if __name__ == "__main__":
    unittest.main()

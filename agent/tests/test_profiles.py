"""Unit tests for Phase 19: Multi-Profile Switching & Auto-Updater config."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai import agent as agent_mod  # noqa: E402
from deskai import brain  # noqa: E402
from deskai import profiles as profiles_mod  # noqa: E402
from deskai import safety  # noqa: E402
from deskai.config import settings  # noqa: E402


class _FakeSpeaker:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.voice_changes = 0

    def say(self, text: str) -> None:
        self.spoken.append(text)

    def stop(self) -> None:
        pass

    def apply_voice_change(self) -> None:
        self.voice_changes += 1


class ProfilesCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.base_docs = self.tmp_dir / "Documents"
        self.base_code = self.base_docs / "Code"
        self.base_dl = self.tmp_dir / "Downloads"
        self.outside = self.tmp_dir / "SecretOutside"
        for d in (self.base_docs, self.base_code, self.base_dl, self.outside):
            d.mkdir(parents=True, exist_ok=True)

        self._orig_file = profiles_mod.PROFILES_FILE
        profiles_mod.PROFILES_FILE = self.tmp_dir / "profiles.json"

        self._orig_settings = {
            "persona": settings.persona,
            "base_url": settings.base_url,
            "model": settings.model,
            "tts_voice": settings.tts_voice,
            "piper_voice": settings.piper_voice,
            "allowlist": list(settings.allowlist),
        }
        settings.persona = "Base calm persona."
        settings.base_url = "https://api.base.example/v1"
        settings.model = "base-model"
        settings.tts_voice = "alloy"
        settings.piper_voice = "en_US-lessac-medium"
        settings.allowlist = [self.base_docs, self.base_dl]
        profiles_mod.reset_base_settings()

    def tearDown(self) -> None:
        profiles_mod.PROFILES_FILE = self._orig_file
        for k, v in self._orig_settings.items():
            setattr(settings, k, v)
        profiles_mod.reset_base_settings()
        self._tmp.cleanup()

    def test_seed_builtins_and_persistence(self) -> None:
        active_id, items = profiles_mod.list_profiles()
        self.assertEqual(active_id, "default")
        ids = [p["id"] for p in items]
        self.assertEqual(ids, ["default", "coding", "research"])
        self.assertTrue(profiles_mod.PROFILES_FILE.exists())

        # Switching persists across reload
        profiles_mod.set_active_profile("coding")
        raw = json.loads(profiles_mod.PROFILES_FILE.read_text(encoding="utf-8"))
        self.assertEqual(raw["active"], "coding")
        self.assertEqual(profiles_mod.get_active_profile()["id"], "coding")
        self.assertIn("Direct, technical", settings.persona)

        # Switching back to default restores base persona
        profiles_mod.set_active_profile("Default")
        self.assertEqual(settings.persona, "Base calm persona.")

    def test_live_overrides_endpoint_model_voice_and_allowlist_subset(self) -> None:
        speaker = _FakeSpeaker()
        with mock.patch.object(brain, "reconfigure_client") as mock_reconf:
            saved = profiles_mod.save_profile(
                {
                    "name": "Local Coder",
                    "description": "Local Ollama coding mode",
                    "persona": "Super terse.",
                    "base_url": "http://localhost:11434/v1",
                    "model": "qwen2.5-coder:14b",
                    "voice": "en_US-ryan-medium",
                    "allowlist": [str(self.base_code)],
                },
                tts_speaker=speaker,
            )
            self.assertEqual(saved["id"], "local-coder")

            profiles_mod.set_active_profile("local-coder", tts_speaker=speaker)
            self.assertEqual(settings.persona, "Super terse.")
            self.assertEqual(settings.base_url, "http://localhost:11434/v1")
            self.assertEqual(settings.model, "qwen2.5-coder:14b")
            self.assertEqual(settings.allowlist, [self.base_code.resolve()])
            mock_reconf.assert_called_once_with(
                base_url="http://localhost:11434/v1",
                api_key=settings.api_key,
            )
            self.assertEqual(speaker.voice_changes, 1)

            # Deleting active custom profile falls back to default and restores baseline
            profiles_mod.delete_profile("local-coder", tts_speaker=speaker)
            self.assertEqual(profiles_mod.get_active_profile()["id"], "default")
            self.assertEqual(settings.base_url, "https://api.base.example/v1")
            self.assertEqual(settings.model, "base-model")
            self.assertEqual(settings.allowlist, [self.base_docs, self.base_dl])

    def test_allowlist_cannot_expand_beyond_base_and_default_undeletable(self) -> None:
        with self.assertRaises(ValueError):
            profiles_mod.save_profile({
                "name": "Unsafe",
                "allowlist": [str(self.outside)],
            })

        with self.assertRaises(ValueError):
            profiles_mod.delete_profile("default")

        self.assertTrue(safety.is_private_part("profiles.json"))
        self.assertTrue(safety.is_private_part("profiles.tmp"))

    def test_parse_mode_command(self) -> None:
        self.assertEqual(profiles_mod.parse_mode_command("/mode coding"), (True, "coding"))
        self.assertEqual(profiles_mod.parse_mode_command("/profile Research"), (True, "Research"))
        self.assertEqual(profiles_mod.parse_mode_command("/mode"), (True, ""))
        self.assertEqual(profiles_mod.parse_mode_command("switch to coding mode"), (True, "coding"))
        self.assertEqual(profiles_mod.parse_mode_command("Please change my mode to research."), (True, "research"))
        self.assertEqual(profiles_mod.parse_mode_command("open Notepad"), (False, ""))
        self.assertEqual(profiles_mod.parse_mode_command("I am in coding mode today"), (False, ""))


class ProfilesAgentIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._orig_file = profiles_mod.PROFILES_FILE
        profiles_mod.PROFILES_FILE = self.tmp_dir / "profiles.json"
        self._orig_persona = settings.persona
        settings.persona = "Base persona"
        profiles_mod.reset_base_settings()

    def tearDown(self) -> None:
        profiles_mod.PROFILES_FILE = self._orig_file
        settings.persona = self._orig_persona
        profiles_mod.reset_base_settings()
        self._tmp.cleanup()

    def _make_agent(self) -> agent_mod.Agent:
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.tts = _FakeSpeaker()
        ag.task = None
        ag.listening = False
        ag.confirm_future = None
        ag._command_queue = agent_mod.deque()
        ag._steer_queue = agent_mod.deque()
        return ag

    async def test_start_command_switches_mode_by_voice_and_slash(self) -> None:
        ag = self._make_agent()
        events: list[tuple[str, dict]] = []
        with mock.patch.object(agent_mod.bus, "emit", side_effect=lambda t, **kw: events.append((t, kw))):
            res1 = await ag.start_command("/mode coding")
            self.assertEqual(res1, "profile_switched")
            self.assertEqual(profiles_mod.get_active_profile()["id"], "coding")
            self.assertTrue(any(t == "profiles" and kw.get("active") == "coding" for t, kw in events))
            self.assertTrue(any("Coding mode" in s for s in ag.tts.spoken))

            res2 = await ag.start_command("switch to research mode")
            self.assertEqual(res2, "profile_switched")
            self.assertEqual(profiles_mod.get_active_profile()["id"], "research")

            res3 = await ag.start_command("/mode")
            self.assertEqual(res3, "profile_list")

            res4 = await ag.start_command("/mode nonexistent")
            self.assertEqual(res4, "profile_unknown")

    async def test_on_ui_profile_crud(self) -> None:
        ag = self._make_agent()
        events: list[tuple[str, dict]] = []
        with mock.patch.object(agent_mod.bus, "emit", side_effect=lambda t, **kw: events.append((t, kw))):
            await ag.on_ui({"type": "get_profiles"})
            self.assertTrue(any(t == "profiles" and kw.get("active") == "default" for t, kw in events))

            events.clear()
            await ag.on_ui({
                "type": "save_profile",
                "profile": {"name": "Writer", "persona": "Warm and editorial."},
            })
            self.assertTrue(any(t == "profile_result" and kw.get("ok") is True for t, kw in events))

            events.clear()
            await ag.on_ui({"type": "switch_profile", "id": "writer"})
            self.assertEqual(profiles_mod.get_active_profile()["id"], "writer")
            self.assertEqual(settings.persona, "Warm and editorial.")

            events.clear()
            await ag.on_ui({"type": "delete_profile", "id": "writer"})
            self.assertEqual(profiles_mod.get_active_profile()["id"], "default")
            self.assertEqual(settings.persona, "Base persona")


class UpdaterConfigTests(unittest.TestCase):
    def test_tauri_updater_config_present_and_valid(self) -> None:
        conf_path = ROOT_DIR / "app" / "src-tauri" / "tauri.conf.json"
        conf = json.loads(conf_path.read_text(encoding="utf-8"))
        self.assertTrue(conf["bundle"].get("createUpdaterArtifacts"))
        updater = conf["plugins"]["updater"]
        endpoints = updater.get("endpoints") or []
        self.assertTrue(any(ep.endswith("/latest.json") and "github.com" in ep for ep in endpoints))
        pubkey = updater.get("pubkey", "")
        decoded = base64.b64decode(pubkey).decode("utf-8")
        self.assertIn("minisign public key", decoded)


if __name__ == "__main__":
    unittest.main()

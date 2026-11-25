from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from deskai.config import DEFAULT_COMMAND_HOTKEY, DEFAULT_PANIC_HOTKEY, Settings
from deskai.hotkeys import normalize_hotkey


class HotkeyConfigAndValidationTests(unittest.TestCase):
    def test_config_hotkey_defaults_and_env_overrides(self) -> None:
        self.assertEqual(DEFAULT_COMMAND_HOTKEY, "Ctrl+Alt+Space")
        self.assertEqual(DEFAULT_PANIC_HOTKEY, "")

        base_env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"DESKAI_COMMAND_HOTKEY", "DESKAI_PANIC_HOTKEY"}
        }

        with patch.dict(os.environ, base_env, clear=True):
            s = Settings()
            self.assertEqual(s.command_hotkey, "Ctrl+Alt+Space")
            self.assertEqual(s.panic_hotkey, "")

        with patch.dict(
            os.environ,
            {
                **base_env,
                "DESKAI_COMMAND_HOTKEY": "Ctrl+Shift+Space",
                "DESKAI_PANIC_HOTKEY": "Ctrl+Alt+Backspace",
            },
            clear=True,
        ):
            s2 = Settings()
            self.assertEqual(s2.command_hotkey, "Ctrl+Shift+Space")
            self.assertEqual(s2.panic_hotkey, "Ctrl+Alt+Backspace")

        # Explicitly empty disables Spotlight hotkey rather than falling back to default
        with patch.dict(os.environ, {**base_env, "DESKAI_COMMAND_HOTKEY": ""}, clear=True):
            s3 = Settings()
            self.assertEqual(s3.command_hotkey, "")

    def test_normalize_hotkey_canonicalizes_and_handles_disabled(self) -> None:
        self.assertEqual(normalize_hotkey("  control + alt + space "), "Ctrl+Alt+Space")
        self.assertEqual(normalize_hotkey("shift+ctrl+k"), "Ctrl+Shift+K")
        self.assertEqual(normalize_hotkey("win+alt+f12"), "Alt+Win+F12")
        self.assertEqual(normalize_hotkey("f10"), "F10")
        self.assertEqual(normalize_hotkey("pause"), "Pause")
        self.assertEqual(normalize_hotkey(""), "")
        self.assertEqual(normalize_hotkey("off"), "")
        self.assertEqual(normalize_hotkey("Esc Esc", allow_double_esc=True), "")
        self.assertEqual(normalize_hotkey("double-esc", allow_double_esc=True), "")

    def test_normalize_hotkey_rejects_invalid_chords(self) -> None:
        for bad in ("Space", "a", "Ctrl+Shift", "Ctrl+A+B", "Ctrl+", "Ctrl+BogusKey"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize_hotkey(bad)
        with self.assertRaises(ValueError):
            normalize_hotkey("Esc Esc", allow_double_esc=False)


if __name__ == "__main__":
    unittest.main()

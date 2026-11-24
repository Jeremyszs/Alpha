import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from deskai import prompt
from deskai.tools import skills


class PromptOrderingTests(unittest.TestCase):
    def test_static_prefix_is_byte_identical_across_turns(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "notepad.md").write_text("Notepad guide\nUse Ctrl+S to save.", "utf-8")
            (root / "demo.json").write_text(
                '{"description": "Demo skill", "params": ["x"], "steps": []}',
                "utf-8",
            )

            class FakeDateTime1(datetime):
                @classmethod
                def now(cls, tz=None):
                    return cls(2026, 11, 24, 9, 15)

            class FakeDateTime2(datetime):
                @classmethod
                def now(cls, tz=None):
                    return cls(2026, 11, 25, 18, 42)

            with (
                patch.object(skills, "ADAPTERS_DIR", root),
                patch.object(skills, "SKILLS_DIR", root),
            ):
                with (
                    patch.object(prompt, "datetime", FakeDateTime1),
                    patch.object(prompt, "visible_windows_summary", return_value="Notepad (notepad.exe)"),
                ):
                    msg1 = prompt.build("say hello", "Notepad (notepad.exe)")["content"]

                with (
                    patch.object(prompt, "datetime", FakeDateTime2),
                    patch.object(prompt, "visible_windows_summary", return_value="Chrome (chrome.exe)"),
                ):
                    msg2 = prompt.build("say hello", "Chrome (chrome.exe)")["content"]

            marker = "\nSaved skills (run_skill):"
            # Everything up through Saved skills (and before Guides for the apps in play / Context) is static.
            end_of_skills = "</untrusted>\n"
            idx1 = msg1.index(marker)
            idx1 = msg1.index(end_of_skills, idx1) + len(end_of_skills)
            idx2 = msg2.index(marker)
            idx2 = msg2.index(end_of_skills, idx2) + len(end_of_skills)

            self.assertEqual(msg1[:idx1], msg2[:idx2])
            self.assertEqual(msg1[:idx1].encode("utf-8"), msg2[:idx2].encode("utf-8"))

            # Verify strict static -> dynamic ordering in msg1 (which also matches notepad.md).
            pos_env = msg1.index("Environment\n- Home folder:")
            pos_guides = msg1.index("App guides (get_app_guide):")
            pos_skills = msg1.index("Saved skills (run_skill):")
            pos_relevant = msg1.index("Guides for the apps in play:")
            pos_context = msg1.index("\nContext\n- Now:")

            self.assertLess(pos_env, pos_guides)
            self.assertLess(pos_guides, pos_skills)
            self.assertLess(pos_skills, pos_relevant)
            self.assertLess(pos_relevant, pos_context)
            self.assertIn("Tuesday 24 November 2026, 09:15", msg1[pos_context:])
            self.assertIn("Wednesday 25 November 2026, 18:42", msg2[msg2.index("\nContext\n- Now:"):])

    def test_post_action_verification_guidance_present(self):
        with patch.object(prompt, "visible_windows_summary", return_value=""):
            content = prompt.build("open notepad", "Desktop")["content"]
        self.assertIn("post-action state", content)
        self.assertIn("ui_act(id=...)", content)


if __name__ == "__main__":
    unittest.main()

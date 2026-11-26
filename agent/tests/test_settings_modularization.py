from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
SETTINGS_ENTRY = APP_DIR / "src" / "settings.ts"
SETTINGS_DIR = APP_DIR / "src" / "settings"

EXPECTED_MODULES = [
    "state.ts",
    "bus.ts",
    "general.ts",
    "appearance.ts",
    "model.ts",
    "voice.ts",
    "listening.ts",
    "privacy.ts",
    "workflows.ts",
    "memory.ts",
    "schedules.ts",
    "integrations.ts",
    "activity.ts",
    "about.ts",
]

PAGE_MODULES = [m for m in EXPECTED_MODULES if m not in ("state.ts", "bus.ts")]


class SettingsModularizationTests(unittest.TestCase):
    def test_all_expected_modules_exist_and_entry_is_slim(self):
        for name in EXPECTED_MODULES:
            path = SETTINGS_DIR / name
            self.assertTrue(path.is_file(), f"Missing Settings module: {path}")

        entry_lines = SETTINGS_ENTRY.read_text(encoding="utf-8").splitlines()
        self.assertLess(
            len(entry_lines),
            600,
            f"settings.ts should be a slim orchestrator (<600 lines), got {len(entry_lines)}",
        )

    def test_acyclic_dependency_structure(self):
        state_src = (SETTINGS_DIR / "state.ts").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r'from\s+["\']\./', state_src),
            "state.ts must not import sibling settings modules",
        )

        bus_src = (SETTINGS_DIR / "bus.ts").read_text(encoding="utf-8")
        bus_sibling_imports = re.findall(r'from\s+["\'](\./[^"\']+)["\']', bus_src)
        self.assertEqual(
            bus_sibling_imports,
            ["./state"],
            f"bus.ts should only import ./state, found {bus_sibling_imports}",
        )

        for name in PAGE_MODULES:
            src = (SETTINGS_DIR / name).read_text(encoding="utf-8")
            self.assertNotRegex(
                src,
                r'from\s+["\']\.\./settings["\']',
                f"{name} must not import ../settings",
            )

    def test_every_custom_field_has_renderer_in_its_page_module(self):
        custom_field_re = re.compile(r'kind:\s*"custom"\s*,\s*id:\s*"([^"]+)"')
        for name in PAGE_MODULES:
            src = (SETTINGS_DIR / name).read_text(encoding="utf-8")
            custom_ids = custom_field_re.findall(src)
            for cid in custom_ids:
                self.assertIn(
                    f'id === "{cid}"',
                    src,
                    f'{name} declares custom field "{cid}" without a matching renderCustom branch',
                )

    def test_frontend_typescript_unit_tests_pass(self):
        rolldown = APP_DIR / "node_modules" / ".bin" / "rolldown.cmd"
        test_src = APP_DIR / "tests" / "settings.test.ts"
        self.assertTrue(test_src.is_file(), f"Missing TS test file: {test_src}")

        with tempfile.TemporaryDirectory() as tmp:
            bundle = subprocess.run(
                [
                    str(rolldown),
                    str(test_src),
                    "--platform",
                    "node",
                    "--format",
                    "esm",
                    "-d",
                    tmp,
                ],
                cwd=str(APP_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                bundle.returncode,
                0,
                f"rolldown failed:\nSTDOUT:\n{bundle.stdout}\nSTDERR:\n{bundle.stderr}",
            )

            out_file = Path(tmp) / "settings.test.js"
            run = subprocess.run(
                ["node", "--test", str(out_file)],
                cwd=str(APP_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                run.returncode,
                0,
                f"node --test failed:\nSTDOUT:\n{run.stdout}\nSTDERR:\n{run.stderr}",
            )


if __name__ == "__main__":
    unittest.main()

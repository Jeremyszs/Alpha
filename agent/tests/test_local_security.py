"""Run with python -m unittest discover -s agent/tests -p test_local_security.py."""

import asyncio
import importlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile


# Register the real system tools without loading the desktop/audio stack or live settings.
_PACKAGE = "_deskai_local_security"
_SOURCE = Path(__file__).resolve().parents[1] / "src" / "deskai"
_package = ModuleType(_PACKAGE)
_package.__path__ = [str(_SOURCE)]
_tools = ModuleType(f"{_PACKAGE}.tools")
_tools.__path__ = [str(_SOURCE / "tools")]
_config = ModuleType(f"{_PACKAGE}.config")
_config.settings = SimpleNamespace(allowlist=[])
_config.TRASH_DIR = Path("unused-in-local-security-tests")
with patch.dict(sys.modules, {m.__name__: m for m in (_package, _tools, _config)}), patch.object(
    subprocess, "CREATE_NO_WINDOW", getattr(subprocess, "CREATE_NO_WINDOW", 0), create=True
):
    system = importlib.import_module(f"{_PACKAGE}.tools.system")
    base = importlib.import_module(f"{_PACKAGE}.tools.base")
    safety = importlib.import_module(f"{_PACKAGE}.safety")


def question(tool, args):
    return base.REGISTRY[tool].risk(args)


def act(tool, args):
    # Match the Desktop agent's copy of the risk-checked arguments, after approval.
    return asyncio.run(base.invoke(base.REGISTRY[tool], dict(args)))


class LaunchSecurityTests(unittest.TestCase):
    def test_app_alias_launches_argv_without_a_shell(self):
        args = {"name": "notepad"}
        self.assertIsNone(question("open_app", args))
        with patch.object(system.subprocess, "Popen") as launch:
            act("open_app", args)
        argv = launch.call_args.args[0]
        self.assertEqual([Path(argv[0]).name, *argv[1:]], ["notepad.exe"])
        self.assertIs(launch.call_args.kwargs.get("shell", False), False)

    def test_interpreter_alias_requires_confirmation_and_ignores_arguments(self):
        for name, exe in [("command prompt", "cmd.exe"), ("powershell", "powershell.exe"),
                          ("terminal", "wt.exe")]:
            with self.subTest(name=name), patch.object(system.subprocess, "Popen") as launch, patch.object(
                system.shutil, "which", return_value=str(Path("WindowsApps") / exe)
            ):
                self.assertTrue(question("open_app", {"name": name}))
                args = {"name": name, "args": "example"}
                self.assertTrue(question("open_app", args))
                act("open_app", args)
                argv = launch.call_args.args[0]
                self.assertEqual([Path(argv[0]).name, *argv[1:]], [exe])

    def test_explicit_and_indexed_interpreters_require_confirmation(self):
        with patch.object(system, "_apps", {"windows terminal": "Microsoft.WindowsTerminal_test!App"}):
            for name in (r"C:\Windows\System32\MSHTA.EXE", "pwsh.exe", "wscript", "cscript.exe",
                         "regsvr32", "Windows Terminal"):
                with self.subTest(name=name):
                    self.assertTrue(question("open_app", {"name": name}))

    def test_native_app_arguments_keep_quotes_spaces_and_backslashes(self):
        raw = r'"C:\A Folder\notes.txt" "" /flag "tea & biscuits"'
        args = {"name": "notepad", "args": raw}
        self.assertTrue(question("open_app", args))
        if os.name != "nt":
            self.skipTest("argument splitting uses Windows CommandLineToArgvW")
        with patch.object(system.subprocess, "Popen") as launch:
            act("open_app", args)
        argv = launch.call_args.args[0]
        self.assertEqual([Path(argv[0]).name, *argv[1:]],
                         ["notepad.exe", r"C:\A Folder\notes.txt", "", "/flag", "tea & biscuits"])

    def test_path_batch_files_do_not_launch_through_cmd(self):
        with patch.object(system, "_apps", {}), patch.object(system.shutil, "which", return_value="app.cmd"), patch.object(
            system.subprocess, "Popen"
        ) as launch:
            with self.assertRaises(ValueError):
                act("open_app", {"name": "sample"})
        launch.assert_not_called()

    def test_non_web_protocols_require_confirmation_and_are_not_rewritten(self):
        for url in ("mailto:someone@example.org", "ms-settings:display", "file:///example.txt"):
            with self.subTest(url=url), patch.object(system.os, "startfile", create=True) as launch:
                args = {"url": url}
                self.assertTrue(question("open_url", args))
                act("open_url", args)
                launch.assert_called_once_with(url)
        for url in ("example.org", "HTTPS://example.org", "example.org:8080/doc"):
            with self.subTest(url=url):
                self.assertIsNone(question("open_url", {"url": url}))

    def test_malformed_web_urls_do_not_reach_the_shell(self):
        with patch.object(system.os, "startfile", create=True) as launch:
            for url in ("https://", "https://example.org\x00", "https://exam\tple.org"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    act("open_url", {"url": url})
        launch.assert_not_called()


class FileSecurityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.allowed = self.root / "approved"
        self.allowed.mkdir()
        self.outside = self.root / "approved-other"
        self.outside.mkdir()
        self.enterContext(patch.object(_config.settings, "allowlist", [self.allowed]))
        self.enterContext(patch.object(system, "TRASH_DIR", self.root / "trash"))
        safety.UNDO.clear()
        self.addCleanup(safety.UNDO.clear)

    def test_runnable_open_and_new_write_are_confirmed(self):
        for suffix in ("exe", "bat", "cmd", "ps1", "vbs", "js", "lnk", "hta", "msi", "scr", "reg"):
            with self.subTest(suffix=suffix):
                args = {"path": str(self.allowed / f"Example.{suffix.upper()}")}
                self.assertTrue(question("open_path", args))
                self.assertTrue(question("write_text_file", {**args, "content": "sample"}))
        for name in ("note.PS1. ", "note.CMD:stream"):
            self.assertTrue(question("write_text_file", {"path": str(self.allowed / name)}))
        args = {"path": str(self.allowed / "notes.txt"), "content": "sample"}
        self.assertIsNone(question("write_text_file", args))
        act("write_text_file", args)
        self.assertTrue(question("write_text_file", args))

    def test_text_reads_require_approved_nonsensitive_paths(self):
        ordinary = self.allowed / "notes.txt"
        ordinary.write_text("x" * 8100, encoding="utf-8")
        result = act("read_text_file", {"path": str(ordinary)})
        self.assertEqual(result.text, "x" * 8000)
        self.assertTrue(result.untrusted)
        for blocked in (self.outside / "notes.txt", self.allowed / ".ENV", self.allowed / ".env.local",
                        self.allowed / "mcp.JSON", self.allowed / ".ssh" / "config",
                        self.allowed / ".AWS" / "credentials", self.allowed / "browser-pairing.json",
                        self.allowed / "browser-pairing.tmp",
                        self.allowed / "Google" / "Chrome" / "User Data" / "Default" / "Preferences",
                        self.allowed / "Mozilla" / "Firefox" / "Profiles" / "example" / "prefs.js"):
            with self.subTest(blocked=blocked):
                blocked.parent.mkdir(parents=True, exist_ok=True)
                blocked.write_text("test data", encoding="utf-8")
                with self.assertRaises(PermissionError):
                    act("read_text_file", {"path": str(blocked)})
        with self.assertRaises(PermissionError):
            act("read_text_file", {"path": str(ordinary) + ":stream"})

    @unittest.skipUnless(os.name == "nt", "Windows device names")
    def test_text_reads_reject_windows_device_names(self):
        for name in (str(self.allowed / "NUL.txt"), "\\\\?\\" + str(self.allowed / "notes.txt")):
            with self.subTest(name=name), self.assertRaises(PermissionError):
                act("read_text_file", {"path": name})

    def test_read_denylist_covers_resolved_links(self):
        secret = self.allowed / ".env"
        secret.write_text("test data", encoding="utf-8")
        link = self.allowed / "notes.txt"
        try:
            link.symlink_to(secret)
        except OSError as exc:
            self.skipTest(f"symlinks not available: {exc}")
        with self.assertRaises(PermissionError):
            act("read_text_file", {"path": str(link)})

    def test_move_and_copy_confirm_the_overwritten_child(self):
        for op in ("move_path", "copy_path"):
            with self.subTest(op=op):
                src = self.allowed / "notes.txt"
                src.write_text("new", encoding="utf-8")
                dest = self.allowed / "folder"
                dest.mkdir(exist_ok=True)
                final = dest / src.name
                final.write_text("old", encoding="utf-8")
                args = {"src": str(src), "dest": str(dest)}
                self.assertIn(str(final), question(op, args))
                self.assertIn(str(final), act(op, args).text)
                self.assertEqual(final.read_text(encoding="utf-8"), "new")
                self.assertEqual(src.exists(), op == "copy_path")

    def test_move_and_copy_do_not_retarget_after_destination_becomes_a_directory(self):
        src = self.allowed / "notes.txt"
        src.write_text("new", encoding="utf-8")
        for op in ("move_path", "copy_path"):
            with self.subTest(op=op):
                dest = self.allowed / op
                args = {"src": str(src), "dest": str(dest)}
                self.assertIsNone(question(op, args))
                dest.mkdir()
                with self.assertRaises((FileExistsError, PermissionError)):
                    act(op, args)
                self.assertEqual(list(dest.iterdir()), [])
                self.assertTrue(src.is_file())

    def test_move_and_copy_refuse_redirected_final_child(self):
        src = self.allowed / "notes.txt"
        src.write_text("new", encoding="utf-8")
        dest = self.allowed / "folder"
        dest.mkdir()
        other = self.outside / src.name
        other.write_text("old", encoding="utf-8")
        try:
            (dest / src.name).symlink_to(other)
        except OSError as exc:
            self.skipTest(f"symlinks not available: {exc}")
        for op in ("move_path", "copy_path"):
            with self.subTest(op=op):
                args = {"src": str(src), "dest": str(dest)}
                with self.assertRaises(PermissionError):
                    question(op, args)
                with self.assertRaises(PermissionError):
                    act(op, args)
                self.assertEqual(other.read_text(encoding="utf-8"), "old")

    def test_extract_confirms_the_real_output_directory(self):
        src = self.allowed / "example.tar.zip"
        with zipfile.ZipFile(src, "w") as archive:
            archive.writestr("notes.txt", "new")
        for override in ("", str(self.allowed / "custom")):
            with self.subTest(override=override):
                final = Path(override) if override else self.allowed / "example"
                final.mkdir()
                (final / "notes.txt").write_text("old", encoding="utf-8")
                args = {"path": str(src), "dest": override}
                self.assertIn(str(final), question("extract_archive", args))
                self.assertIn(str(final), act("extract_archive", args).text)
                self.assertEqual((final / "notes.txt").read_text(encoding="utf-8"), "new")

    def test_extract_does_not_overwrite_a_new_destination(self):
        src = self.allowed / "example.zip"
        with zipfile.ZipFile(src, "w") as archive:
            archive.writestr("notes.txt", "new")
        args = {"path": str(src)}
        self.assertIsNone(question("extract_archive", args))
        final = self.allowed / "example"
        final.mkdir()
        member = final / "notes.txt"
        member.write_text("old", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            act("extract_archive", args)
        self.assertEqual(member.read_text(encoding="utf-8"), "old")


if __name__ == "__main__":
    unittest.main()

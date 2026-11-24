import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from deskai.tools import desktop, uia


class PostActionVerificationTests(unittest.TestCase):
    def test_desktop_tools_report_post_action_state(self):
        with (
            patch.object(desktop, "find_window", return_value=101),
            patch.object(desktop, "focus_hwnd"),
            patch.object(desktop.win32gui, "GetWindowText", return_value="Notepad"),
            patch.object(desktop.win32gui, "GetForegroundWindow", return_value=101),
            patch.object(desktop, "foreground_info", return_value="Notepad (notepad.exe)"),
            patch.object(desktop.time, "sleep"),
        ):
            res = desktop.focus_window("notepad")
            self.assertTrue(res.untrusted)
            self.assertIn("confirmed", res.text)
            self.assertIn("Foreground is now: Notepad (notepad.exe)", res.text)

        with (
            patch.object(desktop, "find_window", return_value=101),
            patch.object(desktop, "focus_hwnd"),
            patch.object(desktop.win32gui, "GetWindowText", return_value="Notepad"),
            patch.object(desktop.win32gui, "GetForegroundWindow", return_value=202),
            patch.object(desktop, "foreground_info", return_value="Chrome (chrome.exe)"),
        ):
            res = desktop.focus_window("notepad")
            self.assertIn("warning: target window is not foreground", res.text)
            self.assertIn("Chrome (chrome.exe)", res.text)

        with (
            patch.object(desktop, "find_window", return_value=101),
            patch.object(desktop.win32gui, "GetWindowText", return_value="Notepad"),
            patch.object(desktop.win32gui, "ShowWindow"),
            patch.object(desktop.win32gui, "IsIconic", return_value=True),
            patch.object(desktop, "foreground_info", return_value="Desktop (explorer.exe)"),
            patch.object(desktop.time, "sleep"),
        ):
            res = desktop.window_action("notepad", "minimize")
            self.assertTrue(res.untrusted)
            self.assertIn("minimized", res.text)
            self.assertIn("Foreground is now: Desktop (explorer.exe)", res.text)

        with (
            patch.object(desktop, "press_combo"),
            patch.object(desktop, "foreground_info", return_value="Notepad (notepad.exe)"),
            patch.object(desktop.time, "sleep"),
        ):
            res = desktop.press_keys(["ctrl+s"])
            self.assertTrue(res.untrusted)
            self.assertIn("Foreground is now: Notepad (notepad.exe)", res.text)

        with (
            patch.object(desktop.kb, "type"),
            patch.object(desktop, "press_combo"),
            patch.object(desktop, "foreground_info", return_value="Notepad (notepad.exe)"),
            patch.object(desktop.time, "sleep"),
        ):
            res = desktop.type_text("hello", enter=True)
            self.assertTrue(res.untrusted)
            self.assertIn("Typed 5 chars.", res.text)
            self.assertIn("Foreground is now: Notepad (notepad.exe)", res.text)

    def test_ui_act_reads_back_value_and_toggle_state(self):
        el_edit = Mock()
        el_edit.top_level_parent.return_value = SimpleNamespace(handle=50)
        el_edit.element_info = SimpleNamespace(name="Search")
        el_edit.get_value.return_value = "hello world"

        el_toggle = Mock()
        el_toggle.top_level_parent.return_value = SimpleNamespace(handle=50)
        el_toggle.element_info = SimpleNamespace(name="Dark Mode")
        el_toggle.get_toggle_state.return_value = 1

        with (
            patch.dict(uia._cache, {1: el_edit, 2: el_toggle}, clear=True),
            patch.object(uia, "focus_hwnd"),
            patch.object(uia, "foreground_info", return_value="Settings (ApplicationFrameHost.exe)"),
            patch.object(uia.time, "sleep"),
        ):
            res_edit = uia.ui_act(1, "set_text", "hello world")
            res_toggle = uia.ui_act(2, "toggle")

        self.assertTrue(res_edit.untrusted)
        self.assertIn('value="hello world"', res_edit.text)
        self.assertIn("foreground=Settings (ApplicationFrameHost.exe)", res_edit.text)

        self.assertTrue(res_toggle.untrusted)
        self.assertIn("toggle=on", res_toggle.text)

    def test_ui_act_graceful_fallback_when_get_value_or_toggle_state_unsupported(self):
        el_edit = Mock()
        el_edit.top_level_parent.return_value = SimpleNamespace(handle=50)
        el_edit.element_info = SimpleNamespace(name="CustomField")
        el_edit.get_value.side_effect = AttributeError("ValuePattern not supported")

        el_toggle = Mock()
        el_toggle.top_level_parent.return_value = SimpleNamespace(handle=50)
        el_toggle.element_info = SimpleNamespace(name="CustomToggle")
        el_toggle.get_toggle_state.side_effect = RuntimeError("TogglePattern not supported")

        with (
            patch.dict(uia._cache, {1: el_edit, 2: el_toggle}, clear=True),
            patch.object(uia, "focus_hwnd"),
            patch.object(uia, "foreground_info", return_value="App (app.exe)"),
            patch.object(uia.time, "sleep"),
        ):
            res_edit = uia.ui_act(1, "set_text", "abc")
            res_toggle = uia.ui_act(2, "toggle")

        self.assertTrue(res_edit.untrusted)
        self.assertIn('set_text on "CustomField" done', res_edit.text)
        self.assertNotIn("value=", res_edit.text)
        self.assertIn("foreground=App (app.exe)", res_edit.text)

        self.assertTrue(res_toggle.untrusted)
        self.assertIn('toggle on "CustomToggle" done', res_toggle.text)
        self.assertNotIn("toggle=", res_toggle.text)
        self.assertIn("foreground=App (app.exe)", res_toggle.text)


if __name__ == "__main__":
    unittest.main()

import ctypes
import unittest
from unittest.mock import patch

import win32con

from deskai.tools import desktop


class WindowFilteringTests(unittest.TestCase):
    def test_filters_cloaked_and_shell_helper_windows(self):
        fake_windows = {
            1: {"visible": True, "owner": 0, "title": "Notepad", "ex": 0, "cloaked": 0, "proc": "notepad.exe"},
            2: {"visible": True, "owner": 0, "title": "Settings", "ex": 0, "cloaked": 2, "proc": "ApplicationFrameHost.exe"},
            3: {"visible": True, "owner": 0, "title": "Windows Input Experience", "ex": 0, "cloaked": 0, "proc": "TextInputHost.exe"},
            4: {"visible": True, "owner": 0, "title": "Nahimic", "ex": 0, "cloaked": 0, "proc": "Nahimic3.exe"},
            5: {"visible": True, "owner": 0, "title": "NVIDIA", "ex": 0, "cloaked": 0, "proc": "NVIDIA Overlay.exe"},
            6: {"visible": True, "owner": 0, "title": "Search", "ex": 0, "cloaked": 0, "proc": "SearchHost.exe"},
            7: {"visible": True, "owner": 0, "title": "Shell", "ex": 0, "cloaked": 0, "proc": "ShellExperienceHost.exe"},
            8: {"visible": True, "owner": 0, "title": "Start", "ex": 0, "cloaked": 0, "proc": "StartMenuExperienceHost.exe"},
            9: {"visible": True, "owner": 0, "title": "Tool", "ex": win32con.WS_EX_TOOLWINDOW, "cloaked": 0, "proc": "app.exe"},
            10: {"visible": False, "owner": 0, "title": "Hidden", "ex": 0, "cloaked": 0, "proc": "app.exe"},
            11: {"visible": True, "owner": 1, "title": "Owned", "ex": 0, "cloaked": 0, "proc": "app.exe"},
            12: {"visible": True, "owner": 0, "title": "Chrome", "ex": 0, "cloaked": 0, "proc": "chrome.exe"},
        }

        def fake_enum(cb, _param):
            for hwnd in fake_windows:
                cb(hwnd, None)

        def fake_dwm(hwnd_ptr, attr, out_ptr, _size):
            self.assertEqual(attr, desktop.DWMWA_CLOAKED)
            hwnd = hwnd_ptr.value
            ctypes.cast(out_ptr, ctypes.POINTER(ctypes.c_int))[0] = fake_windows[hwnd]["cloaked"]
            return 0

        with (
            patch.object(desktop.win32gui, "EnumWindows", side_effect=fake_enum),
            patch.object(desktop.win32gui, "IsWindowVisible", side_effect=lambda h: fake_windows[h]["visible"]),
            patch.object(desktop.win32gui, "GetWindow", side_effect=lambda h, _f: fake_windows[h]["owner"]),
            patch.object(desktop.win32gui, "GetWindowText", side_effect=lambda h: fake_windows[h]["title"]),
            patch.object(desktop.win32gui, "GetWindowLong", side_effect=lambda h, _f: fake_windows[h]["ex"]),
            patch.object(desktop, "_proc_name", side_effect=lambda h: fake_windows[h]["proc"]),
            patch.object(desktop.ctypes.windll.dwmapi, "DwmGetWindowAttribute", side_effect=fake_dwm),
        ):
            wins = desktop._windows()

        self.assertEqual(wins, [(1, "Notepad", "notepad.exe"), (12, "Chrome", "chrome.exe")])

    def test_is_cloaked_handles_dwmapi_error_gracefully(self):
        with patch.object(desktop.ctypes.windll.dwmapi, "DwmGetWindowAttribute", side_effect=OSError("unavailable")):
            self.assertFalse(desktop._is_cloaked(123))


if __name__ == "__main__":
    unittest.main()

"""Rung 2: windows and keyboard. Shortcuts beat clicking."""

from __future__ import annotations

import ctypes
import time

import win32con
import win32gui
import win32process
from pynput.keyboard import Controller, Key, KeyCode

from .base import S, tool

kb = Controller()
user32 = ctypes.windll.user32

KEYS = {
    "ctrl": Key.ctrl, "control": Key.ctrl, "shift": Key.shift, "alt": Key.alt,
    "win": Key.cmd, "windows": Key.cmd, "cmd": Key.cmd, "enter": Key.enter, "return": Key.enter,
    "esc": Key.esc, "escape": Key.esc, "tab": Key.tab, "space": Key.space,
    "backspace": Key.backspace, "delete": Key.delete, "del": Key.delete, "insert": Key.insert,
    "home": Key.home, "end": Key.end, "pageup": Key.page_up, "pagedown": Key.page_down,
    "up": Key.up, "down": Key.down, "left": Key.left, "right": Key.right,
    "capslock": Key.caps_lock, "printscreen": Key.print_screen, "menu": Key.menu,
    "volumeup": Key.media_volume_up, "volumedown": Key.media_volume_down,
    "mute": Key.media_volume_mute, "playpause": Key.media_play_pause,
    "nexttrack": Key.media_next, "prevtrack": Key.media_previous,
    **{f"f{i}": getattr(Key, f"f{i}") for i in range(1, 21)},
}


def _key(name: str):
    n = name.strip().lower().replace(" ", "").replace("_", "")
    if n in KEYS:
        return KEYS[n]
    if len(name.strip()) == 1:
        return KeyCode.from_char(name.strip().lower())
    raise ValueError(f"Unknown key '{name}'")


def press_combo(combo: str) -> None:
    parts = [p for p in combo.replace(" + ", "+").split("+") if p.strip()] or ["+"]
    keys = [_key(p) for p in parts]
    for k in keys[:-1]:
        kb.press(k)
    try:
        kb.press(keys[-1])
        kb.release(keys[-1])
    finally:
        for k in reversed(keys[:-1]):
            kb.release(k)


def release_all() -> None:
    """Panic helper: make sure no modifier stays held down."""
    for k in (Key.ctrl, Key.ctrl_r, Key.shift, Key.shift_r, Key.alt, Key.alt_r, Key.cmd):
        try:
            kb.release(k)
        except Exception:  # noqa: BLE001
            pass


# -- windows ---------------------------------------------------------------

def _windows() -> list[tuple[int, str, str]]:
    out: list[tuple[int, str, str]] = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindow(hwnd, win32con.GW_OWNER):
            return True
        title = win32gui.GetWindowText(hwnd)
        if not title or title in {"Program Manager", "Deskai"}:
            return True
        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex & win32con.WS_EX_TOOLWINDOW:
            return True
        out.append((hwnd, title, _proc_name(hwnd)))
        return True
    win32gui.EnumWindows(cb, None)
    return out


def _proc_name(hwnd: int) -> str:
    try:
        import psutil
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return psutil.Process(pid).name()
    except Exception:  # noqa: BLE001
        return "?"


def foreground_info() -> str:
    hwnd = win32gui.GetForegroundWindow()
    return f"{win32gui.GetWindowText(hwnd)} ({_proc_name(hwnd)})" if hwnd else "none"


def find_window(query: str) -> int:
    q = query.lower()
    wins = _windows()
    for hwnd, title, proc in wins:
        if q in title.lower() or q in proc.lower():
            return hwnd
    raise LookupError(f"No open window matches '{query}'. Open windows: "
                      + "; ".join(t for _, t, _ in wins[:15]))


def focus_hwnd(hwnd: int) -> None:
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # Windows only lets the foreground process hand focus away; a synthetic Alt
    # tap makes this process eligible.
    kb.press(Key.alt)
    kb.release(Key.alt)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:  # noqa: BLE001
        user32.SwitchToThisWindow(hwnd, True)
    time.sleep(0.15)


def visible_windows_summary() -> str:
    return "; ".join(f"{t} ({p})" for _, t, p in _windows()[:15])


@tool("list_windows", "List open windows with their app names.", rung=2)
def list_windows() -> str:
    return "\n".join(f"{t}  [{p}]" for _, t, p in _windows()) or "No windows."


@tool("focus_window", "Bring a window to the front by part of its title or process name.",
      {"window": S("Title or app, e.g. 'notepad'")}, ["window"], rung=2, drives_ui=True)
def focus_window(window: str) -> str:
    hwnd = find_window(window)
    focus_hwnd(hwnd)
    return f"Focused {win32gui.GetWindowText(hwnd)}."


@tool("window_action", "Minimize, maximize, restore or close a window.",
      {"window": S("Title or app"), "action": S("minimize|maximize|restore|close",
                                                enum=["minimize", "maximize", "restore", "close"])},
      ["window", "action"], rung=2, drives_ui=True)
def window_action(window: str, action: str) -> str:
    hwnd = find_window(window)
    if action == "close":
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    else:
        win32gui.ShowWindow(hwnd, {"minimize": win32con.SW_MINIMIZE, "maximize": win32con.SW_MAXIMIZE,
                                   "restore": win32con.SW_RESTORE}[action])
    return f"{action.title()}d {win32gui.GetWindowText(hwnd) or window}."


@tool("press_keys", "Press keyboard shortcuts in order, e.g. ['ctrl+t'] or ['ctrl+l', 'enter']. "
      "Optionally focus a window first. Prefer this over clicking.",
      {"keys": S("Combos", "array", items={"type": "string"}),
       "window": S("Window to focus first (optional)")}, ["keys"], rung=2, drives_ui=True)
def press_keys(keys: list[str], window: str = "") -> str:
    if window:
        focus_hwnd(find_window(window))
    for combo in keys:
        press_combo(combo)
        time.sleep(0.08)
    return f"Pressed {', '.join(keys)} in {foreground_info()}."


@tool("type_text", "Type text into the focused field. Optionally focus a window first. "
      "Set enter=true to press Enter after.",
      {"text": S("Text to type"), "window": S("Window to focus first (optional)"),
       "enter": S("Press Enter after", "boolean")}, ["text"], rung=2, drives_ui=True)
def type_text(text: str, window: str = "", enter: bool = False) -> str:
    if window:
        focus_hwnd(find_window(window))
    kb.type(text)
    if enter:
        press_combo("enter")
    return f"Typed {len(text)} chars into {foreground_info()}."


@tool("wait", "Wait for an app or page to load.", {"seconds": S("1-10", "number")}, ["seconds"])
def wait(seconds: float) -> str:
    time.sleep(max(0.1, min(float(seconds), 10)))
    return "Waited."

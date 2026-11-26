"""Rung 2: windows and keyboard. Shortcuts beat clicking."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import time

import win32con
import win32gui
import win32process
from pynput.keyboard import Controller, Key, KeyCode

from .base import Result, S, tool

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
    norm = combo.replace(" + ", "+").strip()
    if norm.endswith("++"):
        parts = [p for p in norm[:-2].split("+") if p.strip()] + ["+"]
    else:
        parts = [p for p in norm.split("+") if p.strip()] or ["+"]
    keys = [_key(p) for p in parts]
    pressed: list[Any] = []
    try:
        for k in keys[:-1]:
            kb.press(k)
            pressed.append(k)
        kb.press(keys[-1])
        kb.release(keys[-1])
    finally:
        for k in reversed(pressed):
            try:
                kb.release(k)
            except Exception:  # noqa: BLE001
                pass


def release_all() -> None:
    """Panic helper: make sure no modifier stays held down."""
    for k in (Key.ctrl, Key.ctrl_r, Key.shift, Key.shift_r, Key.alt, Key.alt_r, Key.cmd):
        try:
            kb.release(k)
        except Exception:  # noqa: BLE001
            pass


# -- windows ---------------------------------------------------------------

DWMWA_CLOAKED = 14
IGNORED_PROCESSES = frozenset({
    "textinputhost.exe",
    "nahimic3.exe",
    "nvidia overlay.exe",
    "searchhost.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
})


def _is_cloaked(hwnd: int) -> bool:
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(hwnd),
            DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:  # noqa: BLE001
        return False


def _windows() -> list[tuple[int, str, str]]:
    out: list[tuple[int, str, str]] = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindow(hwnd, win32con.GW_OWNER):
            return True
        title = win32gui.GetWindowText(hwnd)
        if not title or title in {"Program Manager", "Deskai", "Alpha"}:
            return True
        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex & win32con.WS_EX_TOOLWINDOW:
            return True
        if _is_cloaked(hwnd):
            return True
        proc = _proc_name(hwnd)
        if proc.lower() in IGNORED_PROCESSES:
            return True
        out.append((hwnd, title, proc))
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
        user32.SwitchToThisWindow(ctypes.c_void_p(hwnd), True)
    time.sleep(0.15)


def visible_windows_summary() -> str:
    return "; ".join(f"{t} ({p})" for _, t, p in _windows()[:15])


@tool("list_windows", "List open windows with their app names.", rung=2)
def list_windows() -> Result:
    return Result("\n".join(f"{t}  [{p}]" for _, t, p in _windows()) or "No windows.", untrusted=True)


@tool("focus_window", "Bring a window to the front by part of its title or process name.",
      {"window": S("Title or app, e.g. 'notepad'")}, ["window"], rung=2, drives_ui=True)
def focus_window(window: str) -> Result:
    hwnd = find_window(window)
    title = win32gui.GetWindowText(hwnd) or window
    focus_hwnd(hwnd)
    fg = foreground_info()
    status = "confirmed" if win32gui.GetForegroundWindow() == hwnd else "warning: target window is not foreground"
    return Result(f"Focused {title} ({status}). Foreground is now: {fg}.", untrusted=True)


@tool("window_action", "Minimize, maximize, restore or close a window.",
      {"window": S("Title or app"), "action": S("minimize|maximize|restore|close",
                                                enum=["minimize", "maximize", "restore", "close"])},
      ["window", "action"], rung=2, drives_ui=True)
def window_action(window: str, action: str) -> Result:
    hwnd = find_window(window)
    title = win32gui.GetWindowText(hwnd) or window
    if action == "close":
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    else:
        win32gui.ShowWindow(hwnd, {"minimize": win32con.SW_MINIMIZE, "maximize": win32con.SW_MAXIMIZE,
                                   "restore": win32con.SW_RESTORE}[action])
    time.sleep(0.1)
    if action == "close":
        state = "still open" if win32gui.IsWindow(hwnd) else "closed"
    elif action == "minimize":
        state = "minimized" if win32gui.IsIconic(hwnd) else "not minimized"
    elif action == "maximize":
        state = "maximized" if win32gui.IsZoomed(hwnd) else "not maximized"
    else:
        state = "minimized" if win32gui.IsIconic(hwnd) else "restored"
    return Result(f"{action.title()}d {title} ({state}). Foreground is now: {foreground_info()}.", untrusted=True)


@tool("press_keys", "Press keyboard shortcuts in order, e.g. ['ctrl+t'] or ['ctrl+l', 'enter']. "
      "Optionally focus a window first. Prefer this over clicking.",
      {"keys": S("Combos", "array", items={"type": "string"}),
       "window": S("Window to focus first (optional)")}, ["keys"], rung=2, drives_ui=True)
def press_keys(keys: list[str], window: str = "") -> Result:
    if window:
        focus_hwnd(find_window(window))
    for combo in keys:
        press_combo(combo)
        time.sleep(0.08)
    time.sleep(0.1)
    return Result(f"Pressed {', '.join(keys)}. Foreground is now: {foreground_info()}.", untrusted=True)


@tool("type_text", "Type text into the focused field. Optionally focus a window first. "
      "Set enter=true to press Enter after.",
      {"text": S("Text to type"), "window": S("Window to focus first (optional)"),
       "enter": S("Press Enter after", "boolean")}, ["text"], rung=2, drives_ui=True)
def type_text(text: str, window: str = "", enter: bool = False) -> Result:
    if window:
        focus_hwnd(find_window(window))
    kb.type(text)
    if enter:
        press_combo("enter")
    time.sleep(0.1)
    return Result(f"Typed {len(text)} chars. Foreground is now: {foreground_info()}.", untrusted=True)


SNAP_POSITIONS = [
    "left", "right", "top_left", "top_right", "bottom_left", "bottom_right",
    "center", "maximize", "next_monitor",
]

MONITOR_DEFAULTTONEAREST = 2
MONITORINFOF_PRIMARY = 1


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _monitor_info_from_handle(hmon: int) -> dict:
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if not user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(info)):
        raise OSError("GetMonitorInfoW failed")
    return {
        "handle": hmon,
        "monitor": (info.rcMonitor.left, info.rcMonitor.top, info.rcMonitor.right, info.rcMonitor.bottom),
        "work": (info.rcWork.left, info.rcWork.top, info.rcWork.right, info.rcWork.bottom),
        "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
    }


def monitor_info_for_window(hwnd: int) -> dict:
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    hmon = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), MONITOR_DEFAULTTONEAREST)
    if not hmon:
        raise OSError("Could not determine monitor for window")
    return _monitor_info_from_handle(int(hmon))


def list_monitors() -> list[dict]:
    """Return all connected monitors with primary first, then left-to-right, top-to-bottom."""
    monitors: list[dict] = []
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def _cb(hmon, _hdc, _lprect, _lparam):
        if hmon:
            try:
                monitors.append(_monitor_info_from_handle(int(hmon)))
            except OSError:
                pass
        return True

    user32.EnumDisplayMonitors(None, None, callback_type(_cb), 0)
    monitors.sort(key=lambda m: (not m["primary"], m["monitor"][0], m["monitor"][1]))
    return monitors


def monitors_summary() -> str:
    """Human-readable summary of connected monitors matching screenshot(monitor='1'|'2'|...)."""
    try:
        monitors = list_monitors()
    except Exception:  # noqa: BLE001
        return "1 connected"
    if not monitors:
        return "1 connected"
    prim = next((m for m in monitors if m["primary"]), monitors[0])
    pl, pt, pr, pb = prim["monitor"]
    parts: list[str] = []
    for i, m in enumerate(monitors, 1):
        ml, mt, mr, mb = m["monitor"]
        w, h = mr - ml, mb - mt
        if m["primary"]:
            pos = "primary"
        elif mr <= pl:
            pos = "left of primary"
        elif ml >= pr:
            pos = "right of primary"
        elif mb <= pt:
            pos = "above primary"
        elif mt >= pb:
            pos = "below primary"
        else:
            pos = f"at {ml},{mt}"
        parts.append(f"[{i}] {w}x{h} ({pos})")
    return f"{len(monitors)} connected: " + "; ".join(parts)


def compute_snap_rect(
    work: tuple[int, int, int, int],
    position: str,
    cur_size: tuple[int, int] | None = None,
) -> tuple[int, int, int, int]:
    """Compute target (x, y, width, height) inside a monitor's rcWork rect."""
    wl, wt, wr, wb = work
    ww = max(1, wr - wl)
    wh = max(1, wb - wt)
    hw = ww // 2
    hh = wh // 2

    if position == "left":
        return (wl, wt, hw, wh)
    if position == "right":
        return (wl + hw, wt, ww - hw, wh)
    if position == "top_left":
        return (wl, wt, hw, hh)
    if position == "top_right":
        return (wl + hw, wt, ww - hw, hh)
    if position == "bottom_left":
        return (wl, wt + hh, hw, wh - hh)
    if position == "bottom_right":
        return (wl + hw, wt + hh, ww - hw, wh - hh)
    if position == "maximize":
        return (wl, wt, ww, wh)
    if position == "center":
        if cur_size and cur_size[0] > 0 and cur_size[1] > 0:
            w = min(ww, max(min(400, ww), cur_size[0]))
            h = min(wh, max(min(300, wh), cur_size[1]))
        else:
            w = round(ww * 0.75)
            h = round(wh * 0.8)
        return (wl + (ww - w) // 2, wt + (wh - h) // 2, w, h)
    raise ValueError(f"Unknown snap position: {position}")


@tool("snap_window", "Snap or arrange a window to a screen half, quarter, center, maximize, or next monitor.",
      {"window": S("Title or app name, e.g. 'notepad' or 'chrome'"),
       "position": S("Target placement", enum=SNAP_POSITIONS)},
      ["window", "position"], rung=2, drives_ui=True, group="core")
def snap_window(window: str, position: str) -> Result:
    if position not in SNAP_POSITIONS:
        raise ValueError(f"Unsupported position '{position}'. Choose one of: {', '.join(SNAP_POSITIONS)}.")
    hwnd = find_window(window)
    title = win32gui.GetWindowText(hwnd) or window
    was_maximized = bool(win32gui.IsZoomed(hwnd))
    was_minimized = bool(win32gui.IsIconic(hwnd))
    if was_minimized:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.05)

    cur_mon = monitor_info_for_window(hwnd)
    if was_maximized or was_minimized:
        try:
            nl, nt, nr, nb = win32gui.GetWindowPlacement(hwnd)[4]
            cur_size = (max(1, nr - nl), max(1, nb - nt))
        except Exception:  # noqa: BLE001
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            cur_size = (max(1, right - left), max(1, bottom - top))
    else:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        cur_size = (max(1, right - left), max(1, bottom - top))

    if position == "next_monitor":
        monitors = list_monitors()
        if len(monitors) < 2:
            return Result(f"Only one monitor is connected; left {title} where it is.", untrusted=True)
        idx = next((i for i, m in enumerate(monitors) if m["handle"] == cur_mon["handle"]), 0)
        target_mon = monitors[(idx + 1) % len(monitors)]
        if was_maximized:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        x, y, w, h = compute_snap_rect(target_mon["work"], "center", cur_size)
        ok = user32.SetWindowPos(
            ctypes.c_void_p(hwnd),
            None,
            x,
            y,
            w,
            h,
            win32con.SWP_NOZORDER | win32con.SWP_SHOWWINDOW,
        )
        if not ok:
            raise PermissionError(f"Windows refused to move {title} (it may be running as administrator).")
        if was_maximized:
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        time.sleep(0.1)
        return Result(
            f"Moved {title} to next monitor ({x}, {y}, {w}x{h}). Foreground is now: {foreground_info()}.",
            untrusted=True,
        )

    if position == "maximize":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        time.sleep(0.1)
        state = "maximized" if win32gui.IsZoomed(hwnd) else "not maximized"
        return Result(f"Maximized {title} ({state}). Foreground is now: {foreground_info()}.", untrusted=True)

    if was_maximized:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    x, y, w, h = compute_snap_rect(cur_mon["work"], position, cur_size)
    ok = user32.SetWindowPos(
        ctypes.c_void_p(hwnd),
        None,
        x,
        y,
        w,
        h,
        win32con.SWP_NOZORDER | win32con.SWP_SHOWWINDOW,
    )
    if not ok:
        raise PermissionError(f"Windows refused to move {title} (it may be running as administrator).")
    time.sleep(0.1)
    return Result(
        f"Snapped {title} to {position} ({x}, {y}, {w}x{h}). Foreground is now: {foreground_info()}.",
        untrusted=True,
    )


@tool("wait", "Wait for an app or page to load.", {"seconds": S("1-10", "number")}, ["seconds"])
def wait(seconds: float) -> str:
    time.sleep(max(0.1, min(float(seconds), 10)))
    return "Waited."

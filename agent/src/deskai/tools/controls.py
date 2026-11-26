"""Everyday PC controls: volume, brightness, media, dark mode, lock, status.

These are reversible and harmless, so they run without asking. Sleep, restart,
shut down and sign out end what the user is doing, so they ask first.
"""

from __future__ import annotations

import ctypes
import subprocess
import winreg

from .base import S, tool

NO_WINDOW = subprocess.CREATE_NO_WINDOW


def _clamp(v: float) -> int:
    return int(max(0, min(100, round(v))))


# ---------------------------------------------------------------- volume

def _endpoint():
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


@tool("set_volume", "Set the speaker volume. Give level (0-100) for an exact value, or change "
      "(e.g. +10 or -20) to adjust. Unmutes when raising the volume.",
      {"level": S("Exact volume 0-100", "number"), "change": S("Relative change in points", "number")},
      com_thread=True, group="system_controls")
def set_volume(level: float | None = None, change: float | None = None) -> str:
    ep = _endpoint()
    now = ep.GetMasterVolumeLevelScalar() * 100
    target = _clamp(level if level is not None else now + (change or 0))
    ep.SetMasterVolumeLevelScalar(target / 100, None)
    if target > now:
        ep.SetMute(0, None)
    return f"Volume is now {target}%."


@tool("mute", "Mute, unmute, or toggle the speakers.",
      {"state": S("on|off|toggle", enum=["on", "off", "toggle"])}, ["state"], com_thread=True, group="system_controls")
def mute(state: str) -> str:
    if state not in ("on", "off", "toggle"):
        raise ValueError("state must be 'on', 'off', or 'toggle'.")
    ep = _endpoint()
    on = not ep.GetMute() if state == "toggle" else state == "on"
    ep.SetMute(1 if on else 0, None)
    return "Muted." if on else f"Unmuted, volume {_clamp(ep.GetMasterVolumeLevelScalar() * 100)}%."


# ---------------------------------------------------------------- brightness

def _wmi():
    import win32com.client
    return win32com.client.GetObject("winmgmts:root\\WMI")


@tool("set_brightness", "Set the laptop screen brightness. Give level (0-100) or change "
      "(e.g. -20). External monitors usually can't be controlled this way.",
      {"level": S("Exact brightness 0-100", "number"), "change": S("Relative change in points", "number")},
      com_thread=True, group="system_controls")
def set_brightness(level: float | None = None, change: float | None = None) -> str:
    wmi = _wmi()
    current = list(wmi.InstancesOf("WmiMonitorBrightness"))
    methods = list(wmi.InstancesOf("WmiMonitorBrightnessMethods"))
    if not current or not methods:
        raise RuntimeError("This screen's brightness can't be set from Windows (external monitor?).")
    now = current[0].CurrentBrightness
    target = _clamp(level if level is not None else now + (change or 0))
    # WMI methods need typed in-parameters; a plain dynamic call is rejected
    inp = methods[0].Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
    inp.Properties_.Item("Timeout").Value = 1
    inp.Properties_.Item("Brightness").Value = target
    methods[0].ExecMethod_("WmiSetBrightness", inp)
    return f"Brightness is now {target}%."


# ---------------------------------------------------------------- media

@tool("media", "Control whatever is playing (YouTube, Spotify, ...): play/pause, next, previous, stop.",
      {"action": S("play_pause|next|previous|stop", enum=["play_pause", "next", "previous", "stop"])},
      ["action"], group="system_controls")
def media(action: str) -> str:
    from pynput.keyboard import Key, KeyCode
    from .desktop import kb
    key_map = {
        "play_pause": Key.media_play_pause,
        "next": Key.media_next,
        "previous": Key.media_previous,
        "stop": KeyCode.from_vk(0xB2),  # VK_MEDIA_STOP
    }
    if action not in key_map:
        raise ValueError(f"Unknown media action: {action}")
    key = key_map[action]
    kb.press(key)
    kb.release(key)
    return f"Sent {action.replace('_', '/')}."


# ---------------------------------------------------------------- appearance

PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


@tool("set_dark_mode", "Switch Windows between dark and light mode.",
      {"mode": S("dark|light|toggle", enum=["dark", "light", "toggle"])}, ["mode"], group="system_controls")
def set_dark_mode(mode: str) -> str:
    if mode not in ("dark", "light", "toggle"):
        raise ValueError("mode must be 'dark', 'light', or 'toggle'.")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE, 0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        if mode == "toggle":
            try:
                light_now = winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 1
            except FileNotFoundError:
                light_now = True
            light = not light_now
        else:
            light = mode == "light"
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 1 if light else 0)
    # tell open windows to repaint with the new theme
    HWND_BROADCAST, WM_SETTINGCHANGE = 0xFFFF, 0x001A
    ctypes.windll.user32.SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0,
                                             "ImmersiveColorSet", 2, 1000, None)
    return f"Switched to {'light' if light else 'dark'} mode."


SETTINGS_PAGES = {
    "display": "ms-settings:display", "sound": "ms-settings:sound", "wifi": "ms-settings:network-wifi",
    "bluetooth": "ms-settings:bluetooth", "battery": "ms-settings:batterysaver",
    "notifications": "ms-settings:notifications", "night light": "ms-settings:nightlight",
    "focus": "ms-settings:quiethours", "apps": "ms-settings:appsfeatures",
    "updates": "ms-settings:windowsupdate", "personalization": "ms-settings:personalization",
    "mouse": "ms-settings:mousetouchpad", "privacy": "ms-settings:privacy",
}


@tool("open_settings_page", "Open a Windows Settings page so the user can change something there: "
      + ", ".join(SETTINGS_PAGES) + ".", {"page": S("Page name")}, ["page"], group="system_controls")
def open_settings_page(page: str) -> str:
    import os
    uri = SETTINGS_PAGES.get(page.lower().strip())
    if not uri:
        raise ValueError(f"Unknown page. Options: {', '.join(SETTINGS_PAGES)}")
    os.startfile(uri)
    return f"Opened {page} settings."


# ---------------------------------------------------------------- status and power

@tool("system_status", "Current volume, mute, screen brightness and battery.", com_thread=True, group="system_controls")
def system_status() -> str:
    import psutil
    parts = []
    try:
        ep = _endpoint()
        parts.append(f"volume {_clamp(ep.GetMasterVolumeLevelScalar() * 100)}%"
                     + (" (muted)" if ep.GetMute() else ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        b = list(_wmi().InstancesOf("WmiMonitorBrightness"))
        if b:
            parts.append(f"brightness {b[0].CurrentBrightness}%")
    except Exception:  # noqa: BLE001
        pass
    bat = psutil.sensors_battery()
    if bat:
        state = "charging" if bat.power_plugged else f"{bat.secsleft // 60} min left" if bat.secsleft > 0 else "on battery"
        parts.append(f"battery {bat.percent:.0f}% ({state})")
    return ", ".join(parts) or "No status available."


@tool("lock_screen", "Lock the PC (the user signs back in to continue).", group="system_controls")
def lock_screen() -> str:
    if not ctypes.windll.user32.LockWorkStation():
        raise RuntimeError("Windows refused to lock the workstation.")
    return "Locked."


@tool("power", "Sleep, restart, shut down, or sign out. Always needs the user's yes.",
      {"action": S("sleep|restart|shutdown|sign_out", enum=["sleep", "restart", "shutdown", "sign_out"])},
      ["action"], risk=lambda a: {"sleep": "Put the PC to sleep?", "restart": "Restart the PC now?",
                                  "shutdown": "Shut down the PC now?",
                                  "sign_out": "Sign out of Windows now?"}.get(a.get("action"), "Do that?"),
      group="system_controls")
def power(action: str) -> str:
    if action == "sleep":
        if not ctypes.windll.powrprof.SetSuspendState(0, 0, 0):
            raise RuntimeError("Windows refused to enter sleep mode.")
    else:
        flag = {"restart": "/r", "shutdown": "/s", "sign_out": "/l"}[action]
        args = ["shutdown", flag] + ([] if action == "sign_out" else ["/t", "5"])
        subprocess.run(args, check=True, creationflags=NO_WINDOW)
    return f"{action.replace('_', ' ').title()} started."

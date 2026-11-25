"""Global keys: hold-to-talk and the double-Esc panic.

Injected key events (the agent's own typing) are ignored, so the agent can press
Esc or Ctrl without triggering itself.
"""

from __future__ import annotations

import time
from typing import Callable

from pynput import keyboard


_MODIFIER_ALIASES = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "option": "Alt",
    "shift": "Shift",
    "win": "Win",
    "windows": "Win",
    "super": "Win",
    "meta": "Win",
    "cmd": "Win",
    "command": "Win",
}
_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Win")
_SPECIAL_KEYS = {
    "space": ("Space", False),
    "spacebar": ("Space", False),
    "esc": ("Esc", False),
    "escape": ("Esc", False),
    "tab": ("Tab", False),
    "enter": ("Enter", False),
    "return": ("Enter", False),
    "backspace": ("Backspace", False),
    "back": ("Backspace", False),
    "delete": ("Delete", False),
    "del": ("Delete", False),
    "insert": ("Insert", False),
    "ins": ("Insert", False),
    "home": ("Home", False),
    "end": ("End", False),
    "pageup": ("PageUp", False),
    "pgup": ("PageUp", False),
    "pagedown": ("PageDown", False),
    "pgdn": ("PageDown", False),
    "up": ("Up", False),
    "arrowup": ("Up", False),
    "down": ("Down", False),
    "arrowdown": ("Down", False),
    "left": ("Left", False),
    "arrowleft": ("Left", False),
    "right": ("Right", False),
    "arrowright": ("Right", False),
    "pause": ("Pause", True),
    "break": ("Pause", True),
    "scrolllock": ("ScrollLock", True),
    "scroll_lock": ("ScrollLock", True),
    "printscreen": ("PrintScreen", True),
    "prtsc": ("PrintScreen", True),
    "snapshot": ("PrintScreen", True),
    "`": ("`", False),
    "backquote": ("`", False),
    "grave": ("`", False),
    "tilde": ("`", False),
    "-": ("-", False),
    "minus": ("-", False),
    "=": ("=", False),
    "equal": ("=", False),
    "equals": ("=", False),
    "[": ("[", False),
    "bracketleft": ("[", False),
    "]": ("]", False),
    "bracketright": ("]", False),
    "\\": ("\\", False),
    "backslash": ("\\", False),
    ";": (";", False),
    "semicolon": (";", False),
    "'": ("'", False),
    "quote": ("'", False),
    ",": (",", False),
    "comma": (",", False),
    ".": (".", False),
    "period": (".", False),
    "/": ("/", False),
    "slash": ("/", False),
}


def normalize_hotkey(raw: str, *, allow_double_esc: bool = False) -> str:
    """Validate and canonicalize a global hotkey string (matches Rust parser).

    Returns ``""`` when disabled (empty, ``off``, ``none``, or ``Esc Esc`` when
    ``allow_double_esc=True``). Raises ``ValueError`` for invalid chords.
    """
    trimmed = raw.strip()
    if not trimmed:
        return ""
    lowered = trimmed.lower()
    if lowered in {"none", "off", "disabled"}:
        return ""
    if allow_double_esc and lowered in {
        "esc esc", "escape escape", "double esc", "double-esc", "double_esc",
    }:
        return ""

    mods: set[str] = set()
    main_key: tuple[str, bool] | None = None
    for part in trimmed.split("+"):
        token = part.strip()
        if not token:
            raise ValueError(f"Invalid shortcut {trimmed!r}: empty key segment.")
        low = token.lower()
        if low in _MODIFIER_ALIASES:
            mods.add(_MODIFIER_ALIASES[low])
            continue
        if main_key is not None:
            raise ValueError(f"Invalid shortcut {trimmed!r}: only one main key is allowed.")
        if len(low) == 1 and low.isascii() and low.isalnum():
            main_key = (low.upper(), False)
        elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
            main_key = (f"F{int(low[1:])}", True)
        elif low in _SPECIAL_KEYS:
            main_key = _SPECIAL_KEYS[low]
        else:
            raise ValueError(f"Unsupported key {token!r} in shortcut {trimmed!r}.")

    if main_key is None:
        raise ValueError(f"Invalid shortcut {trimmed!r}: include a main key.")
    key_name, allow_unmodified = main_key
    if not mods and not allow_unmodified:
        raise ValueError(
            f"Shortcut {key_name!r} must include at least one modifier (Ctrl, Alt, Shift, or Win)."
        )
    ordered = [m for m in _MODIFIER_ORDER if m in mods]
    ordered.append(key_name)
    return "+".join(ordered)


def parse_key(name: str):
    n = name.strip().lower()
    if hasattr(keyboard.Key, n):
        return getattr(keyboard.Key, n)
    if len(n) == 1:
        return keyboard.KeyCode.from_char(n)
    raise ValueError(f"Unknown push-to-talk key: {name}")


class Hotkeys:
    def __init__(self, ptt_key: str, panic_window: float, on_ptt_down: Callable[[], None],
                 on_ptt_up: Callable[[], None], on_panic: Callable[[], None]) -> None:
        self.ptt = parse_key(ptt_key)
        self.panic_window = panic_window
        self.on_ptt_down, self.on_ptt_up, self.on_panic = on_ptt_down, on_ptt_up, on_panic
        self._held = False
        self._last_esc = 0.0
        self._listener = keyboard.Listener(on_press=self._press, on_release=self._release)

    def start(self) -> None:
        self._listener.start()

    def stop(self) -> None:
        self._listener.stop()

    def _press(self, key, injected: bool = False) -> None:
        if injected:
            return
        if key == keyboard.Key.esc:
            now = time.monotonic()
            if now - self._last_esc < self.panic_window:
                self._last_esc = 0.0
                self.on_panic()
            else:
                self._last_esc = now
        elif key == self.ptt and not self._held:  # ignore auto-repeat
            self._held = True
            self.on_ptt_down()

    def _release(self, key, injected: bool = False) -> None:
        if not injected and key == self.ptt and self._held:
            self._held = False
            self.on_ptt_up()

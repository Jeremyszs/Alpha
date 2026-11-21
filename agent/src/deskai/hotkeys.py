"""Global keys: hold-to-talk and the double-Esc panic.

Injected key events (the agent's own typing) are ignored, so the agent can press
Esc or Ctrl without triggering itself.
"""

from __future__ import annotations

import time
from typing import Callable

from pynput import keyboard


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

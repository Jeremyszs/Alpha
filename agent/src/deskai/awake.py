"""Windows display-awake guard using SetThreadExecutionState.

Keeps the monitor awake while Deskai is actively executing commands, recording
a workflow, or running a background window watcher, and always releases the
execution state on idle, panic, or process exit.
"""

from __future__ import annotations

import atexit
from contextlib import contextmanager
import ctypes
import logging
import sys
import threading
from typing import Callable, Iterator

log = logging.getLogger("deskai.awake")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

AWAKE_FLAGS = ES_CONTINUOUS | ES_DISPLAY_REQUIRED
IDLE_FLAGS = ES_CONTINUOUS


def _win32_set_execution_state(flags: int) -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags)))
    except Exception:  # noqa: BLE001
        log.debug("SetThreadExecutionState failed", exc_info=True)
        return 0


class DisplayAwakeGuard:
    """Thread-safe, lease-keyed wrapper around SetThreadExecutionState."""

    def __init__(self, setter: Callable[[int], int] | None = None) -> None:
        self._setter = setter or _win32_set_execution_state
        self._lock = threading.Lock()
        self._reasons: set[str] = set()
        self._held = False

    @property
    def active(self) -> bool:
        with self._lock:
            return self._held

    @property
    def reasons(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._reasons)

    def acquire(self, reason: str = "work") -> bool:
        """Hold display-awake for ``reason``. Returns True if OS state transitioned to awake."""
        key = (reason or "work").strip() or "work"
        with self._lock:
            self._reasons.add(key)
            if self._held:
                return False
            self._held = True
        self._setter(AWAKE_FLAGS)
        return True

    def release(self, reason: str = "work") -> bool:
        """Release display-awake for ``reason``. Returns True if OS state transitioned to idle."""
        key = (reason or "work").strip() or "work"
        with self._lock:
            self._reasons.discard(key)
            if not self._held or self._reasons:
                return False
            self._held = False
        self._setter(IDLE_FLAGS)
        return True

    def release_all(self) -> bool:
        """Unconditionally clear all leases and release OS display-awake state."""
        with self._lock:
            was_held = self._held
            self._reasons.clear()
            self._held = False
        if was_held:
            self._setter(IDLE_FLAGS)
        return was_held

    @contextmanager
    def hold(self, reason: str = "work") -> Iterator[None]:
        self.acquire(reason)
        try:
            yield
        finally:
            self.release(reason)


display_awake = DisplayAwakeGuard()
atexit.register(display_awake.release_all)

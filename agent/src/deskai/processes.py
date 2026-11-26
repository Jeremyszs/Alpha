"""Unified Background Process Manager (`ProcessRegistry`).

Tracks all long-running agent-spawned shell processes, active `watch_window`
watchers, and running scheduled workflows in one thread-safe registry.
Exposes live status, elapsed time, scrubbed tail output, and Stop/Kill control
to Settings -> Activity over `bus.py`.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Callable
import uuid

from .safety import redact_secrets

log = logging.getLogger("deskai.processes")

VALID_KINDS = frozenset({"shell", "watcher", "scheduled_workflow", "background"})
VALID_STATUSES = frozenset({"running", "completed", "stopped", "failed"})
TAIL_MAX_LINES = 40
TAIL_LINE_MAX_CHARS = 300
MAX_FINISHED_RETAINED = 30
OUTPUT_BROADCAST_INTERVAL = 0.35


@dataclass
class ManagedProcess:
    id: str
    kind: str
    name: str
    detail: str = ""
    status: str = "running"
    pid: int | None = None
    returncode: int | None = None
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    started_mono: float = field(default_factory=time.monotonic)
    ended_at: str | None = None
    ended_mono: float | None = None
    tail: deque[str] = field(default_factory=lambda: deque(maxlen=TAIL_MAX_LINES))
    _stop_fn: Callable[[], Any] | None = field(default=None, repr=False)

    def elapsed_seconds(self, now_mono: float | None = None) -> float:
        end = self.ended_mono if self.ended_mono is not None else (
            now_mono if now_mono is not None else time.monotonic()
        )
        return max(0.0, round(end - self.started_mono, 1))

    def to_dict(self, now_mono: float | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": redact_secrets(self.name)[:140],
            "detail": redact_secrets(self.detail)[:240],
            "status": self.status,
            "pid": self.pid,
            "returncode": self.returncode,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "elapsed_seconds": self.elapsed_seconds(now_mono),
            "tail": list(self.tail),
            "can_stop": self.status == "running" and self._stop_fn is not None,
        }


class ProcessRegistry:
    """Thread-safe registry for background shell processes, watchers, and scheduled workflows."""

    def __init__(self, *, emit_updates: bool = True) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, ManagedProcess] = {}
        self._emit_updates = emit_updates
        self._last_output_emit = 0.0

    def _broadcast(self, *, force: bool = True) -> None:
        if not self._emit_updates:
            return
        now = time.monotonic()
        if not force and (now - self._last_output_emit) < OUTPUT_BROADCAST_INTERVAL:
            return
        self._last_output_emit = now
        try:
            from .bus import bus
        except Exception:  # noqa: BLE001
            return
        bus.emit("processes", items=self.list_processes())

    def _trim_finished_locked(self) -> None:
        finished = [p for p in self._items.values() if p.status != "running"]
        if len(finished) <= MAX_FINISHED_RETAINED:
            return
        finished.sort(key=lambda p: p.ended_mono or p.started_mono)
        for old in finished[: len(finished) - MAX_FINISHED_RETAINED]:
            self._items.pop(old.id, None)

    def register(
        self,
        kind: str,
        name: str,
        *,
        detail: str = "",
        pid: int | None = None,
        stop_fn: Callable[[], Any] | None = None,
        proc_id: str | None = None,
    ) -> ManagedProcess:
        norm_kind = kind if kind in VALID_KINDS else "background"
        clean_id = (proc_id or f"proc-{uuid.uuid4().hex[:8]}").strip()
        proc = ManagedProcess(
            id=clean_id,
            kind=norm_kind,
            name=(name or norm_kind).strip()[:140],
            detail=(detail or "").strip()[:240],
            pid=pid,
            _stop_fn=stop_fn,
        )
        with self._lock:
            self._items[proc.id] = proc
            self._trim_finished_locked()
        self._broadcast(force=True)
        return proc

    def append_output(self, proc_id: str, text: str) -> None:
        if not proc_id or not text:
            return
        scrubbed = redact_secrets(text)
        lines = [line.rstrip("\r")[:TAIL_LINE_MAX_CHARS] for line in scrubbed.splitlines()]
        lines = [line for line in lines if line]
        if not lines:
            return
        changed = False
        with self._lock:
            proc = self._items.get(proc_id)
            if proc is not None:
                for line in lines:
                    proc.tail.append(line)
                changed = True
        if changed:
            self._broadcast(force=False)

    def finish(
        self,
        proc_id: str,
        status: str = "completed",
        *,
        returncode: int | None = None,
        note: str = "",
    ) -> ManagedProcess | None:
        norm_status = status if status in VALID_STATUSES else "completed"
        with self._lock:
            proc = self._items.get(proc_id)
            if proc is None:
                return None
            if proc.status != "running":
                # Keep first terminal state (e.g., user-initiated "stopped" shouldn't be overwritten by "failed").
                if note:
                    proc.tail.append(redact_secrets(note)[:TAIL_LINE_MAX_CHARS])
                return proc
            proc.status = norm_status
            proc.ended_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            proc.ended_mono = time.monotonic()
            if returncode is not None:
                proc.returncode = returncode
            if note:
                proc.tail.append(redact_secrets(note)[:TAIL_LINE_MAX_CHARS])
            proc._stop_fn = None
            self._trim_finished_locked()
        self._broadcast(force=True)
        return proc

    def stop(self, proc_id: str) -> tuple[bool, str]:
        """Stop/kill a running process by id."""
        stop_fn: Callable[[], Any] | None = None
        proc_name = ""
        with self._lock:
            proc = self._items.get(proc_id)
            if proc is None:
                return False, f"No background process found with id '{proc_id}'."
            proc_name = proc.name
            if proc.status != "running":
                return False, f"“{proc_name}” is already {proc.status}."
            stop_fn = proc._stop_fn
            proc.status = "stopped"
            proc.ended_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            proc.ended_mono = time.monotonic()
            proc.tail.append("Stopped by user.")
            proc._stop_fn = None
            self._trim_finished_locked()

        if stop_fn is not None:
            try:
                stop_fn()
            except Exception as exc:  # noqa: BLE001
                log.warning("stop_fn for %s failed: %s", proc_id, exc)
                self._broadcast(force=True)
                return False, f"Sent stop to “{proc_name}”, but cleanup reported: {exc}"

        self._broadcast(force=True)
        return True, f"Stopped “{proc_name}”."

    def stop_all(self, *, kind: str | None = None) -> int:
        with self._lock:
            targets = [
                p.id for p in self._items.values()
                if p.status == "running" and (kind is None or p.kind == kind)
            ]
        stopped = 0
        for pid in targets:
            ok, _ = self.stop(pid)
            if ok:
                stopped += 1
        return stopped

    def clear_finished(self) -> int:
        with self._lock:
            finished_ids = [p.id for p in self._items.values() if p.status != "running"]
            for pid in finished_ids:
                self._items.pop(pid, None)
        if finished_ids:
            self._broadcast(force=True)
        return len(finished_ids)

    def get(self, proc_id: str) -> ManagedProcess | None:
        with self._lock:
            return self._items.get(proc_id)

    def list_processes(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        now_mono = time.monotonic()
        with self._lock:
            procs = list(self._items.values())
            if active_only:
                procs = [p for p in procs if p.status == "running"]
            procs.sort(key=lambda p: (0 if p.status == "running" else 1, -p.started_mono))
            return [p.to_dict(now_mono) for p in procs]


registry = ProcessRegistry()

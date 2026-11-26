"""Live window / screen watcher with zero-LLM local polling.

Polls a target window completely locally (0 LLM tokens):
- ``text_match``: inspects the window title and UI Automation text on ``COM_POOL``
  for an expected substring or regex.
- ``stabilize``: captures a lightweight downscaled snapshot of the target window
  every N seconds, computes a 64-bit perceptual dHash + normalized grayscale pixel
  diff, and fires once the window stops changing for K consecutive polls (~16s).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import re
import time
import uuid
from typing import Any, Awaitable, Callable

import mss
from PIL import Image, ImageChops, ImageStat
import win32gui

from ..awake import display_awake
from ..bus import bus
from ..processes import registry as process_registry
from . import desktop, uia
from .base import COM_POOL, Result, S, tool

log = logging.getLogger("deskai.watcher")

DEFAULT_POLL_SECONDS = 4.0
DEFAULT_TIMEOUT_MINUTES = 60.0
DEFAULT_STABLE_SECONDS = 16.0  # ~4 consecutive 4s polls
STABLE_HASH_THRESHOLD = 2      # max 64-bit dHash Hamming distance to count as unchanged
STABLE_DIFF_THRESHOLD = 0.005  # max mean normalized pixel diff [0..1] to count as unchanged
MAX_UIA_NODES = 400
MAX_UIA_TEXT_CHARS = 12_000


def compute_dhash(img: Image.Image, hash_size: int = 8) -> int:
    """Compute a lightweight 64-bit difference hash (dHash) of an image."""
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
    px = gray.tobytes()
    bits = 0
    for row in range(hash_size):
        off = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if px[off + col] > px[off + col + 1] else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def frame_diff_ratio(img_a: Image.Image, img_b: Image.Image) -> float:
    """Normalized mean absolute pixel difference in [0.0, 1.0] on a 64x36 grayscale thumb."""
    a = img_a.convert("L").resize((64, 36), Image.Resampling.BILINEAR)
    b = img_b.convert("L").resize((64, 36), Image.Resampling.BILINEAR)
    diff = ImageChops.difference(a, b)
    mean = ImageStat.Stat(diff).mean[0]
    return float(mean) / 255.0


def frames_unchanged(
    prev_img: Image.Image,
    prev_hash: int,
    curr_img: Image.Image,
    curr_hash: int,
    *,
    hash_threshold: int = STABLE_HASH_THRESHOLD,
    diff_threshold: float = STABLE_DIFF_THRESHOLD,
) -> bool:
    return (
        hamming_distance(prev_hash, curr_hash) <= hash_threshold
        and frame_diff_ratio(prev_img, curr_img) <= diff_threshold
    )


def _compile_condition(condition: str) -> re.Pattern[str]:
    raw = (condition or "").strip()
    if len(raw) >= 3 and raw.startswith("/") and raw.endswith("/"):
        pattern = raw[1:-1]
    else:
        pattern = raw
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error:
        return re.compile(re.escape(raw), re.IGNORECASE)


def _is_window_open(hwnd: int) -> bool:
    try:
        return bool(win32gui.IsWindow(hwnd))
    except Exception:  # noqa: BLE001
        return False


def _window_title(hwnd: int) -> str:
    try:
        return str(win32gui.GetWindowText(hwnd) or "")
    except Exception:  # noqa: BLE001
        return ""


def _collect_window_text_com(hwnd: int) -> str:
    """Collect window title + visible UIA text/values (MUST run on COM_POOL)."""
    parts: list[str] = []
    title = _window_title(hwnd).strip()
    if title:
        parts.append(title)
    total = len(title)
    try:
        win = uia._desktop().window(handle=hwnd)
        for idx, el in enumerate(win.descendants()):
            if idx >= MAX_UIA_NODES or total >= MAX_UIA_TEXT_CHARS:
                break
            try:
                info = el.element_info
                name = (info.name or "").strip()
                if name:
                    parts.append(name)
                    total += len(name) + 1
                ctype = info.control_type or ""
                if ctype in {"Edit", "Document", "Text", "ProgressBar", "StatusBar", "ComboBox"}:
                    try:
                        val = str(el.get_value() or "").strip()
                    except Exception:  # noqa: BLE001
                        val = ""
                    if val and val != name:
                        parts.append(val)
                        total += len(val) + 1
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        log.debug("UIA text inspection fell back to window title for hwnd=%s", hwnd, exc_info=True)
    return "\n".join(parts)[:MAX_UIA_TEXT_CHARS]


def _capture_window_snapshot(hwnd: int) -> Image.Image | None:
    """Capture a lightweight downscaled RGB snapshot of the target window rect."""
    try:
        if win32gui.IsIconic(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return None
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    except Exception:  # noqa: BLE001
        return None
    w, h = int(right - left), int(bottom - top)
    if w < 8 or h < 8:
        return None
    with mss.mss() as sct:
        virt = sct.monitors[0]
        v_left = int(virt["left"])
        v_top = int(virt["top"])
        v_right = v_left + int(virt["width"])
        v_bottom = v_top + int(virt["height"])
        cl = max(v_left, int(left))
        ct = max(v_top, int(top))
        cr = min(v_right, int(right))
        cb = min(v_bottom, int(bottom))
        if cr - cl < 8 or cb - ct < 8:
            return None
        shot = sct.grab({"left": cl, "top": ct, "width": cr - cl, "height": cb - ct})
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    if img.width > 160 or img.height > 90:
        img = img.resize((min(160, img.width), min(90, img.height)), Image.Resampling.BILINEAR)
    return img


def _resolve_target_window(window: str) -> tuple[int, str]:
    q = (window or "").strip()
    if not q or q.lower() in {"active", "current", "this", "foreground", "this window"}:
        hwnd = int(win32gui.GetForegroundWindow() or 0)
        if not hwnd:
            raise LookupError("No active foreground window found to watch.")
        return hwnd, _window_title(hwnd) or "current window"
    hwnd = int(desktop.find_window(q))
    return hwnd, _window_title(hwnd) or q


@dataclass
class _WatchJob:
    id: str
    window_query: str
    hwnd: int
    window_title: str
    condition: str
    mode: str
    poll_seconds: float
    timeout_minutes: float
    required_stable: int
    started_at: float
    task: asyncio.Task[None] | None = None
    polls: int = 0
    stable_streak: int = 0

    def short_label(self) -> str:
        title = self.window_title.strip() or self.window_query or "window"
        if len(title) > 26:
            title = title[:25].rstrip() + "…"
        return f"Watching {title}"


class WindowWatcher:
    """Manages active local-only background window watches."""

    def __init__(self) -> None:
        self._jobs: dict[str, _WatchJob] = {}
        self.on_event: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None

    @property
    def active(self) -> bool:
        return bool(self._jobs)

    @property
    def active_jobs(self) -> list[_WatchJob]:
        return list(self._jobs.values())

    def _emit_status(self) -> None:
        jobs = list(self._jobs.values())
        if not jobs:
            display_awake.release("watcher")
            bus.watching(False, count=0, label="", mode="")
            return
        display_awake.acquire("watcher")
        if len(jobs) == 1:
            label = jobs[0].short_label()
            mode = jobs[0].mode
        else:
            label = f"Watching {len(jobs)} windows"
            mode = jobs[0].mode
        bus.watching(True, count=len(jobs), label=label, mode=mode)

    async def _notify(self, event: dict[str, Any]) -> None:
        cb = self.on_event
        if cb is not None:
            try:
                out = cb(event)
                if asyncio.iscoroutine(out):
                    await out
                return
            except Exception:  # noqa: BLE001
                log.exception("watcher on_event callback failed")
        bus.notification(event.get("title", "Window watch"), event.get("detail", ""), kind="watch")

    def start_watch(
        self,
        window: str,
        condition: str = "",
        *,
        mode: str = "stabilize",
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        timeout_minutes: float = DEFAULT_TIMEOUT_MINUTES,
        stable_polls: int | None = None,
    ) -> _WatchJob:
        norm_mode = (mode or "stabilize").strip().lower()
        if norm_mode not in {"stabilize", "text_match"}:
            raise ValueError(f"Unsupported watch mode '{mode}'. Use 'stabilize' or 'text_match'.")
        cond = (condition or "").strip()
        if norm_mode == "text_match" and not cond:
            raise ValueError("text_match mode requires a non-empty condition (text or regex).")

        poll_s = max(0.02, min(float(poll_seconds), 300.0))
        timeout_m = max(0.005, min(float(timeout_minutes), 1440.0))
        if stable_polls is not None:
            req_stable = max(1, int(stable_polls))
        else:
            req_stable = max(2, round(DEFAULT_STABLE_SECONDS / poll_s))

        hwnd, title = _resolve_target_window(window)

        # Replace any existing watch on the same hwnd to avoid duplicate announcements.
        for existing in list(self._jobs.values()):
            if existing.hwnd == hwnd:
                self._cancel_job(existing.id)

        job = _WatchJob(
            id=uuid.uuid4().hex[:8],
            window_query=window or title,
            hwnd=hwnd,
            window_title=title,
            condition=cond,
            mode=norm_mode,
            poll_seconds=poll_s,
            timeout_minutes=timeout_m,
            required_stable=req_stable,
            started_at=time.monotonic(),
        )
        self._jobs[job.id] = job
        proc_id = f"watch-{job.id}"
        cond_detail = f"{norm_mode}: {cond}" if cond else f"{norm_mode} (every {poll_s:g}s)"
        process_registry.register(
            "watcher",
            job.short_label(),
            detail=cond_detail,
            stop_fn=lambda jid=job.id: self.stop(jid),
            proc_id=proc_id,
        )
        process_registry.append_output(
            proc_id,
            f"Watching '{title}' ({cond_detail}, timeout {timeout_m:g}m).",
        )
        job.task = asyncio.create_task(self._run_job(job), name=f"watcher-{job.id}")
        self._emit_status()
        log.info(
            "started watch %s on %r (hwnd=%s, mode=%s, poll=%.2fs, timeout=%.2fm)",
            job.id, title, hwnd, norm_mode, poll_s, timeout_m,
        )
        return job

    def _cancel_job(self, job_id: str) -> _WatchJob | None:
        job = self._jobs.pop(job_id, None)
        if job is None:
            return None
        if job.task is not None and not job.task.done():
            job.task.cancel()
        process_registry.finish(f"watch-{job_id}", "stopped", note="Watcher stopped.")
        return job

    def stop(self, window: str = "") -> list[_WatchJob]:
        """Stop matching watches, or all watches if window is empty."""
        q = (window or "").strip().lower()
        removed: list[_WatchJob] = []
        for job_id, job in list(self._jobs.items()):
            if (
                not q
                or q == job.id.lower()
                or q in job.window_title.lower()
                or q in job.window_query.lower()
            ):
                cancelled = self._cancel_job(job_id)
                if cancelled is not None:
                    removed.append(cancelled)
        self._emit_status()
        return removed

    def stop_all(self, *, reason: str = "user") -> int:
        count = len(self._jobs)
        for job_id in list(self._jobs):
            self._cancel_job(job_id)
        self._emit_status()
        if count:
            log.info("stopped %d active watch(es) (reason=%s)", count, reason)
        return count

    async def _run_job(self, job: _WatchJob) -> None:
        loop = asyncio.get_running_loop()
        proc_id = f"watch-{job.id}"
        deadline = job.started_at + (job.timeout_minutes * 60.0)
        pattern = _compile_condition(job.condition) if job.mode == "text_match" else None
        prev_img: Image.Image | None = None
        prev_hash: int | None = None

        try:
            while True:
                if not _is_window_open(job.hwnd):
                    self._jobs.pop(job.id, None)
                    self._emit_status()
                    detail = f"{job.window_title} closed while I was watching it."
                    process_registry.finish(proc_id, "completed", note=detail)
                    await self._notify({
                        "status": "closed",
                        "id": job.id,
                        "window": job.window_title,
                        "condition": job.condition,
                        "mode": job.mode,
                        "title": "Watch ended",
                        "detail": detail,
                        "spoken": detail,
                    })
                    return

                job.polls += 1

                if job.mode == "text_match":
                    assert pattern is not None
                    text = await loop.run_in_executor(COM_POOL, _collect_window_text_com, job.hwnd)
                    m = await asyncio.to_thread(pattern.search, text or "")
                    if m is not None:
                        matched = m.group(0).strip()
                        self._jobs.pop(job.id, None)
                        self._emit_status()
                        detail = f"{job.window_title} matched “{matched}”."
                        process_registry.finish(proc_id, "completed", note=detail)
                        spoken = f"Heads up: {job.window_title} now shows {matched}."
                        await self._notify({
                            "status": "matched",
                            "id": job.id,
                            "window": job.window_title,
                            "condition": job.condition,
                            "matched": matched,
                            "mode": job.mode,
                            "title": "Watch matched",
                            "detail": detail,
                            "spoken": spoken,
                        })
                        return
                else:
                    snap = await asyncio.to_thread(_capture_window_snapshot, job.hwnd)
                    if snap is not None:
                        curr_hash = compute_dhash(snap)
                        if prev_img is not None and prev_hash is not None:
                            if frames_unchanged(prev_img, prev_hash, snap, curr_hash):
                                job.stable_streak += 1
                            else:
                                job.stable_streak = 0
                        prev_img = snap
                        prev_hash = curr_hash
                        if job.stable_streak >= job.required_stable:
                            self._jobs.pop(job.id, None)
                            self._emit_status()
                            cond_note = f" ({job.condition})" if job.condition else ""
                            detail = f"{job.window_title} has stabilized{cond_note}."
                            process_registry.finish(proc_id, "completed", note=detail)
                            spoken = (
                                f"{job.window_title} looks done — {job.condition}."
                                if job.condition
                                else f"{job.window_title} has stopped changing and looks finished."
                            )
                            await self._notify({
                                "status": "stabilized",
                                "id": job.id,
                                "window": job.window_title,
                                "condition": job.condition,
                                "mode": job.mode,
                                "title": "Window finished",
                                "detail": detail,
                                "spoken": spoken,
                            })
                            return

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._jobs.pop(job.id, None)
                    self._emit_status()
                    mins = round(job.timeout_minutes, 1)
                    mins_str = f"{int(mins)}" if mins == int(mins) else f"{mins}"
                    detail = f"Timed out watching {job.window_title} after {mins_str} minute(s)."
                    process_registry.finish(proc_id, "completed", note=detail)
                    spoken = f"I stopped watching {job.window_title} because it timed out."
                    await self._notify({
                        "status": "timeout",
                        "id": job.id,
                        "window": job.window_title,
                        "condition": job.condition,
                        "mode": job.mode,
                        "title": "Watch timed out",
                        "detail": detail,
                        "spoken": spoken,
                    })
                    return

                await asyncio.sleep(min(job.poll_seconds, remaining))
        except asyncio.CancelledError:
            self._jobs.pop(job.id, None)
            self._emit_status()
            process_registry.finish(proc_id, "stopped", note="Watcher cancelled.")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("watch %s failed", job.id)
            self._jobs.pop(job.id, None)
            self._emit_status()
            detail = f"Stopped watching {job.window_title}: {exc}"
            process_registry.finish(proc_id, "failed", note=detail)
            await self._notify({
                "status": "error",
                "id": job.id,
                "window": job.window_title,
                "condition": job.condition,
                "mode": job.mode,
                "title": "Watch error",
                "detail": detail,
                "spoken": f"I had to stop watching {job.window_title} because of an error.",
            })


watcher = WindowWatcher()


@tool(
    "watch_window",
    "Watch a window in the background with zero LLM polling and notify the user by voice and "
    "Dynamic Island when a condition is met. Use mode='text_match' to wait for specific text or "
    "regex in the window's UIA text/title (e.g. 'Build succeeded', '100%'), or mode='stabilize' "
    "to detect when the window stops changing (e.g. a render, download, or progress bar finishes).",
    {
        "window": S("Target window title or app name, or 'active' for the current foreground window"),
        "condition": S("Text/regex to match in text_match mode, or short description of what you are waiting for in stabilize mode"),
        "mode": S("Polling mode: 'stabilize' (visual stop-changing detection) or 'text_match' (UIA text/title match)",
                  enum=["stabilize", "text_match"]),
        "poll_seconds": S("Seconds between local checks (default 4)", "number"),
        "timeout_minutes": S("Maximum minutes to watch before timing out (default 60)", "number"),
    },
    ["window"],
    rung=2,
    group="learning",
)
async def watch_window(
    window: str,
    condition: str = "",
    mode: str = "stabilize",
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    timeout_minutes: float = DEFAULT_TIMEOUT_MINUTES,
) -> Result:
    job = watcher.start_watch(
        window=window,
        condition=condition,
        mode=mode,
        poll_seconds=poll_seconds,
        timeout_minutes=timeout_minutes,
    )
    if job.mode == "text_match":
        desc = f"Watching '{job.window_title}' for text matching '{job.condition}'"
    else:
        stable_s = round(job.required_stable * job.poll_seconds)
        cond_part = f" ({job.condition})" if job.condition else ""
        desc = f"Watching '{job.window_title}'{cond_part} until it stabilizes for ~{stable_s}s"
    return Result(
        f"{desc} (checking every {job.poll_seconds:g}s, timeout {job.timeout_minutes:g}m, id={job.id}). "
        "Say 'stop watching' or press Esc twice to cancel.",
        untrusted=True,
    )


@tool(
    "stop_watching",
    "Stop active background window watcher(s). Pass a window name/id to stop one, or leave empty to stop all.",
    {
        "window": S("Optional window title, app name, or watch id to stop; leave empty to stop all watches"),
    },
    [],
    rung=1,
    group="learning",
)
async def stop_watching(window: str = "") -> str:
    stopped = watcher.stop(window)
    if not stopped:
        return "No active window watcher was running." if not window else f"No active watcher matched '{window}'."
    if len(stopped) == 1:
        return f"Stopped watching '{stopped[0].window_title}'."
    names = ", ".join(j.window_title for j in stopped)
    return f"Stopped {len(stopped)} watchers ({names})."

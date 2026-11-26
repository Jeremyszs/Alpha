"""Microphone capture: push-to-talk clips, hands-free clips that end on a pause,
and voice-activity segments for the wake word."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from typing import Callable

import numpy as np
import sounddevice as sd

log = logging.getLogger("deskai.recorder")

RATE = 16_000
BLOCK = 480  # 30 ms
PAUSE_BLOCKS = 45  # ~1.35 s of quiet ends a background VAD segment (wake word / confirm)
COMMAND_PAUSE_SECONDS = 3.0  # 3.0 s of silence ends an active hands-free command
SUSTAIN = 0.5  # once speaking, only a level below half the start threshold counts as quiet
MAX_SECONDS = 15
COMMAND_MAX_SECONDS = 60.0  # safety cap for a single hands-free command
TRAILING_SILENCE_BLOCKS = 10  # ~0.3 s of trailing padding kept when trimming long silence


class Recorder:
    """One always-open input stream. It keeps the last second of audio, so a clip
    started late (barge-in) still has its first word."""

    def __init__(self, on_level: Callable[[float], None] | None = None,
                 device: int | None = None) -> None:
        self.on_level = on_level
        self.device = device
        # called from the audio thread with each block's RMS (barge-in detection)
        self.on_block: Callable[[float], None] | None = None
        self._lock = threading.Lock()
        self._stream_lock = threading.Lock()
        self._recording = False
        self._frames: list[np.ndarray] = []
        self._ring: deque[np.ndarray] = deque(maxlen=int(RATE / BLOCK))  # last ~1 s
        self._segments: queue.Queue[np.ndarray] = queue.Queue(maxsize=4)
        self._stream: sd.InputStream | None = None
        self._last_level_emit = 0.0
        self.noise = 0.004  # running estimate of the room's noise floor
        # hands-free clip state
        self._auto_done: Callable[[np.ndarray], None] | None = None
        self._quiet = 0
        self._auto_pause_blocks = max(1, int(round(COMMAND_PAUSE_SECONDS * RATE / BLOCK)))
        self._auto_max_seconds = COMMAND_MAX_SECONDS
        self._auto_require_speech = False
        self._auto_heard_speech = False
        # wake-word VAD state
        self.vad_enabled = False
        self._speech: list[np.ndarray] = []
        self._in_speech = False
        self._silent_blocks = 0

    def _open_locked(self) -> None:
        if self._stream is None:
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                          blocksize=BLOCK, callback=self._callback,
                                          device=self.device)
            self._stream.start()

    def open(self) -> None:
        with self._stream_lock:
            self._open_locked()

    def close(self) -> None:
        with self._stream_lock:
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
                self._stream = None

    def speaking_threshold(self) -> float:
        return max(0.008, self.noise * 3.5)

    def _callback(self, indata, frames, time_info, status) -> None:  # audio thread
        # An exception escaping a PortAudio callback stops the whole stream, which
        # is a mic that silently goes deaf. Log it and keep the stream alive.
        try:
            self._process(indata)
        except Exception:
            log.exception("audio callback error (stream kept alive)")

    def ensure_open(self) -> bool:
        """Reopen the input stream if it died. Returns True when it had to."""
        with self._stream_lock:
            s = self._stream
            if s is not None and s.active:
                return False
            log.warning("microphone stream was not active; reopening")
            try:
                if s is not None:
                    s.close()
            except Exception:
                pass
            self._stream = None
            self._open_locked()
            return True

    def _process(self, indata) -> None:
        block = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(block * block)) + 1e-9)
        start_level = self.speaking_threshold()
        loud = rms > start_level
        # hysteresis: mid-sentence dips and soft syllables must not end the clip
        voiced = rms > start_level * SUSTAIN
        finished: np.ndarray | None = None
        done: Callable[[np.ndarray], None] | None = None
        with self._lock:
            self._ring.append(block)
            if self._recording:
                self._frames.append(block)
                if self._auto_done is not None:
                    if not self._auto_heard_speech:
                        if loud:
                            self._auto_heard_speech = True
                            self._quiet = 0
                        else:
                            self._quiet += 1
                    else:
                        self._quiet = 0 if voiced else self._quiet + 1
                    too_long = len(self._frames) * BLOCK >= int(RATE * self._auto_max_seconds)
                    if self._quiet >= self._auto_pause_blocks or too_long:
                        if self._auto_require_speech and not self._auto_heard_speech:
                            finished = np.zeros(0, dtype=np.float32)
                        else:
                            trim = (
                                self._quiet - TRAILING_SILENCE_BLOCKS
                                if self._quiet > TRAILING_SILENCE_BLOCKS and len(self._frames) > self._quiet
                                else 0
                            )
                            frames = self._frames[:-trim] if trim > 0 else self._frames
                            finished = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
                        done, self._auto_done = self._auto_done, None
                        self._recording = False
                        self._frames = []
                        self._quiet = 0
                        self._auto_heard_speech = False
            else:
                if not loud and not self._in_speech:
                    self.noise = 0.98 * self.noise + 0.02 * rms
                if self.vad_enabled:
                    self._vad(block, loud, voiced)
        if finished is not None and done is not None:
            done(finished)
        now = time.monotonic()
        if self.on_level and (self._recording or self._in_speech) and now - self._last_level_emit > 0.05:
            self._last_level_emit = now
            self.on_level(min(1.0, rms * 12))
        if self.on_block:
            self.on_block(rms)

    def _vad(self, block: np.ndarray, loud: bool, voiced: bool) -> None:
        if not self._in_speech:
            if loud:
                self._in_speech = True
                self._speech = list(self._ring)[-10:]  # 300 ms of lead-in
                self._silent_blocks = 0
            return
        self._speech.append(block)
        self._silent_blocks = 0 if voiced else self._silent_blocks + 1
        too_long = len(self._speech) * BLOCK > RATE * MAX_SECONDS
        if self._silent_blocks > PAUSE_BLOCKS or too_long:
            clip = np.concatenate(self._speech)
            self._in_speech = False
            self._speech = []
            if len(clip) > RATE * 0.4:
                try:
                    self._segments.put_nowait(clip)
                except queue.Full:
                    try:
                        self._segments.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        self._segments.put_nowait(clip)
                    except queue.Full:
                        pass

    # -- push to talk -------------------------------------------------------
    def start(self) -> None:
        self.open()
        with self._lock:
            self._auto_done = None
            self._frames = []
            self._in_speech = False
            self._speech = []
            self._silent_blocks = 0
            self._recording = True

    def stop(self) -> np.ndarray:
        with self._lock:
            self._recording = False
            self._auto_done = None
            self._quiet = 0
            self._auto_heard_speech = False
            frames, self._frames = self._frames, []
        return np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)

    # -- hands-free clip (wake word follow-up & barge-in) ---------------------
    def start_auto(
        self,
        on_done: Callable[[np.ndarray], None],
        preroll: float = 0.6,
        *,
        pause_seconds: float = COMMAND_PAUSE_SECONDS,
        max_seconds: float = COMMAND_MAX_SECONDS,
        require_speech: bool = False,
    ) -> None:
        """Record from `preroll` seconds ago until `pause_seconds` of silence,
        then call on_done(audio) from the audio thread."""
        self.open()
        keep = max(0, int(preroll * RATE / BLOCK))
        with self._lock:
            self._frames = list(self._ring)[-keep:] if keep > 0 else []
            self._quiet = 0
            self._auto_pause_blocks = max(1, int(round(pause_seconds * RATE / BLOCK)))
            self._auto_max_seconds = max_seconds
            self._auto_require_speech = require_speech
            self._auto_heard_speech = not require_speech
            self._auto_done = on_done
            self._in_speech = False
            self._speech = []
            self._silent_blocks = 0
            self._recording = True

    @property
    def recording(self) -> bool:
        return self._recording

    # -- voice activity -----------------------------------------------------
    def next_segment(self, timeout: float | None = None) -> np.ndarray | None:
        """Block until a speech segment ends (VAD must be enabled)."""
        try:
            return self._segments.get(timeout=timeout)
        except queue.Empty:
            return None

    def clear_segments(self) -> None:
        with self._lock:
            while not self._segments.empty():
                try:
                    self._segments.get_nowait()
                except queue.Empty:
                    break
            self._in_speech = False
            self._speech = []
            self._silent_blocks = 0

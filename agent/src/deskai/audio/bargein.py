"""Barge-in: stop talking when the user starts speaking.

The mic also hears Deskai's own voice coming out of the speakers. Deskai knows
exactly what it is playing, so this keeps a running estimate of how loud that
echo arrives at the mic (echo gain, mic level / output level). The user is
talking when the mic is clearly louder than the echo explains for about a
quarter of a second.

No echo cancellation is needed. With headphones the echo gain learns itself
down to almost nothing, which makes interrupting easier still.
"""

from __future__ import annotations

from typing import Callable, Protocol

HITS_NEEDED = 8  # 8 x 30 ms blocks ≈ 240 ms of speech above the echo
WARMUP_BLOCKS = 25  # first ~0.75 s of audible output: calibrate, never interrupt
REFERENCE_WINDOW = 0.25  # seconds of output to compare against (covers output latency)


class _Speaker(Protocol):
    def recent_level(self, window: float = ...) -> float | None: ...


class BargeIn:
    def __init__(self, speaker: _Speaker, threshold: Callable[[], float],
                 allowed: Callable[[], bool], on_trigger: Callable[[], None],
                 sensitivity: float = 2.0) -> None:
        self.speaker = speaker
        self.threshold = threshold  # the room's speech threshold (noise-floor based)
        self.allowed = allowed
        self.on_trigger = on_trigger
        self.sensitivity = sensitivity  # how far above the echo counts as the user
        self.gain = 0.3
        self.hits = 0
        self.warm = 0  # blocks of audible output seen so far

    def feed(self, mic_rms: float) -> None:
        """Called from the audio thread for every 30 ms mic block."""
        if not self.allowed():
            self.hits = 0
            return
        out = self.speaker.recent_level(REFERENCE_WINDOW)
        if out is None or out < 0.005:  # nothing audible playing, nothing to interrupt
            self.hits = 0
            return
        ratio = min(mic_rms / out, 4.0)

        if self.warm < WARMUP_BLOCKS:
            # calibrating on the first words Deskai says (usually "On it."):
            # follow the echo freely and don't interrupt yet
            self.warm += 1
            self._learn(ratio, rate=0.6)
            return

        limit = self.gain * out * self.sensitivity + self.threshold()
        if mic_rms > limit:
            self.hits += 1
            if self.hits >= HITS_NEEDED:
                self.hits = 0
                self.on_trigger()
            return
        self.hits = max(0, self.hits - 1)
        # readings well above the estimate are probably the user: don't learn from them
        if self.hits == 0 and ratio < self.gain * 1.4:
            self._learn(ratio, rate=0.08)

    def _learn(self, ratio: float, rate: float) -> None:
        """Stochastic 90th-percentile step: settles on the level the echo stays
        under nearly all the time."""
        step = rate * max(self.gain, 0.02)
        self.gain = max(0.0, self.gain + step * (0.9 if ratio > self.gain else -0.1))

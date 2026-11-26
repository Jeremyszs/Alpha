"""Lightweight synthesized sound cues (earcons) for voice-first feedback.

All cues are short (<100ms) float32 mono waveforms synthesized with NumPy using
smooth cosine/exponential envelopes to avoid clicks. Playback runs on a
dedicated non-blocking worker with a private sounddevice OutputStream so it
never blocks the asyncio loop or disturbs TTS/recorder streams, and cancels
immediately on panic.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable

import numpy as np

from .. import config as _config

log = logging.getLogger("deskai.cues")

SAMPLE_RATE = 24_000
BLOCK_FRAMES = 480  # 20ms playback chunks for near-instant cancellation

VALID_MODES = ("subtle", "minimal", "off")
CUE_NAMES = ("listen_start", "confirm", "done", "error", "panic")
MINIMAL_CUES = frozenset({"confirm", "error", "panic"})


def normalize_mode(raw: str | None) -> str:
    val = (raw or "subtle").strip().lower()
    return val if val in VALID_MODES else "subtle"


def normalize_volume(raw: float | str | None, default: float = 0.35) -> float:
    try:
        val = float(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        val = default
    return max(0.0, min(1.0, val))


def _tone(
    freqs: tuple[float, ...],
    duration_s: float,
    *,
    sample_rate: int = SAMPLE_RATE,
    harmonic: float = 0.18,
    attack_s: float = 0.005,
    decay_k: float = 5.5,
) -> np.ndarray:
    """Generate a smooth single- or two-segment harmonic sine tone (<100ms)."""
    n = max(1, int(round(duration_s * sample_rate)))
    t = np.linspace(0.0, duration_s, n, endpoint=False, dtype=np.float32)

    if len(freqs) == 1:
        phase = 2.0 * np.pi * freqs[0] * t
    else:
        # Smooth frequency glide between start and end frequency.
        f0, f1 = freqs[0], freqs[-1]
        inst_f = f0 + (f1 - f0) * (t / max(duration_s, 1e-6))
        phase = 2.0 * np.pi * np.cumsum(inst_f) / sample_rate

    wave = np.sin(phase)
    if harmonic > 0.0:
        wave = wave + harmonic * np.sin(2.0 * phase)

    # Smooth cosine attack + exponential release + short tail fade to zero.
    env = np.exp(-decay_k * (t / max(duration_s, 1e-6))).astype(np.float32)
    attack_n = min(n, max(1, int(round(attack_s * sample_rate))))
    if attack_n > 1:
        env[:attack_n] *= 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, attack_n, dtype=np.float32)))
    tail_n = min(n, max(1, int(round(0.006 * sample_rate))))
    if tail_n > 1:
        env[-tail_n:] *= 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, tail_n, dtype=np.float32)))

    out = (wave * env).astype(np.float32)
    peak = float(np.max(np.abs(out))) if out.size else 1.0
    if peak > 0.0:
        out = out / peak
    return out


def synthesize_cue(name: str, *, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Synthesize a normalized float32 mono earcon waveform (<100ms)."""
    if name == "listen_start":
        # Crisp upward soft ping (~65ms)
        return _tone((587.33, 880.0), 0.065, sample_rate=sample_rate, harmonic=0.16, decay_k=4.8)
    if name == "confirm":
        # Warm two-note inquisitive chime (~90ms total)
        a = _tone((523.25,), 0.042, sample_rate=sample_rate, harmonic=0.20, decay_k=4.0)
        gap = np.zeros(int(round(0.006 * sample_rate)), dtype=np.float32)
        b = _tone((659.25,), 0.042, sample_rate=sample_rate, harmonic=0.18, decay_k=4.5)
        return np.concatenate([a, gap, b])
    if name == "done":
        # Gentle resolved fifth chime (~85ms total)
        a = _tone((659.25,), 0.038, sample_rate=sample_rate, harmonic=0.15, decay_k=4.2)
        gap = np.zeros(int(round(0.005 * sample_rate)), dtype=np.float32)
        b = _tone((880.0,), 0.042, sample_rate=sample_rate, harmonic=0.15, decay_k=5.0)
        return np.concatenate([a, gap, b])
    if name == "error":
        # Muted descending double-tone (~88ms total)
        a = _tone((349.23, 311.13), 0.040, sample_rate=sample_rate, harmonic=0.22, decay_k=4.8)
        gap = np.zeros(int(round(0.006 * sample_rate)), dtype=np.float32)
        b = _tone((261.63, 220.0), 0.042, sample_rate=sample_rate, harmonic=0.22, decay_k=5.2)
        return np.concatenate([a, gap, b])
    if name == "panic":
        # Short dampened stop cue (~55ms)
        return _tone((246.94, 146.83), 0.055, sample_rate=sample_rate, harmonic=0.25, decay_k=6.5)
    raise ValueError(f"Unknown sound cue: {name!r}")


class SoundCues:
    """Non-blocking earcon player with mode filtering and instant cancellation."""

    def __init__(
        self,
        *,
        mode: str | None = None,
        volume: float | None = None,
        sample_rate: int = SAMPLE_RATE,
        player: Callable[[np.ndarray, int, threading.Event], None] | None = None,
    ) -> None:
        cfg = getattr(_config, "settings", None)
        self.mode = normalize_mode(mode if mode is not None else getattr(cfg, "sound_cues", "subtle"))
        self.volume = normalize_volume(volume if volume is not None else getattr(cfg, "sound_volume", 0.35))
        self.sample_rate = sample_rate
        self._player = player or self._play_sounddevice
        self._cache: dict[str, np.ndarray] = {}
        self._lock = threading.Lock()
        self._cancel: threading.Event | None = None
        self._gen = 0

    def set_config(self, *, mode: str | None = None, volume: float | None = None) -> None:
        with self._lock:
            if mode is not None:
                self.mode = normalize_mode(mode)
            if volume is not None:
                self.volume = normalize_volume(volume)

    def should_play(self, name: str, *, mode: str | None = None, force: bool = False) -> bool:
        if name not in CUE_NAMES:
            return False
        if force:
            return True
        active_mode = normalize_mode(mode if mode is not None else self.mode)
        if active_mode == "off":
            return False
        if active_mode == "minimal":
            return name in MINIMAL_CUES
        return True

    def waveform(self, name: str) -> np.ndarray:
        buf = self._cache.get(name)
        if buf is None:
            buf = synthesize_cue(name, sample_rate=self.sample_rate)
            self._cache[name] = buf
        return buf

    def stop(self) -> None:
        """Immediately cancel any currently playing sound cue."""
        with self._lock:
            self._gen += 1
            if self._cancel is not None:
                self._cancel.set()
                self._cancel = None

    def play(
        self,
        name: str,
        *,
        volume: float | None = None,
        mode: str | None = None,
        force: bool = False,
    ) -> bool:
        """Play a sound cue asynchronously. Returns True if playback was scheduled."""
        if not self.should_play(name, mode=mode, force=force):
            return False
        eff_vol = normalize_volume(volume if volume is not None else self.volume)
        if eff_vol <= 0.0:
            return False

        samples = (self.waveform(name) * (eff_vol * 0.45)).astype(np.float32)
        cancel = threading.Event()
        with self._lock:
            self._gen += 1
            if self._cancel is not None:
                self._cancel.set()
            self._cancel = cancel

        threading.Thread(
            target=self._run_playback,
            args=(samples, self.sample_rate, cancel),
            name=f"cue-{name}",
            daemon=True,
        ).start()
        return True

    def _run_playback(self, samples: np.ndarray, sample_rate: int, cancel: threading.Event) -> None:
        try:
            self._player(samples, sample_rate, cancel)
        except Exception:  # noqa: BLE001
            log.debug("sound cue playback failed", exc_info=True)

    @staticmethod
    def _play_sounddevice(samples: np.ndarray, sample_rate: int, cancel: threading.Event) -> None:
        import sounddevice as sd

        with sd.OutputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
            for offset in range(0, len(samples), BLOCK_FRAMES):
                if cancel.is_set():
                    return
                chunk = samples[offset:offset + BLOCK_FRAMES]
                if chunk.size:
                    stream.write(chunk.reshape(-1, 1))


cues = SoundCues()

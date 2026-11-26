"""Interruptible text to speech with look-ahead.

Sentences are queued as the model streams them. Two render threads synthesize
upcoming sentences while the player speaks the current one, so a slow cloud
voice costs its delay once per answer, not once per sentence. stop() cuts
playback within one audio block.

Engines, in order of preference:
  cloud  any OpenAI-compatible /audio/speech endpoint (DESKAI_TTS_BASE_URL + MODEL)
  piper  local neural voice (default, and the fallback when the cloud fails)
  sapi   the built-in Windows voice, last resort
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import numpy as np
import sounddevice as sd

from ..config import VOICES_DIR, settings

log = logging.getLogger("deskai.tts")

BLOCK_SECONDS = 0.05  # playback granularity, so stop() is near-instant
CLOUD_CHUNK_BYTES = 4096  # ~85ms of 24kHz 16-bit mono PCM per network read
WARM = -1  # queue marker for prewarm requests
_STREAM_END = object()
_SAPI_FALLBACK = object()


class _Piper:
    def __init__(self) -> None:
        from piper import PiperVoice
        from piper.download_voices import download_voice

        model = VOICES_DIR / f"{settings.piper_voice}.onnx"
        if not model.exists():
            log.info("downloading piper voice %s", settings.piper_voice)
            download_voice(settings.piper_voice, VOICES_DIR)
        self.voice = PiperVoice.load(str(model))
        self.rate = self.voice.config.sample_rate

    def synth(self, text: str) -> np.ndarray:
        chunks = [c.audio_float_array for c in self.voice.synthesize(text)]
        return np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, np.float32)


class _Cloud:
    """OpenAI-compatible speech endpoint returning raw 16-bit mono PCM (or WAV)."""

    def __init__(self) -> None:
        from openai import OpenAI

        self.client = OpenAI(base_url=settings.tts_base_url, api_key=settings.tts_api_key or "none",
                             timeout=20, max_retries=0)
        self.rate = settings.tts_sample_rate

    def stream(
        self,
        text: str,
        cancelled: threading.Event | None = None,
    ) -> Iterator[tuple[np.ndarray, int]]:
        """Yield (float32_samples, sample_rate) chunks as bytes arrive from the endpoint."""
        request = self.client.audio.speech.with_streaming_response.create
        with request(model=settings.tts_model, voice=settings.tts_voice, input=text,
                     response_format=settings.tts_format, speed=settings.tts_speed) as resp:
            header_buf = bytearray()
            header_parsed = False
            wav_mode = False
            leftover = b""
            rate = self.rate

            for raw in resp.iter_bytes(CLOUD_CHUNK_BYTES):
                if cancelled is not None and cancelled.is_set():
                    return
                if not raw:
                    continue

                if not header_parsed:
                    header_buf.extend(raw)
                    if len(header_buf) >= 3 and (
                        header_buf[:3] == b"ID3"
                        or header_buf[:2] in (b"\xff\xfb", b"\xff\xf3")
                    ):
                        raise RuntimeError("endpoint sent MP3; set DESKAI_TTS_FORMAT=pcm or wav")
                    if len(header_buf) < 4:
                        continue
                    if header_buf[:4] == b"RIFF":
                        wav_mode = True
                        idx = header_buf.find(b"data")
                        if idx < 0 or len(header_buf) < idx + 8 or len(header_buf) < 28:
                            if len(header_buf) >= 65536:
                                rate = int.from_bytes(header_buf[24:28], "little") or self.rate
                                self.rate = rate
                                chunk_bytes = bytes(header_buf[44:])
                                header_buf.clear()
                                header_parsed = True
                            else:
                                continue
                        else:
                            rate = int.from_bytes(header_buf[24:28], "little") or self.rate
                            self.rate = rate
                            chunk_bytes = bytes(header_buf[idx + 8:])
                            header_buf.clear()
                            header_parsed = True
                    else:
                        chunk_bytes = bytes(header_buf)
                        header_buf.clear()
                        header_parsed = True
                else:
                    chunk_bytes = raw

                if leftover:
                    chunk_bytes = leftover + chunk_bytes
                    leftover = b""
                if len(chunk_bytes) % 2:
                    leftover = chunk_bytes[-1:]
                    chunk_bytes = chunk_bytes[:-1]
                if not chunk_bytes:
                    continue
                samples = np.frombuffer(chunk_bytes, "<i2").astype(np.float32) / 32768.0
                if samples.size:
                    yield samples, rate

            if not header_parsed and header_buf:
                if header_buf[:3] == b"ID3" or header_buf[:2] in (b"\xff\xfb", b"\xff\xf3"):
                    raise RuntimeError("endpoint sent MP3; set DESKAI_TTS_FORMAT=pcm or wav")
                if wav_mode:
                    if len(header_buf) >= 28:
                        rate = int.from_bytes(header_buf[24:28], "little") or self.rate
                        self.rate = rate
                    idx = header_buf.find(b"data")
                    tail = bytes(header_buf[idx + 8:]) if idx >= 0 else bytes(header_buf[44:])
                else:
                    tail = bytes(header_buf)
                usable = len(tail) - len(tail) % 2
                if usable:
                    samples = np.frombuffer(tail[:usable], "<i2").astype(np.float32) / 32768.0
                    if samples.size:
                        yield samples, rate

    def synth(self, text: str) -> np.ndarray:
        chunks = [samples for samples, _ in self.stream(text)]
        return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)


class _AudioStream:
    """Thread-safe chunk pipe between a render worker and the playback thread."""

    def __init__(self, cancel: threading.Event) -> None:
        self.queue: queue.Queue[tuple[np.ndarray, int] | object] = queue.Queue()
        self.cancel = cancel

    def wake(self) -> None:
        self.cancel.set()
        self.queue.put(_STREAM_END)


class _Sapi:
    """Windows built-in voice, used when nothing else loads.

    COM STA objects must be created and used on the same thread, so the
    underlying ``SAPI.SpVoice`` is initialized lazily on the player thread.
    """

    def __init__(self) -> None:
        self.voice = None

    def _ensure(self):
        if self.voice is None:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            self.voice = win32com.client.Dispatch("SAPI.SpVoice")
        return self.voice

    def speak(self, text: str, cancelled: threading.Event) -> None:
        voice = self._ensure()
        voice.Speak(text, 1)  # async
        while not voice.WaitUntilDone(50):
            if cancelled.is_set():
                voice.Speak("", 3)  # purge
                return


class Speaker:
    def __init__(self, on_start: Callable[[str], None] | None = None,
                 on_idle: Callable[[], None] | None = None) -> None:
        self.on_start = on_start
        self.on_idle = on_idle
        self._texts: queue.Queue[tuple[int, str | list[str], threading.Event | None]] = queue.Queue()
        self._ready: queue.Queue[tuple[int, str, _AudioStream]] = queue.Queue()
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="tts-render")
        self._lock = threading.Lock()
        self._local_lock = threading.Lock()
        self._gen = 0  # bumped by stop(); sentences from older generations are dropped
        self._pending = 0
        self._cancel = threading.Event()
        self._active_streams: set[_AudioStream] = set()
        self._idle = threading.Event()
        self._idle.set()
        self._loaded = threading.Event()
        self._cache: dict[str, tuple[np.ndarray, int]] = {}
        self._cloud: _Cloud | None = None
        self._local: _Piper | _Sapi | None = None
        self._cloud_failures = 0
        self._levels: deque[tuple[float, float]] = deque(maxlen=64)
        threading.Thread(target=self._dispatch, name="tts-dispatch", daemon=True).start()
        threading.Thread(target=self._player, name="tts-player", daemon=True).start()

    # -- public -------------------------------------------------------------
    def say(self, text: str) -> None:
        text = text.strip()
        if not text or (settings.tts_engine == "none" and not settings.cloud_tts):
            return
        with self._lock:
            self._pending += 1
            self._idle.clear()
            self._texts.put((self._gen, text, self._cancel))

    def prewarm(self, phrases: list[str]) -> None:
        self._texts.put((WARM, phrases, None))

    def stop(self) -> None:
        with self._lock:
            self._gen += 1
            self._pending = 0
            self._cancel.set()
            self._cancel = threading.Event()
            for stream in list(self._active_streams):
                stream.wake()
            self._active_streams.clear()
            for q in (self._texts, self._ready):
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
            self._idle.set()

    @property
    def speaking(self) -> bool:
        return not self._idle.is_set()

    def wait_idle(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    @property
    def engine_name(self) -> str:
        if self._use_cloud():
            return f"cloud ({settings.tts_model}, voice {settings.tts_voice})"
        return type(self._local).__name__.strip("_").lower()

    def apply_voice_change(self) -> None:
        """Clear cached utterances and reload local Piper if the active profile changed voices."""
        self._cache.clear()
        if not settings.cloud_tts and settings.tts_engine == "piper":
            def _reload() -> None:
                try:
                    new_local = _Piper()
                    lock = getattr(self, "_local_lock", None)
                    if lock is not None:
                        with lock:
                            self._local = new_local
                    else:
                        self._local = new_local
                    log.info("voice reloaded for profile: %s", self.engine_name)
                except Exception as exc:  # noqa: BLE001
                    log.warning("could not reload piper voice %s (%s)", settings.piper_voice, exc)
            threading.Thread(target=_reload, daemon=True, name="tts-reload").start()

    # -- engines ------------------------------------------------------------
    def _load(self) -> None:
        if settings.cloud_tts:
            try:
                self._cloud = _Cloud()
            except Exception as exc:  # noqa: BLE001
                log.warning("cloud voice unavailable (%s); using the local voice", exc)
        if settings.tts_engine == "none" and not settings.cloud_tts:
            log.info("voice: disabled")
            self._loaded.set()
            return
        if settings.tts_engine in ("piper", "none"):
            try:
                self._local = _Piper()
            except Exception as exc:  # noqa: BLE001
                log.warning("piper unavailable (%s); using the Windows voice", exc)
        if self._local is None:
            self._local = _Sapi()
        log.info("voice: %s", self.engine_name)
        self._loaded.set()

    def _use_cloud(self) -> bool:
        # three failures in a row: stop trying the cloud for this session
        return self._cloud is not None and self._cloud_failures < 3

    def _render(self, text: str) -> tuple[np.ndarray, int] | None:
        """Audio for one sentence; None means 'speak it with the Windows voice'."""
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        if self._use_cloud():
            try:
                audio = self._cloud.synth(text)
                self._cloud_failures = 0
                return audio, self._cloud.rate
            except Exception as exc:  # noqa: BLE001 - fall back to the local voice for this sentence
                self._cloud_failures += 1
                log.warning("cloud voice failed (%s); speaking locally", _short(exc))
        if isinstance(self._local, _Sapi) or self._local is None:
            return None
        lock = getattr(self, "_local_lock", None)
        if lock is not None:
            with lock:
                return self._local.synth(text), self._local.rate
        return self._local.synth(text), self._local.rate

    def _produce(self, text: str, stream: _AudioStream) -> None:
        """Stream cloud PCM chunks directly into `stream.queue`, falling back locally if needed."""
        try:
            if stream.cancel.is_set():
                return
            cached = self._cache.get(text)
            if cached is not None:
                stream.queue.put(cached)
                return
            if self._use_cloud():
                yielded_any = False
                try:
                    for samples, rate in self._cloud.stream(text, cancelled=stream.cancel):
                        if stream.cancel.is_set():
                            return
                        yielded_any = True
                        stream.queue.put((samples, rate))
                    if not stream.cancel.is_set():
                        self._cloud_failures = 0
                    return
                except Exception as exc:  # noqa: BLE001 - fall back to the local voice for this sentence
                    self._cloud_failures += 1
                    if yielded_any:
                        log.warning("cloud voice failed mid-stream (%s); ending utterance", _short(exc))
                        return
                    log.warning("cloud voice failed (%s); speaking locally", _short(exc))
            if stream.cancel.is_set():
                return
            if isinstance(self._local, _Sapi):
                stream.queue.put(_SAPI_FALLBACK)
                return
            if self._local is not None:
                lock = getattr(self, "_local_lock", None)
                if lock is not None:
                    with lock:
                        audio = self._local.synth(text)
                else:
                    audio = self._local.synth(text)
                stream.queue.put((audio, self._local.rate))
        except Exception:  # noqa: BLE001
            log.exception("tts render failed")
        finally:
            stream.queue.put(_STREAM_END)

    # -- threads ------------------------------------------------------------
    def _dispatch(self) -> None:
        self._load()
        while True:
            gen, item, cancel_ev = self._texts.get()
            if gen == WARM:
                self._warm(item)
                continue
            assert isinstance(item, str)
            cancel = cancel_ev or threading.Event()
            stream = _AudioStream(cancel)
            with self._lock:
                if gen != self._gen or cancel.is_set():
                    continue
                self._active_streams.add(stream)
            self._pool.submit(self._produce, item, stream)
            self._ready.put((gen, item, stream))

    def _player(self) -> None:
        self._loaded.wait()
        while True:
            gen, text, stream = self._ready.get()
            try:
                if gen == self._gen and not stream.cancel.is_set():
                    self._play_stream(text, stream)
            except Exception:  # noqa: BLE001
                log.exception("tts failed")
            finally:
                with self._lock:
                    self._active_streams.discard(stream)
                self._finish(gen)

    def _finish(self, gen: int) -> None:
        with self._lock:
            if gen != self._gen:
                return
            self._pending = max(0, self._pending - 1)
            done = self._pending == 0
            if done:
                self._idle.set()
        if done and self.on_idle:
            self.on_idle()

    def _warm(self, phrases: list[str]) -> None:
        for p in phrases:
            try:
                rendered = self._render(p)
                if rendered is not None:
                    self._cache[p] = rendered
            except Exception as exc:  # noqa: BLE001
                log.warning("could not prepare '%s': %s", p, exc)

    def _write_blocks(
        self,
        out: sd.OutputStream,
        audio: np.ndarray,
        rate: int,
        cancel: threading.Event,
    ) -> bool:
        block = max(1, int(rate * BLOCK_SECONDS))
        for i in range(0, len(audio), block):
            if cancel.is_set():
                return False
            chunk = audio[i:i + block]
            # what is going out of the speakers right now, so barge-in can
            # tell Deskai's own echo apart from the user talking over it
            self._levels.append((time.monotonic(), float(np.sqrt(np.mean(chunk * chunk)))))
            out.write(chunk)
        return True

    def _play_stream(self, text: str, stream: _AudioStream) -> None:
        out: sd.OutputStream | None = None
        current_rate = 0
        started = False
        try:
            while not stream.cancel.is_set():
                item = stream.queue.get()
                if item is _STREAM_END or stream.cancel.is_set():
                    break
                if item is _SAPI_FALLBACK:
                    if not started and self.on_start:
                        started = True
                        self.on_start(text)
                    if isinstance(self._local, _Sapi):
                        self._local.speak(text, stream.cancel)
                    break
                audio, rate = item
                if not audio.size:
                    continue
                if not started and self.on_start:
                    started = True
                    self.on_start(text)
                if out is None or rate != current_rate:
                    if out is not None:
                        out.close()
                    out = sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
                    out.start()
                    current_rate = rate
                if not self._write_blocks(out, audio, rate, stream.cancel):
                    break
        finally:
            if out is not None:
                try:
                    out.stop()
                finally:
                    out.close()

    def _play(self, audio: np.ndarray, rate: int) -> None:
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
            self._write_blocks(out, audio, rate, self._cancel)

    def recent_level(self, window: float = 0.45) -> float | None:
        """Loudest output block in the last `window` seconds (covers output latency),
        or None when nothing has played in that time."""
        cutoff = time.monotonic() - window
        recent = [lv for t, lv in list(self._levels) if t >= cutoff]
        return max(recent) if recent else None


def _short(exc: Exception) -> str:
    """First line of a provider error, with a hint for the usual mistakes."""
    msg = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:220]
    low = msg.lower()
    if "speaker voice" in low or ("voice" in low and "not" in low):
        msg += " (set DESKAI_TTS_VOICE to a voice this model has, e.g. Kore or Puck for Gemini)"
    elif "response_format" in low:
        msg += " (try DESKAI_TTS_FORMAT=pcm)"
    return msg

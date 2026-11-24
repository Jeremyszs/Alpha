"""Unit tests for Phase 6: True Streaming Voice & Low-Latency Pipeline."""

from __future__ import annotations

import asyncio
import queue
import struct
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

AGENT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(AGENT_SRC) not in sys.path:
    sys.path.insert(0, str(AGENT_SRC))

from deskai.agent import Agent, Sentences, _caption_window
from deskai.audio import tts
from deskai.brain import Thought


def _pcm_bytes(num_samples: int, value: int = 8000) -> bytes:
    return np.full(num_samples, value, dtype="<i2").tobytes()


def _wav_header(sample_rate: int, data_bytes: int) -> bytes:
    byte_rate = sample_rate * 2
    return (
        b"RIFF"
        + struct.pack("<I", 36 + data_bytes)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, byte_rate, 2, 16)
        + b"data"
        + struct.pack("<I", data_bytes)
    )


class _FakeStreamingResponse:
    def __init__(self, chunks) -> None:
        self._chunks = chunks
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.closed = True

    def iter_bytes(self, chunk_size: int = 4096):
        yield from self._chunks


class _FakeCloudClient:
    def __init__(self, factory) -> None:
        self.audio = SimpleNamespace(
            speech=SimpleNamespace(
                with_streaming_response=SimpleNamespace(create=factory)
            )
        )


class _FakeOutputStream:
    def __init__(self, samplerate: int, channels: int, dtype: str, *, on_write=None) -> None:
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self.started = False
        self.stopped = False
        self.closed = False
        self.written: list[np.ndarray] = []
        self._on_write = on_write

    def start(self) -> None:
        self.started = True

    def write(self, chunk: np.ndarray) -> None:
        self.written.append(chunk.copy())
        if self._on_write:
            self._on_write(chunk)

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
        self.close()


class _FakeLocalPiper:
    def __init__(self, rate: int = 22050) -> None:
        self.rate = rate
        self.calls: list[str] = []

    def synth(self, text: str) -> np.ndarray:
        self.calls.append(text)
        return np.full(1100, 0.25, dtype=np.float32)


class CloudStreamingTTSTests(unittest.TestCase):
    def _make_cloud(self, response_factory, rate: int = 24000) -> tts._Cloud:
        cloud = object.__new__(tts._Cloud)
        cloud.client = _FakeCloudClient(response_factory)
        cloud.rate = rate
        return cloud

    def test_cloud_stream_yields_pcm_incrementally_and_handles_odd_boundaries(self) -> None:
        raw = _pcm_bytes(10, value=16384)  # 20 bytes
        # Split across odd byte boundaries: 7 + 6 + 7 bytes
        chunks = [raw[:7], raw[7:13], raw[13:]]
        cloud = self._make_cloud(lambda **kw: _FakeStreamingResponse(chunks), rate=24000)

        yielded = list(cloud.stream("hello"))
        self.assertEqual(len(yielded), 3)
        all_samples = np.concatenate([s for s, _ in yielded])
        self.assertEqual(all_samples.size, 10)
        self.assertTrue(all(rate == 24000 for _, rate in yielded))
        np.testing.assert_allclose(all_samples, 0.5, atol=1e-4)

    def test_cloud_stream_parses_split_wav_header(self) -> None:
        pcm = _pcm_bytes(16, value=8192)
        wav = _wav_header(16000, len(pcm)) + pcm
        # Split WAV header across multiple tiny network chunks
        chunks = [wav[:2], wav[2:20], wav[20:40], wav[40:50], wav[50:]]
        cloud = self._make_cloud(lambda **kw: _FakeStreamingResponse(chunks), rate=24000)

        yielded = list(cloud.stream("wav test"))
        self.assertGreaterEqual(len(yielded), 1)
        self.assertEqual(cloud.rate, 16000)
        self.assertTrue(all(rate == 16000 for _, rate in yielded))
        all_samples = np.concatenate([s for s, _ in yielded])
        self.assertEqual(all_samples.size, 16)
        np.testing.assert_allclose(all_samples, 0.25, atol=1e-4)

    def test_cloud_stream_rejects_mp3_immediately(self) -> None:
        cloud = self._make_cloud(lambda **kw: _FakeStreamingResponse([b"ID3\x03\x00\x00"]))
        with self.assertRaises(RuntimeError):
            list(cloud.stream("mp3 test"))

    def test_speaker_streams_first_chunk_before_response_finishes(self) -> None:
        first_written = threading.Event()
        release_second = threading.Event()
        streams_created: list[_FakeOutputStream] = []
        started_texts: list[str] = []

        def chunk_gen():
            yield _pcm_bytes(1200, value=16384)
            # Block until sounddevice has actually received the first chunk!
            assert release_second.wait(timeout=3.0), "first chunk was not played before stream ended"
            yield _pcm_bytes(1200, value=8192)

        cloud = self._make_cloud(lambda **kw: _FakeStreamingResponse(chunk_gen()), rate=24000)

        def fake_output_stream(samplerate, channels, dtype):
            out = _FakeOutputStream(
                samplerate, channels, dtype,
                on_write=lambda _chunk: first_written.set(),
            )
            streams_created.append(out)
            return out

        speaker = self._make_test_speaker(cloud, _FakeLocalPiper(), on_start=started_texts.append)
        with patch.object(tts.sd, "OutputStream", side_effect=fake_output_stream):
            speaker.say("Streaming test.")
            # First chunk MUST play while the second chunk is still blocked in the generator.
            self.assertTrue(first_written.wait(timeout=3.0))
            self.assertEqual(started_texts, ["Streaming test."])
            self.assertIsNotNone(speaker.recent_level())
            release_second.set()
            self.assertTrue(speaker.wait_idle(timeout=3.0))

        self.assertEqual(len(streams_created), 1)
        self.assertTrue(streams_created[0].closed)
        total_samples = sum(c.size for c in streams_created[0].written)
        self.assertEqual(total_samples, 2400)

    def test_speaker_mid_stream_stop_cancels_immediately(self) -> None:
        first_written = threading.Event()
        allow_more = threading.Event()
        second_yielded = threading.Event()
        streams_created: list[_FakeOutputStream] = []

        def chunk_gen():
            yield _pcm_bytes(1200, value=16384)
            allow_more.wait(timeout=3.0)
            second_yielded.set()
            yield _pcm_bytes(4800, value=16384)

        cloud = self._make_cloud(lambda **kw: _FakeStreamingResponse(chunk_gen()), rate=24000)

        def fake_output_stream(samplerate, channels, dtype):
            out = _FakeOutputStream(
                samplerate, channels, dtype,
                on_write=lambda _chunk: first_written.set(),
            )
            streams_created.append(out)
            return out

        speaker = self._make_test_speaker(cloud, _FakeLocalPiper())
        with patch.object(tts.sd, "OutputStream", side_effect=fake_output_stream):
            speaker.say("Long streamed reply.")
            self.assertTrue(first_written.wait(timeout=3.0))
            speaker.stop()
            self.assertFalse(speaker.speaking)
            allow_more.set()
            # Give player thread a brief moment to clean up
            threading.Event().wait(0.1)

        self.assertEqual(len(streams_created), 1)
        self.assertTrue(streams_created[0].closed)
        total_samples = sum(c.size for c in streams_created[0].written)
        self.assertEqual(total_samples, 1200)

    def test_speaker_falls_back_to_local_when_cloud_fails_before_audio(self) -> None:
        def failing_factory(**kw):
            raise RuntimeError("503 service unavailable")

        cloud = self._make_cloud(failing_factory, rate=24000)
        local = _FakeLocalPiper(rate=22050)
        streams_created: list[_FakeOutputStream] = []

        def fake_output_stream(samplerate, channels, dtype):
            out = _FakeOutputStream(samplerate, channels, dtype)
            streams_created.append(out)
            return out

        speaker = self._make_test_speaker(cloud, local)
        with patch.object(tts.sd, "OutputStream", side_effect=fake_output_stream):
            speaker.say("Fallback sentence.")
            self.assertTrue(speaker.wait_idle(timeout=3.0))

        self.assertEqual(local.calls, ["Fallback sentence."])
        self.assertEqual(speaker._cloud_failures, 1)
        self.assertEqual(len(streams_created), 1)
        self.assertEqual(streams_created[0].samplerate, 22050)

    @staticmethod
    def _make_test_speaker(cloud, local, on_start=None) -> tts.Speaker:
        speaker = object.__new__(tts.Speaker)
        speaker.on_start = on_start
        speaker.on_idle = None
        speaker._texts = queue.Queue()
        speaker._ready = queue.Queue()
        speaker._pool = tts.ThreadPoolExecutor(2, thread_name_prefix="test-tts")
        speaker._lock = threading.Lock()
        speaker._gen = 0
        speaker._pending = 0
        speaker._cancel = threading.Event()
        speaker._active_streams = set()
        speaker._idle = threading.Event()
        speaker._idle.set()
        speaker._loaded = threading.Event()
        speaker._loaded.set()
        speaker._cache = {}
        speaker._cloud = cloud
        speaker._local = local
        speaker._cloud_failures = 0
        speaker._levels = tts.deque(maxlen=64)
        speaker._load = lambda: None
        threading.Thread(target=speaker._dispatch, daemon=True).start()
        threading.Thread(target=speaker._player, daemon=True).start()
        return speaker


class SentenceSplitterTests(unittest.TestCase):
    def _run(self, pieces: list[str], **kwargs) -> list[str]:
        out: list[str] = []
        s = Sentences(out.append, **kwargs)
        for p in pieces:
            s.feed(p)
        s.flush()
        return out

    def test_no_false_splits_on_abbreviations_decimals_versions_and_paths(self) -> None:
        text = (
            "Dr. Smith installed v2.0 (3.5 GB) in C:\\... for e.g. Mr. Jones. "
            "Then he opened C:\\Users\\report.pdf and checked version 1.2.3."
        )
        # Feed in small streamed chunks to exercise streaming boundary handling
        chunks = [text[i:i + 7] for i in range(0, len(text), 7)]
        result = self._run(chunks, first_clause_chars=999)
        self.assertEqual(
            result,
            [
                "Dr. Smith installed v2.0 (3.5 GB) in C:\\... for e.g. Mr. Jones.",
                "Then he opened C:\\Users\\report.pdf and checked version 1.2.3.",
            ],
        )

    def test_no_false_split_on_numbered_list_marker(self) -> None:
        result = self._run(["1. Open Notepad.\n2. Type hello."])
        self.assertEqual(result, ["1. Open Notepad.", "2. Type hello."])

    def test_fast_first_clause_flushing_on_comma_colon_semicolon(self) -> None:
        emitted: list[str] = []
        s = Sentences(emitted.append, first_clause_chars=80, min_clause_chars=20)

        part1 = "I checked your Downloads folder and found three PDF files from this week, "
        part2 = "and I am opening the newest one right now, which should take just a second."
        s.feed(part1)
        self.assertEqual(emitted, [])  # 74 chars < 80, not flushed yet

        s.feed("and I am ")  # now > 80 chars, should flush the first clause immediately!
        self.assertEqual(
            emitted,
            ["I checked your Downloads folder and found three PDF files from this week,"],
        )

        # After first clause has flushed, later commas should NOT cause premature splits.
        s.feed("opening the newest one right now, which should take ")
        self.assertEqual(len(emitted), 1)

        s.feed("just a second.")
        s.flush()
        self.assertEqual(
            emitted,
            [
                "I checked your Downloads folder and found three PDF files from this week,",
                "and I am opening the newest one right now, which should take just a second.",
            ],
        )

    def test_fast_first_clause_flushing_supports_colon_and_semicolon(self) -> None:
        for sep in (":", ";"):
            emitted: list[str] = []
            s = Sentences(emitted.append, first_clause_chars=80, min_clause_chars=20)
            s.feed(
                f"Here is a quick summary of what I found in your project workspace{sep} "
                "all tests passed and there are no pending issues."
            )
            self.assertEqual(
                emitted[0],
                f"Here is a quick summary of what I found in your project workspace{sep}",
            )


class StreamingCaptionTests(unittest.IsolatedAsyncioTestCase):
    def test_caption_window_trims_long_text_cleanly(self) -> None:
        long_text = " ".join(f"word{i}" for i in range(60))
        window = _caption_window(long_text, limit=60)
        self.assertLessEqual(len(window), 60)
        self.assertTrue(window.startswith("…"))
        self.assertTrue(window.endswith("word59"))

    async def test_think_and_act_emits_incremental_and_final_captions(self) -> None:
        agent = object.__new__(Agent)
        agent.history = [{"role": "user", "content": "tell me about deskai"}]
        agent._streaming_caption = False
        spoken: list[str] = []
        agent.tts = SimpleNamespace(say=spoken.append)

        captions: list[tuple[str, bool, bool]] = []

        async def fake_think(messages, schemas, on_text=None):
            pieces = [
                "Dr. Ada ",
                "checked v2.0 ",
                "and everything ",
                "is ready.",
            ]
            for idx, piece in enumerate(pieces):
                if on_text:
                    on_text(piece)
                if idx < len(pieces) - 1:
                    await asyncio.sleep(0.06)
            return Thought("Dr. Ada checked v2.0 and everything is ready.", [])

        with (
            patch("deskai.agent.prompt.build", return_value={"role": "system", "content": "sys"}),
            patch("deskai.agent.select_tools", return_value=[]),
            patch("deskai.agent.brain.think", side_effect=fake_think),
            patch("deskai.agent.bus.state"),
            patch(
                "deskai.agent.bus.caption",
                side_effect=lambda text, *, streaming=False, final=False: captions.append((text, streaming, final)),
            ),
        ):
            summary = await agent._think_and_act("tell me about deskai", "Desktop")

        self.assertEqual(summary, "Dr. Ada checked v2.0 and everything is ready.")
        self.assertEqual(spoken, ["Dr. Ada checked v2.0 and everything is ready."])
        self.assertGreaterEqual(len(captions), 2)
        self.assertTrue(any(streaming and not final for _, streaming, final in captions))
        self.assertEqual(captions[-1], ("Dr. Ada checked v2.0 and everything is ready.", False, True))
        self.assertFalse(agent._streaming_caption)


if __name__ == "__main__":
    unittest.main()

import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np

from deskai.agent import Agent
from deskai.audio.recorder import BLOCK, RATE, Recorder
from deskai.bus import bus


def _block(amplitude: float) -> np.ndarray:
    return np.full((BLOCK, 1), amplitude, dtype=np.float32)


class RecorderAutoSilenceTests(unittest.TestCase):
    def _make_recorder(self) -> Recorder:
        rec = Recorder()
        # Avoid opening a real PortAudio stream in unit tests.
        rec.open = MagicMock()
        return rec

    def test_stops_after_three_seconds_of_silence_when_no_speech(self):
        rec = self._make_recorder()
        results: list[np.ndarray] = []
        rec.start_auto(results.append, preroll=0.0, pause_seconds=3.0, require_speech=True)

        # 99 quiet blocks = 2.97s -> must still be listening.
        for _ in range(99):
            rec._process(_block(0.001))
        self.assertEqual(results, [])
        self.assertTrue(rec.recording)

        # 100th quiet block = 3.00s -> stops with empty clip.
        rec._process(_block(0.001))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].size, 0)
        self.assertFalse(rec.recording)

    def test_keeps_listening_while_user_talks_beyond_old_six_second_limit(self):
        rec = self._make_recorder()
        results: list[np.ndarray] = []
        rec.start_auto(results.append, preroll=0.0, pause_seconds=3.0, max_seconds=60.0, require_speech=True)

        # 1.0s initial pause before user starts speaking
        for _ in range(33):
            rec._process(_block(0.001))
        self.assertEqual(results, [])

        # 10.0s of continuous speech (well past the old 6s timeout)
        for _ in range(334):
            rec._process(_block(0.08))
        self.assertEqual(results, [])
        self.assertTrue(rec.recording)

        # 2.5s mid-sentence pause -> still listening
        for _ in range(83):
            rec._process(_block(0.001))
        self.assertEqual(results, [])
        self.assertTrue(rec.recording)

        # More speech (even softer syllables above start_level * SUSTAIN) resets silence timer
        for _ in range(20):
            rec._process(_block(0.012))
        self.assertEqual(results, [])

        # 2.97s trailing silence -> still listening
        for _ in range(99):
            rec._process(_block(0.001))
        self.assertEqual(results, [])

        # 3.00s trailing silence -> stops and delivers speech clip
        rec._process(_block(0.001))
        self.assertEqual(len(results), 1)
        self.assertFalse(rec.recording)
        # Speech was ~13.5s + 0.3s trimmed trailing padding (not empty, not truncated at 6s)
        self.assertGreater(results[0].size, int(RATE * 10.0))

    def test_vad_does_not_queue_duplicate_segments_while_auto_recording(self):
        rec = self._make_recorder()
        rec.vad_enabled = True
        results: list[np.ndarray] = []
        rec.start_auto(results.append, preroll=0.0, pause_seconds=3.0, require_speech=True)

        for _ in range(30):
            rec._process(_block(0.08))
        for _ in range(100):
            rec._process(_block(0.001))

        self.assertEqual(len(results), 1)
        self.assertIsNone(rec.next_segment(timeout=0.01))


class WakeListenAgentTests(unittest.IsolatedAsyncioTestCase):
    def _make_agent(self) -> Agent:
        agent = Agent.__new__(Agent)
        agent.text_mode = False
        agent.mic = None
        agent.recorder = MagicMock()
        agent.stt = MagicMock()
        agent.tts = MagicMock()
        agent.tts.speaking = False
        agent.tts.wait_idle = MagicMock(return_value=True)
        agent.history = []
        agent.task = None
        agent.confirm_future = None
        agent.listening = False
        agent.hands_free = False
        agent._background = set()
        agent.loop = asyncio.get_running_loop()
        return agent

    async def test_wake_listen_uses_three_second_auto_recording_after_yes(self):
        agent = self._make_agent()
        events: list[str] = []
        agent.tts.stop.side_effect = lambda: events.append("tts.stop")
        agent.tts.say.side_effect = lambda text: events.append(f"tts.say:{text}")
        agent.tts.wait_idle.side_effect = lambda timeout=None: events.append("tts.wait_idle") or True
        agent.recorder.clear_segments.side_effect = lambda: events.append("clear_segments")
        agent.recorder.start_auto.side_effect = lambda *args, **kwargs: events.append("start_auto")

        ready = threading.Event()
        with patch.object(bus, "state") as state_mock:
            await agent._wake_listen(ready)

        self.assertTrue(ready.is_set())
        self.assertTrue(agent.listening)
        self.assertTrue(agent.hands_free)
        state_mock.assert_called_once_with("listening")
        # tts.stop must happen synchronously before saying "Yes?"
        self.assertEqual(events, ["tts.stop", "tts.say:Yes?", "tts.wait_idle", "clear_segments", "start_auto"])

        _, kwargs = agent.recorder.start_auto.call_args
        self.assertEqual(kwargs["pause_seconds"], 3.0)
        self.assertEqual(kwargs["max_seconds"], 60.0)
        self.assertTrue(kwargs["require_speech"])

    async def test_hands_free_done_returns_to_idle_on_empty_audio(self):
        agent = self._make_agent()
        agent.listening = True
        agent.hands_free = True
        agent._handle_audio = AsyncMock()

        with patch.object(bus, "state") as state_mock:
            agent._hands_free_done(np.zeros(0, dtype=np.float32))

        self.assertFalse(agent.listening)
        self.assertFalse(agent.hands_free)
        state_mock.assert_called_once_with("idle")
        agent._handle_audio.assert_not_called()

    async def test_wake_listen_aborts_if_panic_occurs_during_yes(self):
        agent = self._make_agent()

        def simulate_panic(timeout=None):
            agent.hands_free = False
            agent.listening = False
            return True

        agent.tts.wait_idle.side_effect = simulate_panic
        ready = threading.Event()
        with patch.object(bus, "state"):
            await agent._wake_listen(ready)

        self.assertTrue(ready.is_set())
        agent.recorder.start_auto.assert_not_called()

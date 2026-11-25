import asyncio
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from deskai import brain
from deskai.agent import Agent
from deskai.bus import bus
from deskai.tools import REGISTRY, invoke, select_tools
from deskai.tools import watcher as watcher_mod


def _make_frame(bar_width: int) -> Image.Image:
    """Create a deterministic synthetic window frame with a progress bar of given width."""
    img = Image.new("RGB", (160, 90), (24, 24, 28))
    draw = ImageDraw.Draw(img)
    draw.rectangle((10, 35, 10 + bar_width, 55), fill=(48, 209, 88))
    return img


class WatcherUnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._prev_on_event = watcher_mod.watcher.on_event
        watcher_mod.watcher.stop_all(reason="test-setup")
        watcher_mod.watcher.on_event = None

    def tearDown(self) -> None:
        watcher_mod.watcher.stop_all(reason="test-teardown")
        watcher_mod.watcher.on_event = self._prev_on_event

    def test_tool_registration_and_routing(self):
        self.assertIn("watch_window", REGISTRY)
        self.assertIn("stop_watching", REGISTRY)
        self.assertEqual(REGISTRY["watch_window"].group, "learning")
        self.assertEqual(REGISTRY["stop_watching"].group, "learning")

        routed = {t.name for t in select_tools("tell me when this finishes", "Terminal", [], True, 0)}
        self.assertIn("watch_window", routed)
        self.assertIn("stop_watching", routed)

        routed_stop = {t.name for t in select_tools("stop watching", "Terminal", [], True, 0)}
        self.assertIn("stop_watching", routed_stop)

    def test_perceptual_hash_and_pixel_diff_helpers(self):
        f1 = _make_frame(20)
        f2 = _make_frame(20)
        f3 = _make_frame(120)

        h1 = watcher_mod.compute_dhash(f1)
        h2 = watcher_mod.compute_dhash(f2)
        h3 = watcher_mod.compute_dhash(f3)

        self.assertEqual(watcher_mod.hamming_distance(h1, h2), 0)
        self.assertEqual(watcher_mod.frame_diff_ratio(f1, f2), 0.0)
        self.assertTrue(watcher_mod.frames_unchanged(f1, h1, f2, h2))

        self.assertGreater(watcher_mod.frame_diff_ratio(f1, f3), watcher_mod.STABLE_DIFF_THRESHOLD)
        self.assertFalse(watcher_mod.frames_unchanged(f1, h1, f3, h3))

    async def test_text_match_zero_llm_calls_and_voice_announcement(self):
        agent = Agent.__new__(Agent)
        agent.tts = Mock()
        watcher_mod.watcher.on_event = agent._on_watch_event

        texts = iter([
            "Terminal\nCompiling 25%...",
            "Terminal\nCompiling 78%...",
            "Terminal\nBuild succeeded in 12.4s",
        ])
        done_evt = asyncio.Event()
        orig_on_event = agent._on_watch_event

        async def tracked_event(ev):
            await orig_on_event(ev)
            done_evt.set()

        watcher_mod.watcher.on_event = tracked_event

        with (
            patch.object(brain, "think", side_effect=AssertionError("LLM must not be called during watch polling")),
            patch.object(watcher_mod, "_resolve_target_window", return_value=(1001, "Windows Terminal")),
            patch.object(watcher_mod, "_is_window_open", return_value=True),
            patch.object(watcher_mod, "_collect_window_text_com", side_effect=lambda _hwnd: next(texts)),
            patch.object(bus, "watching") as mock_watching,
            patch.object(bus, "notification") as mock_notify,
        ):
            res = await invoke(
                REGISTRY["watch_window"],
                {
                    "window": "Terminal",
                    "condition": r"Build succeeded",
                    "mode": "text_match",
                    "poll_seconds": 0.02,
                    "timeout_minutes": 1,
                },
            )
            self.assertTrue(res.untrusted)
            self.assertIn("Watching 'Windows Terminal'", res.text)
            self.assertTrue(watcher_mod.watcher.active)

            await asyncio.wait_for(done_evt.wait(), timeout=2.0)

        self.assertFalse(watcher_mod.watcher.active)
        mock_watching.assert_any_call(True, count=1, label="Watching Windows Terminal", mode="text_match")
        mock_watching.assert_any_call(False, count=0, label="", mode="")
        mock_notify.assert_called_once()
        title, body = mock_notify.call_args.args[:2]
        self.assertEqual(title, "Watch matched")
        self.assertIn("Build succeeded", body)
        self.assertEqual(mock_notify.call_args.kwargs.get("kind"), "watch")
        agent.tts.say.assert_called_once()
        self.assertIn("Build succeeded", agent.tts.say.call_args.args[0])

    async def test_stabilize_detection_zero_llm_calls(self):
        agent = Agent.__new__(Agent)
        agent.tts = Mock()
        done_evt = asyncio.Event()
        received: list[dict] = []

        async def on_event(ev):
            received.append(ev)
            await agent._on_watch_event(ev)
            done_evt.set()

        watcher_mod.watcher.on_event = on_event

        # Changing progress bar, then 4 identical frames (3 consecutive unchanged transitions).
        frames = [
            _make_frame(15),
            _make_frame(55),
            _make_frame(110),
            _make_frame(140),
            _make_frame(140),
            _make_frame(140),
            _make_frame(140),
        ]
        frame_iter = iter(frames)

        with (
            patch.object(brain, "think", side_effect=AssertionError("LLM must not be called during stabilization")),
            patch.object(watcher_mod, "_resolve_target_window", return_value=(2002, "Blender Render")),
            patch.object(watcher_mod, "_is_window_open", return_value=True),
            patch.object(watcher_mod, "_capture_window_snapshot", side_effect=lambda _hwnd: next(frame_iter, frames[-1])),
            patch.object(bus, "watching") as mock_watching,
            patch.object(bus, "notification") as mock_notify,
        ):
            job = watcher_mod.watcher.start_watch(
                "Blender",
                "the render finishes",
                mode="stabilize",
                poll_seconds=0.02,
                timeout_minutes=1,
                stable_polls=3,
            )
            self.assertEqual(job.required_stable, 3)
            await asyncio.wait_for(done_evt.wait(), timeout=2.0)

        self.assertFalse(watcher_mod.watcher.active)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["status"], "stabilized")
        self.assertGreaterEqual(job.polls, 6)
        mock_watching.assert_any_call(True, count=1, label="Watching Blender Render", mode="stabilize")
        mock_watching.assert_any_call(False, count=0, label="", mode="")
        mock_notify.assert_called_once()
        self.assertEqual(mock_notify.call_args.args[0], "Window finished")
        agent.tts.say.assert_called_once()
        self.assertIn("Blender Render", agent.tts.say.call_args.args[0])

    async def test_timeout_announces_and_cleans_up(self):
        agent = Agent.__new__(Agent)
        agent.tts = Mock()
        done_evt = asyncio.Event()
        received: list[dict] = []

        async def on_event(ev):
            received.append(ev)
            await agent._on_watch_event(ev)
            done_evt.set()

        watcher_mod.watcher.on_event = on_event

        # Keep returning changing frames so stabilization never triggers before timeout.
        widths = [10, 40, 80, 120, 20, 60, 100, 140]
        idx = 0

        def next_frame(_hwnd):
            nonlocal idx
            frame = _make_frame(widths[idx % len(widths)])
            idx += 1
            return frame

        with (
            patch.object(brain, "think", side_effect=AssertionError("LLM must not be called on timeout")),
            patch.object(watcher_mod, "_resolve_target_window", return_value=(3003, "Long Export")),
            patch.object(watcher_mod, "_is_window_open", return_value=True),
            patch.object(watcher_mod, "_capture_window_snapshot", side_effect=next_frame),
            patch.object(bus, "watching") as mock_watching,
            patch.object(bus, "notification") as mock_notify,
        ):
            watcher_mod.watcher.start_watch(
                "Long Export",
                "export done",
                mode="stabilize",
                poll_seconds=0.02,
                timeout_minutes=0.005,  # 0.3 seconds
                stable_polls=5,
            )
            await asyncio.wait_for(done_evt.wait(), timeout=2.0)

        self.assertFalse(watcher_mod.watcher.active)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["status"], "timeout")
        mock_watching.assert_any_call(False, count=0, label="", mode="")
        mock_notify.assert_called_once()
        self.assertEqual(mock_notify.call_args.args[0], "Watch timed out")
        agent.tts.say.assert_called_once()
        self.assertIn("timed out", agent.tts.say.call_args.args[0].lower())

    async def test_panic_and_voice_stop_cancel_watcher(self):
        agent = Agent.__new__(Agent)
        agent.tts = Mock()
        agent.recorder = Mock()
        agent.listening = False
        agent.hands_free = False
        agent.task = None
        agent.confirm_future = None
        agent._streaming_caption = False
        agent._scheduled_queue = []
        agent._scheduled_runner = None
        fired: list[dict] = []
        watcher_mod.watcher.on_event = lambda ev: fired.append(ev)

        with (
            patch.object(brain, "think", side_effect=AssertionError("LLM must not be called")),
            patch.object(watcher_mod, "_resolve_target_window", return_value=(4004, "Chrome Downloads")),
            patch.object(watcher_mod, "_is_window_open", return_value=True),
            patch.object(watcher_mod, "_collect_window_text_com", return_value="Chrome Downloads 45%"),
            patch.object(bus, "watching") as mock_watching,
            patch.object(bus, "emit"),
            patch.object(bus, "caption"),
            patch.object(bus, "progress"),
            patch.object(bus, "state"),
            patch("deskai.agent.release_all"),
            patch("deskai.agent.clear_marks"),
        ):
            job = watcher_mod.watcher.start_watch(
                "Chrome",
                "100%",
                mode="text_match",
                poll_seconds=0.5,
                timeout_minutes=5,
            )
            self.assertTrue(watcher_mod.watcher.active)
            await asyncio.sleep(0.02)

            # Esc Esc panic cancels the active watch cleanly.
            agent.panic()
            await asyncio.gather(job.task, return_exceptions=True)

            self.assertFalse(watcher_mod.watcher.active)
            self.assertEqual(fired, [])
            mock_watching.assert_any_call(False, count=0, label="", mode="")

            # Start again and cancel via voice "stop watching" fast-path (zero LLM calls).
            job2 = watcher_mod.watcher.start_watch(
                "Chrome",
                "100%",
                mode="text_match",
                poll_seconds=0.5,
                timeout_minutes=5,
            )
            self.assertTrue(watcher_mod.watcher.active)
            await agent._command("stop watching")
            await asyncio.gather(job2.task, return_exceptions=True)
            self.assertFalse(watcher_mod.watcher.active)
            self.assertEqual(fired, [])
            agent.tts.say.assert_any_call("Stopped watching.")

            # Start again and cancel via stop_watching tool.
            job3 = watcher_mod.watcher.start_watch(
                "Chrome",
                "100%",
                mode="text_match",
                poll_seconds=0.5,
                timeout_minutes=5,
            )
            stop_res = await invoke(REGISTRY["stop_watching"], {"window": "Chrome"})
            await asyncio.gather(job3.task, return_exceptions=True)
            self.assertFalse(watcher_mod.watcher.active)
            self.assertIn("Stopped watching", stop_res.text)


if __name__ == "__main__":
    unittest.main()

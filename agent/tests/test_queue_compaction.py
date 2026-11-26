"""Unit tests for Phase 16: FIFO command queue, mid-task steering, and context compaction."""

from __future__ import annotations

import asyncio
from collections import deque
import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from deskai import agent as agent_mod  # noqa: E402
from deskai import brain, prompt  # noqa: E402
from deskai.agent import Agent, is_steer_command  # noqa: E402
from deskai.config import settings  # noqa: E402


def _make_agent() -> Agent:
    a = Agent.__new__(Agent)
    a.text_mode = False
    a.history = []
    a._session_summary = ""
    a._workflow_chat_history = []
    a.task = None
    a.confirm_future = None
    a._confirm_id = ""
    a._confirm_rule = None
    a.listening = False
    a.hands_free = False
    a._streaming_caption = False
    a._background = set()
    a._command_queue = deque()
    a._steer_queue = deque()
    a._scheduled_queue = deque()
    a._scheduled_runner = None
    a.tts = MagicMock()
    a.tts.speaking = False
    a.tts.wait_idle = MagicMock()
    a.recorder = MagicMock()
    a.recorder.recording = False
    a.stt = MagicMock()
    a.mic = None
    return a


class TestCommandQueueAndModes(unittest.IsolatedAsyncioTestCase):
    async def test_fifo_queue_runs_commands_in_order_and_emits_queue(self) -> None:
        a = _make_agent()
        executed: list[str] = []
        first_started = asyncio.Event()
        release_first = asyncio.Event()

        async def fake_command(text: str, *, silent_ack: bool = False, stt_ms: int | None = None) -> None:
            executed.append(text)
            if text == "first":
                first_started.set()
                await release_first.wait()

        a._command = fake_command  # type: ignore[method-assign]
        queue_events: list[tuple[int, list[str]]] = []

        def capture_queue(items: list[dict]) -> None:
            queue_events.append((len(items), [it["text"] for it in items]))

        with (
            patch.object(settings, "busy_mode", "queue"),
            patch.object(agent_mod.bus, "queue", side_effect=capture_queue),
            patch.object(agent_mod.bus, "state"),
        ):
            r1 = await a.start_command("first")
            await first_started.wait()
            r2 = await a.start_command("second")
            r3 = await a.start_command("third")

            self.assertEqual((r1, r2, r3), ("started", "queued", "queued"))
            self.assertEqual(queue_events[0], (1, ["second"]))
            self.assertEqual(queue_events[1], (2, ["second", "third"]))

            release_first.set()
            assert a.task is not None
            await a.task

        self.assertEqual(executed, ["first", "second", "third"])
        self.assertEqual(queue_events[-1], (0, []))
        self.assertEqual(len(a._command_queue), 0)

    async def test_clear_queue_cancels_pending_without_stopping_active(self) -> None:
        a = _make_agent()
        executed: list[str] = []
        first_started = asyncio.Event()
        release_first = asyncio.Event()

        async def fake_command(text: str, *, silent_ack: bool = False, stt_ms: int | None = None) -> None:
            executed.append(text)
            if text == "first":
                first_started.set()
                await release_first.wait()

        a._command = fake_command  # type: ignore[method-assign]

        with (
            patch.object(settings, "busy_mode", "queue"),
            patch.object(agent_mod.bus, "queue") as mock_q,
            patch.object(agent_mod.bus, "state"),
        ):
            await a.start_command("first")
            await first_started.wait()
            await a.start_command("second")
            await a.start_command("third")
            self.assertEqual(len(a._command_queue), 2)

            await a.on_ui({"type": "clear_queue"})
            self.assertEqual(len(a._command_queue), 0)
            self.assertFalse(a.task.done())  # active task keeps running

            release_first.set()
            await a.task

        self.assertEqual(executed, ["first"])
        mock_q.assert_any_call([])

    async def test_stop_command_always_aborts_immediately_and_clears_queue(self) -> None:
        a = _make_agent()
        first_started = asyncio.Event()
        cancelled = False

        async def fake_command(text: str, *, silent_ack: bool = False, stt_ms: int | None = None) -> None:
            nonlocal cancelled
            first_started.set()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled = True
                raise

        a._command = fake_command  # type: ignore[method-assign]

        with (
            patch.object(settings, "busy_mode", "queue"),
            patch.object(agent_mod.bus, "queue"),
            patch.object(agent_mod.bus, "state") as mock_state,
        ):
            await a.start_command("long task")
            await first_started.wait()
            await a.start_command("queued follow-up")
            self.assertEqual(len(a._command_queue), 1)

            res = await a.start_command("stop")
            self.assertEqual(res, "stopped")
            await asyncio.gather(a.task, return_exceptions=True)

        self.assertTrue(cancelled)
        self.assertEqual(len(a._command_queue), 0)
        mock_state.assert_any_call("idle", "Stopped")

    async def test_interrupt_mode_cancels_active_and_runs_new_command(self) -> None:
        a = _make_agent()
        first_started = asyncio.Event()
        events: list[str] = []

        async def fake_command(text: str, *, silent_ack: bool = False, stt_ms: int | None = None) -> None:
            events.append(f"start:{text}")
            if text == "first":
                first_started.set()
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    events.append("cancelled:first")
                    raise
            events.append(f"done:{text}")

        a._command = fake_command  # type: ignore[method-assign]

        with (
            patch.object(settings, "busy_mode", "interrupt"),
            patch.object(agent_mod.bus, "queue"),
            patch.object(agent_mod.bus, "state"),
        ):
            await a.start_command("first")
            await first_started.wait()
            res = await a.start_command("second")
            self.assertEqual(res, "started")
            assert a.task is not None
            await a.task

        self.assertEqual(events, ["start:first", "cancelled:first", "start:second", "done:second"])

    async def test_set_session_prefs_updates_settings_live(self) -> None:
        a = _make_agent()
        orig_mode = settings.busy_mode
        orig_limit = settings.context_limit
        try:
            await a.on_ui({"type": "set_session_prefs", "busy_mode": "steer", "context_limit": 64000})
            self.assertEqual(settings.busy_mode, "steer")
            self.assertEqual(settings.context_limit, 64000)

            # Invalid mode is ignored; too-small context limit is clamped
            await a.on_ui({"type": "set_session_prefs", "busy_mode": "invalid", "context_limit": 500})
            self.assertEqual(settings.busy_mode, "steer")
            self.assertEqual(settings.context_limit, 4000)
        finally:
            settings.busy_mode = orig_mode
            settings.context_limit = orig_limit


class TestMidTaskSteering(unittest.IsolatedAsyncioTestCase):
    def test_steer_prefix_detection(self) -> None:
        self.assertTrue(is_steer_command("actually save it to Documents instead"))
        self.assertTrue(is_steer_command("Actually, make it dark mode"))
        self.assertTrue(is_steer_command("wait, also close the old tab"))
        self.assertTrue(is_steer_command("Wait also add a title"))
        self.assertTrue(is_steer_command("instead of that, open Calculator"))
        self.assertFalse(is_steer_command("open Notepad"))
        self.assertFalse(is_steer_command("check my downloads folder"))

    async def test_steer_prefix_injects_into_active_loop_without_discarding_steps(self) -> None:
        a = _make_agent()
        a.history.append({"role": "user", "content": "Create a draft"})
        seen_histories: list[list[dict]] = []
        actions: list[dict] = []

        async def fake_think(messages, schemas, on_text=None):
            # Snapshot message list passed to the model
            seen_histories.append([dict(m) for m in messages])
            if len(seen_histories) == 1:
                return brain.Thought(
                    text="Creating draft.",
                    calls=[brain.ToolCall("c1", "dummy_tool", {"step": 1})],
                )
            return brain.Thought(text="Updated with your change.", calls=[])

        async def fake_execute(call, limit=8000):
            # Simulate a steering command arriving mid-tool-execution in queue mode!
            a._steer_queue.append("wait, also include the Q4 numbers")
            return "Step 1 completed.", None

        a._execute = fake_execute  # type: ignore[method-assign]

        with (
            patch.object(settings, "busy_mode", "queue"),
            patch.object(prompt, "build", return_value={"role": "system", "content": "SYS"}),
            patch.object(brain, "think", side_effect=fake_think),
            patch.object(agent_mod.bus, "state"),
            patch.object(agent_mod.bus, "caption"),
            patch.object(agent_mod.bus, "progress"),
        ):
            summary = await a._think_and_act("Create a draft", "Notepad", actions=actions)

        self.assertEqual(summary, "Updated with your change.")
        self.assertEqual(len(seen_histories), 2)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["tool"], "dummy_tool")
        # Second model turn must contain both the completed tool result AND the injected steer message
        second_msgs = seen_histories[1]
        self.assertTrue(any(m.get("role") == "tool" and "Step 1 completed." in str(m.get("content")) for m in second_msgs))
        self.assertTrue(any(
            m.get("role") == "user" and "wait, also include the Q4 numbers" in str(m.get("content"))
            for m in second_msgs
        ))

    async def test_steer_arriving_in_queue_mode_via_start_command_steers_active_task(self) -> None:
        a = _make_agent()
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_command(text: str, *, silent_ack: bool = False, stt_ms: int | None = None) -> None:
            started.set()
            await release.wait()

        a._command = fake_command  # type: ignore[method-assign]

        with (
            patch.object(settings, "busy_mode", "queue"),
            patch.object(agent_mod.bus, "queue"),
            patch.object(agent_mod.bus, "state"),
        ):
            await a.start_command("draft email")
            await started.wait()
            res = await a.start_command("actually, send it to Alex instead")
            self.assertEqual(res, "steered")
            self.assertEqual(list(a._steer_queue), ["actually, send it to Alex instead"])
            self.assertEqual(len(a._command_queue), 0)
            release.set()
            await a.task


class TestContextCompaction(unittest.IsolatedAsyncioTestCase):
    def test_estimate_tokens_handles_text_tool_calls_and_images(self) -> None:
        text_msgs = [{"role": "user", "content": "a" * 400}]
        img_msgs = [{"role": "user", "content": [
            {"type": "text", "text": "Screenshot"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + ("A" * 100_000)}},
        ]}]
        t_text = brain.estimate_tokens(text_msgs)
        t_img = brain.estimate_tokens(img_msgs)
        self.assertGreaterEqual(t_text, 100)
        self.assertLess(t_text, 120)
        # Image should be estimated around ~800 tokens, not 25,000+ from base64 length
        self.assertGreaterEqual(t_img, 800)
        self.assertLess(t_img, 1000)

    def test_split_turns_keeps_tool_calls_and_screenshots_atomic(self) -> None:
        history = [
            {"role": "user", "content": "turn 1"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "screenshot", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "t1", "content": "ok"},
            {"role": "user", "content": [{"type": "text", "text": "Screenshot"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}]},
            {"role": "assistant", "content": "I see Notepad."},
            {"role": "user", "content": "turn 2"},
            {"role": "assistant", "content": "Done 2."},
        ]
        turns = Agent._split_turns(history)
        self.assertEqual(len(turns), 2)
        self.assertEqual(len(turns[0]), 5)
        self.assertEqual(len(turns[1]), 2)

    async def test_compaction_triggers_above_turn_limit_and_preserves_static_prefix_and_tail(self) -> None:
        a = _make_agent()
        for i in range(1, 23):  # 22 turns (> 20)
            a.history.append({"role": "user", "content": f"Command {i}"})
            a.history.append({"role": "assistant", "content": f"Completed {i}."})

        system_msg = prompt.build("Command 22", "Notepad")
        sys_before = system_msg["content"]

        with (
            patch.object(settings, "compact_max_turns", 20),
            patch.object(settings, "compact_keep_turns", 6),
            patch.object(settings, "context_limit", 32000),
            patch.object(brain, "summarize_history", new=AsyncMock(return_value="- Completed commands 1 through 16.")),
        ):
            compacted = await a._maybe_compact(system_msg)

        self.assertTrue(compacted)
        # System prompt static prefix is completely untouched
        self.assertEqual(system_msg["content"], sys_before)
        # Last 6 raw turns (12 messages) are preserved intact
        self.assertEqual(len(a.history), 12)
        self.assertEqual(a.history[0]["content"], "Command 17")
        self.assertEqual(a.history[-1]["content"], "Completed 22.")
        # _trimmed injects <session_summary> right before the kept raw turns
        trimmed = a._trimmed()
        self.assertEqual(trimmed[0]["role"], "user")
        self.assertIn("<session_summary>", trimmed[0]["content"])
        self.assertIn("Completed commands 1 through 16.", trimmed[0]["content"])
        self.assertEqual(trimmed[1]["role"], "assistant")
        self.assertEqual(trimmed[2]["content"], "Command 17")

    async def test_compaction_triggers_above_token_threshold(self) -> None:
        a = _make_agent()
        # 10 turns (<= 20), but large payloads exceeding 60% of 4000-token budget (> 2400 tokens)
        for i in range(1, 11):
            a.history.append({"role": "user", "content": f"Analyze file {i}"})
            a.history.append({"role": "assistant", "content": ("x" * 1600) + f" done {i}"})

        with (
            patch.object(settings, "compact_max_turns", 20),
            patch.object(settings, "compact_keep_turns", 4),
            patch.object(settings, "context_limit", 4000),
            patch.object(settings, "compact_threshold", 0.6),
            patch.object(brain, "summarize_history", new=AsyncMock(return_value="- Analyzed files 1 to 6.")),
        ):
            compacted = await a._maybe_compact()

        self.assertTrue(compacted)
        self.assertEqual(len(a.history), 8)  # 4 kept turns
        self.assertEqual(a.history[0]["content"], "Analyze file 7")

    async def test_summarize_history_falls_back_cleanly_on_llm_error(self) -> None:
        older = [
            {"role": "user", "content": "Open Notepad"},
            {"role": "assistant", "content": "Opened Notepad."},
        ]
        with patch.object(brain, "think", side_effect=RuntimeError("network down")):
            summary = await brain.summarize_history(older, existing_summary="- Earlier fact.")
        self.assertIn("Earlier fact.", summary)
        self.assertIn("Open Notepad", summary)
        self.assertIn("Opened Notepad.", summary)


if __name__ == "__main__":
    unittest.main()

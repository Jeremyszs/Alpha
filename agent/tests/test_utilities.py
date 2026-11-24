import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from deskai import prompt, safety
from deskai.agent import Agent
from deskai.bus import bus
from deskai.config import settings
from deskai.tools import desktop, marks, select_tools, system, vision


class ClipboardTests(unittest.TestCase):
    def test_clipboard_read_truncates_and_marks_untrusted(self):
        long_text = "A" * 5000
        with patch.object(system, "_read_clipboard_text", return_value=long_text):
            res = system.clipboard_read()
        self.assertTrue(res.untrusted)
        self.assertEqual(len(res.text), 4000)
        self.assertEqual(res.text, "A" * 4000)

    def test_clipboard_write_saves_previous_text_to_undo(self):
        state = {"clip": "original text"}

        def fake_read() -> str:
            return state["clip"]

        def fake_write(val: str) -> None:
            state["clip"] = val

        safety.UNDO.clear()
        with (
            patch.object(system, "_read_clipboard_text", side_effect=fake_read),
            patch.object(system, "_write_clipboard_text", side_effect=fake_write),
        ):
            out = system.clipboard_write("new text")
            self.assertEqual(state["clip"], "new text")
            self.assertIn("clipboard", out.lower())
            self.assertEqual(len(safety.UNDO), 1)
            undid = safety.pop_undo()
            self.assertIn("clipboard write", undid)
            self.assertEqual(state["clip"], "original text")


class FindFilesTests(unittest.TestCase):
    def test_find_files_enforces_allowlist_and_skips_private_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            allowed = root / "allowed"
            outside = root / "outside"
            allowed.mkdir()
            outside.mkdir()

            old_file = allowed / "report_old.pdf"
            new_file = allowed / "report_new.pdf"
            old_file.write_text("old", encoding="utf-8")
            new_file.write_text("new", encoding="utf-8")

            # Private files and folders inside allowlist must be skipped
            (allowed / ".env").write_text("SECRET=1", encoding="utf-8")
            (allowed / ".env.local").write_text("SECRET=2", encoding="utf-8")
            ssh_dir = allowed / ".ssh"
            ssh_dir.mkdir()
            (ssh_dir / "report_key.pdf").write_text("key", encoding="utf-8")
            profile_dir = allowed / "User Data"
            profile_dir.mkdir()
            (profile_dir / "report_cookie.pdf").write_text("cookie", encoding="utf-8")

            now = time.time()
            os.utime(old_file, (now - 10 * 86400, now - 10 * 86400))
            os.utime(new_file, (now - 60, now - 60))

            with patch.object(settings, "allowlist", [allowed]):
                # Outside allowlist must raise PermissionError
                with self.assertRaises(PermissionError):
                    system.find_files("report", folder=str(outside))

                # Private folder directly requested must raise PermissionError
                with self.assertRaises(PermissionError):
                    system.find_files("report", folder=str(profile_dir))

                # Glob search defaults to allowlist, sorts newest first, skips private parts
                res = system.find_files("*.pdf")
                self.assertTrue(res.untrusted)
                lines = res.text.splitlines()
                self.assertEqual(len(lines), 2)
                self.assertIn("report_new.pdf", lines[0])
                self.assertIn("report_old.pdf", lines[1])
                self.assertNotIn(".ssh", res.text)
                self.assertNotIn("User Data", res.text)
                self.assertNotIn(".env", res.text)

                # modified_within_days filters out older files
                recent = system.find_files("report", modified_within_days=2)
                self.assertTrue(recent.untrusted)
                self.assertIn("report_new.pdf", recent.text)
                self.assertNotIn("report_old.pdf", recent.text)

                # limit clamps results
                limited = system.find_files("report", limit=1)
                self.assertEqual(len(limited.text.splitlines()), 1)


class SnapWindowTests(unittest.TestCase):
    def test_compute_snap_rect_all_positions_and_negative_monitor(self):
        # Standard work area (e.g. 1920x1040 with 40px taskbar at bottom)
        work = (0, 0, 1920, 1040)
        self.assertEqual(desktop.compute_snap_rect(work, "left"), (0, 0, 960, 1040))
        self.assertEqual(desktop.compute_snap_rect(work, "right"), (960, 0, 960, 1040))
        self.assertEqual(desktop.compute_snap_rect(work, "top_left"), (0, 0, 960, 520))
        self.assertEqual(desktop.compute_snap_rect(work, "top_right"), (960, 0, 960, 520))
        self.assertEqual(desktop.compute_snap_rect(work, "bottom_left"), (0, 520, 960, 520))
        self.assertEqual(desktop.compute_snap_rect(work, "bottom_right"), (960, 520, 960, 520))
        self.assertEqual(desktop.compute_snap_rect(work, "maximize"), (0, 0, 1920, 1040))
        self.assertEqual(desktop.compute_snap_rect(work, "center", (800, 600)), (560, 220, 800, 600))

        # Left-of-primary monitor with negative left coordinate
        left_work = (-1920, 0, 0, 1040)
        self.assertEqual(desktop.compute_snap_rect(left_work, "left"), (-1920, 0, 960, 1040))
        self.assertEqual(desktop.compute_snap_rect(left_work, "right"), (-960, 0, 960, 1040))
        self.assertEqual(desktop.compute_snap_rect(left_work, "center", (1000, 500)), (-1460, 270, 1000, 500))


class MultiMonitorTests(unittest.IsolatedAsyncioTestCase):
    def test_vision_select_monitor_and_negative_coordinate_mapping(self):
        screens = [
            {"left": -1920, "top": 0, "width": 1920, "height": 1080},
            {"left": 0, "top": 0, "width": 2560, "height": 1440, "is_primary": True},
        ]
        virtual = {"left": -1920, "top": 0, "width": 4480, "height": 1440}

        # Active monitor matches foreground monitor on left-of-primary screen
        with patch.object(vision, "_active_monitor_rect", return_value=(-1920, 0, 0, 1080)):
            chosen = vision._select_monitor(screens, virtual, "active")
        self.assertEqual(chosen["left"], -1920)

        self.assertEqual(vision._select_monitor(screens, virtual, "primary")["left"], 0)
        self.assertEqual(vision._select_monitor(screens, virtual, "all"), virtual)
        # Primary is always monitor "1", secondaries are "2", "3", ...
        self.assertEqual(vision._select_monitor(screens, virtual, "1")["left"], 0)
        self.assertEqual(vision._select_monitor(screens, virtual, "2")["left"], -1920)

        # Negative coordinate mapping round-trip
        geo = {"left": -1920, "top": -100, "scale": 0.5, "w": 960, "h": 540}
        ix, iy = vision.screen_to_image(-1520, 100, geo)
        self.assertAlmostEqual(ix, 200.0)
        self.assertAlmostEqual(iy, 100.0)
        with patch.dict(vision._last, geo, clear=False):
            self.assertEqual(vision.to_screen(ix, iy), (-1520, 100))

    def test_prompt_and_routing_expose_multi_monitor_capability(self):
        fake_monitors = [
            {"handle": 1, "monitor": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040), "primary": True},
            {"handle": 2, "monitor": (1920, 0, 4480, 1440), "work": (1920, 0, 4480, 1400), "primary": False},
        ]
        with (
            patch.object(desktop, "list_monitors", return_value=fake_monitors),
            patch.object(prompt, "visible_windows_summary", return_value="Notepad (notepad.exe)"),
        ):
            summary = desktop.monitors_summary()
            self.assertIn("2 connected", summary)
            self.assertIn("[1] 1920x1080 (primary)", summary)
            self.assertIn("[2] 2560x1440 (right of primary)", summary)

            sys_prompt = prompt.build("check my second monitor", "Desktop")["content"]
            self.assertIn('screenshot(monitor="2")', sys_prompt)
            self.assertIn("- Monitors: 2 connected:", sys_prompt)

        routed = {t.name for t in select_tools("check my second monitor", "Desktop", [], True, 0)}
        self.assertIn("screenshot", routed)

    async def test_marks_validates_against_virtual_desktop_negative_coords(self):
        emitted: list[tuple[str, dict]] = []

        def fake_emit(kind, **payload):
            emitted.append((kind, payload))

        with (
            patch.object(marks, "_virtual_desktop", return_value=(-1920, 0, 3840, 1080)),
            patch.object(marks, "_place", new=AsyncMock(return_value=(-1500, 200, 120, 40))),
            patch.object(marks, "_Watcher", return_value=MagicMock()),
            patch.object(bus, "emit", side_effect=fake_emit),
        ):
            out = await marks.mark_screen([{"x": 100, "y": 100, "label": "1", "note": "Click here"}])

        self.assertIn("Marked: 1.", out)
        mark_events = [p for k, p in emitted if k == "marks"]
        self.assertEqual(len(mark_events), 1)
        self.assertEqual(mark_events[0]["items"][0]["x"], -1500)


class GuidedAutoAdvanceAndProgressTests(unittest.TestCase):
    def test_watcher_auto_next_triggers_after_settle_on_click(self):
        fired = threading.Event()
        received: list[list[dict]] = []

        def on_adv(items):
            received.append(items)
            fired.set()

        item = {"id": 1, "x": 100, "y": 200, "w": 80, "h": 30, "label": "1", "note": "Settings", "tone": "point"}
        with (
            patch.object(marks, "_root_at", return_value=0),
            patch.object(marks, "AUTO_NEXT_SETTLE", 0.05),
            patch.object(bus, "emit"),
        ):
            watcher = marks._Watcher([item], auto_next=True, on_advance=on_adv, start_thread=False)
            watcher._on_click(120, 215, None, True)
            self.assertTrue(fired.wait(timeout=1.0))

        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0]["note"], "Settings")

    def test_bus_progress_emits_structured_message(self):
        emitted: list[tuple[str, dict]] = []
        with patch.object(bus, "emit", side_effect=lambda t, **kw: emitted.append((t, kw))):
            bus.progress(2, 5, "Opening Settings…")
            bus.progress(0, 0)

        self.assertEqual(emitted[0], ("progress", {"step": 2, "total": 5, "label": "Opening Settings…"}))
        self.assertEqual(emitted[1], ("progress", {"step": 0, "total": 0, "label": ""}))

    def test_agent_on_mark_auto_next_spawns_silent_continuation(self):
        agent = Agent.__new__(Agent)
        agent.listening = False
        agent.confirm_future = None
        agent.task = None
        spawned: list[str] = []

        async def fake_start(text: str, *, silent_ack: bool = False):
            spawned.append(f"{silent_ack}:{text}")

        agent.start_command = fake_start  # type: ignore[method-assign]
        agent._spawn = lambda coro: coro.close()  # type: ignore[method-assign]

        # Calling with a mock _spawn that runs the coroutine synchronously via asyncio.run
        import asyncio
        agent._spawn = lambda coro: asyncio.run(coro)  # type: ignore[method-assign]
        agent._on_mark_auto_next([{"note": "File menu", "label": "1"}])
        self.assertEqual(len(spawned), 1)
        self.assertTrue(spawned[0].startswith("True:I clicked File menu."))


if __name__ == "__main__":
    unittest.main()

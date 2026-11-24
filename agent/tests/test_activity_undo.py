from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from deskai import agent as agent_mod
from deskai import safety


class UndoByIdTests(unittest.TestCase):
    def setUp(self) -> None:
        safety.UNDO.clear()

    def tearDown(self) -> None:
        safety.UNDO.clear()

    def test_push_undo_assigns_unique_ids_and_undo_by_id_removes_target(self) -> None:
        calls: list[str] = []
        id1 = safety.push_undo("first action", lambda: (calls.append("first"), "reverted 1")[1])
        id2 = safety.push_undo("second action", lambda: (calls.append("second"), "reverted 2")[1])

        self.assertNotEqual(id1, id2)
        self.assertTrue(safety.has_undo(id1))
        self.assertTrue(safety.has_undo(id2))

        ok, msg = safety.undo_by_id(id1)
        self.assertTrue(ok)
        self.assertIn("Undid: first action", msg)
        self.assertIn("reverted 1", msg)
        self.assertEqual(calls, ["first"])
        self.assertFalse(safety.has_undo(id1))
        self.assertTrue(safety.has_undo(id2))

        # Re-undoing the same id fails gracefully.
        ok_again, msg_again = safety.undo_by_id(id1)
        self.assertFalse(ok_again)
        self.assertIn("no longer be undone", msg_again)

        # pop_undo still works on remaining entry.
        pop_msg = safety.pop_undo()
        self.assertIn("Undid: second action", pop_msg)
        self.assertEqual(calls, ["first", "second"])

    def test_undo_by_id_catches_callback_exception(self) -> None:
        def boom() -> str:
            raise OSError("disk locked")

        uid = safety.push_undo("broken undo", boom)
        ok, msg = safety.undo_by_id(uid)
        self.assertFalse(ok)
        self.assertIn("Could not undo broken undo", msg)
        self.assertIn("disk locked", msg)


class HistoryPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        safety.UNDO.clear()

    def tearDown(self) -> None:
        safety.UNDO.clear()

    def test_record_load_trim_and_mark_undone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = Path(tmp) / "history.jsonl"
            uid = safety.push_undo("move report.pdf", lambda: "Moved back.")

            # Write 55 entries to verify trimming to last 50.
            for i in range(55):
                safety.record_history(
                    f"command {i}",
                    f"summary {i}",
                    [{"tool": "move_path", "label": "Moving…", "result": "ok"}],
                    undo_id=uid if i == 54 else None,
                    undo_label="move report.pdf" if i == 54 else None,
                    path=hist_path,
                )

            items = safety.load_history(path=hist_path)
            self.assertEqual(len(items), safety.HISTORY_MAX)
            # Newest-first ordering.
            self.assertEqual(items[0]["command"], "command 54")
            self.assertEqual(items[-1]["command"], "command 5")
            self.assertTrue(items[0]["can_undo"])
            self.assertFalse(items[0]["undone"])

            # Mark undone and verify persistence.
            changed = safety.mark_history_undone(uid, path=hist_path)
            self.assertTrue(changed)
            items_after = safety.load_history(path=hist_path)
            self.assertTrue(items_after[0]["undone"])
            self.assertFalse(items_after[0]["can_undo"])


class AgentHistoryBusTests(unittest.TestCase):
    def setUp(self) -> None:
        safety.UNDO.clear()

    def tearDown(self) -> None:
        safety.UNDO.clear()

    def test_on_ui_get_history_and_undo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = Path(tmp) / "history.jsonl"
            uid = safety.push_undo("copy text", lambda: "Clipboard restored.")
            safety.record_history(
                "Copy hello",
                "Copied hello.",
                [{"tool": "clipboard_write", "label": "Copying to the clipboard…", "result": "Copied"}],
                undo_id=uid,
                undo_label="copy text",
                path=hist_path,
            )

            emitted: list[tuple[str, dict]] = []

            def fake_emit(type_: str, **payload) -> None:
                emitted.append((type_, payload))

            ag = object.__new__(agent_mod.Agent)
            with (
                mock.patch.object(safety, "HISTORY_FILE", hist_path),
                mock.patch.object(agent_mod.bus, "emit", side_effect=fake_emit),
            ):
                asyncio.run(ag.on_ui({"type": "get_history"}))
                self.assertEqual(emitted[-1][0], "history")
                self.assertEqual(len(emitted[-1][1]["items"]), 1)
                self.assertTrue(emitted[-1][1]["items"][0]["can_undo"])

                emitted.clear()
                asyncio.run(ag.on_ui({"type": "undo", "id": uid}))
                types = [t for t, _ in emitted]
                self.assertIn("undo_result", types)
                self.assertIn("history", types)
                undo_payload = dict(emitted)["undo_result"]
                self.assertTrue(undo_payload["ok"])
                self.assertIn("Clipboard restored.", undo_payload["message"])
                hist_payload = dict(emitted)["history"]
                self.assertTrue(hist_payload["items"][0]["undone"])
                self.assertFalse(hist_payload["items"][0]["can_undo"])


if __name__ == "__main__":
    unittest.main()

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from deskai import brain, safety
from deskai.agent import Agent, DECLINED, _scheduled_label
from deskai.bus import bus
from deskai.tools import browser
from deskai.tools.scheduler import _schedule_task_q


class ApprovalStoreTests(unittest.TestCase):
    def test_persistence_exact_match_revocation_and_corrupt_file(self):
        rule = safety.domain_approval("https://Example.org:443/path")
        self.assertEqual(rule, safety.domain_approval("https://example.org"))
        for url in ("https://www.example.org", "http://example.org", "https://example.org:444"):
            self.assertNotEqual(rule, safety.domain_approval(url))
        self.assertIsNone(safety.domain_approval("https://example.org@evil.example"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "approvals.json"
            with patch.object(safety, "APPROVALS_FILE", path):
                rows = safety.grant_approval(rule)
                self.assertEqual(rows, safety.grant_approval(rule))
                self.assertTrue(safety.has_approval(rule))
                with self.assertRaises(PermissionError):
                    safety.protect_approvals(path.parent, subtree=True)
                self.assertEqual(safety.revoke_approval(rows[0]["id"]), [])
                self.assertFalse(safety.has_approval(rule))
                path.write_text('{', encoding="utf-8")
                self.assertFalse(safety.has_approval(rule))
                self.assertEqual(safety.revoke_approval(), [])


class ApprovalAgentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.agent = Agent.__new__(Agent)
        self.agent.loop = asyncio.get_running_loop()
        self.agent.text_mode = False
        self.agent.confirm_future = None
        self.agent.tts = Mock()
        self.agent.stt = Mock()
        self.agent.recorder = Mock(recording=False, next_segment=Mock(return_value=None))
        self.agent.listening = False
        self.addCleanup(patch.stopall)
        self.emit = patch.object(bus, "emit").start()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patch.object(safety, "APPROVALS_FILE", Path(directory.name) / "approvals.json").start()

    async def prompt(self, rule=None):
        task = asyncio.create_task(self.agent.confirm("Do it?", approval=rule))
        await asyncio.sleep(0)
        return task, self.agent._confirm_id

    async def reply(self, identifier, decision):
        await self.agent.on_ui({"type": "confirm_reply", "id": identifier, "decision": decision})

    async def test_first_reply_wins_and_stale_voice_or_click_cannot_approve(self):
        task, first = await self.prompt()
        stale = self.agent.confirm_future
        await self.reply(first, "always")
        self.assertFalse(stale.done())
        await self.reply(first, "no")
        self.assertFalse(await task)
        task, second = await self.prompt()
        self.agent.stt.transcribe.return_value = "yes"
        await self.agent._answer_confirm(None, stale)
        await self.reply(first, "yes")
        self.assertFalse(self.agent.confirm_future.done())
        await self.agent._answer_confirm(None, self.agent.confirm_future)
        await self.reply(second, "no")
        self.assertTrue(await task)
        self.emit.assert_any_call("confirm", id="", question="", always_target="")

    async def test_cancel_clears_prompt_and_ignores_late_click(self):
        task, identifier = await self.prompt()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNone(self.agent.confirm_future)
        await self.reply(identifier, "yes")
        self.emit.assert_any_call("confirm", id="", question="", always_target="")

    async def test_always_revocation_and_forbidden_scopes(self):
        rule = await self.agent._standing_scope("power", {"action": "sleep"})
        task, identifier = await self.prompt(rule)
        await self.reply(identifier, "always")
        self.assertTrue(await task)
        self.assertTrue(await self.agent.confirm("Do it?", approval=rule))
        await self.agent.on_ui({"type": "revoke_approval", "id": ""})
        self.assertTrue(safety.has_approval(rule))
        await self.agent.on_ui({"type": "revoke_all_approvals"})
        self.assertFalse(safety.has_approval(rule))
        for name, args in (("run_powershell", {"command": "Get-Date"}), ("delete_paths", {"paths": ["a", "b"]}),
                           ("power", {"action": "shutdown"})):
            self.assertIsNone(await self.agent._standing_scope(name, args))
        with patch.object(self.agent, "confirm", AsyncMock(return_value=False)):
            self.assertEqual(await self.agent._execute(brain.ToolCall("1", "run_powershell", {"command": "Get-Date"})),
                             (DECLINED, None))

    async def test_timeout_declines_and_clears_prompt(self):
        with patch("deskai.agent.settings", Mock(confirm_timeout=-2, wake_word="")):
            task, identifier = await self.prompt()
            self.assertFalse(await task)
        await self.reply(identifier, "yes")
        self.emit.assert_any_call("confirm", id="", question="", always_target="")

    async def test_failed_save_does_not_approve_or_invalidate_one_time_reply(self):
        rule = safety.ApprovalScope("tool", "Put the PC to sleep")
        task, identifier = await self.prompt(rule)
        with patch("deskai.agent.grant_approval", side_effect=OSError):
            await self.reply(identifier, "always")
        self.assertFalse(self.agent.confirm_future.done())
        self.assertEqual(self.emit.call_args_list[-2].kwargs["confirm_id"], identifier)
        await self.reply(identifier, "yes")
        self.assertFalse(self.agent.confirm_future.done())
        await self.reply(self.agent._confirm_id, "yes")
        self.assertTrue(await task)
        self.assertFalse(safety.has_approval(rule))

    async def test_workflow_rule_matches_revision_and_schedule_only(self):
        args = {"kind": "workflow", "workflow": "Morning", "schedule": "daily at 9am"}
        self.assertIn("Schedule workflow", _schedule_task_q({**args, "kind": "reminder"}))
        with patch("deskai.agent.wf_mod.get_workflow", side_effect=[{"slug": "morning", "steps": ["a"]},
                                                                  {"slug": "morning", "steps": ["b"]}]):
            rule = await self.agent._standing_scope("schedule_task", args)
            self.assertEqual(rule.scope, "workflow")
            self.assertEqual(args["workflow"], "morning")
            self.assertNotEqual(rule, await self.agent._standing_scope("schedule_task", args))

    async def test_browser_scope_never_applies_to_sensitive_fields_or_submit(self):
        target = {"origin": "https://example.org", "ticket": "test", "label": "Search", "signals": "",
                  "type": "text", "autocomplete": "", "submits": False, "uncertain": False}
        confirm = AsyncMock(return_value=False)
        with patch.object(browser.bridge, "confirm", confirm), patch.object(browser, "_inspect", AsyncMock(return_value=target)):
            await browser.browser_type("test")
            self.assertEqual(confirm.call_args.kwargs["approval"], safety.domain_approval(target["origin"]))
            await browser.browser_type("test", submit=True)
            self.assertEqual(confirm.call_args.kwargs, {})
            target["type"] = "password"
            await browser.browser_type("test")
            self.assertEqual(confirm.call_args.kwargs, {})

    async def test_background_results_and_scheduled_undo(self):
        await self.agent._fire_reminder({"label": "Tea"})
        await self.agent._on_watch_event({"title": "Build", "detail": "Completed"})
        self.agent.history = []
        undo_id = "undo-for-test"
        with patch("deskai.agent.UNDO", []) as entries, patch("deskai.agent.foreground_info"), \
                patch("deskai.agent.clear_marks"), patch("deskai.agent.record_history"), patch("deskai.agent.load_history"):
            async def think(*args, **kwargs):
                entries.append(Mock(id=undo_id, label="Restore"))
                return "Finished the workflow."
            self.agent._think_and_act = think
            token = _scheduled_label.set("Morning")
            try:
                await self.agent._command("Run Morning", silent_ack=True)
            finally:
                _scheduled_label.reset(token)
        cards = [kw for (kind,), kw in self.emit.call_args_list if kind == "shelf_item"]
        self.assertEqual([card["kind"] for card in cards], ["reminder", "watch", "schedule"])
        self.assertEqual(len({card["id"] for card in cards}), 3)
        self.assertEqual(cards[-1]["undo_id"], undo_id)

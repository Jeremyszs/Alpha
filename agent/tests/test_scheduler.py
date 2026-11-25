import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from deskai import scheduler as sched_mod
from deskai.agent import Agent
from deskai.bus import bus
from deskai.tools import REGISTRY, invoke, select_tools

TZ = timezone(timedelta(hours=7))


class SchedulerTimeAndCronTests(unittest.TestCase):
    def test_one_shot_durations_and_clock_times(self):
        # Wednesday 2026-11-25 14:00+07:00
        now = datetime(2026, 11, 25, 14, 0, 0, tzinfo=TZ)

        dt1, desc1 = sched_mod.parse_one_shot(when="in 20 minutes", now=now)
        self.assertEqual(dt1, datetime(2026, 11, 25, 14, 20, 0, tzinfo=TZ))
        self.assertIn("20m", desc1)

        dt2, _ = sched_mod.parse_one_shot(when="in 1 hour 30 minutes", now=now)
        self.assertEqual(dt2, datetime(2026, 11, 25, 15, 30, 0, tzinfo=TZ))

        dt3, desc3 = sched_mod.parse_one_shot(when="at 5pm", now=now)
        self.assertEqual(dt3, datetime(2026, 11, 25, 17, 0, 0, tzinfo=TZ))
        self.assertIn("Today at 17:00", desc3)

        # Bare clock time already passed today rolls forward to tomorrow
        dt4, desc4 = sched_mod.parse_one_shot(when="at 9am", now=now)
        self.assertEqual(dt4, datetime(2026, 11, 26, 9, 0, 0, tzinfo=TZ))
        self.assertIn("Tomorrow at 09:00", desc4)

        dt5, _ = sched_mod.parse_one_shot(when="tomorrow at 8:30am", now=now)
        self.assertEqual(dt5, datetime(2026, 11, 26, 8, 30, 0, tzinfo=TZ))

        dt6, _ = sched_mod.parse_one_shot(delay_seconds=90, now=now)
        self.assertEqual(dt6, datetime(2026, 11, 25, 14, 1, 30, tzinfo=TZ))

        with self.assertRaises(ValueError):
            sched_mod.parse_one_shot(delay_seconds=0, now=now)
        with self.assertRaises(ValueError):
            sched_mod.parse_one_shot(when="not a valid time", now=now)

    def test_recurrence_and_cron_next_run_weekday_rollover(self):
        cron, label = sched_mod.parse_recurrence("every weekday at 9am")
        self.assertEqual(cron, "0 9 * * 1-5")
        self.assertEqual(label, "Every weekday at 09:00")

        # Friday 2026-11-27 09:00+07:00 -> next weekday must skip Sat/Sun to Mon 2026-11-30 09:00
        fri = datetime(2026, 11, 27, 9, 0, 0, tzinfo=TZ)
        next_mon = sched_mod.next_cron_run(cron, after=fri)
        self.assertEqual(next_mon, datetime(2026, 11, 30, 9, 0, 0, tzinfo=TZ))

        # Direct 5-field cron step
        cron15, label15 = sched_mod.parse_recurrence("*/15 * * * *")
        self.assertEqual(cron15, "*/15 * * * *")
        self.assertEqual(label15, "Every 15 minutes")
        self.assertEqual(
            sched_mod.next_cron_run(cron15, after=datetime(2026, 11, 25, 14, 15, 0, tzinfo=TZ)),
            datetime(2026, 11, 25, 14, 30, 0, tzinfo=TZ),
        )

        # Specific days of week
        cron_mw, _ = sched_mod.parse_recurrence("every monday and wednesday at 14:30")
        self.assertEqual(cron_mw, "30 14 * * 1,3")
        # Wed 14:30 -> next Mon 14:30
        self.assertEqual(
            sched_mod.next_cron_run(cron_mw, after=datetime(2026, 11, 25, 14, 30, 0, tzinfo=TZ)),
            datetime(2026, 11, 30, 14, 30, 0, tzinfo=TZ),
        )

        with self.assertRaises(ValueError):
            sched_mod.parse_cron("99 * * * *")
        with self.assertRaises(ValueError):
            sched_mod.parse_cron("0 9 * *")


class SchedulerPersistenceTests(unittest.TestCase):
    def test_atomic_persistence_toggle_pop_and_cancel(self):
        now = datetime(2026, 11, 25, 14, 0, 0, tzinfo=TZ)
        with tempfile.TemporaryDirectory() as directory:
            sched_file = Path(directory) / "schedules.json"

            t1 = sched_mod.add_timer("Check the oven", delay_seconds=1200, now=now, path=sched_file)
            self.assertTrue(sched_file.exists())
            self.assertFalse(sched_file.with_suffix(".json.tmp").exists())
            self.assertEqual(t1["kind"], "reminder")
            self.assertEqual(t1["schedule_type"], "once")

            w1 = sched_mod.add_schedule(
                "Morning Setup",
                kind="workflow",
                workflow="Morning Setup",
                when="every weekday at 9am",
                now=now,
                path=sched_file,
            )
            self.assertEqual(w1["kind"], "workflow")
            self.assertEqual(w1["schedule_type"], "recurring")
            self.assertEqual(w1["cron"], "0 9 * * 1-5")

            # Deterministic listing: earlier next_run_at (14:20) before tomorrow 09:00
            items = sched_mod.list_schedules(path=sched_file)
            self.assertEqual([i["id"] for i in items], [t1["id"], w1["id"]])

            # Toggle off pauses without deleting
            paused = sched_mod.toggle_schedule(w1["id"], False, now=now, path=sched_file)
            self.assertFalse(paused["enabled"])
            self.assertEqual(len(sched_mod.list_schedules(include_disabled=False, path=sched_file)), 1)

            # Pop at 14:20: one-shot timer fires and is removed; paused workflow stays untouched
            due = sched_mod.pop_due_schedules(now=datetime(2026, 11, 25, 14, 20, 0, tzinfo=TZ), path=sched_file)
            self.assertEqual([d["id"] for d in due], [t1["id"]])
            remaining = sched_mod.list_schedules(path=sched_file)
            self.assertEqual([i["id"] for i in remaining], [w1["id"]])

            # Re-enable recurring workflow on Friday 10:00 -> next_run_at jumps to Monday 09:00
            fri_late = datetime(2026, 11, 27, 10, 0, 0, tzinfo=TZ)
            resumed = sched_mod.toggle_schedule(w1["id"], True, now=fri_late, path=sched_file)
            self.assertTrue(resumed["enabled"])
            self.assertEqual(resumed["next_run_at"], datetime(2026, 11, 30, 9, 0, 0, tzinfo=TZ).isoformat(timespec="seconds"))

            # Cancel by case-insensitive label
            removed = sched_mod.cancel_schedule("morning setup", path=sched_file)
            self.assertEqual(removed["id"], w1["id"])
            self.assertEqual(sched_mod.list_schedules(path=sched_file), [])

            with self.assertRaises(KeyError):
                sched_mod.cancel_schedule("missing", path=sched_file)


class SchedulerToolsAndAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_registration_routing_and_invoke(self):
        for name in ("set_timer", "schedule_task", "list_schedules", "cancel_schedule"):
            self.assertIn(name, REGISTRY)
            self.assertEqual(REGISTRY[name].group, "learning")

        for cmd in (
            "remind me in 20 minutes to check the oven",
            "every weekday at 9am run my morning setup workflow",
            "list my active timers",
            "cancel my oven reminder",
        ):
            chosen = {t.name for t in select_tools(cmd, "Desktop", [], has_vision=True, step=0)}
            self.assertIn("set_timer", chosen)
            self.assertIn("schedule_task", chosen)
            self.assertIn("list_schedules", chosen)
            self.assertIn("cancel_schedule", chosen)

        with tempfile.TemporaryDirectory() as directory:
            sched_file = Path(directory) / "schedules.json"
            emitted: list[tuple[str, dict]] = []
            with (
                patch.object(sched_mod, "SCHEDULES_FILE", sched_file),
                patch.object(bus, "emit", side_effect=lambda t, **kw: emitted.append((t, kw))),
            ):
                res_timer = await invoke(
                    REGISTRY["set_timer"],
                    {"label": "Check the oven", "minutes": 20},
                )
                self.assertIn("Check the oven", res_timer.text)
                self.assertTrue(any(t == "schedules" for t, _ in emitted))

                res_wf = await invoke(
                    REGISTRY["schedule_task"],
                    {
                        "label": "Morning Setup",
                        "schedule": "every weekday at 9am",
                        "kind": "workflow",
                        "workflow": "Morning Setup",
                    },
                )
                self.assertIn("Morning Setup", res_wf.text)

                res_list = await invoke(REGISTRY["list_schedules"], {})
                self.assertTrue(res_list.untrusted)
                self.assertIn("Check the oven", res_list.text)
                self.assertIn("Morning Setup", res_list.text)

                res_cancel = await invoke(REGISTRY["cancel_schedule"], {"identifier": "Check the oven"})
                self.assertIn("Cancelled", res_cancel.text)

    async def test_firing_reminders_vs_queued_workflows_and_bus_crud(self):
        now = datetime(2026, 11, 25, 14, 0, 0, tzinfo=TZ)
        agent = Agent.__new__(Agent)
        agent.tts = Mock()
        agent.task = None
        agent.listening = False
        agent.confirm_future = None
        agent._background = set()
        agent._scheduled_runner = None

        started_commands: list[tuple[str, bool]] = []
        active_gate = asyncio.Event()

        async def fake_active_task():
            await active_gate.wait()

        async def fake_start_command(text: str, *, silent_ack: bool = False):
            started_commands.append((text, silent_ack))
            agent.task = asyncio.create_task(asyncio.sleep(0))

        agent.start_command = fake_start_command  # type: ignore[method-assign]

        emitted: list[tuple[str, dict]] = []

        with tempfile.TemporaryDirectory() as directory:
            sched_file = Path(directory) / "schedules.json"
            sched_mod.add_timer("Check the oven", delay_seconds=60, now=now, path=sched_file)
            wf = sched_mod.add_schedule(
                "Morning Setup",
                kind="workflow",
                workflow="Morning Setup",
                when="every day at 14:01",
                now=now,
                path=sched_file,
            )

            with (
                patch.object(sched_mod, "SCHEDULES_FILE", sched_file),
                patch.object(bus, "emit", side_effect=lambda t, **kw: emitted.append((t, kw))),
            ):
                # Simulate an active user command running when both schedules become due.
                agent.task = asyncio.create_task(fake_active_task())

                due = await agent._check_schedules_once(now=datetime(2026, 11, 25, 14, 1, 0, tzinfo=TZ))
                self.assertEqual(len(due), 2)

                # Reminder fires immediately via TTS + Dynamic Island notification without interrupting.
                agent.tts.say.assert_called_once_with("Reminder: Check the oven")
                notif_events = [kw for t, kw in emitted if t == "notification"]
                self.assertTrue(any(n["kind"] == "reminder" and n["body"] == "Check the oven" for n in notif_events))

                # Workflow is queued and has NOT started yet while active command is running.
                await asyncio.sleep(0.02)
                self.assertEqual(started_commands, [])

                # Complete active command -> queued workflow triggers cleanly with silent_ack=True.
                active_gate.set()
                await agent._scheduled_runner
                self.assertEqual(
                    started_commands,
                    [("Run the saved workflow 'Morning Setup'.", True)],
                )

                # Recurring workflow advanced to next day (2026-11-26 14:01) and one-shot reminder was removed.
                remaining = sched_mod.list_schedules(path=sched_file)
                self.assertEqual(len(remaining), 1)
                self.assertEqual(remaining[0]["id"], wf["id"])
                self.assertEqual(
                    remaining[0]["next_run_at"],
                    datetime(2026, 11, 26, 14, 1, 0, tzinfo=TZ).isoformat(timespec="seconds"),
                )

                # Settings bus CRUD: get_schedules, toggle_schedule, delete_schedule
                await agent.on_ui({"type": "get_schedules"})
                self.assertEqual(emitted[-1][0], "schedules")
                self.assertEqual(len(emitted[-1][1]["items"]), 1)

                await agent.on_ui({"type": "toggle_schedule", "id": wf["id"], "enabled": False})
                self.assertEqual(emitted[-1][0], "schedule_result")
                self.assertTrue(emitted[-1][1]["ok"])
                self.assertFalse(sched_mod.list_schedules(path=sched_file)[0]["enabled"])

                await agent.on_ui({"type": "delete_schedule", "id": wf["id"]})
                self.assertEqual(emitted[-1][0], "schedule_result")
                self.assertTrue(emitted[-1][1]["ok"])
                self.assertEqual(sched_mod.list_schedules(path=sched_file), [])


if __name__ == "__main__":
    unittest.main()

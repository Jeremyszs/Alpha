"""Agent tools for timers, reminders, and scheduled workflows (in 'learning' group)."""

from __future__ import annotations

from .. import scheduler as sched
from ..bus import bus
from .base import Result, S, tool


def _broadcast_schedules() -> None:
    try:
        bus.emit("schedules", items=sched.list_schedules())
    except Exception:  # noqa: BLE001
        pass


@tool(
    "set_timer",
    "Set a one-shot timer or spoken reminder (e.g. 'remind me in 20 minutes to check the oven' "
    "or 'at 5pm remind me to send the report').",
    {
        "label": S("What the timer or reminder is for, e.g. 'Check the oven' or 'Send the report'"),
        "minutes": S("Optional relative delay in minutes (can be fractional)", "number"),
        "seconds": S("Optional relative delay in seconds", "number"),
        "hours": S("Optional relative delay in hours (can be fractional)", "number"),
        "at": S("Optional time expression, e.g. 'at 5pm', 'tomorrow at 9am', 'in 20 minutes', or ISO timestamp"),
    },
    ["label"],
    group="learning",
)
def set_timer_tool(
    label: str,
    minutes: float | None = None,
    seconds: float | None = None,
    hours: float | None = None,
    at: str = "",
) -> str:
    delay: float | None = None
    if any(v is not None for v in (hours, minutes, seconds)):
        delay = float(hours or 0) * 3600.0 + float(minutes or 0) * 60.0 + float(seconds or 0)
    entry = sched.add_timer(label=label, delay_seconds=delay, when=at)
    _broadcast_schedules()
    return f"Timer set: '{entry['label']}' ({entry['schedule_text']}, id: {entry['id']})."


def _schedule_task_q(args: dict[str, Any]) -> str | None:
    kind = str(args.get("kind") or "").strip().lower()
    if str(args.get("workflow") or "").strip():
        kind = "workflow"
    elif not kind:
        kind = "command" if str(args.get("command") or "").strip() else "reminder"
    if kind in ("command", "workflow"):
        label = str(args.get("label") or args.get("workflow") or args.get("command") or "task").strip()
        when = str(args.get("schedule") or "").strip()
        return f"Schedule {kind} '{label}' ({when})?"
    return None


@tool(
    "schedule_task",
    "Schedule a one-shot or recurring reminder, saved workflow, or command "
    "(e.g. 'every weekday at 9am run my morning setup workflow', 'daily at 5pm', or 5-field cron '0 9 * * 1-5').",
    {
        "label": S("Short title for the scheduled task"),
        "schedule": S(
            "When to run: recurring phrase ('every weekday at 9am', 'daily at 17:30', 'every 30 minutes'), "
            "5-field cron ('0 9 * * 1-5'), or one-shot ('at 5pm', 'in 20 minutes')"
        ),
        "kind": S("Type of scheduled action: workflow, command, or reminder", enum=list(sched.VALID_KINDS)),
        "workflow": S("Name or slug of a saved workflow to run (when kind='workflow')"),
        "command": S("Natural-language command for Alpha to execute (when kind='command')"),
        "message": S("Spoken reminder text (when kind='reminder')"),
    },
    ["label", "schedule"],
    risk=_schedule_task_q,
    group="learning",
)
def schedule_task_tool(
    label: str,
    schedule: str,
    kind: str = "",
    workflow: str = "",
    command: str = "",
    message: str = "",
) -> str:
    inferred_kind = kind
    if not inferred_kind:
        if workflow.strip():
            inferred_kind = "workflow"
        elif command.strip():
            inferred_kind = "command"
        else:
            inferred_kind = "reminder"
    entry = sched.add_schedule(
        label=label,
        kind=inferred_kind,
        message=message,
        workflow=workflow,
        command=command,
        when=schedule,
    )
    _broadcast_schedules()
    return (
        f"Scheduled {entry['kind']} '{entry['label']}' ({entry['schedule_text']}; "
        f"next run {entry['next_run_at']}, id: {entry['id']})."
    )


@tool(
    "list_schedules",
    "List active timers, reminders, and recurring scheduled workflows or commands.",
    {
        "include_disabled": S("Include paused/disabled schedules (default true)", "boolean"),
    },
    group="learning",
)
def list_schedules_tool(include_disabled: bool = True) -> Result:
    items = sched.list_schedules(include_disabled=include_disabled)
    if not items:
        return Result("No timers or scheduled tasks are set.", untrusted=True)
    lines: list[str] = []
    for item in items:
        state = "enabled" if item.get("enabled", True) else "paused"
        target = item.get("workflow") or item.get("command") or item.get("message") or ""
        extra = f" -> {target}" if target and target != item["label"] else ""
        cron_note = f" [{item['cron']}]" if item.get("cron") else ""
        lines.append(
            f"- [{item['kind']}/{item['schedule_type']}/{state}] {item['label']}{extra} — "
            f"{item['schedule_text']}{cron_note} (next: {item['next_run_at']}, id: {item['id']})"
        )
    return Result("\n".join(lines), untrusted=True)


@tool(
    "cancel_schedule",
    "Cancel and remove an active timer, reminder, or recurring schedule by its id or label.",
    {
        "identifier": S("Schedule id or label (e.g. 'Check the oven' or id from list_schedules)"),
    },
    ["identifier"],
    group="learning",
)
def cancel_schedule_tool(identifier: str) -> str:
    try:
        removed = sched.cancel_schedule(identifier)
    except KeyError:
        return f"No timer or schedule found matching '{identifier}'."
    _broadcast_schedules()
    return f"Cancelled '{removed['label']}'."

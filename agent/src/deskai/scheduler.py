"""Timers, reminders, and recurring scheduled workflows.

Atomic JSON persistence at ~/.deskai/schedules.json.

Each entry has the shape:
  {
    "id": "a1b2c3d4e5f6",
    "kind": "reminder",            # "reminder" | "workflow" | "command"
    "label": "Check the oven",
    "message": "Check the oven",
    "workflow": "",
    "command": "",
    "schedule_type": "once",       # "once" | "recurring"
    "cron": "",                    # 5-field POSIX cron when recurring
    "schedule_text": "In 20 minutes",
    "next_run_at": "2026-11-25T14:22:30+07:00",
    "last_run_at": "",
    "enabled": true,
    "created_at": "2026-11-25T14:02:30+07:00",
    "updated_at": "2026-11-25T14:02:30+07:00"
  }
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import config as _config

log = logging.getLogger("deskai.scheduler")

_DATA_DIR: Path = getattr(_config, "DATA_DIR", Path.home() / ".deskai")
SCHEDULES_FILE: Path = getattr(_config, "SCHEDULES_FILE", _DATA_DIR / "schedules.json")

MAX_SCHEDULES = 100
MAX_LABEL_LEN = 140
MAX_TEXT_LEN = 500
VALID_KINDS = ("reminder", "workflow", "command")
VALID_TYPES = ("once", "recurring")

_LOCK = threading.RLock()

_DOW_NAMES = {
    "sun": 0, "sunday": 0, "sundays": 0,
    "mon": 1, "monday": 1, "mondays": 1,
    "tue": 2, "tues": 2, "tuesday": 2, "tuesdays": 2,
    "wed": 3, "weds": 3, "wednesday": 3, "wednesdays": 3,
    "thu": 4, "thur": 4, "thurs": 4, "thursday": 4, "thursdays": 4,
    "fri": 5, "friday": 5, "fridays": 5,
    "sat": 6, "saturday": 6, "saturdays": 6,
}

_DOW_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

_DURATION_PART_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d)\b",
    re.I,
)

_TIME_RE = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?::(?P<second>\d{2}))?\s*(?P<ampm>am|pm)?\b",
    re.I,
)


def local_now() -> datetime:
    """Return timezone-aware local current time."""
    return datetime.now().astimezone()


def _ensure_aware(dt: datetime | None) -> datetime:
    if dt is None:
        return local_now()
    if dt.tzinfo is None:
        return dt.astimezone()
    return dt


def _parse_iso(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return _ensure_aware(dt)


def _collapse(text: str) -> str:
    return " ".join((text or "").split())


def _parse_clock_time(text: str) -> tuple[int, int, int] | None:
    """Parse a time of day like '5pm', '9:30 am', '17:00', 'noon', 'midnight'."""
    low = text.strip().lower()
    if re.search(r"\bnoon\b", low):
        return (12, 0, 0)
    if re.search(r"\bmidnight\b", low):
        return (0, 0, 0)
    m = _TIME_RE.search(low)
    if not m:
        return None
    hour = int(m.group("hour"))
    minute = int(m.group("minute") or 0)
    second = int(m.group("second") or 0)
    ampm = (m.group("ampm") or "").lower()
    if minute > 59 or second > 59:
        raise ValueError(f"Invalid clock time: {text!r}")
    if ampm:
        if hour < 1 or hour > 12:
            raise ValueError(f"Invalid 12-hour clock time: {text!r}")
        if ampm == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    else:
        if hour > 23:
            raise ValueError(f"Invalid 24-hour clock time: {text!r}")
    return (hour, minute, second)


def _format_clock(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def _format_duration(seconds: float) -> str:
    total = max(1, int(round(seconds)))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if mins:
        parts.append(f"{mins}m")
    if secs and not days and not hours:
        parts.append(f"{secs}s")
    return " ".join(parts) or "1s"


def parse_duration_seconds(text: str) -> float | None:
    """Parse relative durations like 'in 20 minutes', '1h 30m', 'half an hour'."""
    raw = _collapse(text).lower()
    if not raw:
        return None
    if re.fullmatch(r"(?:in\s+)?half\s+an\s+hour", raw):
        return 1800.0
    if re.fullmatch(r"(?:in\s+)?an?\s+hour", raw):
        return 3600.0
    if re.fullmatch(r"(?:in\s+)?a\s+minute", raw):
        return 60.0

    stripped = re.sub(r"^(?:in|after)\s+", "", raw)
    stripped = re.sub(r"\band\b", " ", stripped)
    matches = list(_DURATION_PART_RE.finditer(stripped))
    if not matches:
        return None
    # Verify there is no unrelated trailing text (like "every 5 minutes" or "at 5pm").
    leftover = _DURATION_PART_RE.sub("", stripped).strip(" ,.")
    if leftover:
        return None

    total = 0.0
    for m in matches:
        val = float(m.group("num"))
        unit = m.group("unit").lower()
        if unit.startswith("s"):
            total += val
        elif unit.startswith("m"):
            total += val * 60.0
        elif unit.startswith("h"):
            total += val * 3600.0
        elif unit.startswith("d"):
            total += val * 86400.0
    return total if total > 0 else None


def parse_one_shot(
    *,
    delay_seconds: float | None = None,
    when: str = "",
    now: datetime | None = None,
) -> tuple[datetime, str]:
    """Resolve a one-shot target timestamp and human-readable description."""
    base = _ensure_aware(now)
    if delay_seconds is not None:
        secs = float(delay_seconds)
        if secs <= 0:
            raise ValueError("Timer duration must be greater than zero.")
        target = base + timedelta(seconds=secs)
        return target, f"In {_format_duration(secs)} ({target.strftime('%H:%M')})"

    raw = _collapse(when)
    if not raw:
        raise ValueError("Specify a duration (e.g. 'in 20 minutes') or a time (e.g. 'at 5pm').")

    # 1. Relative duration
    dur = parse_duration_seconds(raw)
    if dur is not None:
        target = base + timedelta(seconds=dur)
        return target, f"In {_format_duration(dur)} ({target.strftime('%H:%M')})"

    # 2. ISO-8601 datetime
    iso_dt = _parse_iso(raw)
    if iso_dt is not None:
        if iso_dt <= base:
            raise ValueError(f"Scheduled time '{raw}' is in the past.")
        return iso_dt, iso_dt.strftime("%Y-%m-%d %H:%M")

    # 3. Natural clock time ("at 5pm", "tomorrow at 9am", "today at 17:30")
    low = raw.lower()
    day_offset = 0
    explicit_today = False
    if "tomorrow" in low:
        day_offset = 1
    elif "today" in low:
        explicit_today = True

    cleaned = re.sub(r"\b(at|today|tomorrow|on)\b", " ", low)
    clock = _parse_clock_time(cleaned)
    if clock is None:
        raise ValueError(
            f"Could not understand time '{raw}'. Try 'in 20 minutes', 'at 5pm', or 'tomorrow at 9am'."
        )
    hour, minute, second = clock
    target = base.replace(hour=hour, minute=minute, second=second, microsecond=0) + timedelta(days=day_offset)
    if target <= base:
        if day_offset == 0 and not explicit_today:
            target += timedelta(days=1)
        else:
            raise ValueError(f"Scheduled time '{raw}' is already in the past.")

    day_label = "Today" if target.date() == base.date() else (
        "Tomorrow" if target.date() == (base + timedelta(days=1)).date()
        else target.strftime("%a %b %d")
    )
    return target, f"{day_label} at {_format_clock(hour, minute)}"


# ------------------------------------------------------------------ cron engine


def _parse_cron_field(
    expr: str,
    min_val: int,
    max_val: int,
    *,
    is_dow: bool = False,
) -> tuple[set[int], bool]:
    """Parse one 5-field cron component into (allowed_values, is_wildcard)."""
    raw = expr.strip().lower()
    if not raw:
        raise ValueError("Empty cron field.")
    if is_dow:
        for name, num in _DOW_NAMES.items():
            raw = re.sub(rf"\b{name}\b", str(num), raw)

    is_wild = raw == "*"
    values: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Invalid cron field: {expr!r}")
        step = 1
        if "/" in part:
            base_part, step_str = part.split("/", 1)
            if not step_str.isdigit() or int(step_str) <= 0:
                raise ValueError(f"Invalid cron step in {expr!r}")
            step = int(step_str)
        else:
            base_part = part

        if base_part == "*":
            lo, hi = min_val, max_val
        elif "-" in base_part:
            lo_s, hi_s = base_part.split("-", 1)
            if not (lo_s.isdigit() and hi_s.isdigit()):
                raise ValueError(f"Invalid cron range in {expr!r}")
            lo, hi = int(lo_s), int(hi_s)
        else:
            if not base_part.isdigit():
                raise ValueError(f"Invalid cron value in {expr!r}")
            lo = hi = int(base_part)

        if is_dow:
            # Standard POSIX cron accepts 7 as Sunday (0).
            lo_was_7 = lo == 7
            if lo == 7:
                lo = 0
            if hi == 7 and lo_was_7:
                hi = 0

        if lo < min_val or hi > (7 if is_dow else max_val) or lo > hi:
            raise ValueError(f"Cron value out of range in {expr!r}")

        for v in range(lo, hi + 1, step):
            values.add(0 if (is_dow and v == 7) else v)

    if not values:
        raise ValueError(f"Cron field matched no values: {expr!r}")
    return values, is_wild


def parse_cron(expr: str) -> tuple[set[int], set[int], set[int], bool, set[int], set[int], bool]:
    """Validate and parse a 5-field POSIX cron expression: min hour dom mon dow."""
    parts = _collapse(expr).split()
    if len(parts) != 5:
        raise ValueError(f"Cron expression must have 5 fields (min hour dom mon dow), got: {expr!r}")
    minutes, _ = _parse_cron_field(parts[0], 0, 59)
    hours, _ = _parse_cron_field(parts[1], 0, 23)
    doms, dom_wild = _parse_cron_field(parts[2], 1, 31)
    months, _ = _parse_cron_field(parts[3], 1, 12)
    dows, dow_wild = _parse_cron_field(parts[4], 0, 6, is_dow=True)
    return minutes, hours, doms, dom_wild, months, dows, dow_wild


def _cron_dow(dt: datetime) -> int:
    # Python weekday(): Mon=0..Sun=6 -> POSIX cron: Sun=0, Mon=1..Sat=6
    return (dt.weekday() + 1) % 7


def next_cron_run(cron_expr: str, after: datetime | None = None) -> datetime:
    """Compute the next strictly-future local datetime matching a 5-field cron."""
    minutes, hours, doms, dom_wild, months, dows, dow_wild = parse_cron(cron_expr)
    base = _ensure_aware(after)
    candidate = (base + timedelta(minutes=1)).replace(second=0, microsecond=0)
    limit = base + timedelta(days=366 * 5)

    while candidate <= limit:
        if candidate.month not in months:
            if candidate.month == 12:
                candidate = candidate.replace(year=candidate.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                candidate = candidate.replace(month=candidate.month + 1, day=1, hour=0, minute=0)
            continue

        dom_match = candidate.day in doms
        dow_match = _cron_dow(candidate) in dows
        if dom_wild and dow_wild:
            day_ok = True
        elif dom_wild:
            day_ok = dow_match
        elif dow_wild:
            day_ok = dom_match
        else:
            day_ok = dom_match or dow_match

        if not day_ok:
            candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if candidate.hour not in hours:
            candidate = (candidate + timedelta(hours=1)).replace(minute=0)
            continue

        if candidate.minute not in minutes:
            candidate += timedelta(minutes=1)
            continue

        return candidate

    raise ValueError(f"No future run found within 5 years for cron expression {cron_expr!r}")


def parse_recurrence(schedule: str) -> tuple[str, str]:
    """Convert a 5-field cron or natural recurring phrase into (cron, human_label)."""
    raw = _collapse(schedule)
    if not raw:
        raise ValueError("Recurring schedule cannot be empty.")

    # Direct 5-field cron
    parts = raw.split()
    if len(parts) == 5:
        try:
            parse_cron(raw)
            return raw, describe_cron(raw)
        except ValueError:
            pass

    low = raw.lower()

    # "every N minutes" / "every minute"
    m_min = re.fullmatch(r"every\s+(?:(\d+)\s+)?minutes?", low)
    if m_min:
        n = int(m_min.group(1) or 1)
        if n < 1 or n > 59:
            raise ValueError("Minute interval must be between 1 and 59.")
        cron = "* * * * *" if n == 1 else f"*/{n} * * * *"
        return cron, ("Every minute" if n == 1 else f"Every {n} minutes")

    # "every N hours" / "hourly" / "every hour"
    if low in {"hourly", "every hour"}:
        return "0 * * * *", "Every hour"
    m_hr = re.fullmatch(r"every\s+(\d+)\s+hours?(?:\s+at\s+:?(\d{1,2}))?", low)
    if m_hr:
        n = int(m_hr.group(1))
        minute = int(m_hr.group(2) or 0)
        if n < 1 or n > 23 or minute > 59:
            raise ValueError("Hour interval must be between 1 and 23.")
        cron = f"{minute} */{n} * * *"
        return cron, f"Every {n} hours"

    # Parse optional time of day (default 09:00 if omitted on day-based schedules)
    has_day_phrase = bool(re.search(
        r"\b(daily|every\s+day|weekdays?|weekends?|weekly|"
        r"mon|mondays?|tue|tues|tuesdays?|wed|weds|wednesdays?|thu|thur|thurs|thursdays?|"
        r"fri|fridays?|sat|saturdays?|sun|sundays?)\b",
        low,
    ))
    if not has_day_phrase:
        raise ValueError(
            f"Could not parse recurring schedule '{raw}'. "
            "Use a phrase like 'every weekday at 9am', 'daily at 5:30pm', or a 5-field cron like '0 9 * * 1-5'."
        )

    time_part = low.split(" at ", 1)[1] if " at " in low else low
    clock = _parse_clock_time(time_part)
    hour, minute = (clock[0], clock[1]) if clock is not None else (9, 0)

    if re.search(r"\b(weekdays?|mon(?:day)?\s*(?:-|to|through)\s*fri(?:day)?)\b", low):
        cron = f"{minute} {hour} * * 1-5"
        return cron, f"Every weekday at {_format_clock(hour, minute)}"
    if re.search(r"\bweekends?\b", low):
        cron = f"{minute} {hour} * * 0,6"
        return cron, f"Every weekend at {_format_clock(hour, minute)}"
    if re.search(r"\b(daily|every\s+day)\b", low):
        cron = f"{minute} {hour} * * *"
        return cron, f"Every day at {_format_clock(hour, minute)}"

    # Specific day(s) of week ("every monday at 9am", "every mon and wed at 14:00")
    found_days: list[int] = []
    for token in re.findall(r"[a-z]+", low):
        if token in _DOW_NAMES:
            d = _DOW_NAMES[token]
            if d not in found_days:
                found_days.append(d)
    if found_days:
        found_days.sort()
        dow_expr = ",".join(str(d) for d in found_days)
        names = ", ".join(_DOW_SHORT[d] for d in found_days)
        return f"{minute} {hour} * * {dow_expr}", f"Every {names} at {_format_clock(hour, minute)}"

    if "weekly" in low:
        return f"{minute} {hour} * * 1", f"Every Mon at {_format_clock(hour, minute)}"

    raise ValueError(f"Could not parse recurring schedule '{raw}'.")


def describe_cron(cron_expr: str) -> str:
    """Produce a concise human description for common 5-field cron expressions."""
    parts = _collapse(cron_expr).split()
    if len(parts) != 5:
        return cron_expr
    mi, hr, dom, mon, dow = parts
    if cron_expr == "* * * * *":
        return "Every minute"
    if mi.startswith("*/") and hr == dom == mon == dow == "*":
        return f"Every {mi[2:]} minutes"
    if mi == "0" and hr == "*" and dom == mon == dow == "*":
        return "Every hour"
    if mi.isdigit() and hr.isdigit() and dom == "*" and mon == "*":
        t = _format_clock(int(hr), int(mi))
        if dow == "*":
            return f"Every day at {t}"
        if dow in {"1-5", "1,2,3,4,5"}:
            return f"Every weekday at {t}"
        if dow in {"0,6", "6,0"}:
            return f"Every weekend at {t}"
        if all(p.isdigit() and 0 <= int(p) <= 7 for p in dow.split(",")):
            names = ", ".join(_DOW_SHORT[int(p) % 7] for p in dow.split(","))
            return f"Every {names} at {t}"
    return f"Cron ({cron_expr})"


def is_recurring_phrase(text: str) -> bool:
    raw = _collapse(text)
    if not raw:
        return False
    parts = raw.split()
    if len(parts) == 5:
        try:
            parse_cron(raw)
            return True
        except ValueError:
            pass
    return bool(re.search(r"\b(every|daily|weekly|hourly|weekdays?|weekends?)\b", raw, re.I))


# ------------------------------------------------------------------ persistence


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(staging, path)


def _normalize_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "reminder").strip().lower()
    if kind not in VALID_KINDS:
        kind = "reminder"
    schedule_type = str(raw.get("schedule_type") or "once").strip().lower()
    if schedule_type not in VALID_TYPES:
        schedule_type = "recurring" if raw.get("cron") else "once"
    label = _collapse(str(raw.get("label") or ""))[:MAX_LABEL_LEN]
    message = str(raw.get("message") or "").strip()[:MAX_TEXT_LEN]
    workflow = _collapse(str(raw.get("workflow") or ""))[:MAX_LABEL_LEN]
    command = str(raw.get("command") or "").strip()[:MAX_TEXT_LEN]
    if not label:
        label = (message or workflow or command)[:MAX_LABEL_LEN]
    if not label:
        return None
    cron = _collapse(str(raw.get("cron") or ""))
    if schedule_type == "recurring":
        try:
            parse_cron(cron)
        except ValueError:
            return None
    entry_id = str(raw.get("id") or "").strip() or uuid.uuid4().hex[:12]
    schedule_text = _collapse(str(raw.get("schedule_text") or ""))[:MAX_LABEL_LEN]
    if not schedule_text and cron:
        schedule_text = describe_cron(cron)
    next_run_at = str(raw.get("next_run_at") or "").strip()
    last_run_at = str(raw.get("last_run_at") or "").strip()
    enabled = bool(raw.get("enabled", True))
    now_iso = local_now().isoformat(timespec="seconds")
    created_at = str(raw.get("created_at") or "").strip() or now_iso
    updated_at = str(raw.get("updated_at") or "").strip() or now_iso
    return {
        "id": entry_id,
        "kind": kind,
        "label": label,
        "message": message,
        "workflow": workflow,
        "command": command,
        "schedule_type": schedule_type,
        "cron": cron,
        "schedule_text": schedule_text,
        "next_run_at": next_run_at,
        "last_run_at": last_run_at,
        "enabled": enabled,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _read_raw(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("failed reading schedules file %s: %s", path, exc)
        return []
    raw_items = data.get("items", []) if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return []
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for raw in raw_items:
        entry = _normalize_entry(raw)
        if entry is None:
            continue
        if entry["id"] in seen:
            entry["id"] = uuid.uuid4().hex[:12]
        seen.add(entry["id"])
        items.append(entry)
    return items[:MAX_SCHEDULES]


def _sort_entries(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key_fn(e: dict[str, Any]) -> tuple[int, str, str]:
        return (0 if e.get("enabled", True) else 1, e.get("next_run_at") or "9999", e["id"])
    return sorted(items, key=key_fn)


def _write_entries(path: Path, items: list[dict[str, Any]]) -> None:
    _atomic_write_json(path, {"version": 1, "items": _sort_entries(items)})


# ------------------------------------------------------------------ public API


def list_schedules(*, include_disabled: bool = True, path: Path | None = None) -> list[dict[str, Any]]:
    """Return active/saved schedules sorted deterministically."""
    target = path or SCHEDULES_FILE
    with _LOCK:
        items = _sort_entries(_read_raw(target))
    if not include_disabled:
        items = [e for e in items if e.get("enabled", True)]
    return [dict(e) for e in items]


def add_timer(
    label: str,
    *,
    delay_seconds: float | None = None,
    when: str = "",
    now: datetime | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Create a one-shot timer or spoken reminder."""
    clean_label = _collapse(label)[:MAX_LABEL_LEN]
    if not clean_label:
        raise ValueError("Timer or reminder label is required.")
    return add_schedule(
        label=clean_label,
        kind="reminder",
        message=clean_label,
        delay_seconds=delay_seconds,
        when=when,
        now=now,
        path=path,
    )


def add_schedule(
    label: str,
    *,
    kind: str = "command",
    message: str = "",
    workflow: str = "",
    command: str = "",
    when: str = "",
    cron: str = "",
    delay_seconds: float | None = None,
    now: datetime | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Create and persist a one-shot or recurring schedule."""
    base = _ensure_aware(now)
    clean_kind = (kind or "").strip().lower()
    if workflow.strip() and clean_kind not in ("workflow",):
        clean_kind = "workflow"
    elif clean_kind not in VALID_KINDS:
        clean_kind = "command" if command.strip() else "reminder"

    clean_wf = _collapse(workflow)[:MAX_LABEL_LEN]
    clean_cmd = (command or "").strip()[:MAX_TEXT_LEN]
    clean_msg = (message or "").strip()[:MAX_TEXT_LEN]
    clean_label = _collapse(label)[:MAX_LABEL_LEN] or (clean_msg or clean_wf or clean_cmd)[:MAX_LABEL_LEN]
    if not clean_label:
        raise ValueError("Schedule label is required.")

    if clean_kind == "reminder" and not clean_msg:
        clean_msg = clean_label
    elif clean_kind == "workflow" and not clean_wf:
        raise ValueError("Workflow name is required for a scheduled workflow.")
    elif clean_kind == "command" and not clean_cmd:
        raise ValueError("Command text is required for a scheduled command.")

    schedule_type = "once"
    cron_expr = ""
    schedule_text = ""

    if cron.strip() or (delay_seconds is None and is_recurring_phrase(when)):
        cron_expr, schedule_text = parse_recurrence(cron.strip() or when)
        next_dt = next_cron_run(cron_expr, after=base)
        schedule_type = "recurring"
    else:
        next_dt, schedule_text = parse_one_shot(delay_seconds=delay_seconds, when=when, now=base)
        schedule_type = "once"

    now_iso = base.isoformat(timespec="seconds")
    entry: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "kind": clean_kind,
        "label": clean_label,
        "message": clean_msg,
        "workflow": clean_wf,
        "command": clean_cmd,
        "schedule_type": schedule_type,
        "cron": cron_expr,
        "schedule_text": schedule_text,
        "next_run_at": next_dt.isoformat(timespec="seconds"),
        "last_run_at": "",
        "enabled": True,
        "created_at": now_iso,
        "updated_at": now_iso,
    }

    target = path or SCHEDULES_FILE
    with _LOCK:
        items = _read_raw(target)
        items.append(entry)
        if len(items) > MAX_SCHEDULES:
            # Prefer evicting disabled entries first, then oldest-created ones
            # rather than dropping index 0 (the soonest active schedule).
            items.sort(key=lambda e: (not e.get("enabled", True), e.get("created_at", ""), e.get("id", "")))
            items = items[-MAX_SCHEDULES:]
        _write_entries(target, items)
    return dict(entry)


def _find_index(items: list[dict[str, Any]], identifier: str) -> int | None:
    ident = (identifier or "").strip()
    if not ident:
        return None
    for i, e in enumerate(items):
        if e["id"] == ident:
            return i
    fold = _collapse(ident).casefold()
    for i, e in enumerate(items):
        if e["label"].casefold() == fold:
            return i
    matches = [i for i, e in enumerate(items) if fold in e["label"].casefold()]
    if len(matches) == 1:
        return matches[0]
    return None


def toggle_schedule(
    identifier: str,
    enabled: bool | None = None,
    *,
    now: datetime | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Enable or disable a schedule by id or label."""
    ident = (identifier or "").strip()
    if not ident:
        raise ValueError("Schedule id or label is required.")
    base = _ensure_aware(now)
    target = path or SCHEDULES_FILE
    with _LOCK:
        items = _read_raw(target)
        idx = _find_index(items, ident)
        if idx is None:
            raise KeyError(f"No schedule found matching '{ident}'.")
        item = dict(items[idx])
        new_enabled = (not item["enabled"]) if enabled is None else bool(enabled)
        item["enabled"] = new_enabled
        if new_enabled and item["schedule_type"] == "recurring" and item["cron"]:
            next_dt = _parse_iso(item["next_run_at"])
            if next_dt is None or next_dt <= base:
                item["next_run_at"] = next_cron_run(item["cron"], after=base).isoformat(timespec="seconds")
        item["updated_at"] = base.isoformat(timespec="seconds")
        items[idx] = item
        _write_entries(target, items)
        return dict(item)


def cancel_schedule(identifier: str, *, path: Path | None = None) -> dict[str, Any]:
    """Cancel/delete a timer, reminder, or recurring schedule by id or label."""
    ident = (identifier or "").strip()
    if not ident:
        raise ValueError("Schedule id or label is required.")
    target = path or SCHEDULES_FILE
    with _LOCK:
        items = _read_raw(target)
        idx = _find_index(items, ident)
        if idx is None:
            raise KeyError(f"No schedule found matching '{ident}'.")
        removed = items.pop(idx)
        _write_entries(target, items)
        return dict(removed)


def pop_due_schedules(
    *,
    now: datetime | None = None,
    path: Path | None = None,
) -> list[dict[str, Any]]:
    """Atomically return all enabled schedules due at or before ``now``.

    One-shot timers/reminders are removed once popped. Recurring schedules have
    ``last_run_at`` updated and ``next_run_at`` advanced strictly past ``now``
    so missed runs during sleep never fire in a burst.
    """
    base = _ensure_aware(now)
    now_iso = base.isoformat(timespec="seconds")
    target = path or SCHEDULES_FILE
    with _LOCK:
        items = _read_raw(target)
        due: list[dict[str, Any]] = []
        remaining: list[dict[str, Any]] = []
        changed = False

        for item in items:
            if not item.get("enabled", True):
                remaining.append(item)
                continue
            next_dt = _parse_iso(item.get("next_run_at", ""))
            if next_dt is None or next_dt > base:
                remaining.append(item)
                continue

            due.append(dict(item))
            changed = True
            if item["schedule_type"] == "recurring" and item.get("cron"):
                updated = dict(item)
                updated["last_run_at"] = now_iso
                updated["next_run_at"] = next_cron_run(item["cron"], after=base).isoformat(timespec="seconds")
                updated["updated_at"] = now_iso
                remaining.append(updated)
            # One-shot items are intentionally removed after firing.

        if changed:
            _write_entries(target, remaining)
        return due

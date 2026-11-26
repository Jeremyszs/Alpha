"""Usage/latency telemetry, scrubbed diagnostics export, and portable backup/restore."""

from __future__ import annotations

import base64
import io
import json
import os
import platform
import re
import sys
import threading
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from . import config as _config
from .config import settings
from .safety import (
    REDACTED,
    _parse_dotenv_file,
    collect_env_secrets,
    is_secret_env_key,
    redact_secrets,
)

TELEMETRY_FILE = getattr(_config, "TELEMETRY_FILE", getattr(_config, "DATA_DIR", Path.home() / ".deskai") / "telemetry.jsonl")
TELEMETRY_MAX = 500
_TELEMETRY_LOCK = threading.Lock()

_DIAG_LOG_MAX_LINES = 2000
_DIAG_LOG_MAX_BYTES = 512 * 1024
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")


# -- Usage & latency telemetry -----------------------------------------------

def _read_telemetry_raw(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("timestamp"):
                entries.append(obj)
    except OSError:
        return []
    return entries


def _write_telemetry_raw(path: Path, entries: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = entries[-TELEMETRY_MAX:]
    payload = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in trimmed)
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def _opt_ms(value: int | float | None) -> int | None:
    if value is None:
        return None
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, num)


def record_turn(
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cached_tokens: int = 0,
    stt_ms: int | float | None = None,
    ttft_ms: int | float | None = None,
    tts_ms: int | float | None = None,
    model: str = "",
    endpoint_id: str = "",
    steps: int = 1,
    timestamp: datetime | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Append one completed turn's token usage and latency timings to telemetry.jsonl."""
    target = path or TELEMETRY_FILE
    in_tok = max(0, int(input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    cached_tok = max(0, min(in_tok, int(cached_tokens or 0))) if in_tok > 0 else max(0, int(cached_tokens or 0))
    cache_hit_pct = round((cached_tok / in_tok) * 100.0, 1) if in_tok > 0 else 0.0
    ts = timestamp or datetime.now().astimezone()
    entry: dict[str, Any] = {
        "timestamp": ts.isoformat(timespec="seconds"),
        "model": str(model or getattr(settings, "model", ""))[:120],
        "endpoint_id": str(endpoint_id or "")[:80],
        "steps": max(1, int(steps or 1)),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cached_tokens": cached_tok,
        "cache_hit_pct": cache_hit_pct,
        "stt_ms": _opt_ms(stt_ms),
        "ttft_ms": _opt_ms(ttft_ms),
        "tts_ms": _opt_ms(tts_ms),
    }
    with _TELEMETRY_LOCK:
        entries = _read_telemetry_raw(target)
        entries.append(entry)
        try:
            _write_telemetry_raw(target, entries)
        except OSError:
            pass
    return entry


def load_telemetry(limit: int = TELEMETRY_MAX, *, path: Path | None = None) -> list[dict[str, Any]]:
    """Return recent telemetry entries oldest-to-newest (capped by limit)."""
    target = path or TELEMETRY_FILE
    with _TELEMETRY_LOCK:
        entries = _read_telemetry_raw(target)
    return entries[-max(1, min(limit, TELEMETRY_MAX)):]


def _parse_ts(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _aggregate_bucket(entries: list[dict[str, Any]]) -> dict[str, Any]:
    turns = len(entries)
    in_tok = sum(max(0, int(e.get("input_tokens") or 0)) for e in entries)
    out_tok = sum(max(0, int(e.get("output_tokens") or 0)) for e in entries)
    cached_tok = sum(max(0, int(e.get("cached_tokens") or 0)) for e in entries)
    hit_pct = round((cached_tok / in_tok) * 100.0, 1) if in_tok > 0 else 0.0
    return {
        "turns": turns,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cached_tokens": cached_tok,
        "total_tokens": in_tok + out_tok,
        "cache_hit_pct": hit_pct,
    }


def _avg_ms(entries: list[dict[str, Any]], key: str) -> int | None:
    vals = [int(e[key]) for e in entries if isinstance(e.get(key), (int, float)) and e[key] >= 0]
    if not vals:
        return None
    return int(round(sum(vals) / len(vals)))


def _cost_lookup_tables() -> tuple[dict[str, tuple[float, float]], dict[str, tuple[float, float]]]:
    by_eid: dict[str, tuple[float, float]] = {}
    by_model: dict[str, tuple[float, float]] = {}
    try:
        from . import endpoints as endpoints_mod
        for ep in endpoints_mod.list_endpoints():
            in_c = ep.get("input_cost_per_1m")
            out_c = ep.get("output_cost_per_1m")
            if in_c is None and out_c is None:
                continue
            pair = (float(in_c or 0.0), float(out_c or 0.0))
            eid = str(ep.get("id") or "").strip()
            model = str(ep.get("model") or "").strip()
            if eid:
                by_eid[eid] = pair
            if model and model not in by_model:
                by_model[model] = pair
    except Exception:  # noqa: BLE001
        pass
    return by_eid, by_model


def _entry_cost_usd(
    entry: dict[str, Any],
    by_eid: dict[str, tuple[float, float]],
    by_model: dict[str, tuple[float, float]],
) -> float | None:
    eid = str(entry.get("endpoint_id") or "").strip()
    model = str(entry.get("model") or "").strip()
    rates = by_eid.get(eid) if eid and eid in by_eid else by_model.get(model)
    if rates is None:
        return None
    in_tok = max(0, int(entry.get("input_tokens") or 0))
    out_tok = max(0, int(entry.get("output_tokens") or 0))
    return (in_tok / 1_000_000.0) * rates[0] + (out_tok / 1_000_000.0) * rates[1]


def summarize_telemetry(*, path: Path | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Compute today / 7-day token totals, cache hit rate, per-model cost, and voice latency."""
    entries = load_telemetry(TELEMETRY_MAX, path=path)
    ref_now = now or datetime.now().astimezone()
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    local_today = ref_now.date()
    seven_days_ago = ref_now - timedelta(days=7)

    today_entries: list[dict[str, Any]] = []
    week_entries: list[dict[str, Any]] = []
    for item in entries:
        dt = _parse_ts(item.get("timestamp"))
        if dt is None:
            continue
        dt_local = dt.astimezone(ref_now.tzinfo)
        if dt_local.date() == local_today:
            today_entries.append(item)
        if dt_local >= seven_days_ago:
            week_entries.append(item)

    by_eid, by_model_rates = _cost_lookup_tables()
    model_groups: dict[str, list[dict[str, Any]]] = {}
    for item in week_entries if week_entries else entries:
        m_name = str(item.get("model") or "").strip() or "unknown"
        model_groups.setdefault(m_name, []).append(item)

    by_model: list[dict[str, Any]] = []
    for m_name, m_entries in model_groups.items():
        agg = _aggregate_bucket(m_entries)
        costs = [_entry_cost_usd(e, by_eid, by_model_rates) for e in m_entries]
        known_costs = [c for c in costs if c is not None]
        est_cost = round(sum(known_costs), 4) if known_costs else None
        last_eid = next((str(e.get("endpoint_id") or "") for e in reversed(m_entries) if e.get("endpoint_id")), "")
        by_model.append({
            "model": m_name,
            "endpoint_id": last_eid,
            **agg,
            "estimated_cost_usd": est_cost,
        })
    by_model.sort(key=lambda r: (r["total_tokens"], r["turns"]), reverse=True)

    today_agg = _aggregate_bucket(today_entries)
    today_costs = [c for c in (_entry_cost_usd(e, by_eid, by_model_rates) for e in today_entries) if c is not None]
    today_agg["estimated_cost_usd"] = round(sum(today_costs), 4) if today_costs else None

    week_agg = _aggregate_bucket(week_entries)
    week_costs = [c for c in (_entry_cost_usd(e, by_eid, by_model_rates) for e in week_entries) if c is not None]
    week_agg["estimated_cost_usd"] = round(sum(week_costs), 4) if week_costs else None

    latency_source = week_entries if week_entries else entries
    avg_stt = _avg_ms(latency_source, "stt_ms")
    avg_ttft = _avg_ms(latency_source, "ttft_ms")
    avg_tts = _avg_ms(latency_source, "tts_ms")

    voice_totals: list[int] = []
    for e in latency_source:
        parts = [e.get("stt_ms"), e.get("ttft_ms"), e.get("tts_ms")]
        nums = [int(v) for v in parts if isinstance(v, (int, float)) and v >= 0]
        if nums:
            voice_totals.append(sum(nums))
    avg_total = int(round(sum(voice_totals) / len(voice_totals))) if voice_totals else None

    return {
        "today": today_agg,
        "last_7_days": week_agg,
        "by_model": by_model,
        "latency": {
            "avg_stt_ms": avg_stt,
            "avg_ttft_ms": avg_ttft,
            "avg_tts_ms": avg_tts,
            "avg_total_voice_ms": avg_total,
            "samples": len(voice_totals),
        },
        "total_entries": len(entries),
    }


# -- Scrubbed diagnostics export ---------------------------------------------

def _default_env_paths() -> list[Path]:
    paths: list[Path] = []
    for attr in ("ROOT_DIR", "AGENT_DIR"):
        base = getattr(_config, attr, None)
        if isinstance(base, Path):
            p = base / ".env"
            if p not in paths:
                paths.append(p)
    return paths


def _redacted_config_snapshot(
    *,
    env_paths: Iterable[Path] | None = None,
    known_secrets: list[str],
) -> dict[str, Any]:
    paths = list(env_paths) if env_paths is not None else _default_env_paths()
    env_out: dict[str, str] = {}
    for p in paths:
        for k, v in _parse_dotenv_file(p).items():
            if is_secret_env_key(k):
                env_out[k] = REDACTED if v.strip() else ""
            else:
                env_out[k] = redact_secrets(v, known_secrets=known_secrets)

    runtime = {
        "base_url": redact_secrets(str(getattr(settings, "base_url", "")), known_secrets=known_secrets),
        "model": redact_secrets(str(getattr(settings, "model", "")), known_secrets=known_secrets),
        "vision_model": redact_secrets(str(getattr(settings, "vision_model", "")), known_secrets=known_secrets),
        "tool_mode": str(getattr(settings, "tool_mode", "")),
        "vision": bool(getattr(settings, "vision", True)),
        "stt_model": str(getattr(settings, "stt_model", "")),
        "cloud_stt": bool(getattr(settings, "cloud_stt", False)),
        "tts_engine": str(getattr(settings, "tts_engine", "")),
        "cloud_tts": bool(getattr(settings, "cloud_tts", False)),
        "sound_cues": str(getattr(settings, "sound_cues", "subtle")),
        "bridge_port": int(getattr(settings, "bridge_port", 8766)),
        "api_key_configured": bool(str(getattr(settings, "api_key", "")).strip()),
    }
    return {"env": env_out, "runtime": runtime}


def _read_tail_log(log_path: Path, *, known_secrets: list[str]) -> str:
    if not log_path.is_file():
        return "(deskai.log not found)\n"
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as fh:
            if size > _DIAG_LOG_MAX_BYTES:
                fh.seek(size - _DIAG_LOG_MAX_BYTES)
            raw = fh.read()
        text = raw.decode("utf-8", errors="replace")
    except OSError as exc:
        return f"(could not read deskai.log: {exc})\n"
    lines = text.splitlines()[-_DIAG_LOG_MAX_LINES:]
    scrubbed = redact_secrets("\n".join(lines), known_secrets=known_secrets)
    return scrubbed + ("\n" if scrubbed else "")


def export_diagnostics(
    *,
    dest_dir: Path | None = None,
    data_dir: Path | None = None,
    env_paths: Iterable[Path] | None = None,
    probe_results: dict[str, Any] | None = None,
    telemetry_path: Path | None = None,
) -> dict[str, Any]:
    """Create a scrubbed diagnostics zip containing recent logs, redacted config, and probe results."""
    base_data = data_dir or getattr(_config, "DATA_DIR", Path.home() / ".deskai")
    out_dir = dest_dir or getattr(_config, "EXPORTS_DIR", base_data / "exports")
    out_dir.mkdir(parents=True, exist_ok=True)

    known_secrets = collect_env_secrets(env_paths=env_paths)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"deskai-diagnostics-{stamp}.zip"
    target = out_dir / filename

    log_text = _read_tail_log(base_data / "deskai.log", known_secrets=known_secrets)
    cfg_snapshot = _redacted_config_snapshot(env_paths=env_paths, known_secrets=known_secrets)
    telem_summary = summarize_telemetry(path=telemetry_path or (base_data / "telemetry.jsonl"))
    probe_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "probe": probe_results if probe_results is not None else {},
    }

    def _scrub_json(obj: Any) -> str:
        raw = json.dumps(obj, ensure_ascii=False, indent=2)
        return redact_secrets(raw, known_secrets=known_secrets) + "\n"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("deskai.log", log_text.encode("utf-8"))
        zf.writestr("config.redacted.json", _scrub_json(cfg_snapshot).encode("utf-8"))
        zf.writestr("probe.json", _scrub_json(probe_payload).encode("utf-8"))
        zf.writestr("telemetry_summary.json", _scrub_json(telem_summary).encode("utf-8"))

    zip_bytes = buf.getvalue()
    tmp = target.with_suffix(".zip.tmp")
    tmp.write_bytes(zip_bytes)
    os.replace(tmp, target)

    return {
        "ok": True,
        "path": str(target),
        "filename": filename,
        "size": len(zip_bytes),
        "files": ["deskai.log", "config.redacted.json", "probe.json", "telemetry_summary.json"],
        "bytes_b64": base64.b64encode(zip_bytes).decode("ascii"),
        "message": f"Saved scrubbed diagnostics to {target}",
    }


# -- Portable backup export & import -----------------------------------------

def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _validate_workflows_map(raw: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    valid: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for raw_slug, obj in raw.items():
        slug = re.sub(r"[^a-z0-9_-]+", "-", str(raw_slug).strip().lower()).strip("-_")[:80]
        if not slug or not _SAFE_SLUG_RE.match(slug):
            warnings.append(f"Skipped workflow with invalid slug '{raw_slug}'.")
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("name"), str) or not obj["name"].strip():
            warnings.append(f"Skipped invalid workflow '{slug}'.")
            continue
        if not isinstance(obj.get("steps"), list):
            warnings.append(f"Skipped workflow '{slug}' with invalid steps.")
            continue
        copy = dict(obj)
        copy["slug"] = slug
        valid[slug] = copy
    return valid, warnings


def _validate_memory_list(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        raise ValueError("memory.json must be a JSON array.")
    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("memory.json contains a non-object entry.")
        key = str(item.get("key") or "").strip()
        val = str(item.get("value") or "").strip()
        if not key or not val:
            raise ValueError("memory.json entries require non-empty key and value.")
        out.append(item)
    return out


def _validate_schedules_list(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        raise ValueError("schedules.json must be a JSON array.")
    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            raise ValueError("schedules.json entries require a string id.")
        if not isinstance(item.get("label"), str) or not item["label"].strip():
            raise ValueError("schedules.json entries require a string label.")
        out.append(item)
    return out


def _validate_approvals_list(data: Any) -> list[dict[str, str]]:
    if not isinstance(data, list):
        raise ValueError("approvals.json must be a JSON array.")
    out: list[dict[str, str]] = []
    for item in data:
        if (
            not isinstance(item, dict)
            or any(not isinstance(item.get(k), str) or not item[k] for k in ("id", "scope", "target", "created_at"))
            or item["scope"] not in {"tool", "domain", "workflow"}
        ):
            raise ValueError("approvals.json contains an invalid standing approval rule.")
        out.append({
            "id": item["id"],
            "scope": item["scope"],
            "target": item["target"],
            "created_at": item["created_at"],
        })
    return out


def export_backup(
    *,
    dest_dir: Path | None = None,
    data_dir: Path | None = None,
    workflows_dir: Path | None = None,
) -> dict[str, Any]:
    """Create a portable backup zip of workflows/, memory.json, schedules.json, and approvals.json."""
    base_data = data_dir or getattr(_config, "DATA_DIR", Path.home() / ".deskai")
    wf_dir = workflows_dir or (base_data / "workflows")
    out_dir = dest_dir or getattr(_config, "EXPORTS_DIR", base_data / "exports")
    out_dir.mkdir(parents=True, exist_ok=True)

    counts = {"workflows": 0, "memories": 0, "schedules": 0, "approvals": 0}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if wf_dir.is_dir():
            for wf_file in sorted(wf_dir.glob("*.json")):
                try:
                    obj = json.loads(wf_file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(obj, dict):
                    zf.writestr(f"workflows/{wf_file.name}", json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
                    counts["workflows"] += 1

        for fname, key in (
            ("memory.json", "memories"),
            ("schedules.json", "schedules"),
            ("approvals.json", "approvals"),
        ):
            src = base_data / fname
            if src.is_file():
                try:
                    parsed = json.loads(src.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                zf.writestr(fname, json.dumps(parsed, ensure_ascii=False, indent=2) + "\n")
                if isinstance(parsed, list):
                    counts[key] = len(parsed)

        manifest = {
            "format": "deskai-backup",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "counts": counts,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    zip_bytes = buf.getvalue()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"deskai-backup-{stamp}.zip"
    target = out_dir / filename
    tmp = target.with_suffix(".zip.tmp")
    tmp.write_bytes(zip_bytes)
    os.replace(tmp, target)

    return {
        "ok": True,
        "path": str(target),
        "filename": filename,
        "size": len(zip_bytes),
        "counts": counts,
        "bytes_b64": base64.b64encode(zip_bytes).decode("ascii"),
        "message": (
            f"Backup saved to {target} "
            f"({counts['workflows']} workflows, {counts['memories']} memories, "
            f"{counts['schedules']} schedules, {counts['approvals']} approvals)."
        ),
    }


def _is_safe_zip_member(name: str) -> bool:
    if not name or name.startswith(("/", "\\")) or ":" in name:
        return False
    parts = [p for p in name.replace("\\", "/").split("/") if p]
    return bool(parts) and all(p not in (".", "..") for p in parts)


def import_backup(
    source: bytes | Path | str | dict[str, Any],
    *,
    data_dir: Path | None = None,
    workflows_dir: Path | None = None,
) -> dict[str, Any]:
    """Restore workflows/, memory.json, schedules.json, and approvals.json from a backup zip or JSON bundle."""
    base_data = data_dir or getattr(_config, "DATA_DIR", Path.home() / ".deskai")
    wf_dir = workflows_dir or (base_data / "workflows")

    workflows_raw: dict[str, Any] = {}
    memory_data: Any = None
    schedules_data: Any = None
    approvals_data: Any = None
    warnings: list[str] = []

    raw_bytes: bytes | None = None
    bundle_dict: dict[str, Any] | None = None

    if isinstance(source, dict):
        bundle_dict = source
    elif isinstance(source, (Path, str)):
        p = Path(source)
        if not p.is_file():
            raise FileNotFoundError(f"Backup file not found: {p}")
        raw_bytes = p.read_bytes()
    elif isinstance(source, (bytes, bytearray)):
        raw_bytes = bytes(source)
    else:
        raise ValueError("Unsupported backup source.")

    if raw_bytes is not None:
        if zipfile.is_zipfile(io.BytesIO(raw_bytes)):
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    member = info.filename.replace("\\", "/")
                    if not _is_safe_zip_member(member):
                        raise ValueError(f"Unsafe path in backup archive: {info.filename}")
                    if member == "manifest.json":
                        continue
                    if member == "memory.json":
                        memory_data = json.loads(zf.read(info).decode("utf-8"))
                    elif member == "schedules.json":
                        schedules_data = json.loads(zf.read(info).decode("utf-8"))
                    elif member == "approvals.json":
                        approvals_data = json.loads(zf.read(info).decode("utf-8"))
                    elif member.startswith("workflows/") and member.endswith(".json") and member.count("/") == 1:
                        slug = Path(member).stem
                        workflows_raw[slug] = json.loads(zf.read(info).decode("utf-8"))
                    else:
                        warnings.append(f"Ignored unrecognized entry '{member}'.")
        else:
            parsed = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("Backup JSON must be an object.")
            bundle_dict = parsed

    if bundle_dict is not None:
        wf_section = bundle_dict.get("workflows")
        if isinstance(wf_section, dict):
            workflows_raw.update(wf_section)
        elif isinstance(wf_section, list):
            for idx, item in enumerate(wf_section):
                if isinstance(item, dict):
                    slug = str(item.get("slug") or item.get("name") or f"workflow-{idx + 1}")
                    workflows_raw[slug] = item
        if "memory" in bundle_dict:
            memory_data = bundle_dict["memory"]
        if "schedules" in bundle_dict:
            schedules_data = bundle_dict["schedules"]
        if "approvals" in bundle_dict:
            approvals_data = bundle_dict["approvals"]

    # Validate everything before writing anything so partial/corrupt backups don't clobber data.
    valid_workflows, wf_warnings = _validate_workflows_map(workflows_raw)
    warnings.extend(wf_warnings)
    valid_memory = _validate_memory_list(memory_data) if memory_data is not None else None
    valid_schedules = _validate_schedules_list(schedules_data) if schedules_data is not None else None
    valid_approvals = _validate_approvals_list(approvals_data) if approvals_data is not None else None

    if not valid_workflows and valid_memory is None and valid_schedules is None and valid_approvals is None:
        raise ValueError("Backup did not contain any workflows, memories, schedules, or approvals.")

    restored = {"workflows": 0, "memories": 0, "schedules": 0, "approvals": 0}
    if valid_workflows:
        wf_dir.mkdir(parents=True, exist_ok=True)
        for slug, wf_obj in valid_workflows.items():
            _atomic_write_json(wf_dir / f"{slug}.json", wf_obj)
            restored["workflows"] += 1
    if valid_memory is not None:
        _atomic_write_json(base_data / "memory.json", valid_memory)
        restored["memories"] = len(valid_memory)
    if valid_schedules is not None:
        _atomic_write_json(base_data / "schedules.json", valid_schedules)
        restored["schedules"] = len(valid_schedules)
    if valid_approvals is not None:
        _atomic_write_json(base_data / "approvals.json", valid_approvals)
        restored["approvals"] = len(valid_approvals)

    return {
        "ok": True,
        "restored": restored,
        "warnings": warnings,
        "message": (
            f"Restored {restored['workflows']} workflows, {restored['memories']} memories, "
            f"{restored['schedules']} schedules, and {restored['approvals']} approvals."
        ),
    }

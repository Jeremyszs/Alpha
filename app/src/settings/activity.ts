import { History, iconSvg } from "../icons";
import { requestHistory, requestProcesses, requestTelemetry, send } from "./bus";
import {
  CHECK,
  CROSS,
  esc,
  formatElapsed,
  formatTime,
  labelHtml,
  requestRender,
  type SettingsPageModule,
  state,
} from "./state";

export function initActivityTimer(): void {
  window.setInterval(() => {
    if (state.current !== "activity" || !state.processItems?.some((p) => p.status === "running")) return;
    const delta = Math.max(0, (Date.now() - state.processSnapshotAt) / 1000);
    document.querySelectorAll<HTMLElement>('[data-proc-elapsed][data-running="true"]').forEach((el) => {
      const base = Number(el.dataset.base || "0");
      el.textContent = formatElapsed(base + delta);
    });
  }, 1000);
}

function renderTelemetry(): string {
  const fmtTok = (n: number) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1_000 ? `${(n / 1_000).toFixed(1)}k` : String(n));
  const fmtMs = (v: number | null) => (v === null || v === undefined ? "—" : v >= 1000 ? `${(v / 1000).toFixed(2)}s` : `${v}ms`);
  if (state.telemetrySummary === null) {
    return `<div class="row">${labelHtml("Usage summary", state.socket ? "Loading…" : "Start the assistant to view usage & latency")}
      <div class="row-control"><button class="btn btn-small" type="button" data-action="refresh-telemetry" ${state.socket ? "" : "disabled"}>Refresh</button></div></div>`;
  }
  const t = state.telemetrySummary.today;
  const w = state.telemetrySummary.last_7_days;
  const l = state.telemetrySummary.latency;
  const cachePct = w.input_tokens > 0 ? `${w.cache_hit_pct.toFixed(1)}%` : t.input_tokens > 0 ? `${t.cache_hit_pct.toFixed(1)}%` : "—";
  const latencyDetail = [
    l.avg_stt_ms !== null ? `STT ${fmtMs(l.avg_stt_ms)}` : "",
    l.avg_ttft_ms !== null ? `TTFT ${fmtMs(l.avg_ttft_ms)}` : "",
    l.avg_tts_ms !== null ? `TTS ${fmtMs(l.avg_tts_ms)}` : "",
  ].filter(Boolean).join(" · ") || "No voice timings yet";
  const fmtUsd = (c: number | null | undefined) => (c === null || c === undefined ? "" : c < 0.01 ? `$${c.toFixed(4)}` : `$${c.toFixed(2)}`);
  const byModel = state.telemetrySummary.by_model ?? [];
  const modelRowsHtml = byModel.length > 0
    ? `<div class="model-cost-list">${byModel.map((m) => {
        const costStr = fmtUsd(m.estimated_cost_usd);
        const stats = [
          `${m.turns} ${m.turns === 1 ? "turn" : "turns"}`,
          `${fmtTok(m.total_tokens)} tok`,
          `${m.cache_hit_pct.toFixed(0)}% cache`,
          costStr ? `~${costStr}` : "",
        ].filter(Boolean).join(" · ");
        return `<div class="model-cost-row">
          <span class="model-cost-name">${esc(m.model)}</span>
          <span class="model-cost-stats">${esc(stats)}</span>
        </div>`;
      }).join("")}</div>`
    : "";
  const todayCost = fmtUsd(t.estimated_cost_usd);
  const weekCost = fmtUsd(w.estimated_cost_usd);
  return `<div class="row stack">
    <div class="folder">
      ${labelHtml("Token usage & voice latency", `${state.telemetrySummary.total_entries} recorded ${state.telemetrySummary.total_entries === 1 ? "turn" : "turns"}`)}
      <button class="btn btn-small" type="button" data-action="refresh-telemetry" ${state.socket ? "" : "disabled"}>Refresh</button>
    </div>
    <div class="telemetry-grid">
      <div class="telemetry-card">
        <span class="telemetry-label">Today</span>
        <strong class="telemetry-value">${esc(fmtTok(t.total_tokens))}</strong>
        <small class="telemetry-sub">${t.turns} ${t.turns === 1 ? "turn" : "turns"} · ${esc(fmtTok(t.input_tokens))} in / ${esc(fmtTok(t.output_tokens))} out${todayCost ? ` · ~${esc(todayCost)}` : ""}</small>
      </div>
      <div class="telemetry-card">
        <span class="telemetry-label">Last 7 days</span>
        <strong class="telemetry-value">${esc(fmtTok(w.total_tokens))}</strong>
        <small class="telemetry-sub">${w.turns} ${w.turns === 1 ? "turn" : "turns"} · ${esc(fmtTok(w.cached_tokens))} cached${weekCost ? ` · ~${esc(weekCost)}` : ""}</small>
      </div>
      <div class="telemetry-card">
        <span class="telemetry-label">Cache hit rate</span>
        <strong class="telemetry-value">${esc(cachePct)}</strong>
        <small class="telemetry-sub">Prompt prefix reuse (7d)</small>
      </div>
      <div class="telemetry-card">
        <span class="telemetry-label">Avg voice latency</span>
        <strong class="telemetry-value">${esc(fmtMs(l.avg_total_voice_ms))}</strong>
        <small class="telemetry-sub">${esc(latencyDetail)}</small>
      </div>
    </div>
    ${modelRowsHtml}
  </div>`;
}

function renderProcesses(): string {
  const items = state.processItems ?? [];
  const runningCount = items.filter((p) => p.status === "running").length;
  const finishedCount = items.length - runningCount;
  const subtitle = state.processItems === null
    ? (state.socket ? "Loading background processes…" : "Start the assistant to view background processes")
    : items.length === 0
      ? "No background processes running or recent."
      : `${runningCount} running · ${finishedCount} recent`;
  const notice = state.processNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.processNotice.ok ? "ok" : "bad"}">${state.processNotice.ok ? CHECK : CROSS}</span><span>${esc(state.processNotice.message)}</span></div></div>`
    : "";
  const header = `<div class="row">${labelHtml("Processes & watchers", subtitle)}<div class="row-control">
    ${finishedCount > 0 ? `<button class="btn btn-small" type="button" data-action="clear-processes" ${state.socket ? "" : "disabled"}>Clear Finished</button>` : ""}
    <button class="btn btn-small" type="button" data-action="refresh-processes" ${state.socket ? "" : "disabled"}>Refresh</button>
  </div></div>`;
  if (state.processItems === null) {
    return `${header}${notice}<div class="row"><small class="empty">${state.socket ? "Loading background processes…" : "Start the assistant to monitor background tasks."}</small></div>`;
  }
  if (items.length === 0) {
    return `${header}${notice}<div class="row"><small class="empty">No active shell processes, window watchers, or scheduled workflow runs.</small></div>`;
  }
  const kindLabel: Record<string, string> = {
    shell: "Shell",
    watcher: "Watcher",
    scheduled_workflow: "Scheduled",
    background: "Task",
  };
  const statusState: Record<string, string> = {
    running: "live",
    completed: "silent",
    stopped: "muted",
    failed: "muted",
  };
  const rows = items.map((p) => {
    const liveElapsed = p.status === "running"
      ? p.elapsed_seconds + Math.max(0, (Date.now() - state.processSnapshotAt) / 1000)
      : p.elapsed_seconds;
    const expanded = state.processExpanded.has(p.id);
    const tailHtml = p.tail.length > 0
      ? `<details class="proc-tail-details" data-proc-details="${esc(p.id)}" ${expanded ? "open" : ""}>
          <summary>Tail output (${p.tail.length} ${p.tail.length === 1 ? "line" : "lines"})</summary>
          <pre class="proc-tail">${esc(p.tail.join("\n"))}</pre>
        </details>`
      : "";
    const stopBtn = p.can_stop
      ? `<button class="btn btn-small btn-danger" type="button" data-proc-stop="${esc(p.id)}" ${state.processStoppingId === p.id || !state.socket ? "disabled" : ""}>${state.processStoppingId === p.id ? "Stopping…" : "Stop / Kill"}</button>`
      : "";
    const metaBits = [
      p.pid ? `PID ${p.pid}` : "",
      p.returncode !== null && p.returncode !== undefined ? `exit ${p.returncode}` : "",
    ].filter(Boolean).join(" · ");
    return `<div class="row stack proc-card">
      <div class="activity-head">
        <div class="activity-main">
          <div class="proc-title-row">
            <span class="proc-kind" data-kind="${esc(p.kind)}">${esc(kindLabel[p.kind] ?? p.kind)}</span>
            <span class="activity-cmd">${esc(p.name)}</span>
          </div>
          ${p.detail ? `<small class="proc-detail">${esc(p.detail)}</small>` : ""}
        </div>
        <div class="activity-actions-right">
          <span class="proc-elapsed" data-proc-elapsed="${esc(p.id)}" data-running="${p.status === "running"}" data-base="${p.elapsed_seconds}">${esc(formatElapsed(liveElapsed))}</span>
          <span class="mic-state" data-state="${statusState[p.status] ?? "silent"}">${esc(p.status[0].toUpperCase() + p.status.slice(1))}</span>
          ${stopBtn}
        </div>
      </div>
      ${metaBits ? `<small class="proc-meta">${esc(metaBits)}</small>` : ""}
      ${tailHtml}
    </div>`;
  }).join("");
  return `${header}${notice}${rows}`;
}

function renderHistory(): string {
  const countLabel = state.historyItems === null
    ? (state.socket ? "Loading…" : "Start the assistant to view activity")
    : `${state.historyItems.length} ${state.historyItems.length === 1 ? "command" : "commands"}`;
  const header = `<div class="row">${labelHtml("Command history", countLabel)}<div class="row-control">
    <button class="btn btn-small" type="button" data-action="refresh-history" ${state.socket ? "" : "disabled"}>Refresh</button></div></div>`;
  const notice = state.undoNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.undoNotice.ok ? "ok" : "bad"}">${state.undoNotice.ok ? CHECK : CROSS}</span><span>${esc(state.undoNotice.message)}</span></div></div>`
    : "";
  if (state.historyItems === null) {
    return `${header}${notice}<div class="row"><small class="empty">${state.socket ? "Loading recent activity…" : "Start the assistant to see recent commands."}</small></div>`;
  }
  if (state.historyItems.length === 0) {
    return `${header}${notice}<div class="row"><small class="empty">No commands recorded yet. Ask Alpha to do something and it will appear here.</small></div>`;
  }
  const rows = state.historyItems.map((item) => {
    const right = item.can_undo && item.undo_id
      ? `<button class="btn btn-small" type="button" data-undo="${esc(item.undo_id)}" ${state.undoPendingId === item.undo_id || !state.socket ? "disabled" : ""}>${state.undoPendingId === item.undo_id ? "Undoing…" : "Undo"}</button>`
      : item.undone
        ? `<span class="mic-state" data-state="live">Undone</span>`
        : "";
    const steps = item.actions?.length
      ? `<details class="activity-steps"><summary>${item.actions.length} ${item.actions.length === 1 ? "step" : "steps"}</summary><ol class="activity-step-list">${item.actions.map((a) => `<li>
          <div class="activity-step-top"><code>${esc(a.tool)}</code><span class="activity-step-label">${esc(a.label)}</span></div>
          ${a.result ? `<small class="activity-step-result">${esc(a.result)}</small>` : ""}</li>`).join("")}</ol></details>`
      : "";
    return `<div class="row stack">
      <div class="activity-head">
        <div class="activity-main">
          <span class="activity-cmd">${esc(item.command)}</span>
          <time class="activity-time">${esc(formatTime(item.timestamp))}</time>
        </div>
        ${right ? `<div class="activity-actions-right">${right}</div>` : ""}
      </div>
      ${item.summary ? `<p class="activity-summary">${esc(item.summary)}</p>` : ""}
      ${steps}
    </div>`;
  }).join("");
  return `${header}${notice}${rows}`;
}

export const activityPage: SettingsPageModule = {
  page: {
    id: "activity",
    title: "Activity",
    blurb: "Usage metrics, background processes, recent commands, and one-click undo.",
    tint: "#5856d6",
    icon: iconSvg(History),
    groups: [
      {
        title: "Usage & Latency",
        note: "Rolling 500-turn summary stored locally in ~/.deskai/telemetry.jsonl. Outbound tool results and logs are automatically scrubbed for secrets.",
        fields: [{ kind: "custom", id: "telemetry" }],
      },
      {
        title: "Background Processes",
        note: "Live agent-spawned PowerShell commands, active window watchers, and running scheduled workflows. Stop or kill any active task here.",
        fields: [{ kind: "custom", id: "processes" }],
      },
      {
        title: "Recent commands",
        note: "The last 50 completed commands are saved locally. One-click Undo is available for reversible actions from this session.",
        fields: [{ kind: "custom", id: "activity" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "telemetry") return renderTelemetry();
    if (id === "processes") return renderProcesses();
    if (id === "activity") return renderHistory();
    return undefined;
  },

  onEnter() {
    requestHistory();
    requestTelemetry();
    requestProcesses();
  },

  onClick(t) {
    const undoBtn = t.closest<HTMLButtonElement>("[data-undo]");
    if (undoBtn) {
      const uid = undoBtn.dataset.undo!;
      state.undoPendingId = uid;
      state.undoNotice = null;
      send({ type: "undo", id: uid });
      requestRender();
      return true;
    }
    const procStopBtn = t.closest<HTMLButtonElement>("[data-proc-stop]");
    if (procStopBtn) {
      const id = procStopBtn.dataset.procStop!;
      state.processStoppingId = id;
      state.processNotice = null;
      send({ type: "stop_process", id });
      requestRender();
      return true;
    }
    const procDetails = t.closest<HTMLElement>("[data-proc-details] > summary")?.parentElement as HTMLDetailsElement | null;
    if (procDetails?.dataset.procDetails) {
      const id = procDetails.dataset.procDetails;
      setTimeout(() => {
        if (procDetails.open) state.processExpanded.add(id);
        else state.processExpanded.delete(id);
      }, 0);
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "refresh-history") {
      requestHistory();
      requestTelemetry();
      return true;
    }
    if (action === "refresh-telemetry") {
      requestTelemetry();
      return true;
    }
    if (action === "refresh-processes") {
      requestProcesses();
      return true;
    }
    if (action === "clear-processes") {
      state.processNotice = null;
      send({ type: "clear_processes" });
      return true;
    }
    return false;
  },
};

import { AlarmClock, iconSvg } from "../icons";
import { requestSchedules, send } from "./bus";
import { CHECK, CROSS, esc, formatTime, labelHtml, type SettingsPageModule, state } from "./state";

function renderScheduleRows(): string {
  if (state.scheduleItems === null) {
    return `<div class="row"><small class="empty">${state.socket ? "Loading schedules…" : "Start the assistant to view active timers and recurring jobs."}</small></div>`;
  }
  if (state.scheduleItems.length === 0) {
    return `<div class="row"><small class="empty">No active timers or recurring jobs. Ask Alpha to set a timer or schedule a workflow.</small></div>`;
  }
  return state.scheduleItems.map((s) => {
    const target = s.kind === "workflow"
      ? (s.workflow ? `Workflow: ${s.workflow}` : "")
      : s.kind === "command"
        ? (s.command && s.command !== s.label ? s.command : "")
        : (s.message && s.message !== s.label ? s.message : "");
    const nextLabel = s.next_run_at ? `Next: ${formatTime(s.next_run_at)}` : "";
    const metaParts = [s.schedule_text, nextLabel, s.cron ? `cron ${s.cron}` : ""].filter(Boolean);
    return `<div class="row sched-item${s.enabled ? "" : " sched-paused"}">
      <div class="mem-main">
        <div class="mem-head">
          <span class="sched-kind" data-kind="${esc(s.kind)}">${esc(s.kind)}</span>
          <span class="sched-type">${s.schedule_type === "recurring" ? "Recurring" : "One-shot"}</span>
          <span class="mem-key">${esc(s.label)}</span>
        </div>
        ${target ? `<p class="mem-value">${esc(target)}</p>` : ""}
        <small class="sched-meta">${esc(metaParts.join(" · "))}</small>
      </div>
      <div class="row-control">
        <input class="switch" type="checkbox" role="switch" data-sched-toggle="${esc(s.id)}" ${s.enabled ? "checked" : ""} ${state.socket ? "" : "disabled"} aria-label="Toggle ${esc(s.label)}">
        <button class="btn btn-small btn-danger-ghost" type="button" data-sched-delete="${esc(s.id)}" ${state.socket ? "" : "disabled"}>Delete</button>
      </div>
    </div>`;
  }).join("");
}

export const schedulesPage: SettingsPageModule = {
  page: {
    id: "schedules",
    title: "Schedules",
    blurb: "Active timers, spoken reminders, and recurring scheduled workflows.",
    tint: "#ff3b30",
    icon: iconSvg(AlarmClock),
    groups: [
      {
        title: "Timers & scheduled jobs",
        note: "Say “remind me in 20 minutes…” or “every weekday at 9am run my morning setup workflow”. Stored locally in ~/.deskai/schedules.json.",
        fields: [{ kind: "custom", id: "schedules-controls" }, { kind: "custom", id: "schedules-list" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "schedules-controls") {
      const activeCount = (state.scheduleItems ?? []).filter((s) => s.enabled).length;
      const totalCount = state.scheduleItems?.length ?? 0;
      const subtitle = state.scheduleItems === null
        ? (state.socket ? "Loading active timers and schedules…" : "Start the assistant to manage timers and schedules.")
        : totalCount === 0
          ? "No timers or recurring schedules set."
          : `${activeCount} active · ${totalCount} total`;
      const notice = state.schedNotice
        ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.schedNotice.ok ? "ok" : "bad"}">${state.schedNotice.ok ? CHECK : CROSS}</span><span>${esc(state.schedNotice.message)}</span></div></div>`
        : "";
      const toolbar = `<div class="row">
        ${labelHtml("Active schedules", subtitle)}
        <div class="row-control">
          <button class="btn btn-small" type="button" data-action="refresh-schedules" ${state.socket ? "" : "disabled"}>Refresh</button>
        </div>
      </div>`;
      return `${toolbar}${notice}`;
    }
    if (id === "schedules-list") {
      return renderScheduleRows();
    }
    return undefined;
  },

  onEnter() {
    requestSchedules();
  },

  onInput(el) {
    if (el instanceof HTMLInputElement && el.dataset.schedToggle) {
      const id = el.dataset.schedToggle;
      state.schedNotice = null;
      send({ type: "toggle_schedule", id, enabled: el.checked });
      return true;
    }
    return false;
  },

  onClick(t) {
    const schedDelete = t.closest<HTMLButtonElement>("[data-sched-delete]");
    if (schedDelete) {
      const id = schedDelete.dataset.schedDelete!;
      const item = state.scheduleItems?.find((s) => s.id === id);
      if (confirm(`Delete schedule “${item?.label ?? id}”?`)) {
        send({ type: "delete_schedule", id });
      }
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "refresh-schedules") {
      requestSchedules();
      return true;
    }
    return false;
  },
};

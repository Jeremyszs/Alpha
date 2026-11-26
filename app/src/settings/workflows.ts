import { iconSvg, Workflow } from "../icons";
import { requestWorkflows, send } from "./bus";
import {
  CHECK,
  CROSS,
  esc,
  labelHtml,
  MINUS,
  requestRender,
  type SettingsPageModule,
  state,
  WORKFLOW_RUNGS,
  type WorkflowEditorState,
  type WorkflowRung,
} from "./state";

function renderWorkflowChat(): string {
  const thread = state.wfChatMessages.length === 0
    ? `<div class="wf-chat-empty">Ask Alpha to create, edit, rename, or remove workflows — e.g. <em>“Make a workflow named Morning Setup: open Chrome, Spotify playing music, Claude, and ChatGPT.”</em></div>`
    : state.wfChatMessages.map((m) => `
      <div class="wf-msg wf-msg-${m.role}">
        <div class="wf-msg-bubble">${esc(m.text)}</div>
        ${m.tools?.length ? `<div class="wf-msg-tools">${m.tools.map((t) => `<code>${esc(t)}</code>`).join("")}</div>` : ""}
      </div>`).join("");
  const thinking = state.wfChatBusy ? `<div class="wf-msg wf-msg-assistant"><div class="wf-msg-bubble wf-thinking"><span class="spinner"></span>Updating workflows…</div></div>` : "";
  return `<div class="row stack wf-chat-panel">
    <div class="wf-chat-head">
      <div class="row-label"><span>Edit with Alpha</span><small>Workflow management only — cannot run desktop actions</small></div>
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="wf-chat-reset" ${state.wfChatBusy || !state.socket ? "disabled" : ""}>New Chat</button>
        <button class="btn btn-small" type="button" data-action="wf-chat-toggle">Close</button>
      </div>
    </div>
    <div class="wf-chat-log" id="wf-chat-log">${thread}${thinking}</div>
    <div class="wf-chat-input-row">
      <input class="field" id="wf-chat-input" value="${esc(state.wfChatDraft)}" placeholder="Ask Alpha to create or edit a workflow…" ${state.wfChatBusy || !state.socket ? "disabled" : ""} style="flex:1;width:auto">
      <button class="btn btn-small btn-primary" type="button" data-action="wf-chat-send" ${state.wfChatBusy || !state.socket ? "disabled" : ""}>Send</button>
    </div>
  </div>`;
}

function renderWorkflowEditor(ed: WorkflowEditorState): string {
  const title = ed.mode === "draft"
    ? "Name & Save Recorded Workflow"
    : ed.mode === "edit"
      ? `Edit “${ed.name || ed.oldSlug || "Workflow"}”`
      : "New Workflow";
  const stepRows = ed.steps.map((s, i) => `
    <div class="wf-ed-step">
      <span class="wf-step-num">${i + 1}</span>
      <input class="field wf-ed-goal" data-wf-step-goal="${i}" value="${esc(s.goal)}" placeholder="Step goal (e.g. Open Google Chrome)">
      <select class="select wf-ed-rung" data-wf-step-rung="${i}">
        ${WORKFLOW_RUNGS.map((r) => `<option value="${r}" ${s.preferred_rung === r ? "selected" : ""}>${r}</option>`).join("")}
      </select>
      <input class="field wf-ed-hint" data-wf-step-hint="${i}" value="${esc(s.fallback_hint)}" placeholder="Fallback hint (optional)">
      <button class="remove" type="button" data-wf-step-remove="${i}" aria-label="Remove step ${i + 1}">${MINUS}</button>
    </div>`).join("");
  return `<div class="row stack wf-editor">
    <div class="wf-chat-head">
      <div class="row-label"><span>${esc(title)}</span>${ed.mode === "draft" ? "<small>Review the distilled steps and give your workflow a name before saving.</small>" : ""}</div>
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="wf-ed-cancel">Cancel</button>
        <button class="btn btn-small btn-primary" type="button" data-action="wf-ed-save" ${state.socket ? "" : "disabled"}>Save Workflow</button>
      </div>
    </div>
    <div class="wf-ed-grid">
      <label class="wf-ed-field"><span>Name</span><input class="field" data-wf-field="name" value="${esc(ed.name)}" placeholder="Morning Setup"></label>
      <label class="wf-ed-field"><span>Description</span><input class="field" data-wf-field="description" value="${esc(ed.description)}" placeholder="What this workflow achieves"></label>
      <label class="wf-ed-field"><span>Preconditions (comma-separated)</span><input class="field" data-wf-field="preconditions" value="${esc(ed.preconditions)}" placeholder="Google Chrome, Spotify"></label>
      <label class="wf-ed-field"><span>Parameters (comma-separated)</span><input class="field" data-wf-field="params" value="${esc(ed.params)}" placeholder="song, recipient"></label>
    </div>
    <div class="wf-ed-steps-head">
      <span>Steps</span>
      <button class="btn btn-small" type="button" data-action="wf-ed-add-step">+ Add Step</button>
    </div>
    <div class="wf-ed-steps">${stepRows}</div>
  </div>`;
}

export function sendWorkflowChat(): void {
  const text = state.wfChatDraft.trim();
  if (!text || state.wfChatBusy || !state.socket) return;
  state.wfChatMessages.push({ role: "user", text });
  state.wfChatDraft = "";
  state.wfChatBusy = true;
  send({ type: "workflow_chat", text, id: String(++state.wfChatReqSeq) });
  requestRender();
  const logEl = document.getElementById("wf-chat-log");
  if (logEl) logEl.scrollTop = logEl.scrollHeight;
}

export const workflowsPage: SettingsPageModule = {
  page: {
    id: "workflows",
    title: "Workflows",
    blurb: "Record demonstrations or author adaptive workflows with Alpha.",
    tint: "#30b0c7",
    icon: iconSvg(Workflow),
    groups: [
      {
        title: "Capture & Assistant",
        note: "Record a demonstration on screen or chat with Alpha to create and edit workflows. The Workflow Assistant can only manage workflow definitions and never touches your desktop.",
        fields: [{ kind: "custom", id: "workflows-controls" }],
      },
      {
        title: "Saved workflows",
        note: "Stored locally in ~/.deskai/workflows/. Running a workflow adapts to your current desktop state, preferring direct tools and shortcuts first.",
        fields: [{ kind: "custom", id: "workflows-list" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "workflows-controls") {
      const recLabel = state.wfRecording
        ? `Stop Recording${state.wfRecordEvents > 0 ? ` (${state.wfRecordEvents})` : ""}`
        : "Record Workflow";
      const notice = state.wfNotice
        ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.wfNotice.ok ? "ok" : "bad"}">${state.wfNotice.ok ? CHECK : CROSS}</span><span>${esc(state.wfNotice.message)}</span></div></div>`
        : "";
      const toolbar = `<div class="row">
        ${labelHtml(state.wfRecording ? "Recording demonstration…" : "Create a workflow", state.wfRecording ? "Perform the steps on your desktop, then click Stop Recording or say “done”." : "Watch a demonstration, write one manually, or edit with Alpha.")}
        <div class="row-control wf-toolbar">
          <button class="btn btn-small ${state.wfRecording ? "btn-danger" : ""}" type="button" data-action="${state.wfRecording ? "wf-record-stop" : "wf-record-start"}" ${state.socket ? "" : "disabled"}>
            ${state.wfRecording ? '<span class="wf-rec-dot" aria-hidden="true"></span>' : ""}${esc(recLabel)}
          </button>
          <button class="btn btn-small ${state.wfChatOpen ? "btn-primary" : ""}" type="button" data-action="wf-chat-toggle">Edit with Alpha</button>
          <button class="btn btn-small" type="button" data-action="wf-new">New</button>
        </div>
      </div>`;

      const chatHtml = state.wfChatOpen ? renderWorkflowChat() : "";
      const editorHtml = state.wfEditor ? renderWorkflowEditor(state.wfEditor) : "";
      return `${toolbar}${notice}${chatHtml}${editorHtml}`;
    }
    if (id === "workflows-list") {
      const countLabel = state.workflowItems === null
        ? (state.socket ? "Loading…" : "Start the assistant to view workflows")
        : `${state.workflowItems.length} ${state.workflowItems.length === 1 ? "workflow" : "workflows"}`;
      const header = `<div class="row">${labelHtml("Your workflows", countLabel)}<div class="row-control">
        <button class="btn btn-small" type="button" data-action="refresh-workflows" ${state.socket ? "" : "disabled"}>Refresh</button></div></div>`;
      if (state.workflowItems === null) {
        return `${header}<div class="row"><small class="empty">${state.socket ? "Loading saved workflows…" : "Start the assistant to manage workflows."}</small></div>`;
      }
      if (state.workflowItems.length === 0) {
        return `${header}<div class="row"><small class="empty">No workflows saved yet. Click Record Workflow, New, or Edit with Alpha to create one.</small></div>`;
      }
      const rows = state.workflowItems.map((wf) => {
        const pre = wf.preconditions?.length
          ? `<div class="wf-pills"><span class="wf-pill-label">Requires</span>${wf.preconditions.map((p) => `<span class="wf-pill">${esc(p)}</span>`).join("")}</div>`
          : "";
        const params = wf.params?.length
          ? `<div class="wf-pills"><span class="wf-pill-label">Params</span>${wf.params.map((p) => `<span class="wf-pill wf-pill-param">{${esc(p)}}</span>`).join("")}</div>`
          : "";
        const steps = wf.steps?.length
          ? `<ol class="wf-steps">${wf.steps.map((s, idx) => `<li>
              <span class="wf-step-num">${idx + 1}</span>
              <span class="wf-rung" data-rung="${esc(s.preferred_rung || "tool")}">${esc(s.preferred_rung || "tool")}</span>
              <div class="wf-step-body">
                <span class="wf-step-goal">${esc(s.goal)}</span>
                ${s.fallback_hint ? `<small class="wf-step-fallback">Fallback: ${esc(s.fallback_hint)}</small>` : ""}
              </div>
            </li>`).join("")}</ol>`
          : `<small class="empty">No steps defined.</small>`;
        return `<div class="row stack wf-card">
          <div class="activity-head">
            <div class="activity-main">
              <span class="activity-cmd">${esc(wf.name)} <code class="wf-slug">${esc(wf.slug)}</code></span>
              ${wf.description ? `<p class="activity-summary">${esc(wf.description)}</p>` : ""}
            </div>
            <div class="activity-actions-right">
              <button class="btn btn-small btn-primary" type="button" data-wf-run="${esc(wf.slug)}" ${state.socket ? "" : "disabled"}>Run</button>
              <button class="btn btn-small" type="button" data-wf-edit="${esc(wf.slug)}">Edit</button>
              <button class="btn btn-small btn-danger-ghost" type="button" data-wf-delete="${esc(wf.slug)}" ${state.socket ? "" : "disabled"}>Delete</button>
            </div>
          </div>
          ${pre}${params}${steps}
        </div>`;
      }).join("");
      return `${header}${rows}`;
    }
    return undefined;
  },

  onEnter() {
    requestWorkflows();
  },

  onInput(el) {
    if (el.id === "wf-chat-input") {
      state.wfChatDraft = el.value;
      return true;
    }
    if (state.wfEditor) {
      const wfField = el.dataset.wfField as keyof Pick<WorkflowEditorState, "name" | "description" | "preconditions" | "params"> | undefined;
      if (wfField) {
        state.wfEditor[wfField] = el.value;
        return true;
      }
      if (el.dataset.wfStepGoal !== undefined) {
        state.wfEditor.steps[Number(el.dataset.wfStepGoal)].goal = el.value;
        return true;
      }
      if (el.dataset.wfStepRung !== undefined) {
        state.wfEditor.steps[Number(el.dataset.wfStepRung)].preferred_rung = el.value as WorkflowRung;
        return true;
      }
      if (el.dataset.wfStepHint !== undefined) {
        state.wfEditor.steps[Number(el.dataset.wfStepHint)].fallback_hint = el.value;
        return true;
      }
    }
    return false;
  },

  onClick(t) {
    const wfRun = t.closest<HTMLButtonElement>("[data-wf-run]");
    if (wfRun) {
      const slug = wfRun.dataset.wfRun!;
      state.wfNotice = null;
      send({ type: "workflow_run", slug });
      return true;
    }
    const wfEdit = t.closest<HTMLButtonElement>("[data-wf-edit]");
    if (wfEdit) {
      const slug = wfEdit.dataset.wfEdit!;
      const item = state.workflowItems?.find((w) => w.slug === slug);
      if (item) {
        state.wfEditor = {
          mode: "edit",
          oldSlug: item.slug,
          name: item.name,
          description: item.description,
          preconditions: (item.preconditions ?? []).join(", "),
          params: (item.params ?? []).join(", "),
          steps: (item.steps ?? []).length
            ? item.steps.map((s) => ({ ...s }))
            : [{ goal: "", preferred_rung: "tool", fallback_hint: "" }],
        };
        state.wfNotice = null;
        requestRender();
      }
      return true;
    }
    const wfDelete = t.closest<HTMLButtonElement>("[data-wf-delete]");
    if (wfDelete) {
      const slug = wfDelete.dataset.wfDelete!;
      const item = state.workflowItems?.find((w) => w.slug === slug);
      if (confirm(`Delete workflow “${item?.name ?? slug}”?`)) {
        send({ type: "workflow_delete", slug });
      }
      return true;
    }
    const wfStepRemove = t.closest<HTMLButtonElement>("[data-wf-step-remove]");
    if (wfStepRemove && state.wfEditor) {
      const idx = Number(wfStepRemove.dataset.wfStepRemove);
      state.wfEditor.steps.splice(idx, 1);
      if (state.wfEditor.steps.length === 0) {
        state.wfEditor.steps.push({ goal: "", preferred_rung: "tool", fallback_hint: "" });
      }
      requestRender();
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "refresh-workflows") {
      requestWorkflows();
      return true;
    }
    if (action === "wf-record-start") {
      state.wfNotice = null;
      send({ type: "workflow_record_start" });
      return true;
    }
    if (action === "wf-record-stop") {
      state.wfNotice = { ok: true, message: "Distilling recorded steps…" };
      send({ type: "workflow_record_stop" });
      requestRender();
      return true;
    }
    if (action === "wf-chat-toggle") {
      state.wfChatOpen = !state.wfChatOpen;
      requestRender();
      if (state.wfChatOpen) {
        (document.getElementById("wf-chat-input") as HTMLInputElement | null)?.focus();
      }
      return true;
    }
    if (action === "wf-chat-reset") {
      state.wfChatMessages = [];
      state.wfChatDraft = "";
      send({ type: "workflow_chat", reset: true, id: String(++state.wfChatReqSeq) });
      requestRender();
      return true;
    }
    if (action === "wf-chat-send") {
      sendWorkflowChat();
      return true;
    }
    if (action === "wf-new") {
      state.wfEditor = {
        mode: "create",
        oldSlug: null,
        name: "",
        description: "",
        preconditions: "",
        params: "",
        steps: [{ goal: "", preferred_rung: "tool", fallback_hint: "" }],
      };
      state.wfNotice = null;
      requestRender();
      return true;
    }
    if (action === "wf-ed-cancel") {
      state.wfEditor = null;
      requestRender();
      return true;
    }
    if (action === "wf-ed-add-step" && state.wfEditor) {
      state.wfEditor.steps.push({ goal: "", preferred_rung: "tool", fallback_hint: "" });
      requestRender();
      return true;
    }
    if (action === "wf-ed-save" && state.wfEditor) {
      const cleanName = state.wfEditor.name.trim();
      const cleanSteps = state.wfEditor.steps
        .map((s) => ({
          goal: s.goal.trim(),
          preferred_rung: s.preferred_rung || "tool",
          fallback_hint: s.fallback_hint.trim(),
        }))
        .filter((s) => s.goal.length > 0);
      if (!cleanName) {
        state.wfNotice = { ok: false, message: "Please give the workflow a name before saving." };
        requestRender();
        return true;
      }
      if (cleanSteps.length === 0) {
        state.wfNotice = { ok: false, message: "Add at least one step with a goal." };
        requestRender();
        return true;
      }
      const splitCsv = (raw: string) => raw.split(",").map((s) => s.trim()).filter(Boolean);
      send({
        type: "workflow_save",
        old_slug: state.wfEditor.oldSlug ?? "",
        workflow: {
          name: cleanName,
          description: state.wfEditor.description.trim() || cleanName,
          preconditions: splitCsv(state.wfEditor.preconditions),
          params: splitCsv(state.wfEditor.params),
          steps: cleanSteps,
        },
      });
      state.wfEditor = null;
      requestRender();
      return true;
    }
    return false;
  },

  onKeydown(e) {
    if (e.key === "Enter" && (e.target as HTMLElement).id === "wf-chat-input") {
      e.preventDefault();
      sendWorkflowChat();
      return true;
    }
    return false;
  },
};

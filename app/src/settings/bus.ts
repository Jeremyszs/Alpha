import {
  $,
  type Approval,
  call,
  dirty,
  esc,
  inTauri,
  type ManagedProcessItem,
  type McpServerItem,
  type McpToolInfo,
  type ProfileItem,
  requestRender,
  type SavedEndpointItem,
  state,
  type TelemetrySummary,
  updateSavebar,
  WORKFLOW_RUNGS,
  type WorkflowRung,
  type WorkflowStep,
  type VaultEntryMeta,
  type VaultProvider,
} from "./state";

let approvalsUpdater: (() => void) | null = null;
let pageEnterHandler: ((pageId: string) => void) | null = null;

export function registerApprovalsUpdater(fn: () => void): void {
  approvalsUpdater = fn;
}

export function registerPageEnterHandler(fn: (pageId: string) => void): void {
  pageEnterHandler = fn;
}

export function send(msg: object): void {
  state.socket?.send(JSON.stringify(msg));
}

export function setStatus(on: boolean): void {
  if (typeof document === "undefined") return;
  const el = $("status");
  el.dataset.on = String(on);
  $("status-text").textContent = on ? "Assistant running" : "Assistant not running";
}

export function updateConfirmation(): void {
  if (typeof document === "undefined") return;
  const title = $("confirmation-title");
  const actions = $("confirmation-actions");
  const question = $("confirmation-question");
  const content = $("content");
  const pending = state.pendingConfirmation;
  // Keep the live region mounted and never take focus when a prompt arrives.
  if (actions.contains(document.activeElement)) content.focus({ preventScroll: true });
  title.hidden = !pending;
  question.textContent = pending?.question ?? "";
  actions.innerHTML = pending ? `
    <div class="safety-actions" role="group" aria-labelledby="confirmation-title confirmation-question">
      <button class="btn" type="button" data-confirm-decision="no">No</button>
      <button class="btn safety-yes" type="button" data-confirm-decision="yes">Yes</button>
      ${pending.alwaysTarget ? `<button class="btn" type="button" data-confirm-decision="always" aria-describedby="confirmation-scope">Always allow</button>` : ""}
    </div>
    ${pending.alwaysTarget ? `<p class="empty" id="confirmation-scope">Save a standing approval for <bdi>${esc(pending.alwaysTarget)}</bdi>.</p>` : ""}
    <p class="empty" id="confirmation-reply" role="status"></p>` : "";
}

export function handleConfirmationClick(target: HTMLElement): boolean {
  const decision = target.closest<HTMLButtonElement>("[data-confirm-decision]")?.dataset.confirmDecision;
  if (!decision) return false;
  const pending = state.pendingConfirmation;
  if (!state.socket || !pending || pending.reply || (decision === "always" && !pending.alwaysTarget)) return true;
  send({ type: "confirm_reply", id: pending.id, decision });
  pending.reply = decision;
  $("confirmation-actions").querySelectorAll("button").forEach((button) => button.setAttribute("aria-disabled", "true"));
  $("confirmation-reply").textContent = "Answer sent. Waiting for Alpha…";
  return true;
}

// ------------------------------------------------------------------ requests

export function requestApprovals(message: { type: "get_approvals" | "revoke_approval" | "revoke_all_approvals"; id?: string }): void {
  if (!state.socket || state.approvalRequest !== undefined) return;
  const loading = message.type === "get_approvals";
  state.approvalStatus = loading ? "Loading standing approvals…" : "Revoking standing approvals…";
  state.approvalRequest = window.setTimeout(() => {
    state.approvalRequest = undefined;
    state.approvalStatus = "Alpha did not respond. Refresh to check standing approvals.";
    approvalsUpdater?.();
  }, 5000);
  approvalsUpdater?.();
  send(message);
}

export function requestMics(): void {
  state.mics = null;
  send({ type: "list_mics" });
  requestRender();
}

export function requestProviders(): void {
  if (!state.socket) return;
  state.detectingProviders = true;
  send({ type: "detect_providers" });
  if (state.current === "model") requestRender();
}

export function requestEndpoints(): void {
  if (!state.socket) return;
  send({ type: "get_endpoints" });
}

export function requestModels(): void {
  if (!state.socket) return;
  state.modelsLoading = true;
  state.modelsNotice = null;
  send({
    type: "list_models",
    base_url: (state.values.DESKAI_BASE_URL ?? "").trim(),
    api_key: (state.values.DESKAI_API_KEY ?? "").trim(),
  });
  if (state.current === "model") requestRender();
}

export function requestHistory(): void {
  if (!state.socket) return;
  send({ type: "get_history" });
}

export function requestTelemetry(): void {
  if (!state.socket) return;
  send({ type: "get_telemetry" });
}

export function requestMcpServers(): void {
  if (!state.socket) return;
  send({ type: "get_mcp_servers" });
}

export function requestVault(): void {
  if (!state.socket) return;
  send({ type: "get_vault" });
}

export function requestProcesses(): void {
  if (!state.socket) return;
  send({ type: "get_processes" });
}

export function requestWorkflows(): void {
  if (!state.socket) return;
  send({ type: "get_workflows" });
}

export function requestMemory(): void {
  if (!state.socket) return;
  send({ type: "get_memory" });
}

export function requestSchedules(): void {
  if (!state.socket) return;
  send({ type: "get_schedules" });
}

export function requestProfiles(): void {
  if (!state.socket) return;
  send({ type: "get_profiles" });
}

// ------------------------------------------------------------------ incoming dispatch

export function handleBusMessage(msg: Record<string, any>): void {
  if (msg.type === "confirm") {
    if (msg.question === "") {
      if (!state.pendingConfirmation || (msg.id && msg.id !== state.pendingConfirmation.id)) return;
      state.pendingConfirmation = null;
    } else {
      if (typeof msg.id !== "string" || !msg.id || typeof msg.question !== "string" || !msg.question.trim()) return;
      if (state.pendingConfirmation?.id === msg.id) return;
      state.pendingConfirmation = {
        id: msg.id,
        question: msg.question,
        alwaysTarget: typeof msg.always_target === "string" ? msg.always_target.trim() : "",
      };
    }
    updateConfirmation();
  } else if (msg.type === "approvals") {
    const requesting = state.approvalRequest !== undefined;
    if (typeof window !== "undefined") window.clearTimeout(state.approvalRequest);
    state.approvalRequest = undefined;
    const items: unknown = msg.items;
    if (typeof msg.error === "string" && msg.error) {
      state.approvalStatus = `Standing approvals: ${msg.error} Refresh to check again.`;
      if (state.pendingConfirmation?.reply === "always" && (msg.confirm_id === state.pendingConfirmation.id || (!msg.confirm_id && !requesting))) {
        state.pendingConfirmation.reply = undefined;
        if (typeof document !== "undefined") {
          $("confirmation-actions").querySelectorAll("button").forEach((button) => button.removeAttribute("aria-disabled"));
          $("confirmation-reply").textContent = msg.error;
        }
      }
    } else if (Array.isArray(items) && items.every((item): item is Approval => item &&
      typeof item.id === "string" && item.id && typeof item.scope === "string" &&
      typeof item.target === "string" && typeof item.created_at === "string")) {
      state.approvals = items;
      state.approvalStatus = "";
    } else {
      state.approvalStatus = "Alpha returned an invalid list. Refresh to check standing approvals.";
    }
    approvalsUpdater?.();
  } else if (msg.type === "mics") {
    state.mics = msg.items;
    if (state.current === "listening") requestRender();
  } else if (msg.type === "extension") {
    state.extension = !!msg.connected;
    if (typeof document !== "undefined") {
      const badge = document.getElementById("bridge-state");
      if (badge) {
        badge.dataset.state = state.extension ? "live" : "silent";
        badge.textContent = state.extension ? "Connected" : "Not connected";
      }
    }
  } else if (msg.type === "probe_result") {
    const eid = typeof msg.endpoint_id === "string" ? msg.endpoint_id.trim() : "";
    if (eid) {
      state.endpointProbes[eid] = msg.results;
    } else {
      state.probe = msg.results;
      const testedModel = typeof msg.model === "string" ? msg.model.trim() : "";
      state.probeTargetLabel = testedModel ? `Tested model: ${testedModel}` : "";
    }
    if (state.current === "model") requestRender();
  } else if (msg.type === "tts_probe_result") {
    state.ttsProbe = { ok: !!msg.ok, detail: String(msg.detail || "") };
    if (state.current === "voice") requestRender();
  } else if (msg.type === "stt_probe_result") {
    state.sttProbe = { ok: !!msg.ok, detail: String(msg.detail || "") };
    if (state.current === "listening") requestRender();
  } else if (msg.type === "endpoints") {
    state.savedEndpoints = Array.isArray(msg.items) ? (msg.items as SavedEndpointItem[]) : [];
    if (state.current === "model" || state.current === "general") requestRender();
  } else if (msg.type === "endpoint_result") {
    state.endpointNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "model") requestRender();
  } else if (msg.type === "endpoint_loaded" && msg.endpoint && typeof msg.endpoint === "object") {
    const ep = msg.endpoint as { id?: string; name?: string; base_url?: string; api_key?: string; model?: string };
    const nextUrl = String(ep.base_url ?? "");
    const nextKey = String(ep.api_key ?? "");
    const nextModel = String(ep.model ?? "");
    state.values.DESKAI_BASE_URL = nextUrl;
    state.values.DESKAI_API_KEY = nextKey;
    state.values.DESKAI_MODEL = nextModel;
    state.fetchedModels = [];
    state.modelsNotice = null;
    state.probe = null;
    state.probeTargetLabel = "";
    if (inTauri) {
      void call("settings_save", {
        values: {
          DESKAI_BASE_URL: nextUrl,
          DESKAI_API_KEY: nextKey,
          DESKAI_MODEL: nextModel,
        },
      }).then(() => {
        state.saved.DESKAI_BASE_URL = nextUrl;
        state.saved.DESKAI_API_KEY = nextKey;
        state.saved.DESKAI_MODEL = nextModel;
        updateSavebar();
      }).catch(() => undefined);
    } else {
      state.saved.DESKAI_BASE_URL = nextUrl;
      state.saved.DESKAI_API_KEY = nextKey;
      state.saved.DESKAI_MODEL = nextModel;
    }
    if (state.socket) {
      send({
        type: "set_model_live",
        endpoint_id: ep.id ? String(ep.id) : "",
        base_url: nextUrl,
        api_key: nextKey,
        model: nextModel,
      });
    }
    state.endpointNotice = {
      ok: true,
      message: `Switched live to “${ep.name || ep.model || "endpoint"}” (${nextModel}).`,
    };
    updateSavebar();
    if (state.current === "model") requestRender();
  } else if (msg.type === "model_live_result") {
    if (msg.ok) {
      const nextUrl = String(msg.base_url ?? "");
      const nextModel = String(msg.model ?? "");
      const nextVision = msg.vision ? "1" : "0";
      const nextToolMode = String(msg.tool_mode ?? "native") === "json" ? "json" : "native";
      const wasDirty = dirty();
      state.values.DESKAI_BASE_URL = nextUrl;
      state.values.DESKAI_MODEL = nextModel;
      state.values.DESKAI_VISION = nextVision;
      state.values.DESKAI_TOOL_MODE = nextToolMode;
      if (!wasDirty || msg.endpoint_id) {
        state.saved.DESKAI_BASE_URL = nextUrl;
        state.saved.DESKAI_MODEL = nextModel;
        state.saved.DESKAI_VISION = nextVision;
        state.saved.DESKAI_TOOL_MODE = nextToolMode;
        updateSavebar();
      }
    } else if (msg.message) {
      state.endpointNotice = { ok: false, message: String(msg.message) };
    }
    if (state.current === "model") requestRender();
  } else if (msg.type === "providers") {
    state.detectingProviders = false;
    if (Array.isArray(msg.presets) && msg.presets.length > 0) {
      state.modelPresets = msg.presets;
    }
    state.localProviders = Array.isArray(msg.local) ? msg.local : [];
    if (state.current === "model") requestRender();
  } else if (msg.type === "models") {
    state.modelsLoading = false;
    const list = Array.isArray(msg.models) ? msg.models.map(String).filter(Boolean) : [];
    if (msg.ok) {
      state.fetchedModels = list;
      state.modelsNotice = {
        ok: true,
        message: list.length
          ? `${list.length} ${list.length === 1 ? "model" : "models"} loaded from /v1/models.`
          : "Endpoint responded, but returned no models.",
      };
    } else {
      state.fetchedModels = [];
      state.modelsNotice = { ok: false, message: String(msg.error || "Could not fetch /v1/models.") };
    }
    if (state.current === "model") requestRender();
  } else if (msg.type === "history") {
    state.historyItems = Array.isArray(msg.items) ? msg.items : [];
    if (state.current === "activity") requestRender();
  } else if (msg.type === "telemetry" && msg.summary && typeof msg.summary === "object") {
    state.telemetrySummary = msg.summary as TelemetrySummary;
    if (state.current === "activity") requestRender();
  } else if (msg.type === "diagnostics_result") {
    state.diagBusy = false;
    state.aboutNotice = {
      ok: !!msg.ok,
      message: String(msg.message || (msg.ok ? "Diagnostics exported." : "Diagnostics export failed.")),
      downloadName: typeof msg.filename === "string" ? msg.filename : undefined,
      downloadB64: typeof msg.bytes_b64 === "string" ? msg.bytes_b64 : undefined,
    };
    if (state.current === "about") requestRender();
  } else if (msg.type === "backup_export_result") {
    state.backupExportBusy = false;
    state.aboutNotice = {
      ok: !!msg.ok,
      message: String(msg.message || (msg.ok ? "Backup exported." : "Backup export failed.")),
      downloadName: typeof msg.filename === "string" ? msg.filename : undefined,
      downloadB64: typeof msg.bytes_b64 === "string" ? msg.bytes_b64 : undefined,
    };
    if (state.current === "about") requestRender();
  } else if (msg.type === "backup_import_result") {
    state.backupImportBusy = false;
    state.aboutNotice = {
      ok: !!msg.ok,
      message: String(msg.message || (msg.ok ? "Backup restored." : "Backup import failed.")),
    };
    if (state.current === "about") requestRender();
  } else if (msg.type === "undo_result") {
    state.undoPendingId = null;
    state.undoNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "activity") requestRender();
  } else if (msg.type === "workflows") {
    state.workflowItems = Array.isArray(msg.items) ? msg.items : [];
    if (state.current === "workflows") requestRender();
  } else if (msg.type === "recording") {
    state.wfRecording = !!msg.active;
    state.wfRecordEvents = Number(msg.events || 0);
    if (state.current === "workflows") requestRender();
  } else if (msg.type === "workflow_draft" && msg.draft && typeof msg.draft === "object") {
    const d = msg.draft;
    state.wfEditor = {
      mode: "draft",
      oldSlug: null,
      name: String(d.suggested_name || d.name || ""),
      description: String(d.description || ""),
      preconditions: Array.isArray(d.preconditions) ? d.preconditions.join(", ") : "",
      params: Array.isArray(d.params) ? d.params.join(", ") : "",
      steps: Array.isArray(d.steps) && d.steps.length
        ? d.steps.map((s: Partial<WorkflowStep>) => ({
          goal: String(s.goal || ""),
          preferred_rung: (WORKFLOW_RUNGS.includes(s.preferred_rung as WorkflowRung) ? s.preferred_rung : "tool") as WorkflowRung,
          fallback_hint: String(s.fallback_hint || ""),
        }))
        : [{ goal: "", preferred_rung: "tool", fallback_hint: "" }],
    };
    if (state.current === "workflows") requestRender();
  } else if (msg.type === "workflow_result") {
    state.wfNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "workflows") requestRender();
  } else if (msg.type === "memory") {
    state.memoryItems = Array.isArray(msg.items) ? msg.items : [];
    if (state.current === "memory") requestRender();
  } else if (msg.type === "memory_result") {
    state.memNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "memory") requestRender();
  } else if (msg.type === "schedules") {
    state.scheduleItems = Array.isArray(msg.items) ? msg.items : [];
    if (state.current === "schedules") requestRender();
  } else if (msg.type === "schedule_result") {
    state.schedNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "schedules") requestRender();
  } else if (msg.type === "mcp_servers") {
    state.mcpServers = Array.isArray(msg.items) ? (msg.items as McpServerItem[]) : [];
    if (state.current === "integrations") requestRender();
  } else if (msg.type === "vault_status") {
    state.vaultProviders = Array.isArray(msg.providers) ? (msg.providers as VaultProvider[]) : [];
    state.vaultEntries = Array.isArray(msg.entries) ? (msg.entries as VaultEntryMeta[]) : [];
    if (state.current === "privacy") requestRender();
  } else if (msg.type === "vault_result") {
    state.vaultNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "privacy") requestRender();
  } else if (msg.type === "processes") {
    state.processItems = Array.isArray(msg.items) ? (msg.items as ManagedProcessItem[]) : [];
    state.processSnapshotAt = Date.now();
    if (state.current === "activity") requestRender();
  } else if (msg.type === "process_result") {
    state.processStoppingId = null;
    state.processNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "activity") requestRender();
  } else if (msg.type === "profiles") {
    state.activeProfileId = String(msg.active || "default");
    state.profileItems = Array.isArray(msg.items) ? (msg.items as ProfileItem[]) : [];
    if (state.current === "general") requestRender();
  } else if (msg.type === "profile_result") {
    state.profileNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "general") requestRender();
  } else if (msg.type === "mcp_result") {
    state.mcpReloading = false;
    state.mcpNotice = { ok: !!msg.ok, message: String(msg.message || "") };
    if (state.current === "integrations") requestRender();
  } else if (msg.type === "mcp_probe_result") {
    const wasDraft = state.mcpProbing === "__draft__";
    state.mcpProbing = null;
    const tools = Array.isArray(msg.tools) ? (msg.tools as McpToolInfo[]) : [];
    const count = Number(msg.tool_count ?? tools.length);
    const summary = msg.ok
      ? `Connected — discovered ${count} ${count === 1 ? "tool" : "tools"}.`
      : String(msg.error || "Connection test failed.");
    if (wasDraft && state.mcpEditor) {
      state.mcpEditor.probeResult = { ok: !!msg.ok, message: summary, tools };
    } else {
      const label = typeof msg.name === "string" && msg.name ? `“${msg.name}”: ` : "";
      state.mcpNotice = { ok: !!msg.ok, message: `${label}${summary}` };
    }
    if (state.current === "integrations") requestRender();
  } else if (msg.type === "workflow_chat_reply") {
    state.wfChatBusy = false;
    state.wfChatMessages.push({
      role: "assistant",
      text: String(msg.text || "Done."),
      tools: Array.isArray(msg.tools) ? msg.tools : [],
      ok: msg.ok !== false,
    });
    if (state.current === "workflows") {
      requestRender();
      if (typeof document !== "undefined") {
        const logEl = document.getElementById("wf-chat-log");
        if (logEl) logEl.scrollTop = logEl.scrollHeight;
        (document.getElementById("wf-chat-input") as HTMLInputElement | null)?.focus();
      }
    }
  }
}

// ------------------------------------------------------------------ connection lifecycle

export async function connect(): Promise<void> {
  const url = await call<string | null>("ws_url").catch(() => null);
  if (!url) return void setTimeout(connect, 1500);
  const ws = new WebSocket(url);
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: "status" }));
    state.socket = ws;
    setStatus(true);
    requestProfiles();
    if (pageEnterHandler) {
      pageEnterHandler(state.current);
    }
    requestRender();
  };
  ws.onclose = () => {
    state.socket = null;
    setStatus(false);
    if (state.probe === "running") state.probe = null;
    for (const key of Object.keys(state.endpointProbes)) {
      if (state.endpointProbes[key] === "running") delete state.endpointProbes[key];
    }
    state.detectingProviders = false;
    state.modelsLoading = false;
    state.diagBusy = false;
    state.backupExportBusy = false;
    state.backupImportBusy = false;
    state.undoPendingId = null;
    state.wfRecording = false;
    state.wfChatBusy = false;
    state.mcpProbing = null;
    state.mcpReloading = false;
    state.processStoppingId = null;
    state.extension = null;
    window.clearTimeout(state.approvalRequest);
    state.approvalRequest = undefined;
    state.approvals = null;
    state.approvalStatus = "";
    state.pendingConfirmation = null;
    updateConfirmation();
    requestRender();
    setTimeout(connect, 1500);
  };
  ws.onmessage = (e) => {
    let msg: Record<string, any>;
    try {
      const parsed = JSON.parse(e.data);
      if (!parsed || typeof parsed !== "object") return;
      msg = parsed;
    } catch {
      return;
    }
    handleBusMessage(msg);
  };
}

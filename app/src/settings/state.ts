import { Check, Eye, EyeOff, iconSvg, Minus, X } from "../icons";

// ------------------------------------------------------------------ types

export type Field =
  | { kind: "text"; key: string; label: string; hint?: string; placeholder?: string; short?: boolean }
  | { kind: "secret"; key: string; label: string; hint?: string; placeholder?: string }
  | { kind: "area"; key: string; label: string; hint?: string; placeholder?: string }
  | { kind: "toggle"; key: string; label: string; hint?: string; on?: string; off?: string }
  | { kind: "select"; key: string; label: string; hint?: string; options: [string, string][] }
  | { kind: "segmented"; key: string; label: string; hint?: string; options: [string, string][] }
  | { kind: "slider"; key: string; label: string; hint?: string; min: number; max: number; step: number; unit?: string }
  | { kind: "custom"; id: string };

export type Group = { title?: string; note?: string; when?: (v: Values) => boolean; fields: Field[] };
export type Page = { id: string; title: string; blurb: string; tint: string; icon: string; groups: Group[] };
export type Values = Record<string, string>;

export interface SettingsPageModule {
  page: Page;
  renderCustom?: (id: string) => string | undefined;
  afterRender?: () => void;
  onInput?: (el: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement) => boolean;
  onClick?: (target: HTMLElement) => boolean;
  onChange?: (el: HTMLInputElement) => boolean;
  onKeydown?: (e: KeyboardEvent) => boolean;
  onEnter?: () => void;
}

export type Approval = { id: string; scope: string; target: string; created_at: string };
export type PendingConfirmation = { id: string; question: string; alwaysTarget: string; reply?: string };
export type ActivityAction = { tool: string; label: string; result: string };
export type ActivityItem = {
  id: string;
  timestamp: string;
  command: string;
  summary: string;
  actions: ActivityAction[];
  undo_id?: string;
  undo_label?: string;
  undone?: boolean;
  can_undo?: boolean;
};

export type WorkflowRung = "tool" | "shortcut" | "browser" | "uia" | "click";
export type WorkflowStep = { goal: string; preferred_rung: WorkflowRung; fallback_hint: string };
export type WorkflowItem = {
  slug: string;
  name: string;
  description: string;
  preconditions: string[];
  params: string[];
  steps: WorkflowStep[];
  created_at?: string;
  updated_at?: string;
};
export type WorkflowEditorState = {
  mode: "create" | "edit" | "draft";
  oldSlug: string | null;
  name: string;
  description: string;
  preconditions: string;
  params: string;
  steps: WorkflowStep[];
};
export type WorkflowChatMsg = { role: "user" | "assistant"; text: string; tools?: string[]; ok?: boolean };
export type MemoryItem = { id: string; key: string; value: string; category: string; updated_at: string };
export type MemoryEditorState = { mode: "create" | "edit"; id: string | null; key: string; value: string; category: string };
export type ScheduleItem = {
  id: string;
  kind: "reminder" | "workflow" | "command";
  label: string;
  message: string;
  workflow: string;
  command: string;
  schedule_type: "once" | "recurring";
  cron: string;
  schedule_text: string;
  next_run_at: string;
  last_run_at: string;
  enabled: boolean;
};
export type McpTransport = "stdio" | "http" | "sse";
export type McpToolInfo = {
  name: string;
  registered_name?: string;
  description: string;
  safe: boolean;
};
export type McpServerItem = {
  name: string;
  transport: McpTransport;
  enabled: boolean;
  command: string;
  args: string[];
  env: Record<string, string>;
  url: string;
  headers: Record<string, string>;
  safe_tools: string[];
  status: "connected" | "error" | "disabled" | "disconnected";
  error: string;
  tools: McpToolInfo[];
  tool_count: number;
};
export type McpEditorState = {
  mode: "create" | "edit";
  oldName: string | null;
  name: string;
  transport: McpTransport;
  enabled: boolean;
  command: string;
  argsText: string;
  envText: string;
  url: string;
  headersText: string;
  safeTools: string[];
  probeResult: { ok: boolean; message: string; tools: McpToolInfo[] } | null;
};
export type HotkeySlotStatus = { configured: string; active: boolean; error: string | null };
export type HotkeyStatus = { command: HotkeySlotStatus; panic: HotkeySlotStatus };
export type ModelPreset = { id: string; name: string; base_url: string; default_model: string; local: boolean; requires_key: boolean };
export type LocalProviderStatus = { id: string; name: string; base_url: string; available: boolean; models: string[]; error: string };
export type ProbeResults = Record<string, { ok: boolean; detail: string }>;
export type SavedEndpointItem = {
  id: string;
  name: string;
  base_url: string;
  model: string;
  has_api_key: boolean;
  api_key_masked: string;
  input_cost_per_1m?: number | null;
  output_cost_per_1m?: number | null;
  created_at?: string;
  updated_at?: string;
};
export type EndpointEditorState = {
  mode: "create" | "edit";
  oldId: string | null;
  name: string;
  base_url: string;
  api_key: string;
  hasExistingKey: boolean;
  apiKeyMasked: string;
  model: string;
  inputCost: string;
  outputCost: string;
};
export type TelemetryBucket = {
  turns: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  total_tokens: number;
  cache_hit_pct: number;
  estimated_cost_usd?: number | null;
};
export type TelemetryModelRow = TelemetryBucket & {
  model: string;
  endpoint_id?: string;
};
export type TelemetrySummary = {
  today: TelemetryBucket;
  last_7_days: TelemetryBucket;
  by_model?: TelemetryModelRow[];
  latency: {
    avg_stt_ms: number | null;
    avg_ttft_ms: number | null;
    avg_tts_ms: number | null;
    avg_total_voice_ms: number | null;
    samples: number;
  };
  total_entries: number;
};
export type VaultProvider = {
  id: string;
  name: string;
  cli: string;
  description: string;
  installed: boolean;
  path: string;
  enabled: boolean;
  ready: boolean;
  entry_count: number | null;
  detail: string;
};
export type VaultEntryMeta = {
  name: string;
  username: string;
  url: string;
  updated_at: string;
  has_secret: boolean;
};
export type VaultEditorState = {
  name: string;
  username: string;
  url: string;
  secret: string;
};
export type ManagedProcessItem = {
  id: string;
  kind: "shell" | "watcher" | "scheduled_workflow" | "background";
  name: string;
  detail: string;
  status: "running" | "completed" | "stopped" | "failed";
  pid: number | null;
  returncode: number | null;
  started_at: string;
  ended_at: string | null;
  elapsed_seconds: number;
  tail: string[];
  can_stop: boolean;
};
export type ProfileItem = {
  id: string;
  name: string;
  description: string;
  builtin: boolean;
  persona: string;
  endpoint_id?: string;
  base_url: string;
  model: string;
  voice: string;
  allowlist: string[];
  updated_at?: string;
};
export type ProfileEditorState = {
  mode: "create" | "edit";
  oldId: string | null;
  builtin: boolean;
  name: string;
  description: string;
  persona: string;
  endpoint_id: string;
  base_url: string;
  model: string;
  voice: string;
  allowlistText: string;
};
export type UpdateInfo = {
  available: boolean;
  current_version: string;
  version: string | null;
  date: string | null;
  body: string | null;
};
export type UpdateProgress = {
  downloaded: number;
  total: number | null;
  percent: number | null;
  stage: "downloading" | "ready" | "installing";
};
export type MonitorEntry = { index: number; primary: boolean; left?: number; top?: number; width: number; height: number };

// ------------------------------------------------------------------ constants

export const KEYS: [string, string][] = [
  ["ctrl_r", "Right Ctrl"], ["alt_r", "Right Alt"], ["f9", "F9"], ["f10", "F10"],
  ["scroll_lock", "Scroll Lock"], ["pause", "Pause"], ["insert", "Insert"],
];

export const DEFAULT_MODEL_PRESETS: ModelPreset[] = [
  { id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1", default_model: "gpt-4.1-mini", local: false, requires_key: true },
  { id: "gemini", name: "Gemini", base_url: "https://generativelanguage.googleapis.com/v1beta/openai/", default_model: "gemini-2.5-flash", local: false, requires_key: true },
  { id: "anthropic", name: "Anthropic", base_url: "https://api.anthropic.com/v1", default_model: "claude-sonnet-4-20250514", local: false, requires_key: true },
  { id: "xai", name: "Grok / xAI", base_url: "https://api.x.ai/v1", default_model: "grok-3-mini", local: false, requires_key: true },
  { id: "deepseek", name: "DeepSeek", base_url: "https://api.deepseek.com/v1", default_model: "deepseek-chat", local: false, requires_key: true },
  { id: "openrouter", name: "OpenRouter", base_url: "https://openrouter.ai/api/v1", default_model: "openai/gpt-4.1-mini", local: false, requires_key: true },
  { id: "ollama", name: "Ollama", base_url: "http://localhost:11434/v1", default_model: "", local: true, requires_key: false },
  { id: "lmstudio", name: "LM Studio", base_url: "http://localhost:1234/v1", default_model: "", local: true, requires_key: false },
];

export const CUE_CHOICES: [string, string][] = [
  ["listen_start", "Listen start"],
  ["confirm", "Confirmation"],
  ["done", "Done"],
  ["error", "Error"],
  ["panic", "Panic"],
];

export const MEMORY_CATEGORIES = ["general", "alias", "preference", "path", "contact", "app"];
export const STATE_NAMES: Record<string, string> = { live: "Live", silent: "Silent", muted: "Muted", fake: "Not a mic", unavailable: "Busy" };
export const WORKFLOW_RUNGS: WorkflowRung[] = ["tool", "shortcut", "browser", "uia", "click"];

export const HOTKEY_KEYS = new Set(["DESKAI_COMMAND_HOTKEY", "DESKAI_PANIC_HOTKEY"]);
export const SOUND_CUE_KEYS = new Set(["DESKAI_SOUND_CUES", "DESKAI_SOUND_VOLUME"]);
export const SESSION_KEYS = new Set(["DESKAI_BUSY_MODE", "DESKAI_CONTEXT_LIMIT"]);
export const MODEL_KEYS = new Set([
  "DESKAI_BASE_URL",
  "DESKAI_API_KEY",
  "DESKAI_MODEL",
  "DESKAI_VISION",
  "DESKAI_TOOL_MODE",
  "DESKAI_FALLBACK_ENDPOINT_ID",
  "DESKAI_VISION_ENDPOINT_ID",
  "DESKAI_VISION_MODEL",
]);
export const LIVE_KEYS = new Set([
  ...HOTKEY_KEYS,
  ...SOUND_CUE_KEYS,
  ...SESSION_KEYS,
  ...MODEL_KEYS,
  "DESKAI_UI_THEME",
  "DESKAI_UI_FONT",
  "DESKAI_DOCK_AUTOHIDE",
  "DESKAI_DOCK_MONITOR",
  "DESKAI_DOCK_COLOR",
  "DESKAI_DOCK_TEXT",
  "DESKAI_MASCOT_SHAPE",
  "DESKAI_MASCOT_COLOR",
  "DESKAI_UI_INTRO",
  "DESKAI_UI_INTRO_SOUND",
  "DESKAI_AUTO_UPDATE_CHECK",
]);

export const EYE = iconSvg(Eye);
export const EYE_OFF = iconSvg(EyeOff);
export const CHECK = iconSvg(Check);
export const CROSS = iconSvg(X);
export const MINUS = iconSvg(Minus);

export const inTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

// ------------------------------------------------------------------ shared mutable state

export const state = {
  monitorList: [] as MonitorEntry[],
  saved: {} as Values,
  values: {} as Values,
  current: "general",
  socket: null as WebSocket | null,
  mics: null as { name: string; match: string; state: string }[] | null,
  probe: null as ProbeResults | "running" | null,
  probeTargetLabel: "",
  ttsProbe: null as { ok: boolean; detail: string } | "running" | null,
  sttProbe: null as { ok: boolean; detail: string } | "running" | null,
  savedEndpoints: null as SavedEndpointItem[] | null,
  endpointEditor: null as EndpointEditorState | null,
  endpointNotice: null as { ok: boolean; message: string } | null,
  endpointProbes: {} as Record<string, ProbeResults | "running">,
  extension: null as boolean | null,
  approvals: null as Approval[] | null,
  approvalStatus: "",
  approvalRequest: undefined as number | undefined,
  pendingConfirmation: null as PendingConfirmation | null,
  historyItems: null as ActivityItem[] | null,
  telemetrySummary: null as TelemetrySummary | null,
  diagBusy: false,
  backupExportBusy: false,
  backupImportBusy: false,
  aboutNotice: null as { ok: boolean; message: string; downloadName?: string; downloadB64?: string } | null,
  undoPendingId: null as string | null,
  undoNotice: null as { ok: boolean; message: string } | null,
  workflowItems: null as WorkflowItem[] | null,
  wfRecording: false,
  wfRecordEvents: 0,
  wfNotice: null as { ok: boolean; message: string } | null,
  wfEditor: null as WorkflowEditorState | null,
  wfChatOpen: false,
  wfChatBusy: false,
  wfChatMessages: [] as WorkflowChatMsg[],
  wfChatDraft: "",
  wfChatReqSeq: 0,
  memoryItems: null as MemoryItem[] | null,
  memNotice: null as { ok: boolean; message: string } | null,
  memEditor: null as MemoryEditorState | null,
  memFilter: "",
  scheduleItems: null as ScheduleItem[] | null,
  schedNotice: null as { ok: boolean; message: string } | null,
  mcpServers: null as McpServerItem[] | null,
  mcpNotice: null as { ok: boolean; message: string } | null,
  mcpEditor: null as McpEditorState | null,
  mcpProbing: null as string | null,
  mcpReloading: false,
  mcpExpanded: new Set<string>(),
  hotkeyStatus: null as HotkeyStatus | null,
  hotkeyNotice: null as { ok: boolean; message: string } | null,
  hotkeyRecordingKey: null as string | null,
  hotkeyApplying: false,
  modelPresets: DEFAULT_MODEL_PRESETS as ModelPreset[],
  localProviders: null as LocalProviderStatus[] | null,
  detectingProviders: false,
  fetchedModels: [] as string[],
  modelsLoading: false,
  modelsNotice: null as { ok: boolean; message: string } | null,
  cuePreviewKind: "listen_start",
  vaultProviders: null as VaultProvider[] | null,
  vaultEntries: null as VaultEntryMeta[] | null,
  vaultNotice: null as { ok: boolean; message: string } | null,
  vaultEditor: null as VaultEditorState | null,
  processItems: null as ManagedProcessItem[] | null,
  processNotice: null as { ok: boolean; message: string } | null,
  processStoppingId: null as string | null,
  processSnapshotAt: Date.now(),
  processExpanded: new Set<string>(),
  profileItems: null as ProfileItem[] | null,
  activeProfileId: "default",
  profileNotice: null as { ok: boolean; message: string } | null,
  profileEditor: null as ProfileEditorState | null,
  appVersion: "0.1.0",
  updateChecking: false,
  updateDownloading: false,
  updateInstalling: false,
  updateInfo: null as UpdateInfo | null,
  updateProgress: null as UpdateProgress | null,
  updateNotice: null as { ok: boolean; message: string } | null,
};

// ------------------------------------------------------------------ DOM & utility helpers

export const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

export async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(cmd, args);
}

export const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export function labelHtml(label: string, hint?: string): string {
  return `<div class="row-label"><span>${esc(label)}</span>${hint ? `<small>${esc(hint)}</small>` : ""}</div>`;
}

export function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const now = new Date();
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  return sameDay
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function formatElapsed(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return `${m}m ${rem}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function dirtyKeys(): string[] {
  return Object.keys(state.values).filter((k) => (state.values[k] ?? "") !== (state.saved[k] ?? ""));
}

export function dirty(): boolean {
  return dirtyKeys().length > 0;
}

export function onlyHotkeysDirty(): boolean {
  const keys = dirtyKeys();
  return keys.length > 0 && keys.every((k) => HOTKEY_KEYS.has(k));
}

export function onlyLiveDirty(): boolean {
  const keys = dirtyKeys();
  return keys.length > 0 && keys.every((k) => LIVE_KEYS.has(k));
}

let renderFn: (() => void) | null = null;

export function registerRender(fn: () => void): void {
  renderFn = fn;
}

export function requestRender(): void {
  renderFn?.();
}

export function updateSavebar(): void {
  if (typeof document === "undefined") return;
  const savebar = document.getElementById("savebar");
  const apply = document.getElementById("apply") as HTMLButtonElement | null;
  const note = document.getElementById("savebar-note");
  if (!savebar || !apply || !note) return;
  const isDirty = dirty();
  savebar.classList.toggle("on", isDirty);
  if (!apply.disabled) {
    apply.textContent = onlyHotkeysDirty() ? "Apply Shortcuts" : onlyLiveDirty() ? "Apply" : "Apply and Restart";
  }
  note.textContent = onlyLiveDirty() ? "Changes apply right away." : "Changes apply when the assistant restarts.";
}

export function set(key: string, value: string, rerender = false): void {
  state.values[key] = value;
  updateSavebar();
  if (rerender) requestRender();
}

// ------------------------------------------------------------------ focus & scroll preservation

export type FocusSnapshot = {
  scrollTop: number;
  innerScrolls: Record<string, number>;
  selector: string | null;
  selectionStart: number | null;
  selectionEnd: number | null;
  selectionDirection: "forward" | "backward" | "none" | null;
};

const FOCUS_ATTRS = [
  "data-key",
  "data-prof-field",
  "data-ep-field",
  "data-wf-field",
  "data-wf-step-goal",
  "data-wf-step-rung",
  "data-wf-step-hint",
  "data-mem-field",
  "data-mcp-field",
  "data-vault-field",
  "data-revoke-approval",
  "data-action",
  "data-preset",
  "data-local-provider",
  "data-profile-switch",
  "data-profile-edit",
  "data-endpoint-use",
  "data-endpoint-test",
  "data-endpoint-edit",
  "data-sched-toggle",
  "data-mcp-toggle",
  "data-vault-toggle",
] as const;

function escapeCssIdent(value: string): string {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(value);
  }
  return value.replace(/[^a-zA-Z0-9_-]/g, (c) => `\\${c}`);
}

function escapeAttrValue(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

export function computeFocusSelector(el: { id?: string; tagName?: string; getAttribute(name: string): string | null } | null): string | null {
  if (!el) return null;
  if (el.id) {
    return `#${escapeCssIdent(el.id)}`;
  }
  const tag = (el.tagName || "").toLowerCase();
  const dataKey = el.getAttribute("data-key");
  const dataVal = el.getAttribute("data-value");
  if (dataKey !== null && dataVal !== null) {
    return `${tag}[data-key="${escapeAttrValue(dataKey)}"][data-value="${escapeAttrValue(dataVal)}"]`;
  }
  for (const attr of FOCUS_ATTRS) {
    const val = el.getAttribute(attr);
    if (val !== null) {
      return `${tag}[${attr}="${escapeAttrValue(val)}"]`;
    }
  }
  return null;
}

export function captureFocusSnapshot(
  root: HTMLElement | null,
  scrollContainer: HTMLElement | null,
): FocusSnapshot {
  const innerScrolls: Record<string, number> = {};
  if (root) {
    root.querySelectorAll<HTMLElement>("[id]").forEach((el) => {
      if (el.scrollTop > 0) innerScrolls[el.id] = el.scrollTop;
    });
  }
  const snapshot: FocusSnapshot = {
    scrollTop: scrollContainer?.scrollTop ?? 0,
    innerScrolls,
    selector: null,
    selectionStart: null,
    selectionEnd: null,
    selectionDirection: null,
  };
  if (typeof document === "undefined" || !root) return snapshot;
  const active = document.activeElement;
  if (!active || !root.contains(active)) return snapshot;
  snapshot.selector = computeFocusSelector(active);
  if (active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement) {
    try {
      snapshot.selectionStart = active.selectionStart;
      snapshot.selectionEnd = active.selectionEnd;
      snapshot.selectionDirection = active.selectionDirection;
    } catch {
      // Non-text inputs (checkbox, range, etc.) do not support selectionStart.
    }
  }
  return snapshot;
}

export function restoreFocusSnapshot(
  root: HTMLElement | null,
  scrollContainer: HTMLElement | null,
  snapshot: FocusSnapshot,
): boolean {
  if (scrollContainer) {
    scrollContainer.scrollTop = snapshot.scrollTop;
  }
  if (root) {
    for (const [id, top] of Object.entries(snapshot.innerScrolls)) {
      const el = root.querySelector<HTMLElement>(`#${escapeCssIdent(id)}`);
      if (el) el.scrollTop = top;
    }
  }
  if (!root || !snapshot.selector) return false;
  const next = root.querySelector<HTMLElement>(snapshot.selector);
  if (!next) return false;
  if ("disabled" in next && (next as HTMLInputElement).disabled) return false;
  next.focus({ preventScroll: true });
  if (
    snapshot.selectionStart !== null
    && (next instanceof HTMLInputElement || next instanceof HTMLTextAreaElement)
  ) {
    try {
      next.setSelectionRange(
        snapshot.selectionStart,
        snapshot.selectionEnd ?? snapshot.selectionStart,
        snapshot.selectionDirection ?? "none",
      );
    } catch {
      // Ignore input types that reject setSelectionRange.
    }
  }
  return true;
}

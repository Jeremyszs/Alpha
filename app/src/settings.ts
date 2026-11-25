import { applyFont, FONT_CHOICES, initUiPrefs } from "./ui-prefs";

// ------------------------------------------------------------------ schema

type Field =
  | { kind: "text"; key: string; label: string; hint?: string; placeholder?: string; short?: boolean }
  | { kind: "secret"; key: string; label: string; hint?: string; placeholder?: string }
  | { kind: "area"; key: string; label: string; hint?: string; placeholder?: string }
  | { kind: "toggle"; key: string; label: string; hint?: string; on?: string; off?: string }
  | { kind: "select"; key: string; label: string; hint?: string; options: [string, string][] }
  | { kind: "segmented"; key: string; label: string; hint?: string; options: [string, string][] }
  | { kind: "slider"; key: string; label: string; hint?: string; min: number; max: number; step: number; unit?: string }
  | { kind: "custom"; id: string };

type Group = { title?: string; note?: string; when?: (v: Values) => boolean; fields: Field[] };
type Page = { id: string; title: string; blurb: string; tint: string; icon: string; groups: Group[] };
type Values = Record<string, string>;

const ICONS = {
  general: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.8v2.4M12 18.8v2.4M4.2 7.5l2.1 1.2M17.7 15.3l2.1 1.2M4.2 16.5l2.1-1.2M17.7 8.7l2.1-1.2"/>',
  model: '<path d="M12 3.5l1.9 4.6 4.6 1.9-4.6 1.9L12 16.5l-1.9-4.6L5.5 10l4.6-1.9z"/><path d="M18.5 15.5l.8 1.9 1.9.8-1.9.8-.8 1.9-.8-1.9-1.9-.8 1.9-.8z"/>',
  voice: '<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/>',
  listening: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>',
  privacy: '<path d="M12 3l7 3v5.5c0 4.3-3 7.9-7 9.5-4-1.6-7-5.2-7-9.5V6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
  workflows: '<rect x="3.5" y="4" width="6.5" height="5" rx="1.5"/><rect x="14" y="4" width="6.5" height="5" rx="1.5"/><rect x="8.75" y="15" width="6.5" height="5" rx="1.5"/><path d="M10 6.5h4M12 6.5V15"/>',
  memory: '<path d="M6.5 4.5h11a1.5 1.5 0 0 1 1.5 1.5v13.5l-7-4-7 4V6a1.5 1.5 0 0 1 1.5-1.5z"/>',
  schedules: '<circle cx="12" cy="13" r="7.5"/><path d="M12 9v4l2.8 1.6M5.2 4.8 3.5 6.5M18.8 4.8l1.7 1.7"/>',
  activity: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 1.8"/>',
  about: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.6v.4"/>',
  appearance: '<path d="M4 7h16M4 12h10M4 17h13"/><path d="M20 4v16"/>',
};

const KEYS: [string, string][] = [
  ["ctrl_r", "Right Ctrl"], ["alt_r", "Right Alt"], ["f9", "F9"], ["f10", "F10"],
  ["scroll_lock", "Scroll Lock"], ["pause", "Pause"], ["insert", "Insert"],
];

const PAGES: Page[] = [
  {
    id: "general", title: "General", blurb: "Name, personality and how you call the assistant.", tint: "#8e8e93", icon: ICONS.general,
    groups: [
      { title: "Assistant", fields: [
        { kind: "text", key: "DESKAI_AGENT_NAME", label: "Name", hint: "What it calls itself" },
        { kind: "area", key: "DESKAI_PERSONA", label: "Personality", placeholder: "Calm and concise. Dry sense of humour." },
        { kind: "text", key: "DESKAI_ACK", label: "Acknowledgement", hint: "Said the moment you stop talking" },
      ] },
      { title: "Calling the assistant", fields: [
        { kind: "select", key: "DESKAI_PTT_KEY", label: "Push to talk", hint: "Hold to speak", options: KEYS },
        { kind: "text", key: "DESKAI_WAKE_WORD", label: "Wake word", hint: "Say it, then your command. Leave empty for push to talk only", placeholder: "Off" },
      ] },
      { title: "Shortcuts", note: "Changes apply immediately without restarting Deskai. Double-tapping Esc always stops Deskai even when a custom Panic shortcut is set.", fields: [
        { kind: "custom", id: "hotkeys" },
      ] },
      { title: "Interrupting", fields: [
        { kind: "toggle", key: "DESKAI_BARGE_IN", label: "Stop when I talk", hint: "Start speaking while it answers and it stops to listen" },
        { kind: "segmented", key: "DESKAI_BARGE_IN_SENSITIVITY", label: "Sensitivity", hint: "Strict ignores more background noise", options: [["1.3", "Easy"], ["1.6", "Normal"], ["2.2", "Strict"]] },
      ] },
    ],
  },
  {
    id: "appearance", title: "Appearance", blurb: "The font, and the dock on your screen.", tint: "#8e8e93", icon: ICONS.appearance,
    groups: [
      { title: "Font", note: "Applies to Settings, the dock and the command bar.", fields: [
        { kind: "select", key: "DESKAI_UI_FONT", label: "Interface font", options: FONT_CHOICES.map((f) => [f.id, f.name] as [string, string]) },
        { kind: "custom", id: "fontsample" },
      ] },
      { title: "Dock", note: "Drag the curved handle under the dock to move it. Pull it toward another side of the screen and it moves there by itself.", fields: [
        { kind: "toggle", key: "DESKAI_DOCK_AUTOHIDE", label: "Hide when idle", hint: "Slides into the screen edge and slides back out when your cursor gets close" },
        { kind: "custom", id: "dockmonitor" },
        { kind: "custom", id: "dockreset" },
      ] },
    ],
  },
  {
    id: "model", title: "Model", blurb: "The AI that understands you and decides what to do.", tint: "#af52de", icon: ICONS.model,
    groups: [
      { title: "Connection", note: "Any OpenAI-compatible endpoint works.", fields: [
        { kind: "text", key: "DESKAI_BASE_URL", label: "Endpoint", placeholder: "https://api.example.com/v1" },
        { kind: "secret", key: "DESKAI_API_KEY", label: "API key", placeholder: "Required" },
        { kind: "text", key: "DESKAI_MODEL", label: "Model", placeholder: "model-id" },
        { kind: "custom", id: "probe" },
      ] },
      { title: "Capabilities", fields: [
        { kind: "toggle", key: "DESKAI_VISION", label: "Can see the screen", hint: "Turn off if the model can't read images" },
        { kind: "segmented", key: "DESKAI_TOOL_MODE", label: "Actions", hint: "How the model asks to act", options: [["native", "Tool calls"], ["json", "JSON text"]] },
        { kind: "slider", key: "DESKAI_MODEL_TIMEOUT", label: "Give up after", hint: "Waiting for the first word, before one retry", min: 5, max: 60, step: 1, unit: "s" },
      ] },
    ],
  },
  {
    id: "voice", title: "Voice", blurb: "How the assistant sounds when it answers.", tint: "#ff2d55", icon: ICONS.voice,
    groups: [
      { fields: [
        { kind: "toggle", key: "DESKAI_TTS_CLOUD", label: "Cloud voice", hint: "Falls back to the local voice if the cloud fails" },
        { kind: "custom", id: "voicetest" },
      ] },
      { title: "Cloud voice", when: (v) => v.DESKAI_TTS_CLOUD !== "0", note: "An OpenAI-compatible /audio/speech endpoint. Voice names depend on the model: OpenAI uses alloy or nova, Gemini uses Kore, Puck or Charon.", fields: [
        { kind: "text", key: "DESKAI_TTS_BASE_URL", label: "Endpoint", placeholder: "https://api.example.com/v1" },
        { kind: "secret", key: "DESKAI_TTS_API_KEY", label: "API key" },
        { kind: "text", key: "DESKAI_TTS_MODEL", label: "Model", placeholder: "tts-model-id" },
        { kind: "text", key: "DESKAI_TTS_VOICE", label: "Voice", short: true },
        { kind: "slider", key: "DESKAI_TTS_SPEED", label: "Speed", min: 0.7, max: 1.5, step: 0.05, unit: "×" },
        { kind: "segmented", key: "DESKAI_TTS_FORMAT", label: "Audio format", options: [["pcm", "PCM"], ["wav", "WAV"]] },
      ] },
      { title: "Local voice", fields: [
        { kind: "select", key: "DESKAI_TTS_ENGINE", label: "Engine", options: [["piper", "Piper (natural)"], ["sapi", "Windows voice"], ["none", "Silent"]] },
        { kind: "text", key: "DESKAI_PIPER_VOICE", label: "Piper voice", hint: "Downloaded on first use" },
      ] },
    ],
  },
  {
    id: "listening", title: "Listening", blurb: "Microphone and speech recognition.", tint: "#ff9500", icon: ICONS.listening,
    groups: [
      { title: "Microphone", fields: [{ kind: "custom", id: "mics" }] },
      { title: "Speech recognition", note: "Runs on your graphics card. Nothing you say leaves this PC unless cloud transcription is on.", fields: [
        { kind: "select", key: "DESKAI_STT_MODEL", label: "Model", options: [["large-v3-turbo", "Large v3 Turbo (best)"], ["distil-large-v3", "Distil Large v3"], ["medium", "Medium"], ["small", "Small (fastest)"]] },
        { kind: "select", key: "DESKAI_STT_LANGUAGE", label: "Language", options: [["en", "English"], ["id", "Bahasa Indonesia"], ["", "Detect automatically"]] },
        { kind: "area", key: "DESKAI_STT_VOCAB", label: "Words to expect", placeholder: "Names, apps or jargon it keeps getting wrong, separated by commas" },
      ] },
      { fields: [{ kind: "toggle", key: "DESKAI_STT_CLOUD", label: "Cloud transcription", hint: "Falls back to local recognition if the cloud fails" }] },
      { title: "Cloud transcription", when: (v) => v.DESKAI_STT_CLOUD !== "0", note: "An OpenAI-compatible /audio/transcriptions endpoint, such as gpt-4o-transcribe.", fields: [
        { kind: "text", key: "DESKAI_STT_BASE_URL", label: "Endpoint", placeholder: "https://api.example.com/v1" },
        { kind: "secret", key: "DESKAI_STT_API_KEY", label: "API key" },
        { kind: "text", key: "DESKAI_STT_CLOUD_MODEL", label: "Model", placeholder: "gpt-4o-transcribe" },
      ] },
    ],
  },
  {
    id: "privacy", title: "Privacy & Safety", blurb: "What the assistant may touch.", tint: "#007aff", icon: ICONS.privacy,
    groups: [
      { title: "Folders it can change", note: "Moving, deleting, extracting and writing files only works inside these folders. Deleted files go to Deskai's trash and can be undone. Leave empty for Desktop, Documents, Downloads, Pictures, Music and Videos.", fields: [{ kind: "custom", id: "folders" }] },
      { title: "Always asks first", note: "Deleting, overwriting, sending, buying and running shell commands always wait for your spoken “yes”, whatever the model says. Text on web pages and in files is treated as data, never as instructions.", fields: [] },
      { title: "Chrome", note: "Load the Deskai extension folder in chrome://extensions (Developer mode). Deskai pairs and connects automatically via Chrome Native Messaging, and still asks before clicking, typing, or closing a tab.", fields: [{ kind: "custom", id: "extension" }] },
    ],
  },
  {
    id: "workflows", title: "Workflows", blurb: "Record demonstrations or author adaptive workflows with Deskai.", tint: "#30b0c7", icon: ICONS.workflows,
    groups: [
      { title: "Capture & Assistant", note: "Record a demonstration on screen or chat with Deskai to create and edit workflows. The Workflow Assistant can only manage workflow definitions and never touches your desktop.", fields: [{ kind: "custom", id: "workflows-controls" }] },
      { title: "Saved workflows", note: "Stored locally in ~/.deskai/workflows/. Running a workflow adapts to your current desktop state, preferring direct tools and shortcuts first.", fields: [{ kind: "custom", id: "workflows-list" }] },
    ],
  },
  {
    id: "memory", title: "Memory", blurb: "Personal facts, preferences, and aliases Deskai remembers.", tint: "#34c759", icon: ICONS.memory,
    groups: [
      { title: "Personal memory", note: "Say “remember that…” or “forget…” anytime, or manage entries directly here.", fields: [{ kind: "custom", id: "memory-controls" }] },
      { title: "Saved facts & aliases", note: "Stored locally in ~/.deskai/memory.json (up to 100 entries). Injected as untrusted reference data so your preferences and aliases stay available without breaking prompt caching.", fields: [{ kind: "custom", id: "memory-list" }] },
    ],
  },
  {
    id: "schedules", title: "Schedules", blurb: "Active timers, spoken reminders, and recurring scheduled workflows.", tint: "#ff3b30", icon: ICONS.schedules,
    groups: [
      { title: "Timers & scheduled jobs", note: "Say “remind me in 20 minutes…” or “every weekday at 9am run my morning setup workflow”. Stored locally in ~/.deskai/schedules.json.", fields: [{ kind: "custom", id: "schedules-controls" }, { kind: "custom", id: "schedules-list" }] },
    ],
  },
  {
    id: "activity", title: "Activity", blurb: "Recent commands, steps taken, and one-click undo.", tint: "#5856d6", icon: ICONS.activity,
    groups: [
      { title: "Recent commands", note: "The last 50 completed commands are saved locally. One-click Undo is available for reversible actions from this session.", fields: [{ kind: "custom", id: "activity" }] },
    ],
  },
  {
    id: "about", title: "About", blurb: "Deskai 0.1 · a voice assistant for your Windows desktop.", tint: "#636366", icon: ICONS.about,
    groups: [{ title: "Folders", fields: [{ kind: "custom", id: "folderlinks" }] }],
  },
];

// ------------------------------------------------------------------ state

type ActivityAction = { tool: string; label: string; result: string };
type ActivityItem = {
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

type WorkflowRung = "tool" | "shortcut" | "browser" | "uia" | "click";
type WorkflowStep = { goal: string; preferred_rung: WorkflowRung; fallback_hint: string };
type WorkflowItem = {
  slug: string;
  name: string;
  description: string;
  preconditions: string[];
  params: string[];
  steps: WorkflowStep[];
  created_at?: string;
  updated_at?: string;
};
type WorkflowEditorState = {
  mode: "create" | "edit" | "draft";
  oldSlug: string | null;
  name: string;
  description: string;
  preconditions: string;
  params: string;
  steps: WorkflowStep[];
};
type WorkflowChatMsg = { role: "user" | "assistant"; text: string; tools?: string[]; ok?: boolean };
type MemoryItem = { id: string; key: string; value: string; category: string; updated_at: string };
type MemoryEditorState = { mode: "create" | "edit"; id: string | null; key: string; value: string; category: string };
type ScheduleItem = {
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
type HotkeySlotStatus = { configured: string; active: boolean; error: string | null };
type HotkeyStatus = { command: HotkeySlotStatus; panic: HotkeySlotStatus };

const MEMORY_CATEGORIES = ["general", "alias", "preference", "path", "contact", "app"];
const HOTKEY_KEYS = new Set(["DESKAI_COMMAND_HOTKEY", "DESKAI_PANIC_HOTKEY"]);
const LIVE_KEYS = new Set([...HOTKEY_KEYS, "DESKAI_UI_FONT", "DESKAI_DOCK_AUTOHIDE", "DESKAI_DOCK_MONITOR"]);
type MonitorEntry = { index: number; primary: boolean; width: number; height: number };
let monitorList: MonitorEntry[] = [];

const inTauri = "__TAURI_INTERNALS__" in window;
let saved: Values = {};
let values: Values = {};
let current = "general";
let socket: WebSocket | null = null;
let mics: { name: string; match: string; state: string }[] | null = null;
let probe: Record<string, { ok: boolean; detail: string }> | "running" | null = null;
let extension: boolean | null = null;
let historyItems: ActivityItem[] | null = null;
let undoPendingId: string | null = null;
let undoNotice: { ok: boolean; message: string } | null = null;
let workflowItems: WorkflowItem[] | null = null;
let wfRecording = false;
let wfRecordEvents = 0;
let wfNotice: { ok: boolean; message: string } | null = null;
let wfEditor: WorkflowEditorState | null = null;
let wfChatOpen = false;
let wfChatBusy = false;
let wfChatMessages: WorkflowChatMsg[] = [];
let wfChatDraft = "";
let wfChatReqSeq = 0;
let memoryItems: MemoryItem[] | null = null;
let memNotice: { ok: boolean; message: string } | null = null;
let memEditor: MemoryEditorState | null = null;
let memFilter = "";
let scheduleItems: ScheduleItem[] | null = null;
let schedNotice: { ok: boolean; message: string } | null = null;
let hotkeyStatus: HotkeyStatus | null = null;
let hotkeyNotice: { ok: boolean; message: string } | null = null;
let hotkeyRecordingKey: string | null = null;
let hotkeyApplying = false;

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const nav = $<HTMLUListElement>("nav");
const content = $<HTMLElement>("content");
const savebar = $<HTMLDivElement>("savebar");

async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(cmd, args);
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const dirtyKeys = () => Object.keys(values).filter((k) => (values[k] ?? "") !== (saved[k] ?? ""));
const dirty = () => dirtyKeys().length > 0;
const onlyHotkeysDirty = () => {
  const keys = dirtyKeys();
  return keys.length > 0 && keys.every((k) => HOTKEY_KEYS.has(k));
};

const onlyLiveDirty = () => {
  const keys = dirtyKeys();
  return keys.length > 0 && keys.every((k) => LIVE_KEYS.has(k));
};

function updateSavebar() {
  const isDirty = dirty();
  savebar.classList.toggle("on", isDirty);
  const apply = $<HTMLButtonElement>("apply");
  if (!apply.disabled) {
    apply.textContent = onlyHotkeysDirty() ? "Apply Shortcuts" : onlyLiveDirty() ? "Apply" : "Apply and Restart";
  }
  $("savebar-note").textContent = onlyLiveDirty() ? "Changes apply right away." : "Changes apply when the assistant restarts.";
}

function set(key: string, value: string, rerender = false) {
  values[key] = value;
  updateSavebar();
  if (rerender) render();
}

// ------------------------------------------------------------------ rendering

function renderNav() {
  nav.innerHTML = PAGES.map((p) => `
    <li><button type="button" data-page="${p.id}" ${p.id === current ? 'aria-current="page"' : ""}>
      <span class="icon" style="--tint:${p.tint}"><svg viewBox="0 0 24 24">${p.icon}</svg></span>${esc(p.title)}
    </button></li>`).join("");
}

function labelHtml(label: string, hint?: string) {
  return `<div class="row-label"><span>${esc(label)}</span>${hint ? `<small>${esc(hint)}</small>` : ""}</div>`;
}

const EYE = '<svg viewBox="0 0 24 24"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/></svg>';
const CHECK = '<svg viewBox="0 0 12 12"><path d="m2.5 6.2 2.2 2.2 4.8-4.9"/></svg>';
const CROSS = '<svg viewBox="0 0 12 12"><path d="M3 3l6 6M9 3 3 9"/></svg>';

function fieldHtml(f: Field): string {
  if (f.kind === "custom") return customHtml(f.id);
  const v = values[f.key] ?? "";
  const k = `data-key="${f.key}"`;
  switch (f.kind) {
    case "text":
      return `<div class="row">${labelHtml(f.label, f.hint)}<div class="row-control">
        <input class="field${f.short ? " short" : ""}" ${k} value="${esc(v)}" placeholder="${esc(f.placeholder ?? "")}" spellcheck="false"></div></div>`;
    case "secret":
      return `<div class="row">${labelHtml(f.label, f.hint)}<div class="row-control secret">
        <input class="field" type="password" ${k} value="${esc(v)}" placeholder="${esc(f.placeholder ?? "Not set")}" spellcheck="false" autocomplete="off">
        <button class="reveal" type="button" data-reveal aria-label="Show ${esc(f.label)}">${EYE}</button></div></div>`;
    case "area":
      return `<div class="row stack">${labelHtml(f.label, f.hint)}
        <textarea class="area" ${k} rows="2" placeholder="${esc(f.placeholder ?? "")}">${esc(v)}</textarea></div>`;
    case "toggle":
      return `<div class="row">${labelHtml(f.label, f.hint)}<div class="row-control">
        <input class="switch" type="checkbox" role="switch" ${k} ${v !== "0" && v !== "" ? "checked" : ""} aria-label="${esc(f.label)}"></div></div>`;
    case "select":
      return `<div class="row">${labelHtml(f.label, f.hint)}<div class="row-control">
        <select class="select" ${k}>${f.options.map(([val, name]) => `<option value="${esc(val)}" ${val === v ? "selected" : ""}>${esc(name)}</option>`).join("")}</select></div></div>`;
    case "segmented":
      return `<div class="row">${labelHtml(f.label, f.hint)}<div class="row-control"><div class="segmented" role="group" aria-label="${esc(f.label)}">
        ${f.options.map(([val, name]) => `<button type="button" ${k} data-value="${esc(val)}" aria-pressed="${val === v}">${esc(name)}</button>`).join("")}</div></div></div>`;
    case "slider": {
      const num = Number(v || f.min);
      return `<div class="row">${labelHtml(f.label, f.hint)}<div class="row-control"><div class="slider">
        <input type="range" ${k} min="${f.min}" max="${f.max}" step="${f.step}" value="${num}" aria-label="${esc(f.label)}">
        <output>${num}${f.unit ?? ""}</output></div></div></div>`;
    }
  }
}

function customHtml(id: string): string {
  if (id === "fontsample") {
    return `<div class="row stack"><p class="font-sample">Open Notepad and start a new tab.<br>Delete 3 files from Downloads? 0123456789</p></div>`;
  }
  if (id === "dockmonitor") {
    const cur = values.DESKAI_DOCK_MONITOR ?? "0";
    const list = monitorList.length ? monitorList : [{ index: 0, primary: true, width: 0, height: 0 }];
    const opts = list.map((m) => {
      const name = m.primary ? "Main display" : `Display ${m.index + 1}`;
      const size = m.width ? ` (${m.width} × ${m.height})` : "";
      return `<option value="${m.index}" ${String(m.index) === cur ? "selected" : ""}>${esc(name + size)}</option>`;
    }).join("");
    const single = list.length <= 1;
    return `<div class="row">${labelHtml("Screen", single ? "Only one display is connected" : "Which display the dock lives on")}<div class="row-control">
      <select class="select" data-key="DESKAI_DOCK_MONITOR" aria-label="Screen for the dock" ${single ? "disabled" : ""}>${opts}</select></div></div>`;
  }
  if (id === "dockreset") {
    return `<div class="row">${labelHtml("Dock position", "Put the dock back on the right edge, centered")}<div class="row-control">
      <button class="btn btn-small" type="button" data-action="dock-reset">Reset position</button></div></div>`;
  }
  if (id === "hotkeys") {
    const cmdVal = values.DESKAI_COMMAND_HOTKEY ?? "";
    const panicVal = values.DESKAI_PANIC_HOTKEY ?? "";
    const hotkeysDirty = (values.DESKAI_COMMAND_HOTKEY ?? "") !== (saved.DESKAI_COMMAND_HOTKEY ?? "")
      || (values.DESKAI_PANIC_HOTKEY ?? "") !== (saved.DESKAI_PANIC_HOTKEY ?? "");

    const slotBadge = (slot: HotkeySlotStatus | undefined, fallbackLabel: string) => {
      if (!slot) return "";
      if (slot.error) return `<span class="mic-state" data-state="muted" title="${esc(slot.error)}">Conflict</span>`;
      if (slot.active) return `<span class="mic-state" data-state="live">Active</span>`;
      return `<span class="mic-state" data-state="silent">${esc(fallbackLabel)}</span>`;
    };

    const row = (
      key: string,
      label: string,
      hint: string,
      val: string,
      placeholder: string,
      badge: string,
    ) => {
      const recording = hotkeyRecordingKey === key;
      return `<div class="row">
        ${labelHtml(label, hint)}
        <div class="row-control hotkey-control">
          ${badge}
          <input class="field hotkey-field" data-key="${key}" value="${esc(val)}" placeholder="${esc(placeholder)}" spellcheck="false" autocomplete="off">
          <button class="btn btn-small ${recording ? "btn-primary" : ""}" type="button" data-hotkey-record="${key}">${recording ? "Press keys…" : "Record"}</button>
        </div>
      </div>`;
    };

    const notice = hotkeyNotice
      ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${hotkeyNotice.ok ? "ok" : "bad"}">${hotkeyNotice.ok ? CHECK : CROSS}</span><span>${esc(hotkeyNotice.message)}</span></div></div>`
      : "";
    const applyRow = hotkeysDirty
      ? `<div class="row">${labelHtml("Apply shortcut changes", "Re-registers global hotkeys live without restarting")}<div class="row-control">
          <button class="btn btn-small btn-primary" type="button" data-action="apply-hotkeys" ${hotkeyApplying ? "disabled" : ""}>${hotkeyApplying ? "Applying…" : "Apply Shortcuts"}</button>
        </div></div>`
      : "";

    return [
      row(
        "DESKAI_COMMAND_HOTKEY",
        "Spotlight command",
        "Open quick text-command bar from anywhere",
        cmdVal,
        "Ctrl+Alt+Space",
        slotBadge(hotkeyStatus?.command, "Off"),
      ),
      row(
        "DESKAI_PANIC_HOTKEY",
        "Panic stop",
        "Optional single-chord stop (Esc Esc always works)",
        panicVal,
        "Esc Esc (or e.g. Ctrl+Alt+Backspace)",
        slotBadge(hotkeyStatus?.panic, "Esc Esc"),
      ),
      applyRow,
      notice,
    ].join("");
  }
  if (id === "probe") {
    let checks = "";
    if (probe === "running") checks = `<div class="check"><span class="spinner"></span><small>Talking to the model…</small></div>`;
    else if (probe) checks = Object.entries(probe).map(([name, r]) => `<div class="check">
        <span class="badge ${r.ok ? "ok" : "bad"}">${r.ok ? CHECK : CROSS}</span><b>${esc(name[0].toUpperCase() + name.slice(1))}</b><small>${esc(r.detail)}</small></div>`).join("");
    return `<div class="row stack"><div class="folder">${labelHtml("Test connection", "Uses the applied settings")}
        <button class="btn btn-small" type="button" data-action="probe" ${probe === "running" || !socket ? "disabled" : ""}>Test</button></div>
        ${checks ? `<div class="checks">${checks}</div>` : ""}</div>`;
  }
  if (id === "voicetest") {
    return `<div class="row">${labelHtml("Hear it", "Uses the applied settings")}<div class="row-control">
      <button class="btn btn-small" type="button" data-action="voice" ${socket ? "" : "disabled"}>Play Sample</button></div></div>`;
  }
  if (id === "mics") {
    const chosen = values.DESKAI_MIC ?? "";
    const opts = [`<option value="" ${chosen === "" ? "selected" : ""}>Windows default</option>`];
    let stateHtml = "";
    for (const m of mics ?? []) {
      const sel = chosen !== "" && m.match.toLowerCase().includes(chosen.toLowerCase());
      opts.push(`<option value="${esc(m.match)}" ${sel ? "selected" : ""}>${esc(m.name)}</option>`);
      if (sel) stateHtml = `<span class="mic-state" data-state="${m.state}">${esc(STATE_NAMES[m.state] ?? m.state)}</span>`;
    }
    if (chosen && mics && !stateHtml) opts.push(`<option value="${esc(chosen)}" selected>${esc(chosen)}</option>`);
    const list = mics === null
      ? `<small class="empty">${socket ? "Checking microphones…" : "Start the assistant to list microphones."}</small>`
      : mics.map((m) => `<div class="folder"><span class="mic-name">${esc(m.name)}</span><span class="mic-state" data-state="${m.state}">${esc(STATE_NAMES[m.state] ?? m.state)}</span></div>`).join("");
    return `<div class="row">${labelHtml("Input", "Speak while checking: a working mic shows Live")}<div class="row-control">${stateHtml}
        <select class="select" data-key="DESKAI_MIC">${opts.join("")}</select></div></div>
      <div class="row stack"><div class="folder">${labelHtml("All microphones")}<button class="btn btn-small" type="button" data-action="mics" ${socket ? "" : "disabled"}>Check Again</button></div>${list}</div>`;
  }
  if (id === "folders") {
    const folders = (values.DESKAI_ALLOWLIST ?? "").split(";").map((s) => s.trim()).filter(Boolean);
    const rows = folders.map((f, i) => `<div class="row"><div class="folder" style="flex:1"><code>${esc(f)}</code>
        <button class="remove" type="button" data-remove="${i}" aria-label="Remove ${esc(f)}"><svg viewBox="0 0 10 10"><path d="M2 5h6"/></svg></button></div></div>`).join("");
    return `${rows || `<div class="row"><small class="empty">Using the default folders.</small></div>`}
      <div class="row"><input class="field" id="new-folder" placeholder="C:\\Users\\you\\Projects" style="flex:1;width:auto" spellcheck="false">
        <button class="btn btn-small" type="button" data-action="add-folder">Add Folder</button></div>`;
  }
  if (id === "extension") {
    return `<div class="row">${labelHtml("Deskai Bridge extension")}
        <div class="row-control"><span id="bridge-state" class="mic-state" data-state="${extension ? "live" : "silent"}">${extension ? "Connected" : "Not connected"}</span>
          <button class="btn btn-small" type="button" data-open="extension">Show Folder</button></div></div>`;
  }
  if (id === "workflows-controls") {
    const recLabel = wfRecording
      ? `Stop Recording${wfRecordEvents > 0 ? ` (${wfRecordEvents})` : ""}`
      : "Record Workflow";
    const notice = wfNotice
      ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${wfNotice.ok ? "ok" : "bad"}">${wfNotice.ok ? CHECK : CROSS}</span><span>${esc(wfNotice.message)}</span></div></div>`
      : "";
    const toolbar = `<div class="row">
      ${labelHtml(wfRecording ? "Recording demonstration…" : "Create a workflow", wfRecording ? "Perform the steps on your desktop, then click Stop Recording or say “done”." : "Watch a demonstration, write one manually, or edit with Deskai.")}
      <div class="row-control wf-toolbar">
        <button class="btn btn-small ${wfRecording ? "btn-danger" : ""}" type="button" data-action="${wfRecording ? "wf-record-stop" : "wf-record-start"}" ${socket ? "" : "disabled"}>
          ${wfRecording ? '<span class="wf-rec-dot" aria-hidden="true"></span>' : ""}${esc(recLabel)}
        </button>
        <button class="btn btn-small ${wfChatOpen ? "btn-primary" : ""}" type="button" data-action="wf-chat-toggle">Edit with Deskai</button>
        <button class="btn btn-small" type="button" data-action="wf-new">New</button>
      </div>
    </div>`;

    const chatHtml = wfChatOpen ? renderWorkflowChat() : "";
    const editorHtml = wfEditor ? renderWorkflowEditor(wfEditor) : "";
    return `${toolbar}${notice}${chatHtml}${editorHtml}`;
  }
  if (id === "workflows-list") {
    const countLabel = workflowItems === null
      ? (socket ? "Loading…" : "Start the assistant to view workflows")
      : `${workflowItems.length} ${workflowItems.length === 1 ? "workflow" : "workflows"}`;
    const header = `<div class="row">${labelHtml("Your workflows", countLabel)}<div class="row-control">
      <button class="btn btn-small" type="button" data-action="refresh-workflows" ${socket ? "" : "disabled"}>Refresh</button></div></div>`;
    if (workflowItems === null) {
      return `${header}<div class="row"><small class="empty">${socket ? "Loading saved workflows…" : "Start the assistant to manage workflows."}</small></div>`;
    }
    if (workflowItems.length === 0) {
      return `${header}<div class="row"><small class="empty">No workflows saved yet. Click Record Workflow, New, or Edit with Deskai to create one.</small></div>`;
    }
    const rows = workflowItems.map((wf) => {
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
            <button class="btn btn-small btn-primary" type="button" data-wf-run="${esc(wf.slug)}" ${socket ? "" : "disabled"}>Run</button>
            <button class="btn btn-small" type="button" data-wf-edit="${esc(wf.slug)}">Edit</button>
            <button class="btn btn-small btn-danger-ghost" type="button" data-wf-delete="${esc(wf.slug)}" ${socket ? "" : "disabled"}>Delete</button>
          </div>
        </div>
        ${pre}${params}${steps}
      </div>`;
    }).join("");
    return `${header}${rows}`;
  }
  if (id === "activity") {
    const countLabel = historyItems === null
      ? (socket ? "Loading…" : "Start the assistant to view activity")
      : `${historyItems.length} ${historyItems.length === 1 ? "command" : "commands"}`;
    const header = `<div class="row">${labelHtml("Command history", countLabel)}<div class="row-control">
      <button class="btn btn-small" type="button" data-action="refresh-history" ${socket ? "" : "disabled"}>Refresh</button></div></div>`;
    const notice = undoNotice
      ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${undoNotice.ok ? "ok" : "bad"}">${undoNotice.ok ? CHECK : CROSS}</span><span>${esc(undoNotice.message)}</span></div></div>`
      : "";
    if (historyItems === null) {
      return `${header}${notice}<div class="row"><small class="empty">${socket ? "Loading recent activity…" : "Start the assistant to see recent commands."}</small></div>`;
    }
    if (historyItems.length === 0) {
      return `${header}${notice}<div class="row"><small class="empty">No commands recorded yet. Ask Deskai to do something and it will appear here.</small></div>`;
    }
    const rows = historyItems.map((item) => {
      const right = item.can_undo && item.undo_id
        ? `<button class="btn btn-small" type="button" data-undo="${esc(item.undo_id)}" ${undoPendingId === item.undo_id || !socket ? "disabled" : ""}>${undoPendingId === item.undo_id ? "Undoing…" : "Undo"}</button>`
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
  if (id === "memory-controls") {
    const notice = memNotice
      ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${memNotice.ok ? "ok" : "bad"}">${memNotice.ok ? CHECK : CROSS}</span><span>${esc(memNotice.message)}</span></div></div>`
      : "";
    const toolbar = `<div class="row">
      ${labelHtml("Facts & aliases", "Add personal paths, preferences, contacts, or shortcuts Deskai should remember.")}
      <div class="row-control">
        <button class="btn btn-small btn-primary" type="button" data-action="mem-new">Add Fact</button>
        <button class="btn btn-small" type="button" data-action="refresh-memory" ${socket ? "" : "disabled"}>Refresh</button>
      </div>
    </div>`;
    const editorHtml = memEditor ? renderMemoryEditor(memEditor) : "";
    return `${toolbar}${notice}${editorHtml}`;
  }
  if (id === "memory-list") {
    const countLabel = memoryItems === null
      ? (socket ? "Loading…" : "Start the assistant to view saved memories")
      : `${memoryItems.length} of 100 ${memoryItems.length === 1 ? "entry" : "entries"}`;
    const filterBar = `<div class="row mem-filter-row">
      <input class="field" id="mem-filter" value="${esc(memFilter)}" placeholder="Filter by key, value, or category…" style="flex:1;width:auto" spellcheck="false">
      <small class="empty">${esc(countLabel)}</small>
    </div>`;
    return `${filterBar}<div id="mem-rows">${renderMemoryRows()}</div>`;
  }
  if (id === "schedules-controls") {
    const activeCount = (scheduleItems ?? []).filter((s) => s.enabled).length;
    const totalCount = scheduleItems?.length ?? 0;
    const subtitle = scheduleItems === null
      ? (socket ? "Loading active timers and schedules…" : "Start the assistant to manage timers and schedules.")
      : totalCount === 0
        ? "No timers or recurring schedules set."
        : `${activeCount} active · ${totalCount} total`;
    const notice = schedNotice
      ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${schedNotice.ok ? "ok" : "bad"}">${schedNotice.ok ? CHECK : CROSS}</span><span>${esc(schedNotice.message)}</span></div></div>`
      : "";
    const toolbar = `<div class="row">
      ${labelHtml("Active schedules", subtitle)}
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="refresh-schedules" ${socket ? "" : "disabled"}>Refresh</button>
      </div>
    </div>`;
    return `${toolbar}${notice}`;
  }
  if (id === "schedules-list") {
    return renderScheduleRows();
  }
  if (id === "folderlinks") {
    return [["data", "Logs and data", "Log file, Chrome profile, trash"], ["skills", "Skills and app guides", "What the assistant has learned"], ["env", "Settings file", "The .env this window edits"]]
      .map(([k, name, hint]) => `<div class="row">${labelHtml(name, hint)}<div class="row-control"><button class="btn btn-small" type="button" data-open="${k}">Show in Explorer</button></div></div>`).join("");
  }
  return "";
}

const STATE_NAMES: Record<string, string> = { live: "Live", silent: "Silent", muted: "Muted", fake: "Not a mic", unavailable: "Busy" };
const WORKFLOW_RUNGS: WorkflowRung[] = ["tool", "shortcut", "browser", "uia", "click"];

function renderWorkflowChat(): string {
  const thread = wfChatMessages.length === 0
    ? `<div class="wf-chat-empty">Ask Deskai to create, edit, rename, or remove workflows — e.g. <em>“Make a workflow named Morning Setup: open Chrome, Spotify playing music, Claude, and ChatGPT.”</em></div>`
    : wfChatMessages.map((m) => `
      <div class="wf-msg wf-msg-${m.role}">
        <div class="wf-msg-bubble">${esc(m.text)}</div>
        ${m.tools?.length ? `<div class="wf-msg-tools">${m.tools.map((t) => `<code>${esc(t)}</code>`).join("")}</div>` : ""}
      </div>`).join("");
  const thinking = wfChatBusy ? `<div class="wf-msg wf-msg-assistant"><div class="wf-msg-bubble wf-thinking"><span class="spinner"></span>Updating workflows…</div></div>` : "";
  return `<div class="row stack wf-chat-panel">
    <div class="wf-chat-head">
      <div class="row-label"><span>Edit with Deskai</span><small>Workflow management only — cannot run desktop actions</small></div>
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="wf-chat-reset" ${wfChatBusy || !socket ? "disabled" : ""}>New Chat</button>
        <button class="btn btn-small" type="button" data-action="wf-chat-toggle">Close</button>
      </div>
    </div>
    <div class="wf-chat-log" id="wf-chat-log">${thread}${thinking}</div>
    <div class="wf-chat-input-row">
      <input class="field" id="wf-chat-input" value="${esc(wfChatDraft)}" placeholder="Ask Deskai to create or edit a workflow…" ${wfChatBusy || !socket ? "disabled" : ""} style="flex:1;width:auto">
      <button class="btn btn-small btn-primary" type="button" data-action="wf-chat-send" ${wfChatBusy || !socket ? "disabled" : ""}>Send</button>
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
      <button class="remove" type="button" data-wf-step-remove="${i}" aria-label="Remove step ${i + 1}"><svg viewBox="0 0 10 10"><path d="M2 5h6"/></svg></button>
    </div>`).join("");
  return `<div class="row stack wf-editor">
    <div class="wf-chat-head">
      <div class="row-label"><span>${esc(title)}</span>${ed.mode === "draft" ? "<small>Review the distilled steps and give your workflow a name before saving.</small>" : ""}</div>
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="wf-ed-cancel">Cancel</button>
        <button class="btn btn-small btn-primary" type="button" data-action="wf-ed-save" ${socket ? "" : "disabled"}>Save Workflow</button>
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

function renderMemoryEditor(ed: MemoryEditorState): string {
  const title = ed.mode === "edit" ? `Edit “${ed.key || "Memory"}”` : "Add Memory";
  const cats = MEMORY_CATEGORIES.includes(ed.category)
    ? MEMORY_CATEGORIES
    : [...MEMORY_CATEGORIES, ed.category];
  return `<div class="row stack mem-editor">
    <div class="wf-chat-head">
      <div class="row-label"><span>${esc(title)}</span></div>
      <div class="row-control">
        <button class="btn btn-small" type="button" data-action="mem-ed-cancel">Cancel</button>
        <button class="btn btn-small btn-primary" type="button" data-action="mem-ed-save" ${socket ? "" : "disabled"}>Save</button>
      </div>
    </div>
    <div class="mem-ed-grid">
      <label class="wf-ed-field"><span>Key / Alias</span><input class="field" id="mem-ed-key" data-mem-field="key" value="${esc(ed.key)}" placeholder="e.g. work folder, favorite browser"></label>
      <label class="wf-ed-field"><span>Category</span><select class="select" data-mem-field="category">
        ${cats.map((c) => `<option value="${esc(c)}" ${ed.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
      </select></label>
    </div>
    <label class="wf-ed-field"><span>Value</span><input class="field" id="mem-ed-value" data-mem-field="value" value="${esc(ed.value)}" placeholder="e.g. C:\\Users\\you\\Projects\\acme"></label>
  </div>`;
}

function renderMemoryRows(): string {
  if (memoryItems === null) {
    return `<div class="row"><small class="empty">${socket ? "Loading saved memories…" : "Start the assistant to manage personal memory."}</small></div>`;
  }
  if (memoryItems.length === 0) {
    return `<div class="row"><small class="empty">No memories saved yet. Say “remember that…” or click Add Fact above.</small></div>`;
  }
  const q = memFilter.trim().toLowerCase();
  const visible = q
    ? memoryItems.filter((m) =>
        m.key.toLowerCase().includes(q)
        || m.value.toLowerCase().includes(q)
        || m.category.toLowerCase().includes(q))
    : memoryItems;
  if (visible.length === 0) {
    return `<div class="row"><small class="empty">No memories match “${esc(memFilter.trim())}”.</small></div>`;
  }
  return visible.map((m) => `<div class="row mem-item">
    <div class="mem-main">
      <div class="mem-head">
        <span class="mem-cat" data-cat="${esc(m.category)}">${esc(m.category)}</span>
        <span class="mem-key">${esc(m.key)}</span>
      </div>
      <p class="mem-value">${esc(m.value)}</p>
    </div>
    <div class="row-control">
      <button class="btn btn-small" type="button" data-mem-edit="${esc(m.id)}">Edit</button>
      <button class="btn btn-small btn-danger-ghost" type="button" data-mem-delete="${esc(m.id)}" ${socket ? "" : "disabled"}>Delete</button>
    </div>
  </div>`).join("");
}

function renderScheduleRows(): string {
  if (scheduleItems === null) {
    return `<div class="row"><small class="empty">${socket ? "Loading schedules…" : "Start the assistant to view active timers and recurring jobs."}</small></div>`;
  }
  if (scheduleItems.length === 0) {
    return `<div class="row"><small class="empty">No active timers or recurring jobs. Ask Deskai to set a timer or schedule a workflow.</small></div>`;
  }
  return scheduleItems.map((s) => {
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
        <input class="switch" type="checkbox" role="switch" data-sched-toggle="${esc(s.id)}" ${s.enabled ? "checked" : ""} ${socket ? "" : "disabled"} aria-label="Toggle ${esc(s.label)}">
        <button class="btn btn-small btn-danger-ghost" type="button" data-sched-delete="${esc(s.id)}" ${socket ? "" : "disabled"}>Delete</button>
      </div>
    </div>`;
  }).join("");
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const now = new Date();
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  return sameDay
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function render() {
  renderNav();
  const page = PAGES.find((p) => p.id === current)!;
  const groups = page.groups
    .filter((g) => !g.when || g.when(values))
    .map((g) => `${g.title ? `<h2 class="group-title">${esc(g.title)}</h2>` : '<div style="height:18px"></div>'}
      ${g.fields.length ? `<div class="group">${g.fields.map(fieldHtml).join("")}</div>` : ""}
      ${g.note ? `<p class="group-note">${esc(g.note)}</p>` : ""}`).join("");
  const scroll = content.scrollTop;
  const same = content.dataset.page === page.id;
  content.dataset.page = page.id;
  content.innerHTML = `<div class="page"${same ? ' style="animation:none"' : ""}>
    <header class="page-head"><span class="icon" style="--tint:${page.tint}"><svg viewBox="0 0 24 24">${page.icon}</svg></span>
      <div><h1>${esc(page.title)}</h1><p>${esc(page.blurb)}</p></div></header>${groups}</div>`;
  if (same) content.scrollTop = scroll;
}

// ------------------------------------------------------------------ events

nav.addEventListener("click", (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-page]");
  if (!btn) return;
  current = btn.dataset.page!;
  render();
  content.scrollTop = 0;
  if (current === "listening" && mics === null) requestMics();
  if (current === "workflows") requestWorkflows();
  if (current === "memory") requestMemory();
  if (current === "schedules") requestSchedules();
  if (current === "activity") requestHistory();
});

content.addEventListener("input", (e) => {
  const el = e.target as HTMLInputElement | HTMLSelectElement;
  if (el.id === "wf-chat-input") {
    wfChatDraft = el.value;
    return;
  }
  if (el.id === "mem-filter") {
    memFilter = el.value;
    const rowsEl = document.getElementById("mem-rows");
    if (rowsEl) rowsEl.innerHTML = renderMemoryRows();
    return;
  }
  if (memEditor) {
    const memField = el.dataset.memField as keyof Pick<MemoryEditorState, "key" | "value" | "category"> | undefined;
    if (memField) {
      memEditor[memField] = el.value;
      return;
    }
  }
  if (wfEditor) {
    const wfField = el.dataset.wfField as keyof Pick<WorkflowEditorState, "name" | "description" | "preconditions" | "params"> | undefined;
    if (wfField) {
      wfEditor[wfField] = el.value;
      return;
    }
    if (el.dataset.wfStepGoal !== undefined) {
      wfEditor.steps[Number(el.dataset.wfStepGoal)].goal = el.value;
      return;
    }
    if (el.dataset.wfStepRung !== undefined) {
      wfEditor.steps[Number(el.dataset.wfStepRung)].preferred_rung = el.value as WorkflowRung;
      return;
    }
    if (el.dataset.wfStepHint !== undefined) {
      wfEditor.steps[Number(el.dataset.wfStepHint)].fallback_hint = el.value;
      return;
    }
  }
  if (el instanceof HTMLInputElement && el.dataset.schedToggle) {
    const id = el.dataset.schedToggle;
    schedNotice = null;
    send({ type: "toggle_schedule", id, enabled: el.checked });
    return;
  }
  const key = el.dataset.key;
  if (!key) return;
  if (el instanceof HTMLInputElement && el.type === "checkbox") return set(key, el.checked ? "1" : "0", true);
  if (el instanceof HTMLInputElement && el.type === "range") {
    const out = el.parentElement!.querySelector("output")!;
    const f = PAGES.flatMap((p) => p.groups.flatMap((g) => g.fields)).find((x) => "key" in x && x.key === key) as { unit?: string } | undefined;
    out.textContent = `${el.value}${f?.unit ?? ""}`;
  }
  if (key === "DESKAI_UI_FONT") applyFont(el.value);
  set(key, el.value, el.tagName === "SELECT");
});

content.addEventListener("click", (e) => {
  const t = e.target as HTMLElement;
  const seg = t.closest<HTMLButtonElement>(".segmented [data-value]");
  if (seg) return set(seg.dataset.key!, seg.dataset.value!, true);
  const reveal = t.closest<HTMLButtonElement>("[data-reveal]");
  if (reveal) {
    const input = reveal.previousElementSibling as HTMLInputElement;
    input.type = input.type === "password" ? "text" : "password";
    return;
  }
  const remove = t.closest<HTMLButtonElement>("[data-remove]");
  if (remove) {
    const list = (values.DESKAI_ALLOWLIST ?? "").split(";").map((s) => s.trim()).filter(Boolean);
    list.splice(Number(remove.dataset.remove), 1);
    return set("DESKAI_ALLOWLIST", list.join(";"), true);
  }
  const undoBtn = t.closest<HTMLButtonElement>("[data-undo]");
  if (undoBtn) {
    const uid = undoBtn.dataset.undo!;
    undoPendingId = uid;
    undoNotice = null;
    send({ type: "undo", id: uid });
    render();
    return;
  }
  const wfRun = t.closest<HTMLButtonElement>("[data-wf-run]");
  if (wfRun) {
    const slug = wfRun.dataset.wfRun!;
    wfNotice = null;
    send({ type: "workflow_run", slug });
    return;
  }
  const wfEdit = t.closest<HTMLButtonElement>("[data-wf-edit]");
  if (wfEdit) {
    const slug = wfEdit.dataset.wfEdit!;
    const item = workflowItems?.find((w) => w.slug === slug);
    if (item) {
      wfEditor = {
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
      wfNotice = null;
      render();
    }
    return;
  }
  const wfDelete = t.closest<HTMLButtonElement>("[data-wf-delete]");
  if (wfDelete) {
    const slug = wfDelete.dataset.wfDelete!;
    const item = workflowItems?.find((w) => w.slug === slug);
    if (confirm(`Delete workflow “${item?.name ?? slug}”?`)) {
      send({ type: "workflow_delete", slug });
    }
    return;
  }
  const wfStepRemove = t.closest<HTMLButtonElement>("[data-wf-step-remove]");
  if (wfStepRemove && wfEditor) {
    const idx = Number(wfStepRemove.dataset.wfStepRemove);
    wfEditor.steps.splice(idx, 1);
    if (wfEditor.steps.length === 0) {
      wfEditor.steps.push({ goal: "", preferred_rung: "tool", fallback_hint: "" });
    }
    render();
    return;
  }
  const memEdit = t.closest<HTMLButtonElement>("[data-mem-edit]");
  if (memEdit) {
    const id = memEdit.dataset.memEdit!;
    const item = memoryItems?.find((m) => m.id === id);
    if (item) {
      memEditor = { mode: "edit", id: item.id, key: item.key, value: item.value, category: item.category };
      memNotice = null;
      render();
      (document.getElementById("mem-ed-key") as HTMLInputElement | null)?.focus();
    }
    return;
  }
  const memDelete = t.closest<HTMLButtonElement>("[data-mem-delete]");
  if (memDelete) {
    const id = memDelete.dataset.memDelete!;
    const item = memoryItems?.find((m) => m.id === id);
    if (confirm(`Delete memory “${item?.key ?? id}”?`)) {
      send({ type: "delete_memory", id });
    }
    return;
  }
  const schedDelete = t.closest<HTMLButtonElement>("[data-sched-delete]");
  if (schedDelete) {
    const id = schedDelete.dataset.schedDelete!;
    const item = scheduleItems?.find((s) => s.id === id);
    if (confirm(`Delete schedule “${item?.label ?? id}”?`)) {
      send({ type: "delete_schedule", id });
    }
    return;
  }
  const open = t.closest<HTMLButtonElement>("[data-open]");
  if (open && inTauri) return void call("open_folder", { which: open.dataset.open });
  const hkRec = t.closest<HTMLButtonElement>("[data-hotkey-record]");
  if (hkRec) {
    const key = hkRec.dataset.hotkeyRecord!;
    hotkeyRecordingKey = hotkeyRecordingKey === key ? null : key;
    hotkeyNotice = hotkeyRecordingKey
      ? { ok: true, message: "Press your desired key combination now (Esc to cancel)." }
      : null;
    render();
    return;
  }
  const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
  if (action === "apply-hotkeys") {
    void applyHotkeysLive();
  } else if (action === "dock-reset") {
    void call("dock_reset").catch(() => undefined);
  } else if (action === "probe") {
    probe = "running";
    send({ type: "probe" });
    render();
  } else if (action === "voice") {
    send({ type: "test_voice", text: `Hi, I'm ${values.DESKAI_AGENT_NAME || "Deskai"}. This is how I sound.` });
  } else if (action === "mics") {
    requestMics();
  } else if (action === "refresh-history") {
    requestHistory();
  } else if (action === "refresh-workflows") {
    requestWorkflows();
  } else if (action === "refresh-memory") {
    requestMemory();
  } else if (action === "refresh-schedules") {
    requestSchedules();
  } else if (action === "mem-new") {
    memEditor = { mode: "create", id: null, key: "", value: "", category: "general" };
    memNotice = null;
    render();
    (document.getElementById("mem-ed-key") as HTMLInputElement | null)?.focus();
  } else if (action === "mem-ed-cancel") {
    memEditor = null;
    render();
  } else if (action === "mem-ed-save" && memEditor) {
    saveMemoryEditor();
  } else if (action === "wf-record-start") {
    wfNotice = null;
    send({ type: "workflow_record_start" });
  } else if (action === "wf-record-stop") {
    wfNotice = { ok: true, message: "Distilling recorded steps…" };
    send({ type: "workflow_record_stop" });
    render();
  } else if (action === "wf-chat-toggle") {
    wfChatOpen = !wfChatOpen;
    render();
    if (wfChatOpen) {
      (document.getElementById("wf-chat-input") as HTMLInputElement | null)?.focus();
    }
  } else if (action === "wf-chat-reset") {
    wfChatMessages = [];
    wfChatDraft = "";
    send({ type: "workflow_chat", reset: true, id: String(++wfChatReqSeq) });
    render();
  } else if (action === "wf-chat-send") {
    sendWorkflowChat();
  } else if (action === "wf-new") {
    wfEditor = {
      mode: "create",
      oldSlug: null,
      name: "",
      description: "",
      preconditions: "",
      params: "",
      steps: [{ goal: "", preferred_rung: "tool", fallback_hint: "" }],
    };
    wfNotice = null;
    render();
  } else if (action === "wf-ed-cancel") {
    wfEditor = null;
    render();
  } else if (action === "wf-ed-add-step" && wfEditor) {
    wfEditor.steps.push({ goal: "", preferred_rung: "tool", fallback_hint: "" });
    render();
  } else if (action === "wf-ed-save" && wfEditor) {
    const cleanName = wfEditor.name.trim();
    const cleanSteps = wfEditor.steps
      .map((s) => ({
        goal: s.goal.trim(),
        preferred_rung: s.preferred_rung || "tool",
        fallback_hint: s.fallback_hint.trim(),
      }))
      .filter((s) => s.goal.length > 0);
    if (!cleanName) {
      wfNotice = { ok: false, message: "Please give the workflow a name before saving." };
      render();
      return;
    }
    if (cleanSteps.length === 0) {
      wfNotice = { ok: false, message: "Add at least one step with a goal." };
      render();
      return;
    }
    const splitCsv = (raw: string) => raw.split(",").map((s) => s.trim()).filter(Boolean);
    send({
      type: "workflow_save",
      old_slug: wfEditor.oldSlug ?? "",
      workflow: {
        name: cleanName,
        description: wfEditor.description.trim() || cleanName,
        preconditions: splitCsv(wfEditor.preconditions),
        params: splitCsv(wfEditor.params),
        steps: cleanSteps,
      },
    });
    wfEditor = null;
    render();
  } else if (action === "add-folder") {
    const input = document.getElementById("new-folder") as HTMLInputElement;
    const path = input.value.trim();
    if (!path) return input.focus();
    const list = (values.DESKAI_ALLOWLIST ?? "").split(";").map((s) => s.trim()).filter(Boolean);
    if (!list.includes(path)) list.push(path);
    set("DESKAI_ALLOWLIST", list.join(";"), true);
  }
});

content.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.target as HTMLElement).id === "new-folder") {
    (content.querySelector('[data-action="add-folder"]') as HTMLButtonElement).click();
  } else if (e.key === "Enter" && (e.target as HTMLElement).id === "wf-chat-input") {
    e.preventDefault();
    sendWorkflowChat();
  } else if (e.key === "Enter" && ((e.target as HTMLElement).id === "mem-ed-key" || (e.target as HTMLElement).id === "mem-ed-value")) {
    e.preventDefault();
    saveMemoryEditor();
  }
});

function formatHotkeyEvent(e: KeyboardEvent): string | null {
  const key = e.key;
  if (key === "Control" || key === "Shift" || key === "Alt" || key === "Meta") {
    return null;
  }
  const mods: string[] = [];
  if (e.ctrlKey) mods.push("Ctrl");
  if (e.altKey) mods.push("Alt");
  if (e.shiftKey) mods.push("Shift");
  if (e.metaKey) mods.push("Win");

  let main = "";
  if (key === " " || e.code === "Space") main = "Space";
  else if (key === "Escape") main = "Esc";
  else if (key === "ArrowUp") main = "Up";
  else if (key === "ArrowDown") main = "Down";
  else if (key === "ArrowLeft") main = "Left";
  else if (key === "ArrowRight") main = "Right";
  else if (/^F([1-9]|1[0-9]|2[0-4])$/i.test(key)) main = key.toUpperCase();
  else if (key.length === 1 && /[a-zA-Z0-9]/.test(key)) main = key.toUpperCase();
  else if (["Backspace", "Delete", "Insert", "Home", "End", "PageUp", "PageDown", "Tab", "Enter", "Pause", "ScrollLock", "PrintScreen"].includes(key)) {
    main = key;
  } else if (key.length === 1 && "`-=[]\\;',./".includes(key)) {
    main = key;
  } else {
    return null;
  }

  return [...mods, main].join("+");
}

window.addEventListener("keydown", (e) => {
  if (!hotkeyRecordingKey) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) {
    hotkeyRecordingKey = null;
    hotkeyNotice = null;
    render();
    return;
  }
  const chord = formatHotkeyEvent(e);
  if (!chord) return;
  const targetKey = hotkeyRecordingKey;
  hotkeyRecordingKey = null;
  hotkeyNotice = null;
  set(targetKey, chord, true);
}, true);

async function applyHotkeysLive() {
  if (hotkeyApplying) return;
  hotkeyApplying = true;
  hotkeyNotice = null;
  render();
  const changed: Values = {
    DESKAI_COMMAND_HOTKEY: values.DESKAI_COMMAND_HOTKEY ?? "",
    DESKAI_PANIC_HOTKEY: values.DESKAI_PANIC_HOTKEY ?? "",
  };
  try {
    if (inTauri) {
      const status = await call<HotkeyStatus>("settings_save", { values: changed });
      hotkeyStatus = status;
      values.DESKAI_COMMAND_HOTKEY = status.command.configured;
      values.DESKAI_PANIC_HOTKEY = status.panic.configured;
    }
    saved.DESKAI_COMMAND_HOTKEY = values.DESKAI_COMMAND_HOTKEY ?? "";
    saved.DESKAI_PANIC_HOTKEY = values.DESKAI_PANIC_HOTKEY ?? "";
    const activeSummary = [
      saved.DESKAI_COMMAND_HOTKEY ? `Spotlight: ${saved.DESKAI_COMMAND_HOTKEY}` : "Spotlight: Off",
      saved.DESKAI_PANIC_HOTKEY ? `Panic: ${saved.DESKAI_PANIC_HOTKEY}` : "Panic: Esc Esc",
    ].join(" · ");
    hotkeyNotice = { ok: true, message: `Shortcuts applied live (${activeSummary}).` };
    updateSavebar();
  } catch (err) {
    hotkeyNotice = { ok: false, message: String(err) };
  } finally {
    hotkeyApplying = false;
    render();
  }
}

$("revert").addEventListener("click", () => {
  values = { ...saved };
  applyFont(saved.DESKAI_UI_FONT ?? "system");
  hotkeyRecordingKey = null;
  hotkeyNotice = null;
  updateSavebar();
  render();
});

$("apply").addEventListener("click", async () => {
  const apply = $<HTMLButtonElement>("apply");
  const liveOnly = onlyLiveDirty();
  apply.disabled = true;
  apply.textContent = liveOnly ? "Applying…" : "Restarting…";
  const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => v !== (saved[k] ?? "")));
  const touchesHotkeys = Object.keys(changed).some((k) => HOTKEY_KEYS.has(k));
  try {
    if (inTauri) {
      const status = await call<HotkeyStatus>("settings_save", { values: changed });
      if (touchesHotkeys) {
        hotkeyStatus = status;
        if ("DESKAI_COMMAND_HOTKEY" in changed) values.DESKAI_COMMAND_HOTKEY = status.command.configured;
        if ("DESKAI_PANIC_HOTKEY" in changed) values.DESKAI_PANIC_HOTKEY = status.panic.configured;
        hotkeyNotice = { ok: true, message: "Shortcuts applied live without restarting." };
      }
      if (!liveOnly) {
        await call("agent_restart");
      }
    }
    saved = { ...values };
    if (!liveOnly) {
      probe = null;
      mics = null;
    }
    savebar.classList.remove("on");
  } catch (err) {
    if (touchesHotkeys) {
      hotkeyNotice = { ok: false, message: String(err) };
      current = "general";
    } else {
      alert(String(err));
    }
  } finally {
    apply.disabled = false;
    updateSavebar();
    render();
  }
});

// ------------------------------------------------------------------ agent link

function send(msg: object) {
  socket?.send(JSON.stringify(msg));
}

function requestMics() {
  mics = null;
  send({ type: "list_mics" });
  render();
}

function requestHistory() {
  if (!socket) return;
  send({ type: "get_history" });
}

function requestWorkflows() {
  if (!socket) return;
  send({ type: "get_workflows" });
}

function requestMemory() {
  if (!socket) return;
  send({ type: "get_memory" });
}

function requestSchedules() {
  if (!socket) return;
  send({ type: "get_schedules" });
}

function saveMemoryEditor() {
  if (!memEditor) return;
  const key = memEditor.key.trim();
  const value = memEditor.value.trim();
  if (!key) {
    memNotice = { ok: false, message: "Please enter a key or alias before saving." };
    render();
    (document.getElementById("mem-ed-key") as HTMLInputElement | null)?.focus();
    return;
  }
  if (!value) {
    memNotice = { ok: false, message: "Please enter a value before saving." };
    render();
    (document.getElementById("mem-ed-value") as HTMLInputElement | null)?.focus();
    return;
  }
  send({
    type: "save_memory",
    id: memEditor.id ?? "",
    key,
    value,
    category: memEditor.category || "general",
  });
  memEditor = null;
  render();
}

function sendWorkflowChat() {
  const text = wfChatDraft.trim();
  if (!text || wfChatBusy || !socket) return;
  wfChatMessages.push({ role: "user", text });
  wfChatDraft = "";
  wfChatBusy = true;
  send({ type: "workflow_chat", text, id: String(++wfChatReqSeq) });
  render();
  const logEl = document.getElementById("wf-chat-log");
  if (logEl) logEl.scrollTop = logEl.scrollHeight;
}

function setStatus(on: boolean) {
  const el = $("status");
  el.dataset.on = String(on);
  $("status-text").textContent = on ? "Assistant running" : "Assistant not running";
}

async function connect() {
  const url = await call<string | null>("ws_url").catch(() => null);
  if (!url) return void setTimeout(connect, 1500);
  const ws = new WebSocket(url);
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: "status" }));
    socket = ws;
    setStatus(true);
    if (current === "listening") requestMics();
    else if (current === "workflows") requestWorkflows();
    else if (current === "memory") requestMemory();
    else if (current === "schedules") requestSchedules();
    else if (current === "activity") requestHistory();
    else render();
  };
  ws.onclose = () => {
    socket = null;
    setStatus(false);
    if (probe === "running") probe = null;
    undoPendingId = null;
    wfRecording = false;
    wfChatBusy = false;
    extension = null;
    render();
    setTimeout(connect, 1500);
  };
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === "mics") {
      mics = msg.items;
      if (current === "listening") render();
    } else if (msg.type === "extension") {
      extension = !!msg.connected;
      const badge = document.getElementById("bridge-state");
      if (badge) {
        badge.dataset.state = extension ? "live" : "silent";
        badge.textContent = extension ? "Connected" : "Not connected";
      }
    } else if (msg.type === "probe_result") {
      probe = msg.results;
      if (current === "model") render();
    } else if (msg.type === "history") {
      historyItems = Array.isArray(msg.items) ? msg.items : [];
      if (current === "activity") render();
    } else if (msg.type === "undo_result") {
      undoPendingId = null;
      undoNotice = { ok: !!msg.ok, message: String(msg.message || "") };
      if (current === "activity") render();
    } else if (msg.type === "workflows") {
      workflowItems = Array.isArray(msg.items) ? msg.items : [];
      if (current === "workflows") render();
    } else if (msg.type === "recording") {
      wfRecording = !!msg.active;
      wfRecordEvents = Number(msg.events || 0);
      if (current === "workflows") render();
    } else if (msg.type === "workflow_draft" && msg.draft && typeof msg.draft === "object") {
      const d = msg.draft;
      wfEditor = {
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
      if (current === "workflows") render();
    } else if (msg.type === "workflow_result") {
      wfNotice = { ok: !!msg.ok, message: String(msg.message || "") };
      if (current === "workflows") render();
    } else if (msg.type === "memory") {
      memoryItems = Array.isArray(msg.items) ? msg.items : [];
      if (current === "memory") render();
    } else if (msg.type === "memory_result") {
      memNotice = { ok: !!msg.ok, message: String(msg.message || "") };
      if (current === "memory") render();
    } else if (msg.type === "schedules") {
      scheduleItems = Array.isArray(msg.items) ? msg.items : [];
      if (current === "schedules") render();
    } else if (msg.type === "schedule_result") {
      schedNotice = { ok: !!msg.ok, message: String(msg.message || "") };
      if (current === "schedules") render();
    } else if (msg.type === "workflow_chat_reply") {
      wfChatBusy = false;
      wfChatMessages.push({
        role: "assistant",
        text: String(msg.text || "Done."),
        tools: Array.isArray(msg.tools) ? msg.tools : [],
        ok: msg.ok !== false,
      });
      if (current === "workflows") {
        render();
        const logEl = document.getElementById("wf-chat-log");
        if (logEl) logEl.scrollTop = logEl.scrollHeight;
        (document.getElementById("wf-chat-input") as HTMLInputElement | null)?.focus();
      }
    }
  };
}

async function load() {
  void initUiPrefs();
  if (inTauri) {
    const res = await call<{ values: Values }>("settings_load");
    saved = res.values;
    monitorList = await call<MonitorEntry[]>("monitors_list").catch(() => []);
    hotkeyStatus = await call<HotkeyStatus>("hotkeys_status").catch(() => null);
    if (hotkeyStatus) {
      const errs = [hotkeyStatus.command.error, hotkeyStatus.panic.error].filter(Boolean);
      if (errs.length > 0) {
        hotkeyNotice = { ok: false, message: errs.join(" ") };
      }
    }
    void connect();
  } else {
    // browser preview with sample values
    saved = { DESKAI_AGENT_NAME: "Deskai", DESKAI_ACK: "On it.", DESKAI_PTT_KEY: "ctrl_r", DESKAI_COMMAND_HOTKEY: "Ctrl+Alt+Space", DESKAI_PANIC_HOTKEY: "", DESKAI_BASE_URL: "https://api.example.com/v1", DESKAI_API_KEY: "sk-demo", DESKAI_MODEL: "deepseek-v4.1-flash", DESKAI_VISION: "1", DESKAI_TOOL_MODE: "native", DESKAI_MODEL_TIMEOUT: "20", DESKAI_TTS_CLOUD: "1", DESKAI_TTS_VOICE: "Kore", DESKAI_TTS_SPEED: "1.0", DESKAI_TTS_FORMAT: "pcm", DESKAI_TTS_ENGINE: "piper", DESKAI_PIPER_VOICE: "en_US-lessac-medium", DESKAI_STT_MODEL: "large-v3-turbo", DESKAI_STT_LANGUAGE: "en", DESKAI_STT_CLOUD: "0", DESKAI_MIC: "Microphone Array (Realtek" };
    hotkeyStatus = {
      command: { configured: "Ctrl+Alt+Space", active: true, error: null },
      panic: { configured: "", active: false, error: null },
    };
    mics = [{ name: "Microphone Array (Realtek(R) Audio)", match: "Microphone Array (Realtek(R) Au", state: "live" }, { name: "Microphone Array (InstaShare 2 - Driver only)", match: "Microphone Array (InstaShare 2 ", state: "fake" }];
    probe = { streaming: { ok: true, detail: "first token 0.66s" }, "tool calling": { ok: true, detail: "" }, vision: { ok: false, detail: "not supported" } };
    historyItems = [
      {
        id: "demo1", timestamp: new Date().toISOString(), command: "Move report.pdf to Documents",
        summary: "Moved report.pdf to your Documents folder.",
        actions: [{ tool: "move_path", label: "Moving…", result: "Moved C:\\Users\\you\\Downloads\\report.pdf to C:\\Users\\you\\Documents\\report.pdf" }],
        undo_id: "u1", undo_label: "move report.pdf", undone: false, can_undo: true,
      },
    ];
    workflowItems = [
      {
        slug: "morning-setup",
        name: "Morning Setup",
        description: "Open Chrome, start music in Spotify, and launch Claude and ChatGPT.",
        preconditions: ["Google Chrome", "Spotify", "Claude", "ChatGPT"],
        params: [],
        steps: [
          { goal: "Open Google Chrome", preferred_rung: "tool", fallback_hint: "Launch Chrome from Start menu" },
          { goal: "Open Spotify and resume music playback", preferred_rung: "tool", fallback_hint: "Press media play/pause" },
          { goal: "Open Claude app", preferred_rung: "tool", fallback_hint: "" },
          { goal: "Open ChatGPT app", preferred_rung: "tool", fallback_hint: "" },
        ],
      },
    ];
    memoryItems = [
      { id: "m1", key: "work folder", value: "C:\\Users\\you\\Projects\\acme", category: "alias", updated_at: new Date().toISOString() },
      { id: "m2", key: "preferred browser", value: "Google Chrome", category: "preference", updated_at: new Date().toISOString() },
    ];
    scheduleItems = [
      {
        id: "s1",
        kind: "reminder",
        label: "Check the oven",
        message: "Check the oven",
        workflow: "",
        command: "",
        schedule_type: "once",
        cron: "",
        schedule_text: "In 20m",
        next_run_at: new Date(Date.now() + 20 * 60_000).toISOString(),
        last_run_at: "",
        enabled: true,
      },
      {
        id: "s2",
        kind: "workflow",
        label: "Morning Setup",
        message: "",
        workflow: "Morning Setup",
        command: "",
        schedule_type: "recurring",
        cron: "0 9 * * 1-5",
        schedule_text: "Every weekday at 09:00",
        next_run_at: new Date(Date.now() + 18 * 3600_000).toISOString(),
        last_run_at: "",
        enabled: true,
      },
    ];
    monitorList = [{ index: 0, primary: true, width: 1920, height: 1080 }, { index: 1, primary: false, width: 2560, height: 1440 }];
    setStatus(true);
    const page = new URLSearchParams(location.search).get("page");
    if (page) current = page;
  }
  saved.DESKAI_TTS_CLOUD ??= "1";
  saved.DESKAI_STT_CLOUD ??= "1";
  saved.DESKAI_BARGE_IN ??= "1";
  saved.DESKAI_BARGE_IN_SENSITIVITY ??= "1.6";
  saved.DESKAI_COMMAND_HOTKEY ??= "Ctrl+Alt+Space";
  saved.DESKAI_PANIC_HOTKEY ??= "";
  saved.DESKAI_UI_FONT ||= "system";
  saved.DESKAI_DOCK_AUTOHIDE ||= "1";
  saved.DESKAI_DOCK_MONITOR ||= "0";
  values = { ...saved };
  updateSavebar();
  render();
}

void load();

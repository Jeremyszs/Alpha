import "@fontsource-variable/inter/opsz.css";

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
  activity: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 1.8"/>',
  about: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.6v.4"/>',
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
      ], note: "Press Esc twice at any time to stop everything the assistant is doing." },
      { title: "Interrupting", fields: [
        { kind: "toggle", key: "DESKAI_BARGE_IN", label: "Stop when I talk", hint: "Start speaking while it answers and it stops to listen" },
        { kind: "segmented", key: "DESKAI_BARGE_IN_SENSITIVITY", label: "Sensitivity", hint: "Strict ignores more background noise", options: [["1.3", "Easy"], ["1.6", "Normal"], ["2.2", "Strict"]] },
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

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const nav = $<HTMLUListElement>("nav");
const content = $<HTMLElement>("content");
const savebar = $<HTMLDivElement>("savebar");

async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(cmd, args);
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const dirty = () => Object.keys(values).some((k) => (values[k] ?? "") !== (saved[k] ?? ""));

function set(key: string, value: string, rerender = false) {
  values[key] = value;
  savebar.classList.toggle("on", dirty());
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
  if (id === "folderlinks") {
    return [["data", "Logs and data", "Log file, Chrome profile, trash"], ["skills", "Skills and app guides", "What the assistant has learned"], ["env", "Settings file", "The .env this window edits"]]
      .map(([k, name, hint]) => `<div class="row">${labelHtml(name, hint)}<div class="row-control"><button class="btn btn-small" type="button" data-open="${k}">Show in Explorer</button></div></div>`).join("");
  }
  return "";
}

const STATE_NAMES: Record<string, string> = { live: "Live", silent: "Silent", muted: "Muted", fake: "Not a mic", unavailable: "Busy" };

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
  if (current === "activity") requestHistory();
});

content.addEventListener("input", (e) => {
  const el = e.target as HTMLInputElement;
  const key = el.dataset.key;
  if (!key) return;
  if (el.type === "checkbox") return set(key, el.checked ? "1" : "0", true);
  if (el.type === "range") {
    const out = el.parentElement!.querySelector("output")!;
    const f = PAGES.flatMap((p) => p.groups.flatMap((g) => g.fields)).find((x) => "key" in x && x.key === key) as { unit?: string } | undefined;
    out.textContent = `${el.value}${f?.unit ?? ""}`;
  }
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
  const open = t.closest<HTMLButtonElement>("[data-open]");
  if (open && inTauri) return void call("open_folder", { which: open.dataset.open });
  const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
  if (action === "probe") {
    probe = "running";
    send({ type: "probe" });
    render();
  } else if (action === "voice") {
    send({ type: "test_voice", text: `Hi, I'm ${values.DESKAI_AGENT_NAME || "Deskai"}. This is how I sound.` });
  } else if (action === "mics") {
    requestMics();
  } else if (action === "refresh-history") {
    requestHistory();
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
  }
});

$("revert").addEventListener("click", () => {
  values = { ...saved };
  savebar.classList.remove("on");
  render();
});

$("apply").addEventListener("click", async () => {
  const apply = $<HTMLButtonElement>("apply");
  apply.disabled = true;
  apply.textContent = "Restarting…";
  const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => v !== (saved[k] ?? "")));
  try {
    if (inTauri) {
      await call("settings_save", { values: changed });
      await call("agent_restart");
    }
    saved = { ...values };
    probe = null;
    mics = null;
    savebar.classList.remove("on");
  } catch (err) {
    alert(String(err));
  } finally {
    apply.disabled = false;
    apply.textContent = "Apply and Restart";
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
    else if (current === "activity") requestHistory();
    else render();
  };
  ws.onclose = () => {
    socket = null;
    setStatus(false);
    if (probe === "running") probe = null;
    undoPendingId = null;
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
    }
  };
}

async function load() {
  if (inTauri) {
    const res = await call<{ values: Values }>("settings_load");
    saved = res.values;
    void connect();
  } else {
    // browser preview with sample values
    saved = { DESKAI_AGENT_NAME: "Deskai", DESKAI_ACK: "On it.", DESKAI_PTT_KEY: "ctrl_r", DESKAI_BASE_URL: "https://api.example.com/v1", DESKAI_API_KEY: "sk-demo", DESKAI_MODEL: "deepseek-v4.1-flash", DESKAI_VISION: "1", DESKAI_TOOL_MODE: "native", DESKAI_MODEL_TIMEOUT: "20", DESKAI_TTS_CLOUD: "1", DESKAI_TTS_VOICE: "Kore", DESKAI_TTS_SPEED: "1.0", DESKAI_TTS_FORMAT: "pcm", DESKAI_TTS_ENGINE: "piper", DESKAI_PIPER_VOICE: "en_US-lessac-medium", DESKAI_STT_MODEL: "large-v3-turbo", DESKAI_STT_LANGUAGE: "en", DESKAI_STT_CLOUD: "0", DESKAI_MIC: "Microphone Array (Realtek" };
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
    setStatus(true);
    const page = new URLSearchParams(location.search).get("page");
    if (page) current = page;
  }
  saved.DESKAI_TTS_CLOUD ??= "1";
  saved.DESKAI_STT_CLOUD ??= "1";
  saved.DESKAI_BARGE_IN ??= "1";
  saved.DESKAI_BARGE_IN_SENSITIVITY ??= "1.6";
  values = { ...saved };
  render();
}

void load();

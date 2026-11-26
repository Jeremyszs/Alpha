import { aboutPage, checkForUpdates } from "./settings/about";
import { activityPage, initActivityTimer } from "./settings/activity";
import { appearancePage } from "./settings/appearance";
import {
  connect,
  handleConfirmationClick,
  registerPageEnterHandler,
  send,
  setStatus,
} from "./settings/bus";
import { generalPage, initGeneralListeners } from "./settings/general";
import { integrationsPage } from "./settings/integrations";
import { listeningPage } from "./settings/listening";
import { memoryPage } from "./settings/memory";
import { modelPage } from "./settings/model";
import { privacyPage } from "./settings/privacy";
import { schedulesPage } from "./settings/schedules";
import {
  $,
  call,
  captureFocusSnapshot,
  esc,
  EYE,
  EYE_OFF,
  type Field,
  HOTKEY_KEYS,
  type HotkeyStatus,
  inTauri,
  labelHtml,
  MODEL_KEYS,
  type MonitorEntry,
  onlyLiveDirty,
  registerRender,
  restoreFocusSnapshot,
  SESSION_KEYS,
  set,
  type SettingsPageModule,
  SOUND_CUE_KEYS,
  state,
  type UpdateProgress,
  updateSavebar,
  type Values,
} from "./settings/state";
import { voicePage } from "./settings/voice";
import { workflowsPage } from "./settings/workflows";
import { applyFont, applyUiTheme, initUiPrefs, normalizeUiTheme } from "./ui-prefs";

// ------------------------------------------------------------------ page registry

const PAGE_MODULES: SettingsPageModule[] = [
  generalPage,
  appearancePage,
  modelPage,
  voicePage,
  listeningPage,
  privacyPage,
  workflowsPage,
  memoryPage,
  schedulesPage,
  integrationsPage,
  activityPage,
  aboutPage,
];

const MODULE_BY_ID = new Map<string, SettingsPageModule>(
  PAGE_MODULES.map((m) => [m.page.id, m]),
);

const appEl = document.querySelector<HTMLElement>(".app");
appEl?.addEventListener("pointermove", (e) => {
  appEl.style.setProperty("--mx", `${e.clientX.toFixed(0)}px`);
  appEl.style.setProperty("--my", `${e.clientY.toFixed(0)}px`);
}, { passive: true });

const nav = $<HTMLUListElement>("nav");
const content = $<HTMLElement>("content");
const savebar = $<HTMLDivElement>("savebar");

function activeModule(): SettingsPageModule {
  return MODULE_BY_ID.get(state.current) ?? generalPage;
}

// ------------------------------------------------------------------ rendering

function renderNav(): void {
  nav.innerHTML = PAGE_MODULES.map(({ page: p }) => `
    <li><button type="button" data-page="${p.id}" ${p.id === state.current ? 'aria-current="page"' : ""}>
      <span class="icon" style="--tint:${p.tint}">${p.icon}</span>${esc(p.title)}
    </button></li>`).join("");
}

function fieldHtml(mod: SettingsPageModule, f: Field): string {
  if (f.kind === "custom") return mod.renderCustom?.(f.id) ?? "";
  const v = state.values[f.key] ?? "";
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

function render(): void {
  renderNav();
  const mod = activeModule();
  const page = mod.page;
  const pageRoot = $("settings-page");
  const same = content.dataset.page === page.id;
  const snapshot = same ? captureFocusSnapshot(pageRoot, content) : null;

  const groups = page.groups
    .filter((g) => !g.when || g.when(state.values))
    .map((g) => `${g.title ? `<h2 class="group-title">${esc(g.title)}</h2>` : '<div style="height:18px"></div>'}
      ${g.fields.length ? `<div class="group">${g.fields.map((f) => fieldHtml(mod, f)).join("")}</div>` : ""}
      ${g.note ? `<p class="group-note">${esc(g.note)}</p>` : ""}`).join("");

  content.dataset.page = page.id;
  pageRoot.innerHTML = `<div class="page"${same ? ' style="animation:none"' : ""}>
    <header class="page-head"><span class="icon" style="--tint:${page.tint}">${page.icon}</span>
      <div><h1>${esc(page.title)}</h1><p>${esc(page.blurb)}</p></div></header>${groups}</div>`;

  mod.afterRender?.();
  if (snapshot) {
    restoreFocusSnapshot(pageRoot, content, snapshot);
  }
}

registerRender(render);
registerPageEnterHandler((pageId) => {
  if (pageId === "general") return; // requestProfiles already sent on ws.onopen
  MODULE_BY_ID.get(pageId)?.onEnter?.();
});

// ------------------------------------------------------------------ events

nav.addEventListener("click", (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-page]");
  if (!btn) return;
  const hadFocus = document.activeElement === btn;
  state.current = btn.dataset.page!;
  render();
  if (hadFocus) nav.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus();
  content.scrollTop = 0;
  activeModule().onEnter?.();
});

content.addEventListener("input", (e) => {
  const el = e.target as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
  if (activeModule().onInput?.(el)) return;

  const key = el.dataset.key;
  if (!key) return;
  if (el instanceof HTMLInputElement && el.type === "checkbox") return set(key, el.checked ? "1" : "0", true);
  if (el instanceof HTMLInputElement && el.type === "range") {
    const out = el.parentElement!.querySelector("output")!;
    const f = PAGE_MODULES
      .flatMap((m) => m.page.groups.flatMap((g) => g.fields))
      .find((x) => "key" in x && x.key === key) as { unit?: string } | undefined;
    out.textContent = `${el.value}${f?.unit ?? ""}`;
  }
  if (key === "DESKAI_UI_FONT") applyFont(el.value);
  set(key, el.value, el.tagName === "SELECT");
});

content.addEventListener("click", (e) => {
  const t = e.target as HTMLElement;
  if (handleConfirmationClick(t)) return;

  const seg = t.closest<HTMLButtonElement>(".segmented [data-value]");
  if (seg) {
    if (seg.dataset.key === "DESKAI_UI_THEME") {
      const nextTheme = normalizeUiTheme(seg.dataset.value);
      applyUiTheme(nextTheme);
      if (inTauri) void call("set_window_glass", { enabled: nextTheme === "liquid-glass" }).catch(() => undefined);
    }
    return set(seg.dataset.key!, seg.dataset.value!, true);
  }

  const reveal = t.closest<HTMLButtonElement>("[data-reveal]");
  if (reveal) {
    const input = reveal.previousElementSibling as HTMLInputElement;
    const showing = input.type === "password";
    input.type = showing ? "text" : "password";
    reveal.innerHTML = showing ? EYE_OFF : EYE;
    return;
  }

  const open = t.closest<HTMLButtonElement>("[data-open]");
  if (open && inTauri) return void call("open_folder", { which: open.dataset.open });

  activeModule().onClick?.(t);
});

content.addEventListener("change", (e) => {
  const el = e.target as HTMLInputElement;
  activeModule().onChange?.(el);
});

content.addEventListener("keydown", (e) => {
  activeModule().onKeydown?.(e);
});

$("revert").addEventListener("click", () => {
  state.values = { ...state.saved };
  applyFont(state.saved.DESKAI_UI_FONT ?? "system");
  const prevTheme = normalizeUiTheme(state.saved.DESKAI_UI_THEME);
  applyUiTheme(prevTheme);
  if (inTauri) void call("set_window_glass", { enabled: prevTheme === "liquid-glass" }).catch(() => undefined);
  state.hotkeyRecordingKey = null;
  state.hotkeyNotice = null;
  updateSavebar();
  render();
});

$("apply").addEventListener("click", async () => {
  const apply = $<HTMLButtonElement>("apply");
  const liveOnly = onlyLiveDirty();
  apply.disabled = true;
  apply.textContent = liveOnly ? "Applying…" : "Restarting…";
  const changed = Object.fromEntries(Object.entries(state.values).filter(([k, v]) => v !== (state.saved[k] ?? "")));
  const touchesHotkeys = Object.keys(changed).some((k) => HOTKEY_KEYS.has(k));
  const touchesSoundCues = Object.keys(changed).some((k) => SOUND_CUE_KEYS.has(k));
  const touchesSession = Object.keys(changed).some((k) => SESSION_KEYS.has(k));
  const touchesModel = Object.keys(changed).some((k) => MODEL_KEYS.has(k));
  try {
    if (inTauri) {
      const status = await call<HotkeyStatus>("settings_save", { values: changed });
      if (touchesHotkeys) {
        state.hotkeyStatus = status;
        if ("DESKAI_COMMAND_HOTKEY" in changed) state.values.DESKAI_COMMAND_HOTKEY = status.command.configured;
        if ("DESKAI_PANIC_HOTKEY" in changed) state.values.DESKAI_PANIC_HOTKEY = status.panic.configured;
        state.hotkeyNotice = { ok: true, message: "Shortcuts applied live without restarting." };
      }
      if (!liveOnly) {
        await call("agent_restart");
      }
    }
    if (touchesSoundCues && state.socket) {
      send({
        type: "set_sound_cues",
        mode: state.values.DESKAI_SOUND_CUES ?? "subtle",
        volume: Number(state.values.DESKAI_SOUND_VOLUME ?? "0.35"),
      });
    }
    if (touchesSession && state.socket) {
      send({
        type: "set_session_prefs",
        busy_mode: state.values.DESKAI_BUSY_MODE ?? "queue",
        context_limit: Number(state.values.DESKAI_CONTEXT_LIMIT ?? "32000"),
      });
    }
    if (touchesModel && state.socket) {
      const payload: Record<string, unknown> = { type: "set_model_live" };
      if ("DESKAI_BASE_URL" in changed) payload.base_url = state.values.DESKAI_BASE_URL ?? "";
      if ("DESKAI_API_KEY" in changed) payload.api_key = state.values.DESKAI_API_KEY ?? "";
      if ("DESKAI_MODEL" in changed) payload.model = state.values.DESKAI_MODEL ?? "";
      if ("DESKAI_VISION" in changed) {
        payload.vision = (state.values.DESKAI_VISION ?? "1") !== "0" && (state.values.DESKAI_VISION ?? "1") !== "";
      }
      if ("DESKAI_TOOL_MODE" in changed) payload.tool_mode = state.values.DESKAI_TOOL_MODE ?? "native";
      if ("DESKAI_FALLBACK_ENDPOINT_ID" in changed) {
        payload.fallback_endpoint_id = state.values.DESKAI_FALLBACK_ENDPOINT_ID ?? "";
      }
      if ("DESKAI_VISION_ENDPOINT_ID" in changed) {
        payload.vision_endpoint_id = state.values.DESKAI_VISION_ENDPOINT_ID ?? "";
      }
      if ("DESKAI_VISION_MODEL" in changed) {
        payload.vision_model = state.values.DESKAI_VISION_MODEL ?? "";
      }
      send(payload);
    }
    state.saved = { ...state.values };
    if (!liveOnly) {
      state.probe = null;
      state.mics = null;
    }
    savebar.classList.remove("on");
  } catch (err) {
    if (touchesHotkeys) {
      state.hotkeyNotice = { ok: false, message: String(err) };
      state.current = "general";
    } else {
      alert(String(err));
    }
  } finally {
    apply.disabled = false;
    updateSavebar();
    render();
  }
});

initGeneralListeners();
initActivityTimer();

// ------------------------------------------------------------------ bootstrap

async function load(): Promise<void> {
  void initUiPrefs();
  if (inTauri) {
    const res = await call<{ values: Values }>("settings_load");
    state.saved = res.values;
    state.appVersion = await call<string>("app_version").catch(() => "0.1.0");
    state.monitorList = await call<MonitorEntry[]>("monitors_list").catch(() => []);
    state.hotkeyStatus = await call<HotkeyStatus>("hotkeys_status").catch(() => null);
    if (state.hotkeyStatus) {
      const errs = [state.hotkeyStatus.command.error, state.hotkeyStatus.panic.error].filter(Boolean);
      if (errs.length > 0) {
        state.hotkeyNotice = { ok: false, message: errs.join(" ") };
      }
    }
    void import("@tauri-apps/api/event").then(({ listen }) =>
      listen<UpdateProgress>("updater-progress", (ev) => {
        state.updateProgress = ev.payload;
        if (ev.payload.stage === "ready") state.updateDownloading = false;
        if (state.current === "about") render();
      }),
    ).catch(() => {});
    if (state.saved.DESKAI_AUTO_UPDATE_CHECK !== "0") {
      void checkForUpdates(true);
    }
    void connect();
  } else {
    // browser preview with sample values
    state.saved = { DESKAI_AGENT_NAME: "Alpha", DESKAI_ACK: "On it.", DESKAI_PTT_KEY: "ctrl_r", DESKAI_COMMAND_HOTKEY: "Ctrl+Alt+Space", DESKAI_PANIC_HOTKEY: "", DESKAI_BASE_URL: "https://api.example.com/v1", DESKAI_API_KEY: "sk-demo", DESKAI_MODEL: "deepseek-v4.1-flash", DESKAI_VISION: "1", DESKAI_TOOL_MODE: "native", DESKAI_MODEL_TIMEOUT: "20", DESKAI_TTS_CLOUD: "1", DESKAI_TTS_VOICE: "Kore", DESKAI_TTS_SPEED: "1.0", DESKAI_TTS_FORMAT: "pcm", DESKAI_TTS_ENGINE: "piper", DESKAI_PIPER_VOICE: "en_US-lessac-medium", DESKAI_STT_MODEL: "large-v3-turbo", DESKAI_STT_LANGUAGE: "en", DESKAI_STT_CLOUD: "0", DESKAI_MIC: "Microphone Array (Realtek" };
    state.hotkeyStatus = {
      command: { configured: "Ctrl+Alt+Space", active: true, error: null },
      panic: { configured: "", active: false, error: null },
    };
    state.mics = [{ name: "Microphone Array (Realtek(R) Audio)", match: "Microphone Array (Realtek(R) Au", state: "live" }, { name: "Microphone Array (InstaShare 2 - Driver only)", match: "Microphone Array (InstaShare 2 ", state: "fake" }];
    state.probe = { model: { ok: true, detail: "deepseek-v4.1-flash (0.42s)" }, streaming: { ok: true, detail: "first token 0.66s" }, "tool calling": { ok: true, detail: "" }, vision: { ok: false, detail: "not supported" } };
    state.savedEndpoints = [
      { id: "openrouter-sonnet", name: "OpenRouter Sonnet", base_url: "https://openrouter.ai/api/v1", model: "anthropic/claude-sonnet-4", has_api_key: true, api_key_masked: "sk-o…9a2f" },
      { id: "local-qwen", name: "Local Qwen", base_url: "http://localhost:11434/v1", model: "qwen2.5:14b", has_api_key: false, api_key_masked: "" },
    ];
    state.historyItems = [
      {
        id: "demo1", timestamp: new Date().toISOString(), command: "Move report.pdf to Documents",
        summary: "Moved report.pdf to your Documents folder.",
        actions: [{ tool: "move_path", label: "Moving…", result: "Moved C:\\Users\\you\\Downloads\\report.pdf to C:\\Users\\you\\Documents\\report.pdf" }],
        undo_id: "u1", undo_label: "move report.pdf", undone: false, can_undo: true,
      },
    ];
    state.telemetrySummary = {
      today: { turns: 8, input_tokens: 14200, output_tokens: 1850, cached_tokens: 9800, total_tokens: 16050, cache_hit_pct: 69.0 },
      last_7_days: { turns: 42, input_tokens: 81500, output_tokens: 10200, cached_tokens: 58600, total_tokens: 91700, cache_hit_pct: 71.9 },
      latency: { avg_stt_ms: 210, avg_ttft_ms: 480, avg_tts_ms: 190, avg_total_voice_ms: 880, samples: 36 },
      total_entries: 42,
    };
    state.workflowItems = [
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
    state.memoryItems = [
      { id: "m1", key: "work folder", value: "C:\\Users\\you\\Projects\\acme", category: "alias", updated_at: new Date().toISOString() },
      { id: "m2", key: "preferred browser", value: "Google Chrome", category: "preference", updated_at: new Date().toISOString() },
    ];
    state.scheduleItems = [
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
    state.monitorList = [{ index: 0, primary: true, width: 1920, height: 1080 }, { index: 1, primary: false, width: 2560, height: 1440 }];
    state.vaultProviders = [
      { id: "local_dpapi", name: "Local Vault (Windows DPAPI)", cli: "", description: "Encrypted locally", installed: true, path: "~/.deskai/vault.bin", enabled: true, ready: true, entry_count: 1, detail: "1 saved entry" },
      { id: "1password", name: "1Password", cli: "op", description: "1Password CLI", installed: false, path: "", enabled: true, ready: false, entry_count: null, detail: "`op` not found on PATH" },
      { id: "bitwarden", name: "Bitwarden", cli: "bw", description: "Bitwarden CLI", installed: false, path: "", enabled: true, ready: false, entry_count: null, detail: "`bw` not found on PATH" },
      { id: "proton_pass", name: "Proton Pass", cli: "pass-cli", description: "Proton Pass CLI", installed: false, path: "", enabled: true, ready: false, entry_count: null, detail: "`pass-cli` not found on PATH" },
    ];
    state.vaultEntries = [
      { name: "GitHub", username: "dev@example.com", url: "https://github.com", updated_at: new Date().toISOString(), has_secret: true },
    ];
    state.processItems = [
      {
        id: "proc-demo1",
        kind: "watcher",
        name: "Watching Build Terminal",
        detail: "text_match: Build succeeded",
        status: "running",
        pid: null,
        returncode: null,
        started_at: new Date().toISOString(),
        ended_at: null,
        elapsed_seconds: 18,
        tail: ["Watching 'Build Terminal' (text_match: Build succeeded, timeout 60m)."],
        can_stop: true,
      },
    ];
    state.processSnapshotAt = Date.now();
    state.activeProfileId = "default";
    state.profileItems = [
      { id: "default", name: "Default", description: "Everyday desktop assistant using your base .env settings.", builtin: true, persona: "", base_url: "", model: "", voice: "", allowlist: [] },
      { id: "coding", name: "Coding", description: "Concise, technical assistant tailored for software development.", builtin: true, persona: "Direct, technical, and concise.", base_url: "", model: "", voice: "", allowlist: [] },
      { id: "research", name: "Research", description: "Thorough, structured assistant for reading and summarizing.", builtin: true, persona: "Thorough, analytical, and clear.", base_url: "", model: "", voice: "", allowlist: [] },
    ];
    state.mcpServers = [
      {
        name: "filesystem",
        transport: "stdio",
        enabled: true,
        command: "npx",
        args: ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/you/Documents"],
        env: {},
        url: "",
        headers: {},
        safe_tools: ["read_file", "list_directory"],
        status: "connected",
        error: "",
        tools: [
          { name: "read_file", description: "Read the complete contents of a file.", safe: true },
          { name: "list_directory", description: "List files and subdirectories in a path.", safe: true },
          { name: "write_file", description: "Create or overwrite a file.", safe: false },
        ],
        tool_count: 3,
      },
      {
        name: "remote-docs",
        transport: "http",
        enabled: false,
        command: "",
        args: [],
        env: {},
        url: "https://mcp.example.com/mcp",
        headers: { Authorization: "Bearer demo" },
        safe_tools: [],
        status: "disabled",
        error: "",
        tools: [],
        tool_count: 0,
      },
    ];
    setStatus(true);
    const page = new URLSearchParams(location.search).get("page");
    if (page) state.current = page;
  }
  state.saved.DESKAI_TTS_CLOUD ??= "1";
  state.saved.DESKAI_STT_CLOUD ??= "1";
  state.saved.DESKAI_BARGE_IN ??= "1";
  state.saved.DESKAI_BARGE_IN_SENSITIVITY ??= "1.6";
  state.saved.DESKAI_COMMAND_HOTKEY ??= "Ctrl+Alt+Space";
  state.saved.DESKAI_PANIC_HOTKEY ??= "";
  state.saved.DESKAI_UI_FONT ||= "system";
  state.saved.DESKAI_DOCK_AUTOHIDE ||= "1";
  state.saved.DESKAI_DOCK_MONITOR ||= "0";
  state.saved.DESKAI_DOCK_COLOR ||= "#000000";
  state.saved.DESKAI_DOCK_TEXT ||= "auto";
  state.saved.DESKAI_MASCOT_SHAPE ||= "squircle";
  state.saved.DESKAI_MASCOT_COLOR ||= "#2b8fff";
  state.saved.DESKAI_UI_INTRO ||= "1";
  state.saved.DESKAI_UI_INTRO_SOUND ||= "1";
  state.saved.DESKAI_SOUND_CUES ||= "subtle";
  state.saved.DESKAI_SOUND_VOLUME ||= "0.35";
  state.saved.DESKAI_BUSY_MODE ||= "queue";
  state.saved.DESKAI_CONTEXT_LIMIT ||= "32000";
  state.saved.DESKAI_AUTO_UPDATE_CHECK ??= "1";
  state.values = { ...state.saved };
  updateSavebar();
  render();
}

void load();

import { iconSvg, Settings } from "../icons";
import { requestEndpoints, requestProfiles, send } from "./bus";
import {
  call,
  CHECK,
  CROSS,
  esc,
  type HotkeySlotStatus,
  type HotkeyStatus,
  inTauri,
  KEYS,
  labelHtml,
  type ProfileEditorState,
  requestRender,
  set,
  type SettingsPageModule,
  state,
  updateSavebar,
  type Values,
} from "./state";

export function formatHotkeyEvent(e: {
  key: string;
  code?: string;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  metaKey: boolean;
}): string | null {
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

export async function applyHotkeysLive(): Promise<void> {
  if (state.hotkeyApplying) return;
  state.hotkeyApplying = true;
  state.hotkeyNotice = null;
  requestRender();
  const changed: Values = {
    DESKAI_COMMAND_HOTKEY: state.values.DESKAI_COMMAND_HOTKEY ?? "",
    DESKAI_PANIC_HOTKEY: state.values.DESKAI_PANIC_HOTKEY ?? "",
  };
  try {
    if (inTauri) {
      const status = await call<HotkeyStatus>("settings_save", { values: changed });
      state.hotkeyStatus = status;
      state.values.DESKAI_COMMAND_HOTKEY = status.command.configured;
      state.values.DESKAI_PANIC_HOTKEY = status.panic.configured;
    }
    state.saved.DESKAI_COMMAND_HOTKEY = state.values.DESKAI_COMMAND_HOTKEY ?? "";
    state.saved.DESKAI_PANIC_HOTKEY = state.values.DESKAI_PANIC_HOTKEY ?? "";
    const activeSummary = [
      state.saved.DESKAI_COMMAND_HOTKEY ? `Spotlight: ${state.saved.DESKAI_COMMAND_HOTKEY}` : "Spotlight: Off",
      state.saved.DESKAI_PANIC_HOTKEY ? `Panic: ${state.saved.DESKAI_PANIC_HOTKEY}` : "Panic: Esc Esc",
    ].join(" · ");
    state.hotkeyNotice = { ok: true, message: `Shortcuts applied live (${activeSummary}).` };
    updateSavebar();
  } catch (err) {
    state.hotkeyNotice = { ok: false, message: String(err) };
  } finally {
    state.hotkeyApplying = false;
    requestRender();
  }
}

export function initGeneralListeners(): void {
  window.addEventListener("keydown", (e) => {
    if (!state.hotkeyRecordingKey) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) {
      state.hotkeyRecordingKey = null;
      state.hotkeyNotice = null;
      requestRender();
      return;
    }
    const chord = formatHotkeyEvent(e);
    if (!chord) return;
    const targetKey = state.hotkeyRecordingKey;
    state.hotkeyRecordingKey = null;
    state.hotkeyNotice = null;
    set(targetKey, chord, true);
  }, true);
}

function renderProfiles(): string {
  const items = state.profileItems ?? [];
  const activeItem = items.find((p) => p.id === state.activeProfileId);
  const activeLabel = activeItem?.name ?? "Default";
  const notice = state.profileNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.profileNotice.ok ? "ok" : "bad"}">${state.profileNotice.ok ? CHECK : CROSS}</span><span>${esc(state.profileNotice.message)}</span></div></div>`
    : "";
  const pills = items.length > 0
    ? `<div class="profile-pills">${items.map((p) => `
        <button class="profile-pill" type="button" data-profile-switch="${esc(p.id)}" data-active="${p.id === state.activeProfileId}" ${state.socket ? "" : "disabled"}>
          <span class="profile-pill-dot"></span><span>${esc(p.name)}</span>
        </button>`).join("")}</div>`
    : `<small class="empty">${state.socket ? "Loading profiles…" : "Start the assistant to switch profiles."}</small>`;

  const header = `<div class="row stack">
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%">
      ${labelHtml("Active mode", `Currently using ${activeLabel} mode`)}
      <div class="row-control">
        <span class="mic-state" data-state="live">${esc(activeLabel)}</span>
        <button class="btn btn-small" type="button" data-action="profile-new" ${state.socket ? "" : "disabled"}>New Profile</button>
      </div>
    </div>
    ${pills}
  </div>`;

  const ed = state.profileEditor;
  const epOptions = [
    `<option value="" ${!ed?.endpoint_id ? "selected" : ""}>Saved Endpoint: None (use base .env or manual override)</option>`,
    ...(state.savedEndpoints ?? []).map((ep) => `<option value="${esc(ep.id)}" ${ed?.endpoint_id === ep.id ? "selected" : ""}>Saved Endpoint: ${esc(ep.name)} (${esc(ep.model)})</option>`),
  ].join("");
  const editorHtml = ed
    ? `<div class="row stack profile-editor">
        <div class="wf-ed-head"><strong>${ed.mode === "create" ? "New Profile" : `Edit Profile: ${esc(ed.name)}`}</strong></div>
        <div class="profile-ed-grid">
          <input class="field" id="prof-ed-name" data-prof-field="name" value="${esc(ed.name)}" placeholder="Profile name (e.g. Coding, Writing)" spellcheck="false">
          <input class="field" id="prof-ed-desc" data-prof-field="description" value="${esc(ed.description)}" placeholder="Short description (optional)">
          <select class="select" id="prof-ed-endpoint" data-prof-field="endpoint_id" aria-label="Linked saved endpoint" style="grid-column:1 / -1;width:100%">${epOptions}</select>
          <input class="field" id="prof-ed-url" data-prof-field="base_url" value="${esc(ed.base_url)}" placeholder="${ed.endpoint_id ? "Using linked Saved Endpoint" : "Endpoint override (blank = base .env)"}" ${ed.endpoint_id ? "disabled" : ""} spellcheck="false">
          <input class="field" id="prof-ed-model" data-prof-field="model" value="${esc(ed.model)}" placeholder="${ed.endpoint_id ? "Using linked Saved Endpoint" : "Model override (blank = base .env)"}" ${ed.endpoint_id ? "disabled" : ""} spellcheck="false">
          <input class="field" id="prof-ed-voice" data-prof-field="voice" value="${esc(ed.voice)}" placeholder="Voice override (cloud or Piper voice)" spellcheck="false">
          <input class="field" id="prof-ed-allow" data-prof-field="allowlistText" value="${esc(ed.allowlistText)}" placeholder="Folder subset (; separated, blank = all base)" spellcheck="false">
        </div>
        <textarea class="area" id="prof-ed-persona" data-prof-field="persona" rows="2" placeholder="Personality override (blank = base .env)">${esc(ed.persona)}</textarea>
        <div class="wf-ed-actions">
          <button class="btn btn-small" type="button" data-action="profile-ed-cancel">Cancel</button>
          <button class="btn btn-small btn-primary" type="button" data-action="profile-ed-save" ${state.socket ? "" : "disabled"}>Save Profile</button>
        </div>
      </div>`
    : "";

  const cards = items.length > 0
    ? `<div class="row stack"><div class="profile-list">${items.map((p) => {
        const linkedEp = p.endpoint_id ? state.savedEndpoints?.find((ep) => ep.id === p.endpoint_id) : undefined;
        const chips = [
          linkedEp ? `endpoint: ${linkedEp.name} (${linkedEp.model})` : (p.endpoint_id ? `endpoint: ${p.endpoint_id}` : ""),
          !p.endpoint_id && p.model ? `model: ${p.model}` : "",
          !p.endpoint_id && p.base_url ? `endpoint: ${p.base_url.replace(/^https?:\/\//, "").slice(0, 28)}` : "",
          p.voice ? `voice: ${p.voice}` : "",
          p.allowlist.length ? `${p.allowlist.length} ${p.allowlist.length === 1 ? "folder" : "folders"}` : "",
          p.persona ? "custom persona" : "",
        ].filter(Boolean);
        const isAct = p.id === state.activeProfileId;
        return `<div class="profile-card" data-active="${isAct}">
          <div class="profile-card-main">
            <div class="profile-card-head">
              <span class="profile-card-name">${esc(p.name)}</span>
              ${isAct ? `<span class="mic-state" data-state="live">Active</span>` : ""}
            </div>
            ${p.description ? `<div class="profile-card-desc">${esc(p.description)}</div>` : ""}
            ${chips.length ? `<div class="profile-card-meta">${chips.map((c) => `<span class="profile-chip">${esc(c)}</span>`).join("")}</div>` : `<div class="profile-card-desc">Uses base .env settings</div>`}
          </div>
          <div class="profile-card-actions">
            ${!isAct ? `<button class="btn btn-small" type="button" data-profile-switch="${esc(p.id)}" ${state.socket ? "" : "disabled"}>Use</button>` : ""}
            <button class="btn btn-small" type="button" data-profile-edit="${esc(p.id)}" ${state.socket ? "" : "disabled"}>Edit</button>
            ${p.id !== "default" ? `<button class="btn btn-small btn-danger-ghost" type="button" data-profile-delete="${esc(p.id)}" ${state.socket ? "" : "disabled"}>Delete</button>` : ""}
          </div>
        </div>`;
      }).join("")}</div></div>`
    : "";

  return `${header}${notice}${editorHtml}${cards}`;
}

function renderHotkeys(): string {
  const cmdVal = state.values.DESKAI_COMMAND_HOTKEY ?? "";
  const panicVal = state.values.DESKAI_PANIC_HOTKEY ?? "";
  const hotkeysDirty = (state.values.DESKAI_COMMAND_HOTKEY ?? "") !== (state.saved.DESKAI_COMMAND_HOTKEY ?? "")
    || (state.values.DESKAI_PANIC_HOTKEY ?? "") !== (state.saved.DESKAI_PANIC_HOTKEY ?? "");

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
    const recording = state.hotkeyRecordingKey === key;
    return `<div class="row">
      ${labelHtml(label, hint)}
      <div class="row-control hotkey-control">
        ${badge}
        <input class="field hotkey-field" data-key="${key}" value="${esc(val)}" placeholder="${esc(placeholder)}" spellcheck="false" autocomplete="off">
        <button class="btn btn-small ${recording ? "btn-primary" : ""}" type="button" data-hotkey-record="${key}">${recording ? "Press keys…" : "Record"}</button>
      </div>
    </div>`;
  };

  const notice = state.hotkeyNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.hotkeyNotice.ok ? "ok" : "bad"}">${state.hotkeyNotice.ok ? CHECK : CROSS}</span><span>${esc(state.hotkeyNotice.message)}</span></div></div>`
    : "";
  const applyRow = hotkeysDirty
    ? `<div class="row">${labelHtml("Apply shortcut changes", "Re-registers global hotkeys live without restarting")}<div class="row-control">
        <button class="btn btn-small btn-primary" type="button" data-action="apply-hotkeys" ${state.hotkeyApplying ? "disabled" : ""}>${state.hotkeyApplying ? "Applying…" : "Apply Shortcuts"}</button>
      </div></div>`
    : "";

  return [
    row(
      "DESKAI_COMMAND_HOTKEY",
      "Spotlight command",
      "Open quick text-command bar from anywhere",
      cmdVal,
      "Ctrl+Alt+Space",
      slotBadge(state.hotkeyStatus?.command, "Off"),
    ),
    row(
      "DESKAI_PANIC_HOTKEY",
      "Panic stop",
      "Optional single-chord stop (Esc Esc always works)",
      panicVal,
      "Esc Esc (or e.g. Ctrl+Alt+Backspace)",
      slotBadge(state.hotkeyStatus?.panic, "Esc Esc"),
    ),
    applyRow,
    notice,
  ].join("");
}

export const generalPage: SettingsPageModule = {
  page: {
    id: "general",
    title: "General",
    blurb: "Mode profiles, personality and how you call the assistant.",
    tint: "#8e8e93",
    icon: iconSvg(Settings),
    groups: [
      {
        title: "Mode & Profiles",
        note: "Switch modes anytime by voice (“switch to coding mode”), Spotlight (/mode coding), or here. Profiles override personality, model/endpoint, voice, and optional folder subsets without restarting.",
        fields: [{ kind: "custom", id: "profiles" }],
      },
      {
        title: "Assistant",
        fields: [
          { kind: "text", key: "DESKAI_AGENT_NAME", label: "Name", hint: "What it calls itself" },
          { kind: "area", key: "DESKAI_PERSONA", label: "Personality", placeholder: "Calm and concise. Dry sense of humour." },
          { kind: "text", key: "DESKAI_ACK", label: "Acknowledgement", hint: "Said the moment you stop talking" },
        ],
      },
      {
        title: "Calling the assistant",
        fields: [
          { kind: "select", key: "DESKAI_PTT_KEY", label: "Push to talk", hint: "Hold to speak", options: KEYS },
          { kind: "text", key: "DESKAI_WAKE_WORD", label: "Wake word", hint: "Say it, then your command. Leave empty for push to talk only", placeholder: "Off" },
        ],
      },
      {
        title: "Shortcuts",
        note: "Changes apply immediately without restarting Alpha. Double-tapping Esc always stops Alpha even when a custom Panic shortcut is set.",
        fields: [{ kind: "custom", id: "hotkeys" }],
      },
      {
        title: "Interrupting",
        fields: [
          { kind: "segmented", key: "DESKAI_BUSY_MODE", label: "When busy", hint: "Queue runs commands in order; Steer adjusts the active task; “stop” and Esc Esc always abort", options: [["queue", "Queue"], ["steer", "Steer"], ["interrupt", "Interrupt"]] },
          { kind: "toggle", key: "DESKAI_BARGE_IN", label: "Stop when I talk", hint: "Start speaking while it answers and it stops to listen" },
          { kind: "segmented", key: "DESKAI_BARGE_IN_SENSITIVITY", label: "Sensitivity", hint: "Strict ignores more background noise", options: [["1.3", "Easy"], ["1.6", "Normal"], ["2.2", "Strict"]] },
        ],
      },
    ],
  },

  renderCustom(id) {
    if (id === "profiles") return renderProfiles();
    if (id === "hotkeys") return renderHotkeys();
    return undefined;
  },

  onEnter() {
    requestProfiles();
    if (state.savedEndpoints === null) requestEndpoints();
  },

  onInput(el) {
    if (state.profileEditor) {
      const pField = el.dataset.profField as keyof Pick<ProfileEditorState, "name" | "description" | "persona" | "endpoint_id" | "base_url" | "model" | "voice" | "allowlistText"> | undefined;
      if (pField) {
        state.profileEditor[pField] = el.value;
        if (pField === "endpoint_id") requestRender();
        return true;
      }
    }
    return false;
  },

  onClick(t) {
    const profSwitch = t.closest<HTMLButtonElement>("[data-profile-switch]");
    if (profSwitch) {
      const pid = profSwitch.dataset.profileSwitch!;
      state.profileNotice = null;
      send({ type: "switch_profile", id: pid });
      return true;
    }
    const profEdit = t.closest<HTMLButtonElement>("[data-profile-edit]");
    if (profEdit) {
      const pid = profEdit.dataset.profileEdit!;
      const item = state.profileItems?.find((p) => p.id === pid);
      if (item) {
        state.profileEditor = {
          mode: "edit",
          oldId: item.id,
          builtin: item.builtin,
          name: item.name,
          description: item.description,
          persona: item.persona,
          endpoint_id: item.endpoint_id ?? "",
          base_url: item.base_url,
          model: item.model,
          voice: item.voice,
          allowlistText: (item.allowlist ?? []).join("; "),
        };
        state.profileNotice = null;
        requestRender();
        (document.getElementById("prof-ed-name") as HTMLInputElement | null)?.focus();
      }
      return true;
    }
    const profDelete = t.closest<HTMLButtonElement>("[data-profile-delete]");
    if (profDelete) {
      const pid = profDelete.dataset.profileDelete!;
      const item = state.profileItems?.find((p) => p.id === pid);
      if (confirm(`Delete profile “${item?.name ?? pid}”?`)) {
        state.profileNotice = null;
        send({ type: "delete_profile", id: pid });
      }
      return true;
    }
    const hkRec = t.closest<HTMLButtonElement>("[data-hotkey-record]");
    if (hkRec) {
      const key = hkRec.dataset.hotkeyRecord!;
      state.hotkeyRecordingKey = state.hotkeyRecordingKey === key ? null : key;
      state.hotkeyNotice = state.hotkeyRecordingKey
        ? { ok: true, message: "Press your desired key combination now (Esc to cancel)." }
        : null;
      requestRender();
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "apply-hotkeys") {
      void applyHotkeysLive();
      return true;
    }
    if (action === "profile-new") {
      state.profileEditor = {
        mode: "create",
        oldId: null,
        builtin: false,
        name: "",
        description: "",
        persona: "",
        endpoint_id: "",
        base_url: "",
        model: "",
        voice: "",
        allowlistText: "",
      };
      state.profileNotice = null;
      requestRender();
      (document.getElementById("prof-ed-name") as HTMLInputElement | null)?.focus();
      return true;
    }
    if (action === "profile-ed-cancel") {
      state.profileEditor = null;
      requestRender();
      return true;
    }
    if (action === "profile-ed-save" && state.profileEditor) {
      const cleanName = state.profileEditor.name.trim();
      if (!cleanName) {
        state.profileNotice = { ok: false, message: "Please enter a profile name before saving." };
        requestRender();
        return true;
      }
      const allowlist = state.profileEditor.allowlistText
        .split(/[;\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      send({
        type: "save_profile",
        old_id: state.profileEditor.oldId ?? "",
        profile: {
          name: cleanName,
          description: state.profileEditor.description.trim(),
          persona: state.profileEditor.persona.trim(),
          endpoint_id: state.profileEditor.endpoint_id.trim(),
          base_url: state.profileEditor.base_url.trim(),
          model: state.profileEditor.model.trim(),
          voice: state.profileEditor.voice.trim(),
          allowlist,
        },
      });
      state.profileEditor = null;
      requestRender();
      return true;
    }
    return false;
  },
};

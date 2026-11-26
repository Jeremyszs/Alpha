import { Brain, iconSvg } from "../icons";
import { requestMemory, send } from "./bus";
import {
  CHECK,
  CROSS,
  esc,
  labelHtml,
  MEMORY_CATEGORIES,
  type MemoryEditorState,
  requestRender,
  type SettingsPageModule,
  state,
} from "./state";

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
        <button class="btn btn-small btn-primary" type="button" data-action="mem-ed-save" ${state.socket ? "" : "disabled"}>Save</button>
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

export function renderMemoryRows(): string {
  if (state.memoryItems === null) {
    return `<div class="row"><small class="empty">${state.socket ? "Loading saved memories…" : "Start the assistant to manage personal memory."}</small></div>`;
  }
  if (state.memoryItems.length === 0) {
    return `<div class="row"><small class="empty">No memories saved yet. Say “remember that…” or click Add Fact above.</small></div>`;
  }
  const q = state.memFilter.trim().toLowerCase();
  const visible = q
    ? state.memoryItems.filter((m) =>
        m.key.toLowerCase().includes(q)
        || m.value.toLowerCase().includes(q)
        || m.category.toLowerCase().includes(q))
    : state.memoryItems;
  if (visible.length === 0) {
    return `<div class="row"><small class="empty">No memories match “${esc(state.memFilter.trim())}”.</small></div>`;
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
      <button class="btn btn-small btn-danger-ghost" type="button" data-mem-delete="${esc(m.id)}" ${state.socket ? "" : "disabled"}>Delete</button>
    </div>
  </div>`).join("");
}

export function saveMemoryEditor(): void {
  if (!state.memEditor) return;
  if (!state.socket) {
    state.memNotice = { ok: false, message: "Start the assistant before saving memories." };
    requestRender();
    return;
  }
  const key = state.memEditor.key.trim();
  const value = state.memEditor.value.trim();
  if (!key) {
    state.memNotice = { ok: false, message: "Please enter a key or alias before saving." };
    requestRender();
    (document.getElementById("mem-ed-key") as HTMLInputElement | null)?.focus();
    return;
  }
  if (!value) {
    state.memNotice = { ok: false, message: "Please enter a value before saving." };
    requestRender();
    (document.getElementById("mem-ed-value") as HTMLInputElement | null)?.focus();
    return;
  }
  send({
    type: "save_memory",
    id: state.memEditor.id ?? "",
    key,
    value,
    category: state.memEditor.category || "general",
  });
  state.memEditor = null;
  requestRender();
}

export const memoryPage: SettingsPageModule = {
  page: {
    id: "memory",
    title: "Memory",
    blurb: "Personal facts, preferences, and aliases Alpha remembers.",
    tint: "#34c759",
    icon: iconSvg(Brain),
    groups: [
      {
        title: "Personal memory",
        note: "Say “remember that…” or “forget…” anytime, or manage entries directly here.",
        fields: [{ kind: "custom", id: "memory-controls" }],
      },
      {
        title: "Saved facts & aliases",
        note: "Stored locally in ~/.deskai/memory.json (up to 100 entries). Injected as untrusted reference data so your preferences and aliases stay available without breaking prompt caching.",
        fields: [{ kind: "custom", id: "memory-list" }],
      },
    ],
  },

  renderCustom(id) {
    if (id === "memory-controls") {
      const notice = state.memNotice
        ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.memNotice.ok ? "ok" : "bad"}">${state.memNotice.ok ? CHECK : CROSS}</span><span>${esc(state.memNotice.message)}</span></div></div>`
        : "";
      const toolbar = `<div class="row">
        ${labelHtml("Facts & aliases", "Add personal paths, preferences, contacts, or shortcuts Alpha should remember.")}
        <div class="row-control">
          <button class="btn btn-small btn-primary" type="button" data-action="mem-new">Add Fact</button>
          <button class="btn btn-small" type="button" data-action="refresh-memory" ${state.socket ? "" : "disabled"}>Refresh</button>
        </div>
      </div>`;
      const editorHtml = state.memEditor ? renderMemoryEditor(state.memEditor) : "";
      return `${toolbar}${notice}${editorHtml}`;
    }
    if (id === "memory-list") {
      const countLabel = state.memoryItems === null
        ? (state.socket ? "Loading…" : "Start the assistant to view saved memories")
        : `${state.memoryItems.length} of 100 ${state.memoryItems.length === 1 ? "entry" : "entries"}`;
      const filterBar = `<div class="row mem-filter-row">
        <input class="field" id="mem-filter" value="${esc(state.memFilter)}" placeholder="Filter by key, value, or category…" style="flex:1;width:auto" spellcheck="false">
        <small class="empty">${esc(countLabel)}</small>
      </div>`;
      return `${filterBar}<div id="mem-rows">${renderMemoryRows()}</div>`;
    }
    return undefined;
  },

  onEnter() {
    requestMemory();
  },

  onInput(el) {
    if (el.id === "mem-filter") {
      state.memFilter = el.value;
      const rowsEl = document.getElementById("mem-rows");
      if (rowsEl) rowsEl.innerHTML = renderMemoryRows();
      return true;
    }
    if (state.memEditor) {
      const memField = el.dataset.memField as keyof Pick<MemoryEditorState, "key" | "value" | "category"> | undefined;
      if (memField) {
        state.memEditor[memField] = el.value;
        return true;
      }
    }
    return false;
  },

  onClick(t) {
    const memEdit = t.closest<HTMLButtonElement>("[data-mem-edit]");
    if (memEdit) {
      const id = memEdit.dataset.memEdit!;
      const item = state.memoryItems?.find((m) => m.id === id);
      if (item) {
        state.memEditor = { mode: "edit", id: item.id, key: item.key, value: item.value, category: item.category };
        state.memNotice = null;
        requestRender();
        (document.getElementById("mem-ed-key") as HTMLInputElement | null)?.focus();
      }
      return true;
    }
    const memDelete = t.closest<HTMLButtonElement>("[data-mem-delete]");
    if (memDelete) {
      const id = memDelete.dataset.memDelete!;
      const item = state.memoryItems?.find((m) => m.id === id);
      if (confirm(`Delete memory “${item?.key ?? id}”?`)) {
        send({ type: "delete_memory", id });
      }
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "refresh-memory") {
      requestMemory();
      return true;
    }
    if (action === "mem-new") {
      state.memEditor = { mode: "create", id: null, key: "", value: "", category: "general" };
      state.memNotice = null;
      requestRender();
      (document.getElementById("mem-ed-key") as HTMLInputElement | null)?.focus();
      return true;
    }
    if (action === "mem-ed-cancel") {
      state.memEditor = null;
      requestRender();
      return true;
    }
    if (action === "mem-ed-save" && state.memEditor) {
      saveMemoryEditor();
      return true;
    }
    return false;
  },

  onKeydown(e) {
    const id = (e.target as HTMLElement).id;
    if (e.key === "Enter" && (id === "mem-ed-key" || id === "mem-ed-value")) {
      e.preventDefault();
      saveMemoryEditor();
      return true;
    }
    return false;
  },
};

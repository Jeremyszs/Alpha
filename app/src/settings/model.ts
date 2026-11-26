import { iconSvg, Sparkles } from "../icons";
import { requestEndpoints, requestModels, requestProviders, send } from "./bus";
import {
  call,
  CHECK,
  CROSS,
  type EndpointEditorState,
  esc,
  EYE,
  inTauri,
  labelHtml,
  type ProbeResults,
  requestRender,
  set,
  type SettingsPageModule,
  state,
  updateSavebar,
} from "./state";

export function renderProbeChecks(res: ProbeResults | "running", runningText: string): string {
  if (res === "running") {
    return `<div class="check"><span class="spinner"></span><small>${esc(runningText)}</small></div>`;
  }
  return Object.entries(res)
    .map(([name, r]) => `<div class="check">
      <span class="badge ${r.ok ? "ok" : "bad"}">${r.ok ? CHECK : CROSS}</span><b>${esc(name[0].toUpperCase() + name.slice(1))}</b><small>${esc(r.detail)}</small></div>`)
    .join("");
}

export function detectedCapabilities(res: ProbeResults | "running" | null | undefined): {
  toolMode: "native" | "json";
  vision: "1" | "0";
  diffLabels: string[];
} | null {
  if (!res || res === "running") return null;
  if (res.model && !res.model.ok) return null;
  const toolRes = res["tool calling"];
  const visionRes = res.vision;
  const toolTested = !!toolRes && !String(toolRes.detail || "").toLowerCase().startsWith("skipped");
  const visionTested = !!visionRes && !String(visionRes.detail || "").toLowerCase().startsWith("skipped");
  if (!toolTested && !visionTested) return null;

  const curToolMode: "native" | "json" = (state.values.DESKAI_TOOL_MODE ?? "native") === "json" ? "json" : "native";
  const curVision: "1" | "0" = (state.values.DESKAI_VISION ?? "1") !== "0" && (state.values.DESKAI_VISION ?? "1") !== "" ? "1" : "0";
  const toolMode: "native" | "json" = toolTested ? (toolRes!.ok ? "native" : "json") : curToolMode;
  const vision: "1" | "0" = visionTested ? (visionRes!.ok ? "1" : "0") : curVision;

  const diffLabels: string[] = [];
  if (toolMode !== curToolMode) {
    diffLabels.push(`Actions: ${toolMode === "native" ? "Tool calls" : "JSON text"}`);
  }
  if (vision !== curVision) {
    diffLabels.push(`Vision: ${vision === "1" ? "On" : "Off"}`);
  }
  if (diffLabels.length === 0) return null;
  return { toolMode, vision, diffLabels };
}

export function renderProbeApplyRow(res: ProbeResults | "running" | null | undefined, targetId: string): string {
  const caps = detectedCapabilities(res);
  if (!caps) return "";
  return `<div class="probe-apply-row">
    <span>Detected: ${esc(caps.diffLabels.join(" · "))}</span>
    <button class="btn btn-small" type="button" data-apply-caps="${esc(targetId)}" ${!state.socket ? "disabled" : ""}>Apply detected capabilities</button>
  </div>`;
}

function renderModelPresets(): string {
  const norm = (u: string) => u.trim().replace(/\/+$/, "").toLowerCase();
  const curUrl = norm(state.values.DESKAI_BASE_URL ?? "");
  const cloudPresets = state.modelPresets.filter((p) => !p.local);
  const presetButtons = cloudPresets.map((p) => {
    const active = curUrl === norm(p.base_url);
    return `<button class="btn btn-small preset-chip${active ? " active" : ""}" type="button" data-preset="${esc(p.id)}">${esc(p.name)}</button>`;
  }).join("");

  const locals = state.localProviders ?? state.modelPresets
    .filter((p) => p.local)
    .map((p) => ({ id: p.id, name: p.name, base_url: p.base_url, available: false, models: [], error: "" }));

  const localRows = locals.map((loc) => {
    const active = curUrl === norm(loc.base_url);
    const badgeState = state.detectingProviders ? "silent" : loc.available ? "live" : "silent";
    const badgeText = state.detectingProviders
      ? "Checking…"
      : loc.available
        ? `${loc.models.length} ${loc.models.length === 1 ? "model" : "models"}`
        : state.localProviders === null
          ? "Not checked"
          : "Not running";
    return `<button class="local-server-btn${active ? " active" : ""}" type="button" data-local-provider="${esc(loc.id)}" title="${esc(loc.base_url)}">
      <span class="local-server-name">${esc(loc.name)}</span>
      <span class="mic-state" data-state="${badgeState}">${esc(badgeText)}</span>
    </button>`;
  }).join("");

  return `<div class="row stack">
      <div class="row-label"><span>Cloud providers</span><small>One-click endpoint &amp; default model presets</small></div>
      <div class="preset-grid">${presetButtons}</div>
    </div>
    <div class="row stack">
      <div class="folder">
        ${labelHtml("Local servers", "Ollama (11434) and LM Studio (1234)")}
        <button class="btn btn-small" type="button" data-action="detect-providers" ${state.detectingProviders || !state.socket ? "disabled" : ""}>${state.detectingProviders ? "Detecting…" : "Detect"}</button>
      </div>
      <div class="local-server-grid">${localRows}</div>
    </div>`;
}

function renderModelSelector(): string {
  const curModel = state.values.DESKAI_MODEL ?? "";
  const hasFetched = state.fetchedModels.length > 0;
  const opts = hasFetched
    ? [
        `<option value="" ${!state.fetchedModels.includes(curModel) ? "selected" : ""}>${curModel && !state.fetchedModels.includes(curModel) ? `Custom: ${curModel}` : "Choose a fetched model…"}</option>`,
        ...state.fetchedModels.map((m) => `<option value="${esc(m)}" ${m === curModel ? "selected" : ""}>${esc(m)}</option>`),
      ].join("")
    : `<option value="">Click Fetch Models to load /v1/models</option>`;
  const notice = state.modelsNotice
    ? `<small class="model-fetch-note ${state.modelsNotice.ok ? "ok" : "bad"}">${esc(state.modelsNotice.message)}</small>`
    : "";
  return `<div class="row stack">
    <div class="folder">
      ${labelHtml("Model", "Pick from /v1/models or enter a model ID manually")}
      <button class="btn btn-small" type="button" data-action="list-models" ${state.modelsLoading || !state.socket ? "disabled" : ""}>${state.modelsLoading ? "Fetching…" : "Fetch Models"}</button>
    </div>
    <div class="model-picker-controls">
      <select class="select" id="model-picker" ${hasFetched ? "" : "disabled"} aria-label="Available models">${opts}</select>
      <input class="field" data-key="DESKAI_MODEL" value="${esc(curModel)}" placeholder="model-id" spellcheck="false" autocomplete="off">
    </div>
    ${notice}
  </div>`;
}

function renderSavedEndpoints(): string {
  const norm = (u: string) => u.trim().replace(/\/+$/, "").toLowerCase();
  const curUrl = norm(state.values.DESKAI_BASE_URL ?? "");
  const curModel = (state.values.DESKAI_MODEL ?? "").trim();
  const items = state.savedEndpoints ?? [];
  const subtitle = state.savedEndpoints === null
    ? (state.socket ? "Loading saved endpoints…" : "Start the assistant to manage saved endpoints")
    : items.length === 0
      ? "No custom endpoints saved yet"
      : `${items.length} saved ${items.length === 1 ? "endpoint" : "endpoints"}`;

  const notice = state.endpointNotice
    ? `<div class="row"><div class="activity-notice" style="flex:1"><span class="badge ${state.endpointNotice.ok ? "ok" : "bad"}">${state.endpointNotice.ok ? CHECK : CROSS}</span><span>${esc(state.endpointNotice.message)}</span></div></div>`
    : "";

  const header = `<div class="row">
    ${labelHtml("Custom endpoints", subtitle)}
    <div class="row-control">
      <button class="btn btn-small" type="button" data-action="ep-save-current" ${state.socket ? "" : "disabled"}>Save Current</button>
      <button class="btn btn-small btn-primary" type="button" data-action="ep-new" ${state.socket ? "" : "disabled"}>New Endpoint</button>
    </div>
  </div>`;

  const ed = state.endpointEditor;
  const editorHtml = ed
    ? `<div class="row stack profile-editor">
        <div class="wf-ed-head"><strong>${ed.mode === "create" ? "Save Custom Endpoint" : `Edit Endpoint: ${esc(ed.name)}`}</strong></div>
        <div class="profile-ed-grid">
          <input class="field" id="ep-ed-name" data-ep-field="name" value="${esc(ed.name)}" placeholder="Name (e.g. OpenRouter Sonnet, Local Qwen)" spellcheck="false" autocomplete="off">
          <input class="field" id="ep-ed-model" data-ep-field="model" value="${esc(ed.model)}" placeholder="Model ID (e.g. gpt-4.1-mini)" spellcheck="false" autocomplete="off">
          <input class="field" id="ep-ed-url" data-ep-field="base_url" value="${esc(ed.base_url)}" placeholder="Endpoint URL (https://api.example.com/v1)" spellcheck="false" autocomplete="off">
          <div class="row-control secret" style="width:100%">
            <input class="field" id="ep-ed-key" type="password" data-ep-field="api_key" value="${esc(ed.api_key)}" placeholder="${esc(ed.mode === "edit" && ed.hasExistingKey ? `Saved (${ed.apiKeyMasked}) — leave blank to keep` : "API key (optional for local)")}" spellcheck="false" autocomplete="new-password" style="width:100%">
            <button class="reveal" type="button" data-reveal aria-label="Show API key">${EYE}</button>
          </div>
          <input class="field" id="ep-ed-in-cost" data-ep-field="inputCost" value="${esc(ed.inputCost)}" placeholder="Input $/1M tokens (optional)" spellcheck="false" inputmode="decimal">
          <input class="field" id="ep-ed-out-cost" data-ep-field="outputCost" value="${esc(ed.outputCost)}" placeholder="Output $/1M tokens (optional)" spellcheck="false" inputmode="decimal">
        </div>
        <div class="wf-ed-actions">
          <button class="btn btn-small" type="button" data-action="ep-ed-cancel">Cancel</button>
          <button class="btn btn-small btn-primary" type="button" data-action="ep-ed-save" ${state.socket ? "" : "disabled"}>Save Endpoint</button>
        </div>
      </div>`
    : "";

  const cards = items.length > 0
    ? `<div class="row stack"><div class="profile-list">${items.map((ep) => {
        const isMatch = curUrl === norm(ep.base_url) && curModel === ep.model.trim();
        const epProbe = state.endpointProbes[ep.id];
        const isTesting = epProbe === "running";
        const costChip = (ep.input_cost_per_1m != null || ep.output_cost_per_1m != null)
          ? `$${ep.input_cost_per_1m ?? 0}/$${ep.output_cost_per_1m ?? 0} per 1M`
          : "";
        const chips = [
          `model: ${ep.model}`,
          ep.base_url.replace(/^https?:\/\//, "").slice(0, 42),
          ep.has_api_key ? `key: ${ep.api_key_masked || "saved"}` : "no API key",
          costChip,
        ].filter(Boolean);
        const checksHtml = epProbe
          ? `<div class="checks endpoint-checks">${renderProbeChecks(epProbe, `Testing ${ep.model}…`)}${renderProbeApplyRow(epProbe, ep.id)}</div>`
          : "";
        return `<div class="profile-card endpoint-card" data-active="${isMatch}">
          <div class="endpoint-card-top">
            <div class="profile-card-main">
              <div class="profile-card-head">
                <span class="profile-card-name">${esc(ep.name)}</span>
                ${isMatch ? `<span class="mic-state" data-state="live">Selected</span>` : ""}
              </div>
              <div class="profile-card-meta">${chips.map((c) => `<span class="profile-chip">${esc(c)}</span>`).join("")}</div>
            </div>
            <div class="profile-card-actions">
              <button class="btn btn-small" type="button" data-endpoint-use="${esc(ep.id)}" ${state.socket ? "" : "disabled"}>Use</button>
              <button class="btn btn-small" type="button" data-endpoint-test="${esc(ep.id)}" ${isTesting || !state.socket ? "disabled" : ""}>${isTesting ? "Testing…" : "Test"}</button>
              <button class="btn btn-small" type="button" data-endpoint-edit="${esc(ep.id)}" ${state.socket ? "" : "disabled"}>Edit</button>
              <button class="btn btn-small btn-danger-ghost" type="button" data-endpoint-delete="${esc(ep.id)}" ${state.socket ? "" : "disabled"}>Delete</button>
            </div>
          </div>
          ${checksHtml}
        </div>`;
      }).join("")}</div></div>`
    : "";

  return `${header}${notice}${editorHtml}${cards}`;
}

export const modelPage: SettingsPageModule = {
  page: {
    id: "model",
    title: "Model",
    blurb: "The AI that understands you and decides what to do.",
    tint: "#af52de",
    icon: iconSvg(Sparkles),
    groups: [
      {
        title: "Presets",
        note: "Pick a cloud provider or a detected local server to fill the endpoint automatically.",
        fields: [{ kind: "custom", id: "model-presets" }],
      },
      {
        title: "Saved endpoints",
        note: "Save custom endpoint, API key, and model ID combinations to switch between or test individually. API keys are encrypted locally on Windows.",
        fields: [{ kind: "custom", id: "saved-endpoints" }],
      },
      {
        title: "Connection",
        note: "Any OpenAI-compatible endpoint works. Fetch live models from /v1/models or type any model ID manually.",
        fields: [
          { kind: "text", key: "DESKAI_BASE_URL", label: "Endpoint", placeholder: "https://api.example.com/v1" },
          { kind: "secret", key: "DESKAI_API_KEY", label: "API key", placeholder: "Required for cloud endpoints" },
          { kind: "custom", id: "model-selector" },
          { kind: "custom", id: "probe" },
        ],
      },
      {
        title: "Capabilities",
        fields: [
          { kind: "toggle", key: "DESKAI_VISION", label: "Can see the screen", hint: "Turn off if the model can't read images" },
          { kind: "segmented", key: "DESKAI_TOOL_MODE", label: "Actions", hint: "How the model asks to act", options: [["native", "Tool calls"], ["json", "JSON text"]] },
          { kind: "custom", id: "fallback-endpoint" },
          { kind: "custom", id: "vision-routing" },
          { kind: "select", key: "DESKAI_CONTEXT_LIMIT", label: "Context budget", hint: "Older turns auto-compact into a summary above 60% or 20 turns", options: [["16000", "16k tokens"], ["32000", "32k tokens (default)"], ["64000", "64k tokens"], ["128000", "128k tokens"]] },
          { kind: "slider", key: "DESKAI_MODEL_TIMEOUT", label: "Give up after", hint: "Waiting for the first word, before one retry", min: 5, max: 60, step: 1, unit: "s" },
        ],
      },
    ],
  },

  renderCustom(id) {
    if (id === "model-presets") return renderModelPresets();
    if (id === "model-selector") return renderModelSelector();
    if (id === "saved-endpoints") return renderSavedEndpoints();
    if (id === "probe") {
      const curModel = (state.values.DESKAI_MODEL ?? "").trim();
      const checks = state.probe
        ? renderProbeChecks(state.probe, curModel ? `Testing ${curModel}…` : "Testing endpoint and model…")
        : "";
      const applyRow = renderProbeApplyRow(state.probe, "connection");
      const sub = state.probeTargetLabel
        ? state.probeTargetLabel
        : "Tests the endpoint, API key, and model ID entered above";
      return `<div class="row stack"><div class="folder">${labelHtml("Test connection", sub)}
          <button class="btn btn-small" type="button" data-action="probe" ${state.probe === "running" || !state.socket ? "disabled" : ""}>${state.probe === "running" ? "Testing…" : "Test"}</button></div>
          ${checks ? `<div class="checks">${checks}${applyRow}</div>` : ""}</div>`;
    }
    if (id === "fallback-endpoint") {
      const curFb = (state.values.DESKAI_FALLBACK_ENDPOINT_ID ?? "").trim();
      const eps = state.savedEndpoints ?? [];
      const opts = [
        `<option value="" ${!curFb ? "selected" : ""}>None (no automatic fallback)</option>`,
        ...eps.map((ep) => `<option value="${esc(ep.id)}" ${ep.id === curFb ? "selected" : ""}>${esc(ep.name)} (${esc(ep.model)})</option>`),
      ];
      if (curFb && !eps.some((ep) => ep.id === curFb)) {
        opts.push(`<option value="${esc(curFb)}" selected>${esc(curFb)} (missing)</option>`);
      }
      return `<div class="row">${labelHtml("Fallback endpoint", "Used automatically if the primary model times out or returns 429 / 5xx")}<div class="row-control">
        <select class="select" data-key="DESKAI_FALLBACK_ENDPOINT_ID">${opts.join("")}</select></div></div>`;
    }
    if (id === "vision-routing") {
      const curVeid = (state.values.DESKAI_VISION_ENDPOINT_ID ?? "").trim();
      const curVmodel = (state.values.DESKAI_VISION_MODEL ?? "").trim();
      const eps = state.savedEndpoints ?? [];
      const opts = [
        `<option value="" ${!curVeid ? "selected" : ""}>Same as primary model</option>`,
        ...eps.map((ep) => `<option value="${esc(ep.id)}" ${ep.id === curVeid ? "selected" : ""}>${esc(ep.name)} (${esc(ep.model)})</option>`),
      ];
      if (curVeid && !eps.some((ep) => ep.id === curVeid)) {
        opts.push(`<option value="${esc(curVeid)}" selected>${esc(curVeid)} (missing)</option>`);
      }
      return `<div class="row stack">
        <div class="folder">
          ${labelHtml("Vision & complex tasks", "Optional stronger endpoint or model ID for screenshots and multi-step turns")}
          <select class="select" data-key="DESKAI_VISION_ENDPOINT_ID" aria-label="Vision and heavy endpoint">${opts.join("")}</select>
        </div>
        ${!curVeid ? `<input class="field" data-key="DESKAI_VISION_MODEL" value="${esc(curVmodel)}" placeholder="Custom vision model ID on primary endpoint (optional)" spellcheck="false" autocomplete="off" style="width:100%">` : ""}
      </div>`;
    }
    return undefined;
  },

  onEnter() {
    if (state.localProviders === null) requestProviders();
    if (state.savedEndpoints === null) requestEndpoints();
  },

  onInput(el) {
    if (el.id === "model-picker") {
      if (el.value) set("DESKAI_MODEL", el.value, true);
      return true;
    }
    if (state.endpointEditor) {
      const epField = el.dataset.epField as keyof Pick<EndpointEditorState, "name" | "base_url" | "api_key" | "model" | "inputCost" | "outputCost"> | undefined;
      if (epField) {
        state.endpointEditor[epField] = el.value;
        return true;
      }
    }
    return false;
  },

  onClick(t) {
    const presetBtn = t.closest<HTMLButtonElement>("[data-preset]");
    if (presetBtn) {
      const preset = state.modelPresets.find((p) => p.id === presetBtn.dataset.preset);
      if (preset) {
        const defaultSet = new Set(state.modelPresets.map((p) => p.default_model).filter(Boolean));
        const curModel = (state.values.DESKAI_MODEL ?? "").trim();
        state.values.DESKAI_BASE_URL = preset.base_url;
        if (preset.default_model && (!curModel || defaultSet.has(curModel))) {
          state.values.DESKAI_MODEL = preset.default_model;
        }
        state.fetchedModels = [];
        state.modelsNotice = null;
        updateSavebar();
        requestRender();
        if (state.socket && (!preset.requires_key || (state.values.DESKAI_API_KEY ?? "").trim())) {
          requestModels();
        }
      }
      return true;
    }
    const localBtn = t.closest<HTMLButtonElement>("[data-local-provider]");
    if (localBtn) {
      const pid = localBtn.dataset.localProvider!;
      const loc = state.localProviders?.find((l) => l.id === pid);
      const preset = state.modelPresets.find((p) => p.id === pid);
      const baseUrl = loc?.base_url ?? preset?.base_url ?? "";
      if (baseUrl) {
        state.values.DESKAI_BASE_URL = baseUrl;
        state.fetchedModels = loc?.models ? [...loc.models] : [];
        if (state.fetchedModels.length > 0) {
          if (!state.fetchedModels.includes((state.values.DESKAI_MODEL ?? "").trim())) {
            state.values.DESKAI_MODEL = state.fetchedModels[0];
          }
          state.modelsNotice = { ok: true, message: `${state.fetchedModels.length} local ${state.fetchedModels.length === 1 ? "model" : "models"} found on ${loc?.name ?? pid}.` };
        } else {
          state.modelsNotice = null;
        }
        updateSavebar();
        requestRender();
        if (state.socket && state.fetchedModels.length === 0) {
          requestModels();
        }
      }
      return true;
    }
    const epUse = t.closest<HTMLButtonElement>("[data-endpoint-use]");
    if (epUse) {
      const eid = epUse.dataset.endpointUse!;
      state.endpointNotice = null;
      send({ type: "use_endpoint", id: eid });
      return true;
    }
    const epTest = t.closest<HTMLButtonElement>("[data-endpoint-test]");
    if (epTest) {
      const eid = epTest.dataset.endpointTest!;
      state.endpointProbes[eid] = "running";
      send({ type: "probe", endpoint_id: eid });
      requestRender();
      return true;
    }
    const epEdit = t.closest<HTMLButtonElement>("[data-endpoint-edit]");
    if (epEdit) {
      const eid = epEdit.dataset.endpointEdit!;
      const item = state.savedEndpoints?.find((ep) => ep.id === eid);
      if (item) {
        state.endpointEditor = {
          mode: "edit",
          oldId: item.id,
          name: item.name,
          base_url: item.base_url,
          api_key: "",
          hasExistingKey: item.has_api_key,
          apiKeyMasked: item.api_key_masked,
          model: item.model,
          inputCost: item.input_cost_per_1m != null ? String(item.input_cost_per_1m) : "",
          outputCost: item.output_cost_per_1m != null ? String(item.output_cost_per_1m) : "",
        };
        state.endpointNotice = null;
        requestRender();
        (document.getElementById("ep-ed-name") as HTMLInputElement | null)?.focus();
      }
      return true;
    }
    const applyCapsBtn = t.closest<HTMLButtonElement>("[data-apply-caps]");
    if (applyCapsBtn) {
      const targetId = applyCapsBtn.dataset.applyCaps || "";
      const res = targetId === "connection" ? state.probe : state.endpointProbes[targetId];
      const caps = detectedCapabilities(res);
      if (caps) {
        state.values.DESKAI_TOOL_MODE = caps.toolMode;
        state.values.DESKAI_VISION = caps.vision;
        if (inTauri) {
          void call("settings_save", {
            values: {
              DESKAI_TOOL_MODE: caps.toolMode,
              DESKAI_VISION: caps.vision,
            },
          }).then(() => {
            state.saved.DESKAI_TOOL_MODE = caps.toolMode;
            state.saved.DESKAI_VISION = caps.vision;
            updateSavebar();
          }).catch(() => undefined);
        } else {
          state.saved.DESKAI_TOOL_MODE = caps.toolMode;
          state.saved.DESKAI_VISION = caps.vision;
        }
        if (state.socket) {
          send({
            type: "set_model_live",
            vision: caps.vision === "1",
            tool_mode: caps.toolMode,
          });
        }
        if (targetId === "connection") {
          state.probeTargetLabel = `Applied ${caps.diffLabels.join(" · ")}`;
        } else {
          state.endpointNotice = { ok: true, message: `Applied detected capabilities (${caps.diffLabels.join(" · ")}).` };
        }
        updateSavebar();
        requestRender();
      }
      return true;
    }
    const epDelete = t.closest<HTMLButtonElement>("[data-endpoint-delete]");
    if (epDelete) {
      const eid = epDelete.dataset.endpointDelete!;
      const item = state.savedEndpoints?.find((ep) => ep.id === eid);
      if (confirm(`Delete saved endpoint “${item?.name ?? eid}”?`)) {
        state.endpointNotice = null;
        delete state.endpointProbes[eid];
        send({ type: "delete_endpoint", id: eid });
      }
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "detect-providers") {
      requestProviders();
      return true;
    }
    if (action === "list-models") {
      requestModels();
      return true;
    }
    if (action === "ep-save-current") {
      const curUrl = (state.values.DESKAI_BASE_URL ?? "").trim();
      const curKey = (state.values.DESKAI_API_KEY ?? "").trim();
      const curModel = (state.values.DESKAI_MODEL ?? "").trim();
      let suggestedName = curModel;
      if (!suggestedName && curUrl) {
        try {
          suggestedName = new URL(curUrl).hostname;
        } catch {
          suggestedName = "Custom Endpoint";
        }
      }
      state.endpointEditor = {
        mode: "create",
        oldId: null,
        name: suggestedName,
        base_url: curUrl,
        api_key: curKey,
        hasExistingKey: false,
        apiKeyMasked: "",
        model: curModel,
        inputCost: "",
        outputCost: "",
      };
      state.endpointNotice = null;
      requestRender();
      (document.getElementById("ep-ed-name") as HTMLInputElement | null)?.focus();
      return true;
    }
    if (action === "ep-new") {
      state.endpointEditor = {
        mode: "create",
        oldId: null,
        name: "",
        base_url: "",
        api_key: "",
        hasExistingKey: false,
        apiKeyMasked: "",
        model: "",
        inputCost: "",
        outputCost: "",
      };
      state.endpointNotice = null;
      requestRender();
      (document.getElementById("ep-ed-name") as HTMLInputElement | null)?.focus();
      return true;
    }
    if (action === "ep-ed-cancel") {
      state.endpointEditor = null;
      requestRender();
      return true;
    }
    if (action === "ep-ed-save" && state.endpointEditor) {
      const cleanName = state.endpointEditor.name.trim();
      const cleanUrl = state.endpointEditor.base_url.trim();
      const cleanModel = state.endpointEditor.model.trim();
      const cleanKey = state.endpointEditor.api_key.trim();
      if (!cleanName) {
        state.endpointNotice = { ok: false, message: "Please enter a name for this endpoint." };
        requestRender();
        (document.getElementById("ep-ed-name") as HTMLInputElement | null)?.focus();
        return true;
      }
      if (!cleanUrl) {
        state.endpointNotice = { ok: false, message: "Please enter an endpoint URL." };
        requestRender();
        (document.getElementById("ep-ed-url") as HTMLInputElement | null)?.focus();
        return true;
      }
      if (!cleanModel) {
        state.endpointNotice = { ok: false, message: "Please enter a model ID." };
        requestRender();
        (document.getElementById("ep-ed-model") as HTMLInputElement | null)?.focus();
        return true;
      }
      send({
        type: "save_endpoint",
        old_id: state.endpointEditor.oldId ?? "",
        endpoint: {
          name: cleanName,
          base_url: cleanUrl,
          api_key: cleanKey,
          keep_api_key: state.endpointEditor.mode === "edit" && state.endpointEditor.hasExistingKey && !cleanKey,
          model: cleanModel,
          input_cost_per_1m: state.endpointEditor.inputCost.trim() || null,
          output_cost_per_1m: state.endpointEditor.outputCost.trim() || null,
        },
      });
      state.endpointEditor = null;
      requestRender();
      return true;
    }
    if (action === "probe") {
      const curUrl = (state.values.DESKAI_BASE_URL ?? "").trim();
      const curKey = (state.values.DESKAI_API_KEY ?? "").trim();
      const curModel = (state.values.DESKAI_MODEL ?? "").trim();
      state.probe = "running";
      state.probeTargetLabel = curModel ? `Testing model: ${curModel}` : "";
      send({ type: "probe", base_url: curUrl, api_key: curKey, model: curModel });
      requestRender();
      return true;
    }
    return false;
  },
};

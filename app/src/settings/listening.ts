import { iconSvg, Mic } from "../icons";
import { requestMics, send } from "./bus";
import { CHECK, CROSS, esc, labelHtml, requestRender, type SettingsPageModule, state, STATE_NAMES } from "./state";

export const listeningPage: SettingsPageModule = {
  page: {
    id: "listening",
    title: "Listening",
    blurb: "Microphone and speech recognition.",
    tint: "#ff9500",
    icon: iconSvg(Mic),
    groups: [
      { title: "Microphone", fields: [{ kind: "custom", id: "mics" }] },
      {
        title: "Speech recognition",
        note: "Runs on your graphics card. Nothing you say leaves this PC unless cloud transcription is on.",
        fields: [
          { kind: "select", key: "DESKAI_STT_MODEL", label: "Model", options: [["large-v3-turbo", "Large v3 Turbo (best)"], ["distil-large-v3", "Distil Large v3"], ["medium", "Medium"], ["small", "Small (fastest)"]] },
          { kind: "select", key: "DESKAI_STT_LANGUAGE", label: "Language", options: [["en", "English"], ["id", "Bahasa Indonesia"], ["", "Detect automatically"]] },
          { kind: "area", key: "DESKAI_STT_VOCAB", label: "Words to expect", placeholder: "Names, apps or jargon it keeps getting wrong, separated by commas" },
        ],
      },
      { fields: [{ kind: "toggle", key: "DESKAI_STT_CLOUD", label: "Cloud transcription", hint: "Falls back to local recognition if the cloud fails" }] },
      {
        title: "Cloud transcription",
        when: (v) => v.DESKAI_STT_CLOUD !== "0",
        note: "An OpenAI-compatible /audio/transcriptions endpoint, such as gpt-4o-transcribe.",
        fields: [
          { kind: "text", key: "DESKAI_STT_BASE_URL", label: "Endpoint", placeholder: "https://api.example.com/v1" },
          { kind: "secret", key: "DESKAI_STT_API_KEY", label: "API key" },
          { kind: "text", key: "DESKAI_STT_CLOUD_MODEL", label: "Model", placeholder: "gpt-4o-transcribe" },
          { kind: "custom", id: "stt-probe" },
        ],
      },
    ],
  },

  renderCustom(id) {
    if (id === "mics") {
      const chosen = state.values.DESKAI_MIC ?? "";
      const opts = [`<option value="" ${chosen === "" ? "selected" : ""}>Windows default</option>`];
      let stateHtml = "";
      let matched = false;
      for (const m of state.mics ?? []) {
        const sel = !matched && chosen !== "" && m.match.toLowerCase().includes(chosen.toLowerCase());
        if (sel) matched = true;
        opts.push(`<option value="${esc(m.match)}" ${sel ? "selected" : ""}>${esc(m.name)}</option>`);
        if (sel) stateHtml = `<span class="mic-state" data-state="${m.state}">${esc(STATE_NAMES[m.state] ?? m.state)}</span>`;
      }
      if (chosen && state.mics && !stateHtml) opts.push(`<option value="${esc(chosen)}" selected>${esc(chosen)}</option>`);
      const list = state.mics === null
        ? `<small class="empty">${state.socket ? "Checking microphones…" : "Start the assistant to list microphones."}</small>`
        : state.mics.map((m) => `<div class="folder"><span class="mic-name">${esc(m.name)}</span><span class="mic-state" data-state="${m.state}">${esc(STATE_NAMES[m.state] ?? m.state)}</span></div>`).join("");
      return `<div class="row">${labelHtml("Input", "Speak while checking: a working mic shows Live")}<div class="row-control">${stateHtml}
          <select class="select" data-key="DESKAI_MIC">${opts.join("")}</select></div></div>
        <div class="row stack"><div class="folder">${labelHtml("All microphones")}<button class="btn btn-small" type="button" data-action="mics" ${state.socket ? "" : "disabled"}>Check Again</button></div>${list}</div>`;
    }
    if (id === "stt-probe") {
      const status = state.sttProbe === "running"
        ? `<div class="checks"><div class="check"><span class="spinner"></span><small>Testing Cloud STT endpoint and model…</small></div></div>`
        : state.sttProbe
          ? `<div class="checks"><div class="check"><span class="badge ${state.sttProbe.ok ? "ok" : "bad"}">${state.sttProbe.ok ? CHECK : CROSS}</span><b>Cloud STT</b><small>${esc(state.sttProbe.detail)}</small></div></div>`
          : "";
      return `<div class="row stack"><div class="folder">${labelHtml("Test cloud transcription", "Verifies /audio/transcriptions endpoint, API key, and model ID")}
        <button class="btn btn-small" type="button" data-action="probe-stt" ${state.sttProbe === "running" || !state.socket ? "disabled" : ""}>${state.sttProbe === "running" ? "Testing…" : "Test"}</button></div>
        ${status}</div>`;
    }
    return undefined;
  },

  onEnter() {
    if (state.mics === null) requestMics();
  },

  onClick(t) {
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "probe-stt") {
      state.sttProbe = "running";
      send({
        type: "probe_stt",
        base_url: (state.values.DESKAI_STT_BASE_URL ?? "").trim(),
        api_key: (state.values.DESKAI_STT_API_KEY ?? "").trim(),
        model: (state.values.DESKAI_STT_CLOUD_MODEL ?? "").trim(),
      });
      requestRender();
      return true;
    }
    if (action === "mics") {
      requestMics();
      return true;
    }
    return false;
  },
};

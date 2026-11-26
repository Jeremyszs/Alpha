import { AudioLines, iconSvg } from "../icons";
import { send } from "./bus";
import { CHECK, CROSS, CUE_CHOICES, esc, labelHtml, requestRender, type SettingsPageModule, state } from "./state";

export const voicePage: SettingsPageModule = {
  page: {
    id: "voice",
    title: "Voice",
    blurb: "How the assistant sounds when it answers.",
    tint: "#ff2d55",
    icon: iconSvg(AudioLines),
    groups: [
      {
        fields: [
          { kind: "toggle", key: "DESKAI_TTS_CLOUD", label: "Cloud voice", hint: "Falls back to the local voice if the cloud fails" },
          { kind: "custom", id: "voicetest" },
        ],
      },
      {
        title: "Sound cues",
        note: "Lightweight earcons (<100ms) played on listening, confirmations, completion, errors, and panic. Minimal plays only confirmations, errors, and panic.",
        fields: [
          { kind: "segmented", key: "DESKAI_SOUND_CUES", label: "Earcons", options: [["subtle", "Subtle"], ["minimal", "Minimal"], ["off", "Off"]] },
          { kind: "slider", key: "DESKAI_SOUND_VOLUME", label: "Cue volume", min: 0, max: 1, step: 0.05 },
          { kind: "custom", id: "cuepreview" },
        ],
      },
      {
        title: "Cloud voice",
        when: (v) => v.DESKAI_TTS_CLOUD !== "0",
        note: "An OpenAI-compatible /audio/speech endpoint. Voice names depend on the model: OpenAI uses alloy or nova, Gemini uses Kore, Puck or Charon.",
        fields: [
          { kind: "text", key: "DESKAI_TTS_BASE_URL", label: "Endpoint", placeholder: "https://api.example.com/v1" },
          { kind: "secret", key: "DESKAI_TTS_API_KEY", label: "API key" },
          { kind: "text", key: "DESKAI_TTS_MODEL", label: "Model", placeholder: "tts-model-id" },
          { kind: "text", key: "DESKAI_TTS_VOICE", label: "Voice", short: true },
          { kind: "slider", key: "DESKAI_TTS_SPEED", label: "Speed", min: 0.7, max: 1.5, step: 0.05, unit: "×" },
          { kind: "segmented", key: "DESKAI_TTS_FORMAT", label: "Audio format", options: [["pcm", "PCM"], ["wav", "WAV"]] },
          { kind: "custom", id: "tts-probe" },
        ],
      },
      {
        title: "Local voice",
        fields: [
          { kind: "select", key: "DESKAI_TTS_ENGINE", label: "Engine", options: [["piper", "Piper (natural)"], ["sapi", "Windows voice"], ["none", "Silent"]] },
          { kind: "text", key: "DESKAI_PIPER_VOICE", label: "Piper voice", hint: "Downloaded on first use" },
        ],
      },
    ],
  },

  renderCustom(id) {
    if (id === "voicetest") {
      return `<div class="row">${labelHtml("Hear it", "Uses the applied settings")}<div class="row-control">
        <button class="btn btn-small" type="button" data-action="voice" ${state.socket ? "" : "disabled"}>Play Sample</button></div></div>`;
    }
    if (id === "cuepreview") {
      const opts = CUE_CHOICES.map(([val, name]) => `<option value="${esc(val)}" ${val === state.cuePreviewKind ? "selected" : ""}>${esc(name)}</option>`).join("");
      return `<div class="row">${labelHtml("Preview cue", "Plays at the volume selected above")}<div class="row-control">
        <select class="select cue-select" id="cue-preview-kind" aria-label="Cue to preview">${opts}</select>
        <button class="btn btn-small" type="button" data-action="preview-cue" ${state.socket ? "" : "disabled"}>Preview</button></div></div>`;
    }
    if (id === "tts-probe") {
      const status = state.ttsProbe === "running"
        ? `<div class="checks"><div class="check"><span class="spinner"></span><small>Testing Cloud TTS endpoint, model, and voice…</small></div></div>`
        : state.ttsProbe
          ? `<div class="checks"><div class="check"><span class="badge ${state.ttsProbe.ok ? "ok" : "bad"}">${state.ttsProbe.ok ? CHECK : CROSS}</span><b>Cloud TTS</b><small>${esc(state.ttsProbe.detail)}</small></div></div>`
          : "";
      return `<div class="row stack"><div class="folder">${labelHtml("Test cloud voice", "Verifies /audio/speech endpoint, API key, model, and voice ID")}
        <button class="btn btn-small" type="button" data-action="probe-tts" ${state.ttsProbe === "running" || !state.socket ? "disabled" : ""}>${state.ttsProbe === "running" ? "Testing…" : "Test"}</button></div>
        ${status}</div>`;
    }
    return undefined;
  },

  onInput(el) {
    if (el.id === "cue-preview-kind") {
      state.cuePreviewKind = el.value;
      return true;
    }
    return false;
  },

  onClick(t) {
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "preview-cue") {
      send({
        type: "preview_cue",
        cue: state.cuePreviewKind,
        volume: Number(state.values.DESKAI_SOUND_VOLUME ?? "0.35"),
        mode: state.values.DESKAI_SOUND_CUES ?? "subtle",
      });
      return true;
    }
    if (action === "probe-tts") {
      state.ttsProbe = "running";
      send({
        type: "probe_tts",
        base_url: (state.values.DESKAI_TTS_BASE_URL ?? "").trim(),
        api_key: (state.values.DESKAI_TTS_API_KEY ?? "").trim(),
        model: (state.values.DESKAI_TTS_MODEL ?? "").trim(),
        voice: (state.values.DESKAI_TTS_VOICE ?? "").trim(),
        format: (state.values.DESKAI_TTS_FORMAT ?? "pcm").trim(),
      });
      requestRender();
      return true;
    }
    if (action === "voice") {
      send({ type: "test_voice", text: `Hi, I'm ${state.values.DESKAI_AGENT_NAME || "Alpha"}. This is how I sound.` });
      return true;
    }
    return false;
  },
};

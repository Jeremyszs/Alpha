import assert from "node:assert/strict";
import test from "node:test";

import { handleBusMessage } from "../src/settings/bus";
import { formatHotkeyEvent } from "../src/settings/general";
import { buildMcpPayload, formatKvLines, parseKvLines } from "../src/settings/integrations";
import { detectedCapabilities } from "../src/settings/model";
import {
  captureFocusSnapshot,
  computeFocusSelector,
  dirty,
  dirtyKeys,
  esc,
  formatElapsed,
  onlyHotkeysDirty,
  onlyLiveDirty,
  registerRender,
  restoreFocusSnapshot,
  state,
} from "../src/settings/state";

// ------------------------------------------------------------------ focus & scroll preservation

test("computeFocusSelector builds stable selectors for IDs, fields, segmented buttons, and editors", () => {
  const makeEl = (tag: string, id: string, attrs: Record<string, string>) => ({
    id,
    tagName: tag,
    getAttribute: (name: string) => (name in attrs ? attrs[name] : null),
  });

  assert.equal(computeFocusSelector(makeEl("INPUT", "ep-ed-name", { "data-ep-field": "name" })), "#ep-ed-name");
  assert.equal(computeFocusSelector(makeEl("INPUT", "", { "data-key": "DESKAI_MODEL" })), 'input[data-key="DESKAI_MODEL"]');
  assert.equal(
    computeFocusSelector(makeEl("BUTTON", "", { "data-key": "DESKAI_TOOL_MODE", "data-value": "json" })),
    'button[data-key="DESKAI_TOOL_MODE"][data-value="json"]',
  );
  assert.equal(
    computeFocusSelector(makeEl("INPUT", "", { "data-wf-step-goal": "2" })),
    'input[data-wf-step-goal="2"]',
  );
  assert.equal(computeFocusSelector(makeEl("DIV", "", {})), null);
});

test("captureFocusSnapshot and restoreFocusSnapshot preserve focus, caret selection, and scroll positions", () => {
  class FakeInput {
    id: string;
    tagName = "INPUT";
    disabled = false;
    selectionStart: number | null;
    selectionEnd: number | null;
    selectionDirection: "forward" | "backward" | "none" | null;
    focused = false;
    focusOpts: unknown = null;
    attrs: Record<string, string>;

    constructor(id: string, attrs: Record<string, string>, start: number | null = null, end: number | null = null) {
      this.id = id;
      this.attrs = attrs;
      this.selectionStart = start;
      this.selectionEnd = end;
      this.selectionDirection = start !== null ? "forward" : null;
    }
    getAttribute(name: string) {
      return name in this.attrs ? this.attrs[name] : null;
    }
    focus(opts?: unknown) {
      this.focused = true;
      this.focusOpts = opts;
    }
    setSelectionRange(start: number, end: number, dir: "forward" | "backward" | "none") {
      this.selectionStart = start;
      this.selectionEnd = end;
      this.selectionDirection = dir;
    }
  }

  // Install minimal DOM globals for capture/restore
  const prevDoc = (globalThis as Record<string, unknown>).document;
  const prevHtmlInput = (globalThis as Record<string, unknown>).HTMLInputElement;
  const prevHtmlTextarea = (globalThis as Record<string, unknown>).HTMLTextAreaElement;

  try {
    (globalThis as Record<string, unknown>).HTMLInputElement = FakeInput;
    (globalThis as Record<string, unknown>).HTMLTextAreaElement = class {};

    const oldInput = new FakeInput("ep-ed-name", { "data-ep-field": "name" }, 3, 7);
    const oldChatLog = { id: "wf-chat-log", scrollTop: 145 };
    const oldRoot = {
      contains: (node: unknown) => node === oldInput,
      querySelectorAll: () => [oldChatLog],
    } as unknown as HTMLElement;
    const scrollContainer = { scrollTop: 320 } as unknown as HTMLElement;

    (globalThis as Record<string, unknown>).document = { activeElement: oldInput };

    const snap = captureFocusSnapshot(oldRoot, scrollContainer);
    assert.equal(snap.scrollTop, 320);
    assert.equal(snap.innerScrolls["wf-chat-log"], 145);
    assert.equal(snap.selector, "#ep-ed-name");
    assert.equal(snap.selectionStart, 3);
    assert.equal(snap.selectionEnd, 7);

    // Simulate DOM replacement resetting scrollTop to 0 and creating fresh elements
    scrollContainer.scrollTop = 0;
    const newInput = new FakeInput("ep-ed-name", { "data-ep-field": "name" }, 0, 0);
    const newChatLog = { id: "wf-chat-log", scrollTop: 0 };
    const newRoot = {
      querySelector: (sel: string) => {
        if (sel === "#ep-ed-name") return newInput;
        if (sel === "#wf-chat-log") return newChatLog;
        return null;
      },
    } as unknown as HTMLElement;

    const restored = restoreFocusSnapshot(newRoot, scrollContainer, snap);
    assert.equal(restored, true);
    assert.equal(scrollContainer.scrollTop, 320);
    assert.equal(newChatLog.scrollTop, 145);
    assert.equal(newInput.focused, true);
    assert.deepEqual(newInput.focusOpts, { preventScroll: true });
    assert.equal(newInput.selectionStart, 3);
    assert.equal(newInput.selectionEnd, 7);
    assert.equal(newInput.selectionDirection, "forward");

    // Disabled replacement should not be focused
    newInput.disabled = true;
    newInput.focused = false;
    assert.equal(restoreFocusSnapshot(newRoot, scrollContainer, snap), false);
    assert.equal(newInput.focused, false);
  } finally {
    (globalThis as Record<string, unknown>).document = prevDoc;
    (globalThis as Record<string, unknown>).HTMLInputElement = prevHtmlInput;
    (globalThis as Record<string, unknown>).HTMLTextAreaElement = prevHtmlTextarea;
  }
});

// ------------------------------------------------------------------ state helpers

test("dirtyKeys, onlyHotkeysDirty, and onlyLiveDirty classify settings changes accurately", () => {
  state.saved = { DESKAI_COMMAND_HOTKEY: "Ctrl+Alt+Space", DESKAI_MODEL: "gpt-4.1-mini", DESKAI_AGENT_NAME: "Deskai" };
  state.values = { ...state.saved };
  assert.equal(dirty(), false);
  assert.deepEqual(dirtyKeys(), []);

  state.values.DESKAI_COMMAND_HOTKEY = "Ctrl+Shift+Space";
  assert.equal(dirty(), true);
  assert.equal(onlyHotkeysDirty(), true);
  assert.equal(onlyLiveDirty(), true);

  state.values.DESKAI_MODEL = "claude-sonnet-4";
  assert.equal(onlyHotkeysDirty(), false);
  assert.equal(onlyLiveDirty(), true);

  state.values.DESKAI_AGENT_NAME = "Nova";
  assert.equal(onlyLiveDirty(), false);
});

test("formatElapsed and esc format values cleanly", () => {
  assert.equal(formatElapsed(0), "0s");
  assert.equal(formatElapsed(59), "59s");
  assert.equal(formatElapsed(125), "2m 5s");
  assert.equal(formatElapsed(3661), "1h 1m");
  assert.equal(esc('<script>"&\'</script>'), "&#60;script&#62;&#34;&#38;&#39;&#60;/script&#62;");
});

// ------------------------------------------------------------------ general, model, integrations helpers

test("formatHotkeyEvent canonicalizes key combinations and ignores bare modifiers", () => {
  assert.equal(formatHotkeyEvent({ key: "Control", ctrlKey: true, altKey: false, shiftKey: false, metaKey: false }), null);
  assert.equal(formatHotkeyEvent({ key: " ", code: "Space", ctrlKey: true, altKey: true, shiftKey: false, metaKey: false }), "Ctrl+Alt+Space");
  assert.equal(formatHotkeyEvent({ key: "k", ctrlKey: true, altKey: false, shiftKey: true, metaKey: false }), "Ctrl+Shift+K");
  assert.equal(formatHotkeyEvent({ key: "f9", ctrlKey: false, altKey: true, shiftKey: false, metaKey: false }), "Alt+F9");
});

test("detectedCapabilities computes diffs only when model succeeded and capabilities differ", () => {
  state.values.DESKAI_TOOL_MODE = "native";
  state.values.DESKAI_VISION = "1";

  assert.equal(detectedCapabilities("running"), null);
  assert.equal(detectedCapabilities({ model: { ok: false, detail: "404" }, vision: { ok: false, detail: "skipped" } }), null);

  const caps = detectedCapabilities({
    model: { ok: true, detail: "ok" },
    "tool calling": { ok: false, detail: "not supported" },
    vision: { ok: false, detail: "not supported" },
  });
  assert.deepEqual(caps, {
    toolMode: "json",
    vision: "0",
    diffLabels: ["Actions: JSON text", "Vision: Off"],
  });

  // Already matching -> null
  state.values.DESKAI_TOOL_MODE = "json";
  state.values.DESKAI_VISION = "0";
  assert.equal(
    detectedCapabilities({
      model: { ok: true, detail: "ok" },
      "tool calling": { ok: false, detail: "not supported" },
      vision: { ok: false, detail: "not supported" },
    }),
    null,
  );
});

test("parseKvLines, formatKvLines, and buildMcpPayload handle stdio and HTTP servers", () => {
  assert.deepEqual(parseKvLines("FOO=bar\nBAZ=1=2\n\n"), { FOO: "bar", BAZ: "1=2" });
  assert.deepEqual(parseKvLines("Authorization: Bearer abc\nX-Test=1", true), { Authorization: "Bearer abc", "X-Test": "1" });
  assert.equal(formatKvLines({ A: "1", B: "2" }, "="), "A=1\nB=2");

  const missingCmd = buildMcpPayload({
    mode: "create",
    oldName: null,
    name: "fs",
    transport: "stdio",
    enabled: true,
    command: "",
    argsText: "",
    envText: "",
    url: "",
    headersText: "",
    safeTools: [],
    probeResult: null,
  });
  assert.ok("error" in missingCmd);

  const validHttp = buildMcpPayload({
    mode: "create",
    oldName: null,
    name: "docs",
    transport: "http",
    enabled: true,
    command: "",
    argsText: "",
    envText: "",
    url: "https://mcp.example.com/mcp",
    headersText: "Authorization: Bearer tok",
    safeTools: ["search"],
    probeResult: null,
  });
  assert.ok("server" in validHttp);
  assert.equal(validHttp.name, "docs");
  assert.deepEqual(validHttp.server.headers, { Authorization: "Bearer tok" });
});

// ------------------------------------------------------------------ bus message dispatch

test("handleBusMessage updates state and only triggers render for the active page", () => {
  let renders = 0;
  registerRender(() => {
    renders += 1;
  });

  state.current = "general";
  handleBusMessage({ type: "endpoints", items: [{ id: "ep1", name: "Fast", base_url: "http://localhost:11434/v1", model: "qwen", has_api_key: false, api_key_masked: "" }] });
  assert.equal(state.savedEndpoints?.length, 1);
  assert.equal(renders, 1); // general renders on endpoints for profile editor dropdown

  handleBusMessage({ type: "tts_probe_result", ok: true, detail: "Audio OK" });
  assert.deepEqual(state.ttsProbe, { ok: true, detail: "Audio OK" });
  assert.equal(renders, 1); // voice is not active, so no unnecessary re-render

  state.current = "voice";
  handleBusMessage({ type: "tts_probe_result", ok: false, detail: "401" });
  assert.equal(renders, 2);

  state.current = "model";
  handleBusMessage({ type: "probe_result", endpoint_id: "ep1", results: { model: { ok: true, detail: "0.3s" } } });
  assert.deepEqual(state.endpointProbes.ep1, { model: { ok: true, detail: "0.3s" } });
  assert.equal(renders, 3);
});

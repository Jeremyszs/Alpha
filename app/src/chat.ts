import { applyTheme, deriveTheme } from "./color";
import { CornerDownLeft, iconSvg, Pin, Square, X } from "./icons";
import { createMascot, type MascotController } from "./mascot";
import { applyFont, applyUiTheme, DEFAULT_PREFS, initUiPrefs, parsePrefs, type UiPrefs } from "./ui-prefs";

type AgentState = "idle" | "listening" | "working" | "confirm" | "speaking";
type Decision = "yes" | "no" | "always";

type HistoryEntry = {
  id?: string;
  command?: string;
  summary?: string;
};

type Msg =
  | { type: "state"; state: AgentState; text?: string }
  | { type: "caption"; text: string; streaming?: boolean; final?: boolean }
  | { type: "progress"; step: number; total: number; label?: string }
  | { type: "confirm"; id?: string; question: string; always_target?: string }
  | { type: "profiles"; active?: string; active_name?: string }
  | { type: "history"; items?: HistoryEntry[] }
  | { type: "notification"; title?: string; body?: string };

const inTauri = "__TAURI_INTERNALS__" in window;

const chatEl = document.getElementById("chat") as HTMLElement;
const headEl = document.getElementById("head") as HTMLElement;
const chatMascotEl = document.getElementById("chat-mascot") as HTMLCanvasElement;
const modePill = document.getElementById("mode-pill") as HTMLSpanElement;
const stopBtn = document.getElementById("stop-btn") as HTMLButtonElement;
const pinBtn = document.getElementById("pin-btn") as HTMLButtonElement;
const closeBtn = document.getElementById("close-btn") as HTMLButtonElement;
const progressRail = document.getElementById("progress-rail") as HTMLDivElement;
const progressFill = document.getElementById("progress-fill") as HTMLDivElement;
const messagesEl = document.getElementById("messages") as HTMLElement;
const emptyEl = document.getElementById("empty") as HTMLDivElement;
const chipsEl = document.getElementById("chips") as HTMLDivElement;
const confirmBar = document.getElementById("confirm-bar") as HTMLDivElement;
const confirmQ = document.getElementById("confirm-q") as HTMLParagraphElement;
const confirmTarget = document.getElementById("confirm-target") as HTMLParagraphElement;
const confirmActions = document.getElementById("confirm-actions") as HTMLDivElement;
const form = document.getElementById("form") as HTMLFormElement;
const input = document.getElementById("input") as HTMLTextAreaElement;
const sendBtn = document.getElementById("send-btn") as HTMLButtonElement;

stopBtn.innerHTML = iconSvg(Square);
pinBtn.innerHTML = iconSvg(Pin);
closeBtn.innerHTML = iconSvg(X);
sendBtn.innerHTML = iconSvg(CornerDownLeft);

const mascot: MascotController = createMascot(chatMascotEl, {
  size: 28,
  shape: DEFAULT_PREFS.mascotShape,
  color: DEFAULT_PREFS.mascotColor,
  mood: "idle",
  interactive: true,
});

let socket: WebSocket | null = null;
let reconnectTimer: number | null = null;
let queuedCommand: string | null = null;
let openedAt = 0;
let lastAnimAt = performance.now();
let historyLoaded = false;
let pinned = false;

let activeStatusEl: HTMLDivElement | null = null;
let activeAssistantEl: HTMLDivElement | null = null;
let lastUserText = "";
let currentState: AgentState = "idle";
let pendingConfirm: { id: string; sent: boolean } | null = null;

const sentHistory: string[] = [];
let historyCursor = -1;
let draftBeforeHistory = "";

function applyPrefs(prefs: UiPrefs) {
  applyFont(prefs.font);
  applyUiTheme(prefs.theme);
  applyTheme(deriveTheme(prefs.dockColor, prefs.textColor));
  mascot.setAppearance(prefs.mascotShape, prefs.mascotColor);
}

function setPinned(next: boolean) {
  pinned = next;
  pinBtn.setAttribute("aria-pressed", String(pinned));
  pinBtn.title = pinned ? "Unpin (auto-close on click outside)" : "Pin open";
  if (inTauri) {
    void call("set_chat_pinned", { pinned }).catch(() => undefined);
  }
}

async function syncPrefsFromDisk() {
  if (!inTauri) return;
  const loaded = await call<{ values: Record<string, string> }>("settings_load").catch(() => null);
  if (loaded) applyPrefs(parsePrefs(loaded.values));
}

async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(cmd, args);
}

function hideWindow() {
  setPinned(false);
  if (inTauri) {
    void call("hide_chat").catch(() => undefined);
  }
}

function scrollBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function updateSendState() {
  sendBtn.disabled = !input.value.trim();
}

function autoSizeInput() {
  input.style.height = "auto";
  input.style.height = `${Math.min(92, Math.max(34, input.scrollHeight))}px`;
}

function focusComposer(edge?: string) {
  const now = performance.now();
  openedAt = now;
  if (edge) {
    chatEl.dataset.edge = edge;
    if (now - lastAnimAt > 350) {
      lastAnimAt = now;
      chatEl.style.animation = "none";
      void chatEl.offsetWidth;
      chatEl.style.animation = "";
    }
  }
  input.focus();
  scrollBottom();
  if (!socket || socket.readyState === WebSocket.CLOSED) {
    void connect();
  }
}

function appendBubble(role: "user" | "assistant", text: string): HTMLDivElement {
  emptyEl.hidden = true;
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  if (activeStatusEl && activeStatusEl.parentElement === messagesEl) {
    messagesEl.insertBefore(el, activeStatusEl);
  } else {
    messagesEl.append(el);
  }
  scrollBottom();
  return el;
}

function setWorkingStatus(text: string) {
  const clean = text.trim();
  if (!clean) {
    activeStatusEl?.remove();
    activeStatusEl = null;
    return;
  }
  emptyEl.hidden = true;
  if (!activeStatusEl) {
    activeStatusEl = document.createElement("div");
    activeStatusEl.className = "msg status";
    messagesEl.append(activeStatusEl);
  }
  activeStatusEl.textContent = clean;
  scrollBottom();
}

function setUiState(next: AgentState | "done" | "stopped") {
  chatEl.dataset.state = next;
  mascot.setMood(next);
  stopBtn.hidden = !(next === "working" || next === "speaking" || next === "listening");
}

function renderConfirm(id: string | undefined, question: string, alwaysTarget?: string) {
  if (!question.trim() || !id) {
    pendingConfirm = null;
    confirmBar.hidden = true;
    return;
  }
  pendingConfirm = { id, sent: false };
  confirmQ.textContent = question;
  const target = (alwaysTarget ?? "").trim();
  confirmTarget.hidden = !target;
  confirmTarget.textContent = target;
  for (const btn of confirmActions.querySelectorAll<HTMLButtonElement>("button")) {
    if (btn.dataset.decision === "always") btn.hidden = !target;
    btn.disabled = false;
  }
  confirmBar.hidden = false;
  scrollBottom();
}

function sendJson(payload: Record<string, unknown>): boolean {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify(payload));
    return true;
  }
  return false;
}

function submitCommand(raw: string) {
  const text = raw.trim();
  if (!text) return;
  input.value = "";
  autoSizeInput();
  updateSendState();

  sentHistory.push(text);
  if (sentHistory.length > 40) sentHistory.shift();
  historyCursor = -1;
  draftBeforeHistory = "";

  lastUserText = text;
  activeAssistantEl = null;
  appendBubble("user", text);

  if (!sendJson({ type: "command", text })) {
    queuedCommand = text;
    void connect();
  }
}

function handleMessage(msg: Msg) {
  switch (msg.type) {
    case "history": {
      if (historyLoaded) return;
      historyLoaded = true;
      const items = (msg.items ?? []).slice(-6);
      if (!items.length) return;
      for (const item of items) {
        const cmd = (item.command ?? "").trim();
        const sum = (item.summary ?? "").trim();
        if (cmd) appendBubble("user", cmd);
        if (sum) appendBubble("assistant", sum);
      }
      break;
    }
    case "profiles": {
      const id = (msg.active ?? "default").trim().toLowerCase();
      const name = (msg.active_name ?? id).trim();
      if (!id || id === "default" || !name) {
        modePill.hidden = true;
        modePill.textContent = "";
      } else {
        modePill.textContent = name;
        modePill.hidden = false;
      }
      break;
    }
    case "progress": {
      if (!msg.total || msg.total <= 0 || !msg.step || msg.step <= 0) {
        progressRail.hidden = true;
        progressFill.style.width = "0%";
      } else {
        const pct = Math.min(100, Math.max(8, Math.round((msg.step / msg.total) * 100)));
        progressRail.hidden = false;
        progressFill.style.width = `${pct}%`;
        if (msg.label) setWorkingStatus(`Step ${msg.step}/${msg.total} · ${msg.label}`);
      }
      break;
    }
    case "confirm": {
      renderConfirm(msg.id, msg.question ?? "", msg.always_target);
      if (msg.question?.trim()) setUiState("confirm");
      break;
    }
    case "caption": {
      const text = (msg.text ?? "").trim();
      if (!text) return;
      setWorkingStatus("");
      if (!activeAssistantEl) {
        activeAssistantEl = appendBubble("assistant", text);
      } else {
        activeAssistantEl.textContent = text;
        scrollBottom();
      }
      if (msg.final) {
        activeAssistantEl = null;
      }
      break;
    }
    case "notification": {
      const title = (msg.title ?? "").trim();
      const body = (msg.body ?? "").trim();
      const full = title && body ? `${title}: ${body}` : body || title;
      if (full) {
        activeAssistantEl = null;
        appendBubble("assistant", full);
      }
      break;
    }
    case "state": {
      const prev = currentState;
      currentState = msg.state;
      const text = (msg.text ?? "").trim();
      if (msg.state === "idle") {
        progressRail.hidden = true;
        progressFill.style.width = "0%";
        setWorkingStatus("");
        activeAssistantEl = null;
        lastUserText = "";
        if (text === "Stopped") {
          setUiState("stopped");
          window.setTimeout(() => {
            if (currentState === "idle") setUiState("idle");
          }, 1200);
        } else if (prev === "working" || prev === "speaking") {
          setUiState("done");
          window.setTimeout(() => {
            if (currentState === "idle") setUiState("idle");
          }, 1100);
        } else {
          setUiState("idle");
        }
        return;
      }
      setUiState(msg.state);
      if (msg.state === "working") {
        // If command started by voice (quoted text), show it as a user bubble once.
        const quoted = text.match(/^[“"](.+)[”"]$/);
        if (quoted && quoted[1].trim() && quoted[1].trim() !== lastUserText) {
          lastUserText = quoted[1].trim();
          activeAssistantEl = null;
          appendBubble("user", lastUserText);
        } else if (text && !quoted) {
          setWorkingStatus(text);
        } else {
          setWorkingStatus("Working…");
        }
      } else if (msg.state === "listening") {
        setWorkingStatus("Listening…");
      } else if (msg.state === "speaking") {
        setWorkingStatus("");
      }
      break;
    }
  }
}

async function connect() {
  if (reconnectTimer !== null) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (!inTauri) {
    chatEl.dataset.connected = "true";
    return;
  }
  const url = await call<string | null>("ws_url").catch(() => null);
  if (!url) {
    chatEl.dataset.connected = "false";
    reconnectTimer = window.setTimeout(() => void connect(), 1500);
    return;
  }
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const ws = new WebSocket(url);
  socket = ws;
  ws.onopen = () => {
    chatEl.dataset.connected = "true";
    if (!historyLoaded) {
      ws.send(JSON.stringify({ type: "get_history" }));
    }
    if (queuedCommand) {
      const cmd = queuedCommand;
      queuedCommand = null;
      ws.send(JSON.stringify({ type: "command", text: cmd }));
    }
  };
  ws.onmessage = (e) => {
    try {
      handleMessage(JSON.parse(e.data) as Msg);
    } catch {
      /* ignore malformed frames */
    }
  };
  ws.onclose = () => {
    if (socket === ws) socket = null;
    chatEl.dataset.connected = "false";
    reconnectTimer = window.setTimeout(() => void connect(), 1500);
  };
  ws.onerror = () => {
    try {
      ws.close();
    } catch {
      /* ignore */
    }
  };
}

// ---------------------------------------------------------------- events

form.addEventListener("submit", (e) => {
  e.preventDefault();
  submitCommand(input.value);
});

input.addEventListener("input", () => {
  autoSizeInput();
  updateSendState();
});

input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    submitCommand(input.value);
    return;
  }
  if (e.key === "ArrowUp" && input.selectionStart === 0 && input.selectionEnd === 0 && sentHistory.length) {
    e.preventDefault();
    if (historyCursor === -1) {
      draftBeforeHistory = input.value;
      historyCursor = sentHistory.length - 1;
    } else if (historyCursor > 0) {
      historyCursor -= 1;
    }
    input.value = sentHistory[historyCursor];
    autoSizeInput();
    updateSendState();
    return;
  }
  if (e.key === "ArrowDown" && historyCursor !== -1) {
    e.preventDefault();
    if (historyCursor < sentHistory.length - 1) {
      historyCursor += 1;
      input.value = sentHistory[historyCursor];
    } else {
      historyCursor = -1;
      input.value = draftBeforeHistory;
    }
    autoSizeInput();
    updateSendState();
  }
});

chipsEl.addEventListener("click", (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-prompt]");
  if (!btn?.dataset.prompt) return;
  submitCommand(btn.dataset.prompt);
});

confirmActions.addEventListener("click", (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>("button[data-decision]");
  const decision = btn?.dataset.decision as Decision | undefined;
  if (!decision || !pendingConfirm || pendingConfirm.sent) return;
  if (sendJson({ type: "confirm_reply", id: pendingConfirm.id, decision })) {
    pendingConfirm.sent = true;
    for (const b of confirmActions.querySelectorAll<HTMLButtonElement>("button")) b.disabled = true;
  }
});

headEl.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  if ((e.target as HTMLElement).closest("button")) return;
  if (inTauri) {
    void call("start_chat_drag").catch(() => undefined);
  }
});

pinBtn.addEventListener("click", () => {
  setPinned(!pinned);
});

stopBtn.addEventListener("click", () => {
  sendJson({ type: "panic" });
});

closeBtn.addEventListener("click", () => {
  hideWindow();
});

chatEl.addEventListener("pointermove", (e) => {
  const r = chatEl.getBoundingClientRect();
  chatEl.style.setProperty("--mx", `${(e.clientX - r.left).toFixed(0)}px`);
  chatEl.style.setProperty("--my", `${(e.clientY - r.top).toFixed(0)}px`);
}, { passive: true });

window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    e.preventDefault();
    hideWindow();
  }
});

window.addEventListener("blur", () => {
  if (pinned || performance.now() - openedAt < 280) return;
  hideWindow();
});

async function init() {
  const prefs = await initUiPrefs(applyPrefs);
  applyPrefs(prefs);
  if (inTauri) {
    const { listen } = await import("@tauri-apps/api/event");
    await listen<{ edge?: string }>("chat-open", (e) => {
      void syncPrefsFromDisk();
      focusComposer(e.payload?.edge);
    });
  }
  void connect();
  focusComposer();
}

void init();

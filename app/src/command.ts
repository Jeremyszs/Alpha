import { CornerDownLeft, iconSvg } from "./icons";
import { initUiPrefs } from "./ui-prefs";

void initUiPrefs();

const hintKbd = document.querySelector("#hint kbd");
if (hintKbd) hintKbd.innerHTML = iconSvg(CornerDownLeft);

const inTauri = "__TAURI_INTERNALS__" in window;
const form = document.getElementById("form") as HTMLFormElement;
const input = document.getElementById("input") as HTMLInputElement;

let socket: WebSocket | null = null;
let queuedCommand: string | null = null;
let reconnectTimer: number | null = null;
let openedAt = 0;

async function call<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(cmd, args);
}

function hideWindow() {
  input.value = "";
  if (inTauri) {
    void call("hide_command").catch(() => {});
  }
}

function focusInput() {
  openedAt = performance.now();
  input.value = "";
  input.focus();
  input.select();
  if (!socket || socket.readyState === WebSocket.CLOSED) {
    void connect();
  }
}

async function connect() {
  if (reconnectTimer !== null) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (!inTauri) {
    form.dataset.connected = "true";
    return;
  }
  const url = await call<string | null>("ws_url").catch(() => null);
  if (!url) {
    form.dataset.connected = "false";
    reconnectTimer = window.setTimeout(() => void connect(), 1500);
    return;
  }
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const ws = new WebSocket(url);
  socket = ws;
  ws.onopen = () => {
    form.dataset.connected = "true";
    if (queuedCommand) {
      const text = queuedCommand;
      queuedCommand = null;
      ws.send(JSON.stringify({ type: "command", text }));
    }
  };
  ws.onclose = () => {
    if (socket === ws) socket = null;
    form.dataset.connected = "false";
    reconnectTimer = window.setTimeout(() => void connect(), 1500);
  };
  ws.onerror = () => {
    try {
      ws.close();
    } catch {
      // ignore
    }
  };
}

function submitCommand(text: string) {
  const trimmed = text.trim();
  if (!trimmed) {
    hideWindow();
    return;
  }
  // Hide immediately so focus returns to the user's app before the agent runs.
  hideWindow();
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: "command", text: trimmed }));
  } else {
    queuedCommand = trimmed;
    void connect();
  }
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  submitCommand(input.value);
});

window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    e.preventDefault();
    hideWindow();
  }
});

window.addEventListener("blur", () => {
  if (performance.now() - openedAt < 250) return;
  hideWindow();
});

async function init() {
  if (inTauri) {
    const { listen } = await import("@tauri-apps/api/event");
    await listen("command-open", () => {
      focusInput();
    });
  }
  void connect();
  focusInput();
}

void init();

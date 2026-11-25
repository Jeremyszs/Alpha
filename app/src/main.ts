import "@fontsource-variable/inter/opsz.css";
import { springEasing } from "./spring";

type AgentState = "idle" | "listening" | "working" | "confirm" | "speaking";
type ViewState = AgentState | "done" | "stopped" | "recording" | "watching" | "notification";

type Msg =
  | { type: "state"; state: AgentState; text: string }
  | { type: "level"; value: number }
  | { type: "caption"; text: string; streaming?: boolean; final?: boolean }
  | { type: "ghost"; x: number; y: number }
  | { type: "glow"; on: boolean }
  | { type: "marks"; items: Mark[] }
  | { type: "marks_remove"; ids: number[] }
  | { type: "progress"; step: number; total: number; label?: string }
  | { type: "recording"; active: boolean; events?: number; status?: string }
  | { type: "watching"; active: boolean; count?: number; label?: string; mode?: string }
  | { type: "notification"; title: string; body?: string; kind?: string };

type Mark = { id?: number; x: number; y: number; w: number; h: number; label: string; note: string; tone: "point" | "problem" };
type MonitorBounds = { left: number; top: number; width: number; height: number; dpi?: number; primary: boolean };

const $ = <T extends Element>(id: string) => document.getElementById(id) as unknown as T;
const pill = $<HTMLDivElement>("pill");
const orb = $<HTMLSpanElement>("orb");
const glyph = $<SVGSVGElement>("glyph");
const line = $<HTMLParagraphElement>("line");
const progressEl = $<HTMLSpanElement>("progress");
const question = $<HTMLParagraphElement>("question");
const caption = $<HTMLParagraphElement>("caption");
const wave = $<HTMLCanvasElement>("wave");
const glow = $<HTMLDivElement>("glow");
const ghost = $<SVGSVGElement>("ghost");
const marks = $<HTMLDivElement>("marks");

const params = new URLSearchParams(window.location.search);
const isSecondaryMonitor = params.get("role") === "monitor";
if (isSecondaryMonitor) {
  document.body.dataset.role = "monitor";
}

let monitorBounds: MonitorBounds | null = null;

function containsPoint(px: number, py: number): boolean {
  if (!monitorBounds) return true;
  return (
    px >= monitorBounds.left &&
    px < monitorBounds.left + monitorBounds.width &&
    py >= monitorBounds.top &&
    py < monitorBounds.top + monitorBounds.height
  );
}

function scaleXY(): { sx: number; sy: number } {
  if (
    monitorBounds &&
    monitorBounds.width > 0 &&
    monitorBounds.height > 0 &&
    window.innerWidth > 0 &&
    window.innerHeight > 0
  ) {
    return {
      sx: window.innerWidth / monitorBounds.width,
      sy: window.innerHeight / Math.max(1, monitorBounds.height - 1),
    };
  }
  const inv = 1 / (window.devicePixelRatio || 1);
  return { sx: inv, sy: inv };
}

function toLocalCss(px: number, py: number): { x: number; y: number } {
  const { sx, sy } = scaleXY();
  const ox = monitorBounds ? monitorBounds.left : 0;
  const oy = monitorBounds ? monitorBounds.top : 0;
  return { x: (px - ox) * sx, y: (py - oy) * sy };
}

// Dynamic Island motion: a slightly under-damped spring (damping 0.82, response 0.42 s).
const spring = springEasing(0.82, 0.42);
document.documentElement.style.setProperty("--spring", spring.easing);
document.documentElement.style.setProperty("--spring-time", `${spring.duration}ms`);

// Status glyphs: a filled disc in the state's tint with a white mark, SF Symbols style.
const DISC = '<circle class="disc" cx="12" cy="12" r="11"/>';
const GLYPHS: Partial<Record<ViewState, string>> = {
  done: DISC + '<path class="mark" d="m7.2 12.4 3.2 3.1 6.4-6.9"/>',
  stopped: DISC + '<rect x="8" y="8" width="8" height="8" rx="1.6" fill="#fff"/>',
  confirm: DISC + '<path class="mark" d="M12 7v6.2"/><circle cx="12" cy="16.6" r="1.35" fill="#fff"/>',
  recording: '<circle class="rec-ring" cx="12" cy="12" r="9"/><circle class="rec-dot" cx="12" cy="12" r="5"/>',
  watching: '<circle class="watch-ring" cx="12" cy="12" r="9"/><circle class="watch-dot" cx="12" cy="12" r="4.2"/>',
  notification: DISC + '<path class="mark" d="M12 7.2v4.8l3.2 2"/>',
};

// ---------------------------------------------------------------- pill state

let view: ViewState = "idle";
let settleTimer = 0;
let currentLineText = "";
let progressText = "";
let recordingActive = false;
let recordingLabel = "REC";
let watchingActive = false;
let watchingLabel = "Watching";

// Off-screen twin of .line, so the island sizes to the real rendered text.
const ruler = document.createElement("span");
ruler.className = "ruler";
document.body.append(ruler);

function lineWidth(text: string, prog = ""): number {
  ruler.textContent = text;
  const textW = ruler.getBoundingClientRect().width;
  const progW = prog ? prog.length * 7.2 + 20 : 0;
  const chrome = 8 + 26 + 10 + 18; // padding-left, orb, gap, padding-right
  return Math.round(Math.min(600, Math.max(180, textW + progW + chrome + 4)));
}

function renderProgress() {
  const visible = view === "working" && progressText.length > 0;
  progressEl.textContent = visible ? progressText : "";
  progressEl.classList.toggle("on", visible);
  if (view === "working") {
    pill.style.setProperty("--w", `${lineWidth(currentLineText, visible ? progressText : "")}px`);
  }
}

function clearProgress() {
  if (!progressText) return;
  progressText = "";
  renderProgress();
}

function show(next: ViewState, text = "") {
  view = next;
  pill.dataset.state = next;
  glyph.innerHTML = GLYPHS[next] ?? "";
  if (next === "confirm") {
    question.textContent = text;
    pill.style.setProperty("--w", "380px");
  } else if (next === "listening" || next === "idle") {
    pill.style.removeProperty("--w");
  } else {
    currentLineText = text;
    line.textContent = text;
    const prog = next === "working" ? progressText : "";
    pill.style.setProperty("--w", `${lineWidth(text, prog)}px`);
  }
  renderProgress();
  pill.setAttribute("aria-label", text || next);
}

function showIdleOrStatus() {
  if (recordingActive) {
    show("recording", recordingLabel);
  } else if (watchingActive) {
    show("watching", watchingLabel);
  } else {
    show("idle");
  }
}

function onState(state: AgentState, text: string) {
  if (isSecondaryMonitor) return;
  clearTimeout(settleTimer);
  if (state === "idle") {
    clearProgress();
    if (text === "Stopped") {
      onCaption("");
      show("stopped", "Stopped");
      settleTimer = window.setTimeout(showIdleOrStatus, 1400);
    } else if (view === "working" || view === "speaking") {
      show("done", "Done");
      settleTimer = window.setTimeout(showIdleOrStatus, 1100);
    } else {
      showIdleOrStatus();
    }
    return;
  }
  if (state === "listening") levels.fill(0);
  show(state, text || (state === "working" ? "Working…" : ""));
}

function onRecording(active: boolean, events = 0, status = "") {
  if (isSecondaryMonitor) return;
  recordingActive = active;
  recordingLabel = status || (events > 0 ? `Recording · ${events}` : "Recording");
  if (active) {
    if (view === "idle" || view === "recording" || view === "watching" || view === "done") {
      clearTimeout(settleTimer);
      show("recording", recordingLabel);
    }
  } else if (view === "recording") {
    showIdleOrStatus();
  }
}

function onWatching(active: boolean, count = 0, label = "") {
  if (isSecondaryMonitor) return;
  watchingActive = active;
  watchingLabel = label || (count > 1 ? `Watching ${count} windows` : "Watching");
  if (active) {
    if (!recordingActive && (view === "idle" || view === "watching" || view === "done")) {
      clearTimeout(settleTimer);
      show("watching", watchingLabel);
    }
  } else if (view === "watching") {
    showIdleOrStatus();
  }
}

function onNotification(title: string, body = "") {
  if (isSecondaryMonitor) return;
  const heading = title.trim();
  const detail = body.trim();
  const full = heading && detail ? `${heading}: ${detail}` : (detail || heading);
  if (!full) return;
  onCaption(full, false, true);
  if (view === "idle" || view === "done" || view === "watching" || view === "notification") {
    clearTimeout(settleTimer);
    show("notification", detail || heading);
    settleTimer = window.setTimeout(showIdleOrStatus, 6000);
  }
}

function onProgress(step: number, total: number, label = "") {
  if (isSecondaryMonitor) return;
  if (!total || total <= 0 || !step || step <= 0) {
    clearProgress();
    return;
  }
  progressText = `Step ${step} of ${total}`;
  if (label && view === "working") {
    currentLineText = label;
    line.textContent = label;
  }
  renderProgress();
}

// ---------------------------------------------------------------- waveform + orb

const BARS = 26;
const levels = new Array<number>(BARS).fill(0);
let smoothed = 0;

function drawWave() {
  requestAnimationFrame(drawWave);
  if (view !== "listening") return;
  const dpr = window.devicePixelRatio || 1;
  const w = wave.clientWidth;
  const h = wave.clientHeight;
  if (wave.width !== Math.round(w * dpr)) {
    wave.width = Math.round(w * dpr);
    wave.height = Math.round(h * dpr);
  }
  const ctx = wave.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const step = w / BARS;
  const bar = Math.max(2.5, step * 0.46);
  ctx.fillStyle = "#fff";
  levels.forEach((lv, i) => {
    const bh = Math.max(3, Math.pow(lv, 0.7) * (h - 16));
    ctx.globalAlpha = 0.3 + 0.7 * (i / BARS);
    ctx.beginPath();
    ctx.roundRect(i * step + (step - bar) / 2, (h - bh) / 2, bar, bh, bar / 2);
    ctx.fill();
  });
}
requestAnimationFrame(drawWave);

function onLevel(v: number) {
  const lv = Math.min(1, Math.max(0, v));
  levels.shift();
  levels.push(lv);
  smoothed = smoothed * 0.6 + lv * 0.4;
  orb.style.setProperty("--level", smoothed.toFixed(3));
}

// ---------------------------------------------------------------- captions, ghost, glow

let captionTimer = 0;
let captionRaf = 0;
let pendingCaption: { text: string; streaming: boolean; final: boolean } | null = null;

function applyCaption(text: string, streaming: boolean, final: boolean) {
  clearTimeout(captionTimer);
  const trimmed = text.trim();
  if (!trimmed) {
    caption.classList.remove("on", "streaming");
    caption.textContent = "";
    return;
  }
  if (caption.textContent !== text) {
    caption.textContent = text;
  }
  if (streaming) {
    caption.classList.add("streaming");
  }
  caption.classList.add("on");
  const ttl = streaming && !final ? 12_000 : 2600 + trimmed.length * 55;
  captionTimer = window.setTimeout(() => {
    caption.classList.remove("on", "streaming");
  }, ttl);
}

function onCaption(text: string, streaming = false, final = false) {
  if (isSecondaryMonitor) return;
  pendingCaption = { text, streaming, final };
  if (captionRaf) return;
  captionRaf = requestAnimationFrame(() => {
    captionRaf = 0;
    const next = pendingCaption;
    pendingCaption = null;
    if (next) applyCaption(next.text, next.streaming, next.final);
  });
}

function onGhost(x: number, y: number) {
  if (x === -1 && y === -1) {
    ghost.classList.remove("on");
    return;
  }
  if (!containsPoint(x, y)) {
    ghost.classList.remove("on");
    return;
  }
  const pos = toLocalCss(x, y);
  ghost.style.translate = `${pos.x}px ${pos.y}px`;
  ghost.classList.remove("on");
  void ghost.getBoundingClientRect();
  ghost.classList.add("on");
}

// ---------------------------------------------------------------- show me: marks

// The agent takes marks down (clicked, scrolled, window moved, user moved on, 60 s);
// this is only the backstop for when the agent goes quiet.
const MARK_LIFE = 75_000;
const RING_PAD = 6; // the ring sits just outside the control, never on its text
const NOTE_GAP = 10;
const EDGE = 12;
const ALERT = '<svg viewBox="0 0 24 24"><path d="M12 7v6.2"/><circle cx="12" cy="16.6" r="1.35"/></svg>';
let marksTimer = 0;

function clearMarks() {
  clearTimeout(marksTimer);
  const old = [...marks.children];
  old.forEach((el) => el.classList.add("out"));
  window.setTimeout(() => old.forEach((el) => el.remove()), 240);
}

function removeMarks(ids: number[]) {
  ids.forEach((id) => {
    const parts = marks.querySelectorAll(`[data-id="${id}"]`);
    parts.forEach((el) => el.classList.add("out"));
    window.setTimeout(() => parts.forEach((el) => el.remove()), 240);
  });
}

function onMarks(items: Mark[]) {
  clearMarks();
  const visible = items.filter((m) => containsPoint(m.x + m.w / 2, m.y + m.h / 2));
  if (!visible.length) return;
  const { sx, sy } = scaleXY();
  visible.forEach((m, i) => {
    const origin = toLocalCss(m.x, m.y);
    const x = origin.x - RING_PAD;
    const y = origin.y - RING_PAD;
    const w = m.w * sx + RING_PAD * 2;
    const h = m.h * sy + RING_PAD * 2;

    const ring = document.createElement("div");
    ring.className = "spot";
    ring.dataset.tone = m.tone;
    ring.dataset.id = String(m.id ?? i);
    ring.dataset.shape = m.w <= 48 && m.h <= 48 ? "dot" : "box";
    ring.style.cssText = `left:${x}px;top:${y}px;width:${w}px;height:${h}px;--d:${i * 110}ms`;
    if (m.label || m.tone === "problem") {
      const badge = document.createElement("span");
      badge.className = "spot-badge";
      if (m.label) badge.textContent = m.label;
      else badge.innerHTML = ALERT;
      ring.append(badge);
    }
    marks.append(ring);

    if (!m.note) return;
    const note = document.createElement("p");
    note.className = "spot-note";
    note.dataset.tone = m.tone;
    note.dataset.id = String(m.id ?? i);
    note.textContent = m.note;
    note.style.setProperty("--d", `${i * 110 + 80}ms`);
    marks.append(note);
    // Below the ring when it fits, above otherwise; always inside the screen.
    const nw = note.offsetWidth;
    const nh = note.offsetHeight;
    const below = y + h + NOTE_GAP + nh <= window.innerHeight - EDGE;
    const top = below ? y + h + NOTE_GAP : Math.max(EDGE, y - NOTE_GAP - nh);
    const left = Math.min(Math.max(EDGE, x), window.innerWidth - nw - EDGE);
    note.dataset.side = below ? "below" : "above";
    note.style.left = `${left}px`;
    note.style.top = `${top}px`;
  });
  marksTimer = window.setTimeout(clearMarks, MARK_LIFE);
}

function handle(msg: Msg) {
  switch (msg.type) {
    case "state":
      return onState(msg.state, msg.text ?? "");
    case "level":
      return onLevel(msg.value);
    case "caption":
      return onCaption(msg.text, Boolean(msg.streaming), Boolean(msg.final));
    case "ghost":
      return onGhost(msg.x, msg.y);
    case "glow":
      return glow.classList.toggle("on", msg.on);
    case "marks":
      return onMarks(msg.items ?? []);
    case "marks_remove":
      return removeMarks(msg.ids ?? []);
    case "progress":
      return onProgress(msg.step, msg.total, msg.label ?? "");
    case "recording":
      return onRecording(Boolean(msg.active), msg.events ?? 0, msg.status ?? "");
    case "watching":
      return onWatching(Boolean(msg.active), msg.count ?? 0, msg.label ?? "");
    case "notification":
      return onNotification(msg.title ?? "", msg.body ?? "");
  }
}

// ---------------------------------------------------------------- agent link

const inTauri = "__TAURI_INTERNALS__" in window;
let socket: WebSocket | null = null;

async function connect() {
  const { invoke } = await import("@tauri-apps/api/core");
  const url = await invoke<string | null>("ws_url").catch(() => null);
  if (!url) {
    setTimeout(connect, 1500);
    return;
  }
  const ws = new WebSocket(url);
  ws.onmessage = (e) => {
    try {
      handle(JSON.parse(e.data) as Msg);
    } catch {
      /* ignore malformed frames */
    }
  };
  ws.onopen = () => (socket = ws);
  ws.onclose = () => {
    socket = null;
    glow.classList.remove("on");
    ghost.classList.remove("on");
    onCaption("");
    clearProgress();
    clearMarks();
    onRecording(false);
    onWatching(false);
    setTimeout(connect, 1500);
  };
}

async function bindShell() {
  const { invoke } = await import("@tauri-apps/api/core");
  monitorBounds = await invoke<MonitorBounds | null>("overlay_bounds").catch(() => null);
  const { listen } = await import("@tauri-apps/api/event");
  await listen<MonitorBounds>("overlay-bounds-changed", (e) => {
    monitorBounds = e.payload;
  });
  await listen<string>("visibility", (e) => {
    document.body.dataset.visibility = e.payload;
  });
  await listen("panic-request", () => socket?.send(JSON.stringify({ type: "panic" })));
}

// A fake form drawn into the demo page so the marks have something to point at.
function demoMarks() {
  const dpr = devicePixelRatio;
  let form = document.getElementById("demo-form");
  if (!form) {
    form = document.createElement("div");
    form.id = "demo-form";
    form.style.cssText =
      "position:fixed;left:14%;top:30%;width:360px;color-scheme:light;padding:22px;border-radius:12px;background:#fff;color:#1d1d1f;font:14px system-ui;display:grid;gap:12px;box-shadow:0 12px 30px -10px rgb(0 0 0/.3)";
    form.innerHTML =
      '<b style="font-size:17px">Create account</b>' +
      '<label>Name<input value="Jordan" style="display:block;width:100%;padding:7px;margin-top:4px"></label>' +
      '<label>Email<input id="demo-email" style="display:block;width:100%;padding:7px;margin-top:4px"></label>' +
      '<button id="demo-submit" style="justify-self:end;padding:8px 16px">Sign up</button>';
    document.body.prepend(form);
  }
  const box = (id: string) => {
    const r = document.getElementById(id)!.getBoundingClientRect();
    return { x: r.left * dpr, y: r.top * dpr, w: r.width * dpr, h: r.height * dpr };
  };
  onState("speaking", "Your email is empty. Fill it in, then press Sign up.");
  onMarks([
    { ...box("demo-email"), label: "", note: "Email is empty", tone: "problem" },
    { ...box("demo-submit"), label: "2", note: "Then press Sign up", tone: "point" },
  ]);
}

// Outside Tauri (plain browser), play every state so the design can be reviewed.
function demo() {
  const script: Array<[number, () => void]> = [
    [1200, () => onState("listening", "")],
    [2600, () => onState("working", "“Open Notepad and start a new tab”")],
    [1500, () => onState("working", "Opening Notepad…")],
    [900, () => (handle({ type: "glow", on: true }), onState("working", "Pressing Ctrl+T…"))],
    [1300, () => onGhost(window.innerWidth * 0.62 * devicePixelRatio, window.innerHeight * 0.55 * devicePixelRatio)],
    [1400, () => (onGhost(-1, -1), onState("speaking", "Notepad is open with a fresh tab."), onCaption("Notepad is open with a fresh tab."))],
    [2200, () => (handle({ type: "glow", on: false }), onState("idle", ""))],
    [1200, demoMarks],
    [6000, () => (onMarks([]), onState("idle", ""))],
    [1600, () => onState("confirm", "Delete 3 files (report.pdf, notes.txt, old.zip)?")],
    [3200, () => onState("idle", "Stopped")],
    [2400, () => ((document.body.dataset.visibility = "covered"), onState("idle", ""))],
    [2200, () => (document.body.dataset.visibility = "normal")],
  ];
  let i = 0;
  const tick = () => {
    const [delay, fn] = script[i % script.length];
    i += 1;
    setTimeout(() => {
      fn();
      tick();
    }, delay);
  };
  tick();
  setInterval(() => view === "listening" && onLevel(0.15 + Math.random() * 0.75 * Math.abs(Math.sin(Date.now() / 300))), 50);
}

if (inTauri) {
  void bindShell();
  void connect();
} else {
  document.body.style.background = "linear-gradient(160deg, #dfe6ee, #c9d3de)";
  demo();
}

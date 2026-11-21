import "@fontsource-variable/inter/opsz.css";
import { springEasing } from "./spring";

type AgentState = "idle" | "listening" | "working" | "confirm" | "speaking";
type ViewState = AgentState | "done" | "stopped";

type Msg =
  | { type: "state"; state: AgentState; text: string }
  | { type: "level"; value: number }
  | { type: "caption"; text: string }
  | { type: "ghost"; x: number; y: number }
  | { type: "glow"; on: boolean };

const $ = <T extends Element>(id: string) => document.getElementById(id) as unknown as T;
const pill = $<HTMLDivElement>("pill");
const orb = $<HTMLSpanElement>("orb");
const glyph = $<SVGSVGElement>("glyph");
const line = $<HTMLParagraphElement>("line");
const question = $<HTMLParagraphElement>("question");
const caption = $<HTMLParagraphElement>("caption");
const wave = $<HTMLCanvasElement>("wave");
const glow = $<HTMLDivElement>("glow");
const ghost = $<SVGSVGElement>("ghost");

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
};

// ---------------------------------------------------------------- pill state

let view: ViewState = "idle";
let settleTimer = 0;

// Off-screen twin of .line, so the island sizes to the real rendered text.
const ruler = document.createElement("span");
ruler.className = "ruler";
document.body.append(ruler);

function lineWidth(text: string): number {
  ruler.textContent = text;
  const chrome = 8 + 26 + 10 + 18; // padding-left, orb, gap, padding-right
  return Math.round(Math.min(560, Math.max(180, ruler.getBoundingClientRect().width + chrome + 4)));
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
    line.textContent = text;
    pill.style.setProperty("--w", `${lineWidth(text)}px`);
  }
  pill.setAttribute("aria-label", text || next);
}

function onState(state: AgentState, text: string) {
  clearTimeout(settleTimer);
  if (state === "idle") {
    if (text === "Stopped") {
      show("stopped", "Stopped");
      settleTimer = window.setTimeout(() => show("idle"), 1400);
    } else if (view === "working" || view === "speaking") {
      show("done", "Done");
      settleTimer = window.setTimeout(() => show("idle"), 1100);
    } else {
      show("idle");
    }
    return;
  }
  if (state === "listening") levels.fill(0);
  show(state, text || (state === "working" ? "Working…" : ""));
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

function onCaption(text: string) {
  clearTimeout(captionTimer);
  caption.textContent = text;
  caption.classList.add("on");
  captionTimer = window.setTimeout(() => caption.classList.remove("on"), 2600 + text.length * 55);
}

function onGhost(x: number, y: number) {
  if (x < 0) {
    ghost.classList.remove("on");
    return;
  }
  const dpr = window.devicePixelRatio || 1;
  ghost.style.translate = `${x / dpr}px ${y / dpr}px`;
  ghost.classList.remove("on");
  void ghost.getBoundingClientRect();
  ghost.classList.add("on");
}

function handle(msg: Msg) {
  switch (msg.type) {
    case "state":
      return onState(msg.state, msg.text ?? "");
    case "level":
      return onLevel(msg.value);
    case "caption":
      return onCaption(msg.text);
    case "ghost":
      return onGhost(msg.x, msg.y);
    case "glow":
      return glow.classList.toggle("on", msg.on);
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
    setTimeout(connect, 1500);
  };
}

async function bindShell() {
  const { listen } = await import("@tauri-apps/api/event");
  await listen<string>("visibility", (e) => {
    document.body.dataset.visibility = e.payload;
  });
  await listen("panic-request", () => socket?.send(JSON.stringify({ type: "panic" })));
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

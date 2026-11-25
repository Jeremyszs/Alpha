import {
  LIQUID_CLOSE,
  LIQUID_OPEN,
  SNAPPY,
  Spring,
  STRETCH_FOLLOW,
  springEasing,
  TUCK,
  WOBBLY,
} from "./spring";
import { DEFAULT_PREFS, initUiPrefs, type UiPrefs } from "./ui-prefs";

type AgentState = "idle" | "listening" | "working" | "confirm" | "speaking";
type ViewState = AgentState | "done" | "stopped" | "recording" | "watching" | "notification";
type Edge = "left" | "right" | "top" | "bottom";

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
const dock = $<HTMLDivElement>("dock");
const dockStage = $<HTMLDivElement>("dock-stage");
const dockEdge = $<SVGPathElement>("dock-edge");
const panelCard = $<HTMLDivElement>("panel-card");
const panel = $<HTMLDivElement>("panel");
const pState = $<HTMLSpanElement>("p-state");
const line = $<HTMLParagraphElement>("line");
const progressEl = $<HTMLParagraphElement>("progress");
const wave = $<HTMLCanvasElement>("wave");
const seatMain = $<HTMLButtonElement>("seat-main");
const seatStop = $<HTMLButtonElement>("seat-stop");
const seatSettings = $<HTMLButtonElement>("seat-settings");
const hook = $<SVGSVGElement>("hook");
const hookVis = $<SVGPathElement>("hook-vis");
const hookHit = $<SVGPathElement>("hook-hit");
const glow = $<HTMLDivElement>("glow");
const ghost = $<SVGSVGElement>("ghost");
const marks = $<HTMLDivElement>("marks");

const inTauri = "__TAURI_INTERNALS__" in window;
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));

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

/** CSS pixels per physical pixel on this overlay window. */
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

// One spring curve for the "show me" marks.
const spring = springEasing(0.82, 0.42);
document.documentElement.style.setProperty("--spring", spring.easing);
document.documentElement.style.setProperty("--spring-time", `${spring.duration}ms`);

// ---------------------------------------------------------------- OpenBot dock geometry
//
// Ported directly from OpenBot's agent-dock-motion.ts and AgentDock.tsx,
// generalized into (u = distance inward from wall, v = position along wall)
// so the exact flared SVG profile, curved handle, and liquid metaball panel
// emergence work seamlessly on all four screen edges.

const SEAT = 38;
const SEAT_GAP = 6;
const DOCK_PAD = 6;
const DOCK_WIDTH = SEAT + DOCK_PAD * 2; // 50px depth from wall
const BAND = DOCK_PAD * 2 + SEAT * 3 + SEAT_GAP * 2; // 138px along wall (3 seats)
const PANEL_GAP = 12;
const PANEL_RADIUS = 18;
const FRAME_EDGE = 0;
const PROFILE_WIDTH = 84.8;
const BEND = 30;
type ProfilePoint = readonly [width: number, distance: number];
const PROFILE_START: ProfilePoint = [PROFILE_WIDTH, 0];
// Smooth, compact fillet into the screen edge (u = 0) with no extra vertical lip.
const PROFILE: readonly (readonly [ProfilePoint, ProfilePoint, ProfilePoint])[] = [
  [
    [84.8, 16],
    [70, 30],
    [52, 30],
  ],
  [
    [32, 30],
    [16, 33],
    [8, 37],
  ],
  [
    [3, 40],
    [0, 44],
    [0, 48],
  ],
];
// Parallel cubic-bezier offset (~7.5px) matching the exact bottom flare contour.
const HANDLE_START: ProfilePoint = [45, 41];
const HANDLE_C1: ProfilePoint = [28, 41.5];
const HANDLE_C2: ProfilePoint = [16, 45];
const HANDLE_END: ProfilePoint = [8, 50.5];
const BEYOND = 60;
const SEAT_LAG = 0.3;
const MAX_STRETCH = 14;
const STRETCH_PER_SPEED = 9;

// Minimized pill constants (single continuous morph from full dock -> slim pill)
const STRIP_WIDTH = 7;
const STRIP_REST = 0.42;
const STRIP_FEEL = 150;
const STRIP_REVEAL = 34;

const OUT: Record<Edge, [number, number]> = { right: [1, 0], left: [-1, 0], top: [0, -1], bottom: [0, 1] };

const S = {
  pv: new Spring(0, WOBBLY, reduce), // dock centre along its wall
  ps: new Spring(0, STRETCH_FOLLOW, reduce), // drag stretch along wall
  tuck: new Spring(0, TUCK, reduce), // 0 = expanded, 1 = minimized slim pill, >1 = hop retreat
  peek: new Spring(0, SNAPPY, reduce), // 0..1 cursor proximity swell while minimized
  open: new Spring(0, LIQUID_OPEN, reduce), // floating card open progress (0..1)
  ph: new Spring(52, SNAPPY, reduce), // floating card height follows its content
};

let W = window.innerWidth;
let H = window.innerHeight;
let edge: Edge = "right";
let prefs: UiPrefs = DEFAULT_PREFS;
let monitorIndex = 0;
let monitorCount = 1;
let dockHere = !inTauri;
let pending: { edge: Edge; v: number } | null = null;
let dragging = false;
let tucked = false;
let panelOpen = false;
let pinned = false;
let dismissed = false;
let cursor: { x: number; y: number } | null = null;
let tuckNear = 0;
let vAlong = 0;
let panelW = 300;

const vert = (e: Edge) => e === "left" || e === "right";
const span = () => (vert(edge) ? H : W);
const margin = () => BAND / 2 + 44;
const xy = (u: number, v: number): [number, number] =>
  edge === "right" ? [W - u, v] : edge === "left" ? [u, v] : edge === "top" ? [v, u] : [v, H - u];
const P = (u: number, v: number) => {
  const [x, y] = xy(u, v);
  return `${x.toFixed(2)} ${y.toFixed(2)}`;
};

function profileFrame(center: number, stretch: number, depth = DOCK_WIDTH, band = BAND) {
  const bandTop = center - band / 2 - Math.max(0, stretch);
  const bandBottom = center + band / 2 + Math.max(0, -stretch);
  const scale = Math.max(0.06, (depth - FRAME_EDGE) / PROFILE_WIDTH);
  const u = (width: number) => FRAME_EDGE + width * scale;
  const up = (distance: number) => bandTop + (BEND - distance) * scale;
  const down = (distance: number) => bandBottom - (BEND - distance) * scale;
  return { bandTop, bandBottom, scale, u, up, down };
}

function buildDockPath(center: number, stretch: number, depth = DOCK_WIDTH, band = BAND): string {
  const { u, up, down } = profileFrame(center, stretch, depth, band);
  const pt = (place: (d: number) => number, [width, distance]: ProfilePoint) => P(u(width), place(distance));
  const topEnd: string[] = [];
  const bottomEnd: string[] = [];
  let from = PROFILE_START;
  for (const [first, second, end] of PROFILE) {
    bottomEnd.push(`C ${pt(down, first)} ${pt(down, second)} ${pt(down, end)}`);
    topEnd.unshift(`C ${pt(up, second)} ${pt(up, first)} ${pt(up, from)}`);
    from = end;
  }
  const tipTop = up(from[1]);
  const tipBottom = down(from[1]);
  return [
    `M ${P(-BEYOND, tipTop)}`,
    `L ${P(FRAME_EDGE, tipTop)}`,
    ...topEnd,
    `L ${pt(down, PROFILE_START)}`,
    ...bottomEnd,
    `L ${P(FRAME_EDGE, tipBottom)}`,
    `L ${P(-BEYOND, tipBottom)}`,
    "Z",
  ].join(" ");
}

function buildHandlePath(center: number, stretch: number, depth = DOCK_WIDTH, band = BAND): string {
  const { u, down } = profileFrame(center, stretch, depth, band);
  const pt = ([width, distance]: ProfilePoint) => P(u(width), down(distance));
  return `M ${pt(HANDLE_START)} C ${pt(HANDLE_C1)} ${pt(HANDLE_C2)} ${pt(HANDLE_END)}`;
}

const MIC = '<svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
const BARS = '<svg viewBox="0 0 24 24"><path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/></svg>';
const CHECK = '<svg viewBox="0 0 24 24"><path d="m6 12.5 4 4 8-9"/></svg>';
const STOP = '<svg viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none"/></svg>';
const ALERT = '<svg viewBox="0 0 24 24"><path d="M12 6.5v7.5"/><circle cx="12" cy="17.6" r="1.2" fill="currentColor" stroke="none"/></svg>';
const CLOCK = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 1.8"/></svg>';
const REC = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="5" fill="currentColor" stroke="none"/></svg>';
const WATCH = '<svg viewBox="0 0 24 24"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/></svg>';
const SEAT_GLYPH: Record<ViewState, string> = {
  idle: MIC,
  listening: MIC,
  working: MIC,
  speaking: BARS,
  confirm: ALERT,
  done: CHECK,
  stopped: STOP,
  recording: REC,
  watching: WATCH,
  notification: CLOCK,
};
const STATE_LABEL: Record<ViewState, string> = {
  idle: "Ready",
  listening: "Listening",
  working: "Working",
  speaking: "Speaking",
  confirm: "Needs your answer",
  done: "Done",
  stopped: "Stopped",
  recording: "Recording",
  watching: "Watching",
  notification: "Reminder",
};

function render() {
  if (!dockHere) return;
  W = window.innerWidth;
  H = window.innerHeight;
  const out = OUT[edge];
  const tk = S.tuck.v;
  // Morph amount m: 0 = full dock, 1 = slim edge pill. During wall-to-wall hop (tk > 1), slide out past wall.
  const morph = clamp(tk, 0, 1) * (1 - 0.28 * clamp(S.peek.v, 0, 1));
  const hopSlide = tk > 1 ? ((tk - 1) / 0.4) * (STRIP_WIDTH + 18) : 0;
  dockStage.style.transform = hopSlide > 0.01 ? `translate(${out[0] * hopSlide}px, ${out[1] * hopSlide}px)` : "";

  const curDepth = DOCK_WIDTH + (STRIP_WIDTH - DOCK_WIDTH) * morph;
  const curBand = BAND + (BAND * STRIP_REST - BAND) * morph;
  const uiAlpha = clamp(1 - morph * 2.1, 0, 1);

  const c = S.pv.v;
  const pull = S.ps.v;

  // 1. Single continuous morphing dock silhouette (full flared dock <-> slim edge pill)
  dockEdge.setAttribute("d", buildDockPath(c, pull, curDepth, curBand));

  // 2. Parallel curved drag handle nestled under the bottom flare
  const arc = buildHandlePath(c, pull, curDepth, curBand);
  hookVis.setAttribute("d", arc);
  hookHit.setAttribute("d", arc);
  hook.style.opacity = `${uiAlpha}`;
  hookHit.style.pointerEvents = uiAlpha > 0.25 ? "stroke" : "none";
  hook.style.setProperty("--tx", vert(edge) ? "0" : "-1");
  hook.style.setProperty("--ty", vert(edge) ? "-1" : "0");
  hook.classList.toggle("on", dragging);

  // 3. Seats glide smoothly inward with the morphing dock and fade cleanly
  const lag = -pull * SEAT_LAG;
  const seatSpread = 1 - morph * 0.55;
  [seatMain, seatStop, seatSettings].forEach((el, i) => {
    const baseOffset = -BAND / 2 + DOCK_PAD + SEAT / 2 + i * (SEAT + SEAT_GAP) + lag;
    const v = c + baseOffset * seatSpread;
    const [x, y] = xy(curDepth / 2, v);
    el.style.translate = `${x - SEAT / 2}px ${y - SEAT / 2}px`;
    el.style.opacity = `${uiAlpha}`;
    el.style.pointerEvents = uiAlpha > 0.25 ? "auto" : "none";
  });
  seatMain.dataset.open = panelOpen ? "1" : "0";

  // 4. Floating notification/status card beside the dock (detached, clean gap)
  const o = clamp(S.open.v, 0, 1.15);
  const ph = Math.max(46, S.ph.v);
  let pl: number;
  let pt: number;
  if (vert(edge)) {
    pl = edge === "right" ? W - curDepth - PANEL_GAP - panelW : curDepth + PANEL_GAP;
    pt = clamp(c - ph / 2, 12, Math.max(12, H - ph - 12));
  } else {
    pl = clamp(c - panelW / 2, 12, Math.max(12, W - panelW - 12));
    pt = edge === "top" ? curDepth + PANEL_GAP : H - curDepth - PANEL_GAP - ph;
  }

  const visible = o > 0.015 || panelOpen;
  const op = clamp(o, 0, 1);
  const sc = 0.92 + 0.08 * o;
  const shift = (1 - op) * 10;
  const tx = out[0] * shift;
  const ty = out[1] * shift;
  const origin = edge === "right" ? "100% 50%" : edge === "left" ? "0% 50%" : edge === "top" ? "50% 0%" : "50% 100%";

  panelCard.style.display = visible ? "block" : "none";
  panelCard.style.left = `${pl}px`;
  panelCard.style.top = `${pt}px`;
  panelCard.style.width = `${panelW}px`;
  panelCard.style.height = `${ph}px`;
  panelCard.style.borderRadius = `${PANEL_RADIUS}px`;
  panelCard.style.opacity = `${op}`;
  panelCard.style.transformOrigin = origin;
  panelCard.style.transform = `translate(${tx}px, ${ty}px) scale(${sc})`;

  const contentOp = clamp((o - 0.15) / 0.85, 0, 1);
  panel.style.left = `${pl}px`;
  panel.style.top = `${pt}px`;
  panel.style.width = `${panelW}px`;
  panel.style.opacity = `${contentOp}`;
  panel.style.visibility = contentOp > 0.01 ? "visible" : "hidden";
  panel.style.transformOrigin = origin;
  panel.style.transform = `translate(${tx}px, ${ty}px) scale(${sc})`;
}

// ---------------------------------------------------------------- animation loop

let raf = 0;
let last = 0;

function wake() {
  if (!raf) {
    last = performance.now();
    raf = requestAnimationFrame(tick);
  }
}

function tick(now: number) {
  const dt = Math.min(1 / 30, (now - last) / 1000 || 1 / 60);
  last = now;
  if (dragging) {
    const pull = clamp(vAlong * STRETCH_PER_SPEED, -MAX_STRETCH, MAX_STRETCH);
    S.ps.to(pull, Math.abs(pull) < 1 ? WOBBLY : STRETCH_FOLLOW);
    vAlong *= 0.8;
  }
  let anySpringMoving = false;
  for (const k of Object.keys(S) as (keyof typeof S)[]) {
    let sMoving = false;
    for (let i = 0; i < 4; i++) sMoving = S[k].step(dt / 4) || sMoving;
    anySpringMoving = sMoving || anySpringMoving;
  }
  if (pending && S.tuck.v > 1.25) {
    // fully inside the old wall: come out of the new one
    edge = pending.edge;
    S.pv.jump(clamp(pending.v, margin(), span() - margin()));
    S.ps.jump(0);
    S.tuck.jump(1.35);
    S.tuck.to(0, TUCK);
    pending = null;
    saveDock();
  }
  render();
  const moving = dragging || Boolean(pending) || anySpringMoving;
  reportRegions(!moving);
  raf = moving ? requestAnimationFrame(tick) : 0;
}

function moveTo(next: Edge, v: number) {
  if (next === edge && !pending) {
    S.pv.to(clamp(v, margin(), span() - margin()), WOBBLY);
    wake();
    return;
  }
  if (panelOpen) closePanel(true);
  pending = { edge: next, v };
  tucked = false;
  S.peek.to(0, SNAPPY);
  S.tuck.to(1.4, TUCK);
  wake();
}

// ---------------------------------------------------------------- click-through regions
//
// The overlay stays click-through. The Rust shell toggles WS_EX_TRANSPARENT
// only while the cursor is over one of these rectangles (physical pixels).

let lastRegions = "";
let lastSent = 0;
let tauriInvoke: (<T>(cmd: string, args?: Record<string, unknown>) => Promise<T>) | null = null;
if (inTauri) {
  void import("@tauri-apps/api/core").then(({ invoke }) => {
    tauriInvoke = invoke;
    reportRegions(true);
  });
}

function rectCss(el: Element): [number, number, number, number] | null {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 ? [r.left, r.top, r.right, r.bottom] : null;
}

function reportRegions(force = false) {
  if (!inTauri || !tauriInvoke) return;
  const now = performance.now();
  if (!force && now - lastSent < 50) return;
  const { sx, sy } = scaleXY();
  const phys = (q: [number, number, number, number], grow = 0) =>
    [Math.floor(q[0] / sx - grow), Math.floor(q[1] / sy - grow), Math.ceil(q[2] / sx + grow), Math.ceil(q[3] / sy + grow)] as [number, number, number, number];
  const hit: number[][] = [];
  const near: number[][] = [];
  if (dockHere) {
    const add = (el: Element, grow = 0) => {
      const q = rectCss(el);
      if (q) hit.push(phys(q, grow));
    };
    const tucking = S.tuck.v > 0.55;
    if (!tucking) {
      add(dockEdge, 10);
      add(hookHit, 28);
      if (S.open.v > 0.3) add(panelCard, 6);
    } else {
      add(dockEdge, 8);
    }
    const c = S.pv.v;
    const reach = tucking ? STRIP_FEEL + 20 : 100;
    const [x0, y0] = xy(-BEYOND, c - BAND / 2 - 40);
    const [x1, y1] = xy(DOCK_WIDTH + reach, c + BAND / 2 + 80);
    near.push(phys([Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)]));
  }
  const regions = { hit, near, capture: dragging && dockHere };
  const payload = JSON.stringify(regions);
  if (!force && payload === lastRegions) return;
  lastRegions = payload;
  lastSent = now;
  void tauriInvoke("dock_regions", { regions }).catch(() => undefined);
}

// ---------------------------------------------------------------- drag and hop

let grab = 0;
let lastP = 0;
let lastT = 0;

const alongOf = (e: Edge, x: number, y: number) => (vert(e) ? y : x);
const wallDist = (e: Edge, x: number, y: number) => ({ left: x, right: W - x, top: y, bottom: H - y })[e];

hookHit.addEventListener("pointerdown", (ev) => {
  if (ev.button !== 0) return;
  ev.preventDefault();
  try {
    hookHit.setPointerCapture(ev.pointerId);
  } catch {
    /* fallback to window listeners */
  }
  dragging = true;
  tucked = false;
  clearTimeout(idleTimer);
  S.tuck.to(0, TUCK);
  lastP = alongOf(edge, ev.clientX, ev.clientY);
  lastT = performance.now();
  vAlong = 0;
  grab = lastP - S.pv.v;
  reportRegions(true);
  wake();
});

window.addEventListener("pointermove", (ev) => {
  if (!dragging) return;
  const target = pending ? pending.edge : edge;
  let best = target;
  for (const e of ["left", "right", "top", "bottom"] as Edge[]) {
    if (wallDist(e, ev.clientX, ev.clientY) + 40 < wallDist(best, ev.clientX, ev.clientY)) best = e;
  }
  if (best !== target) {
    const a = alongOf(best, ev.clientX, ev.clientY);
    moveTo(best, a);
    lastP = a;
    grab = 0;
    return;
  }
  const now = performance.now();
  const el = Math.max(1, now - lastT);
  const cur = alongOf(target, ev.clientX, ev.clientY);
  vAlong = vAlong * 0.5 + ((cur - lastP) / el) * 0.5;
  lastP = cur;
  lastT = now;
  if (pending) pending.v = cur;
  else S.pv.jump(clamp(cur - grab, margin(), span() - margin()));
  wake();
});

function endDrag() {
  if (!dragging) return;
  dragging = false;
  S.ps.to(0, WOBBLY);
  saveDock();
  armIdle();
  reportRegions(true);
  wake();
}
window.addEventListener("pointerup", endDrag);
window.addEventListener("pointercancel", endDrag);
window.addEventListener("blur", endDrag);

dockEdge.addEventListener("click", () => {
  if (tucked) untuck();
});

let saveTimer = 0;
function saveDock() {
  if (!inTauri) return;
  clearTimeout(saveTimer);
  saveTimer = window.setTimeout(async () => {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("dock_state_save", { state: { edge: pending ? pending.edge : edge, along: clamp(S.pv.t / span(), 0, 1) } }).catch(() => undefined);
  }, 400);
}

// ---------------------------------------------------------------- auto-hide

let idleTimer = 0;
let idleDelay = 2000; // stay out briefly on first launch, then tuck quickly (650 ms) after cursor leaves
let pointerOverDock = false;

dockStage.addEventListener("pointerenter", () => {
  pointerOverDock = true;
  clearTimeout(idleTimer);
});
dockStage.addEventListener("pointerleave", () => {
  pointerOverDock = false;
  armIdle();
});

function dockDistance(): number {
  if (!cursor) return 999;
  const { sx, sy } = scaleXY();
  const x = cursor.x * sx;
  const y = cursor.y * sy;
  const along = alongOf(edge, x, y);
  const cross = wallDist(edge, x, y);
  // Include the curved handle below the dock band so hovering it never triggers auto-hide.
  const halfBefore = BAND / 2 + 12;
  const halfAfter = BAND / 2 + 44;
  const dAlong = along < S.pv.t - halfBefore ? S.pv.t - halfBefore - along : along > S.pv.t + halfAfter ? along - (S.pv.t + halfAfter) : 0;
  return Math.hypot(Math.max(0, cross - DOCK_WIDTH), dAlong);
}

function stripDistance(): number {
  if (!cursor) return 999;
  const { sx, sy } = scaleXY();
  const x = cursor.x * sx;
  const y = cursor.y * sy;
  const along = alongOf(edge, x, y);
  const cross = wallDist(edge, x, y);
  return Math.hypot(cross, Math.max(0, Math.abs(along - S.pv.t) - BAND / 2));
}

function isHoveringDock(): boolean {
  return pointerOverDock || dockDistance() < 48;
}

function armIdle() {
  clearTimeout(idleTimer);
  if (!prefs.autohide || !dockHere || panelOpen || dragging || tucked || wantsPanel() || view === "done" || view === "stopped") return;
  if (isHoveringDock()) return;
  idleTimer = window.setTimeout(() => {
    if (!prefs.autohide || panelOpen || dragging || wantsPanel() || isHoveringDock()) return;
    tucked = true;
    idleDelay = 650;
    S.tuck.to(1, TUCK);
    S.peek.to(0, SNAPPY);
    reportRegions(true);
    wake();
  }, idleDelay);
}

function untuck() {
  if (!tucked && S.tuck.t === 0) return;
  tucked = false;
  idleDelay = 650;
  S.tuck.to(0, TUCK);
  S.peek.to(0, SNAPPY);
  tuckNear = 0;
  reportRegions(true);
  wake();
  clearTimeout(idleTimer);
  armIdle();
}

function onCursor(x: number, y: number) {
  cursor = x < 0 ? null : { x, y };
  if (tucked) {
    const d = stripDistance();
    const next = clamp((STRIP_FEEL - d) / (STRIP_FEEL - STRIP_REVEAL), 0, 1);
    if (Math.abs(next - tuckNear) > 0.015) {
      tuckNear = next;
      S.peek.to(next, SNAPPY);
      wake();
    }
    if (d <= STRIP_REVEAL) untuck();
  } else if (isHoveringDock()) {
    clearTimeout(idleTimer);
  } else {
    armIdle();
  }
}

// ---------------------------------------------------------------- dock state and panel

let view: ViewState = "idle";
let settleTimer = 0;
let closeTimer = 0;
let lineText = "";
let captionText = "";
let progressText = "";
let recordingActive = false;
let recordingLabel = "Recording";
let watchingActive = false;
let watchingLabel = "Watching";

function renderPanelText() {
  const text = view === "confirm" ? lineText : captionText || lineText;
  line.textContent = view === "listening" ? "" : text;
  const showProgress = view === "working" && progressText.length > 0;
  progressEl.textContent = showProgress ? progressText : "";
}

function measurePanel() {
  if (!dockHere) return;
  panelW = vert(edge)
    ? clamp(Math.min(300, W - DOCK_WIDTH - PANEL_GAP - 24), 220, 340)
    : clamp(Math.min(320, W - 24), 220, 340);
  panel.style.width = `${panelW}px`;
  const h = panel.offsetHeight;
  if (h > 0 && Math.abs(h - S.ph.t) > 0.5) {
    if (S.open.v < 0.02) S.ph.jump(h);
    else S.ph.to(h);
    wake();
  }
}

function setView(next: ViewState, text = "") {
  view = next;
  panel.dataset.state = next;
  seatMain.dataset.state = next;
  seatMain.innerHTML = SEAT_GLYPH[next];
  pState.textContent = STATE_LABEL[next];
  if (next === "confirm") lineText = text;
  else if (next !== "listening" && next !== "idle") lineText = text;
  else lineText = "";
  if (next !== "working") progressText = "";
  seatMain.setAttribute("aria-label", text ? `Deskai: ${text}` : `Deskai, ${STATE_LABEL[next] || "ready"}`);
  renderPanelText();
  measurePanel();
  syncPanelToState();
}

function showIdleOrStatus() {
  if (recordingActive) setView("recording", recordingLabel);
  else if (watchingActive) setView("watching", watchingLabel);
  else setView("idle");
}

const wantsPanel = () => view === "listening" || view === "working" || view === "speaking" || view === "confirm" || view === "notification";

function openPanel() {
  if (!dockHere) return;
  clearTimeout(closeTimer);
  clearTimeout(idleTimer);
  if (!panelOpen) {
    panelOpen = true;
    seatMain.setAttribute("aria-expanded", "true");
    S.open.to(1, LIQUID_OPEN);
  }
  if (tucked || S.tuck.t !== 0) {
    tucked = false;
    S.tuck.to(0, TUCK);
    tuckNear = 0;
  }
  measurePanel();
  reportRegions(true);
  wake();
}

function closePanel(immediate = false) {
  clearTimeout(closeTimer);
  if (!panelOpen) return;
  panelOpen = false;
  seatMain.setAttribute("aria-expanded", "false");
  S.open.to(0, LIQUID_CLOSE);
  reportRegions(true);
  wake();
  if (!immediate) armIdle();
}

function syncPanelToState() {
  if (!dockHere) return;
  if (wantsPanel()) {
    if (!dismissed) openPanel();
    return;
  }
  dismissed = false;
  if (pinned) return;
  clearTimeout(closeTimer);
  const wait = view === "done" || view === "stopped" ? 1400 : 500;
  closeTimer = window.setTimeout(() => {
    closePanel();
    armIdle();
  }, wait);
}

seatMain.addEventListener("click", () => {
  if (panelOpen) {
    pinned = false;
    dismissed = wantsPanel();
    closePanel();
  } else {
    pinned = !wantsPanel();
    dismissed = false;
    openPanel();
  }
});
seatStop.addEventListener("click", () => socket?.send(JSON.stringify({ type: "panic" })));
seatSettings.addEventListener("click", async () => {
  if (!inTauri) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("show_settings").catch(() => undefined);
});

// ---------------------------------------------------------------- agent state

function onState(state: AgentState, text: string) {
  clearTimeout(settleTimer);
  if (state === "idle") {
    progressText = "";
    if (text === "Stopped") {
      onCaption("");
      setView("stopped", "Stopped");
      settleTimer = window.setTimeout(showIdleOrStatus, 1400);
    } else if (view === "working" || view === "speaking") {
      setView("done", "Done");
      settleTimer = window.setTimeout(showIdleOrStatus, 1100);
    } else {
      showIdleOrStatus();
    }
    return;
  }
  if (state === "listening") levels.fill(0);
  setView(state, text || (state === "working" ? "Working…" : ""));
}

function onRecording(active: boolean, events = 0, status = "") {
  recordingActive = active;
  recordingLabel = status || (events > 0 ? `Recording · ${events}` : "Recording");
  if (active) {
    if (view === "idle" || view === "recording" || view === "watching" || view === "done") {
      clearTimeout(settleTimer);
      setView("recording", recordingLabel);
    }
  } else if (view === "recording") {
    showIdleOrStatus();
  }
}

function onWatching(active: boolean, count = 0, label = "") {
  watchingActive = active;
  watchingLabel = label || (count > 1 ? `Watching ${count} windows` : "Watching");
  if (active) {
    if (!recordingActive && (view === "idle" || view === "watching" || view === "done")) {
      clearTimeout(settleTimer);
      setView("watching", watchingLabel);
    }
  } else if (view === "watching") {
    showIdleOrStatus();
  }
}

function onNotification(title: string, body = "") {
  const heading = title.trim();
  const detail = body.trim();
  const full = heading && detail ? `${heading}: ${detail}` : detail || heading;
  if (!full) return;
  if (view === "idle" || view === "done" || view === "watching" || view === "notification") {
    clearTimeout(settleTimer);
    setView("notification", full);
    settleTimer = window.setTimeout(showIdleOrStatus, 6000);
  }
}

function onProgress(step: number, total: number, label = "") {
  if (!total || total <= 0 || !step || step <= 0) {
    progressText = "";
    renderPanelText();
    measurePanel();
    return;
  }
  progressText = `Step ${step} of ${total}`;
  if (label && view === "working") lineText = label;
  renderPanelText();
  measurePanel();
}

// ---------------------------------------------------------------- waveform

const BAR_COUNT = 30;
const levels = new Array<number>(BAR_COUNT).fill(0);

function drawWave() {
  requestAnimationFrame(drawWave);
  if (view !== "listening" || !dockHere) return;
  const dpr = window.devicePixelRatio || 1;
  const w = wave.clientWidth;
  const h = wave.clientHeight;
  if (w === 0) return;
  if (wave.width !== Math.round(w * dpr)) {
    wave.width = Math.round(w * dpr);
    wave.height = Math.round(h * dpr);
  }
  const ctx = wave.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const step = w / BAR_COUNT;
  const bar = Math.max(2.5, step * 0.42);
  ctx.fillStyle = "#007cf7";
  levels.forEach((lv, i) => {
    const bh = Math.max(3, Math.pow(lv, 0.7) * (h - 4));
    ctx.globalAlpha = 0.35 + 0.65 * (i / BAR_COUNT);
    ctx.beginPath();
    ctx.roundRect(i * step + (step - bar) / 2, (h - bh) / 2, bar, bh, bar / 2);
    ctx.fill();
  });
}
requestAnimationFrame(drawWave);

function onLevel(v: number) {
  levels.shift();
  levels.push(clamp(v, 0, 1));
}

// ---------------------------------------------------------------- captions, ghost, glow

let captionTimer = 0;
let captionRaf = 0;
let pendingCaption: { text: string; streaming: boolean; final: boolean } | null = null;

function applyCaption(text: string, streaming: boolean, final: boolean) {
  clearTimeout(captionTimer);
  const trimmed = text.trim();
  captionText = trimmed;
  renderPanelText();
  measurePanel();
  if (!trimmed) return;
  const ttl = streaming && !final ? 12_000 : 2600 + trimmed.length * 55;
  captionTimer = window.setTimeout(() => {
    captionText = "";
    renderPanelText();
    measurePanel();
  }, ttl);
}

function onCaption(text: string, streaming = false, final = false) {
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

const MARK_LIFE = 75_000;
const RING_PAD = 6;
const NOTE_GAP = 10;
const EDGE = 12;
const ALERT_ICON = '<svg viewBox="0 0 24 24"><path d="M12 7v6.2"/><circle cx="12" cy="16.6" r="1.35"/></svg>';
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
      else badge.innerHTML = ALERT_ICON;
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

// ---------------------------------------------------------------- which monitor hosts the dock

function chosenMonitor(): number {
  return prefs.monitor < monitorCount ? prefs.monitor : 0;
}

function applyHosting() {
  const here = !inTauri || monitorIndex === chosenMonitor();
  if (here === dockHere && dock.dataset.on === (here ? "1" : "0")) return;
  dockHere = here;
  dock.dataset.on = here ? "1" : "0";
  if (here) {
    W = window.innerWidth;
    H = window.innerHeight;
    S.pv.jump(clamp(S.pv.t || span() / 2, margin(), span() - margin()));
    S.tuck.jump(1);
    S.tuck.to(0, TUCK);
    S.peek.jump(0);
    tucked = false;
    S.open.jump(0);
    panelOpen = false;
    setView(view, lineText);
    measurePanel();
    armIdle();
  } else {
    clearTimeout(idleTimer);
    clearTimeout(closeTimer);
    panelOpen = false;
    S.open.jump(0);
  }
  reportRegions(true);
  wake();
}

function onPrefs(next: UiPrefs) {
  const was = prefs;
  prefs = next;
  if (was.monitor !== next.monitor) applyHosting();
  if (!next.autohide && tucked) untuck();
  else armIdle();
}

// ---------------------------------------------------------------- agent link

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
    progressText = "";
    clearMarks();
    onRecording(false);
    onWatching(false);
    setTimeout(connect, 1500);
  };
}

async function bindShell() {
  const { invoke } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");
  monitorBounds = await invoke<MonitorBounds | null>("overlay_bounds").catch(() => null);
  monitorIndex = await invoke<number>("overlay_index").catch(() => 0);
  const monitors = await invoke<unknown[]>("monitors_list").catch(() => []);
  monitorCount = Math.max(1, monitors.length);
  prefs = await initUiPrefs(onPrefs);

  const saved = await invoke<{ edge?: Edge; along?: number } | null>("dock_state_load").catch(() => null);
  if (saved?.edge && ["left", "right", "top", "bottom"].includes(saved.edge)) edge = saved.edge;
  W = window.innerWidth;
  H = window.innerHeight;
  S.pv.jump(clamp((saved?.along ?? 0.5) * span(), margin(), span() - margin()));

  await listen<MonitorBounds>("overlay-bounds-changed", async (e) => {
    monitorBounds = e.payload;
    const list = await invoke<unknown[]>("monitors_list").catch(() => []);
    monitorCount = Math.max(1, list.length);
    applyHosting();
    W = window.innerWidth;
    H = window.innerHeight;
    S.pv.jump(clamp(S.pv.v, margin(), span() - margin()));
    measurePanel();
    reportRegions(true);
    wake();
  });
  await listen<{ x: number; y: number }>("dock-cursor", (e) => onCursor(e.payload.x, e.payload.y));
  await listen("dock-reset", () => {
    edge = "right";
    pinned = false;
    moveTo("right", H / 2);
    untuck();
  });
  await listen<string>("visibility", (e) => {
    document.body.dataset.visibility = e.payload;
  });
  await listen("panic-request", () => socket?.send(JSON.stringify({ type: "panic" })));

  dock.dataset.on = "";
  applyHosting();
  render();
  armIdle();
}

window.addEventListener("resize", () => {
  W = window.innerWidth;
  H = window.innerHeight;
  if (dockHere) {
    S.pv.jump(clamp(S.pv.v, margin(), span() - margin()));
    measurePanel();
    wake();
  }
});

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

function demo() {
  const script: Array<[number, () => void]> = [
    [1200, () => onState("listening", "")],
    [2600, () => onState("working", "“Open Notepad and start a new tab”")],
    [1500, () => (onProgress(1, 3, "Opening Notepad…"), onState("working", "Opening Notepad…"))],
    [900, () => (handle({ type: "glow", on: true }), onProgress(2, 3), onState("working", "Pressing Ctrl+T…"))],
    [1300, () => onGhost(window.innerWidth * 0.62 * devicePixelRatio, window.innerHeight * 0.55 * devicePixelRatio)],
    [1400, () => (onGhost(-1, -1), onState("speaking", "Notepad is open with a fresh tab."), onCaption("Notepad is open with a fresh tab."))],
    [2200, () => (handle({ type: "glow", on: false }), onState("idle", ""))],
    [1200, demoMarks],
    [6000, () => (onMarks([]), onState("idle", ""))],
    [1600, () => onState("confirm", "Delete 3 files (report.pdf, notes.txt, old.zip)?")],
    [3200, () => onState("idle", "Stopped")],
    [4200, () => onState("idle", "")],
  ];
  let i = 0;
  const next = () => {
    const [delay, fn] = script[i % script.length];
    i += 1;
    setTimeout(() => {
      fn();
      next();
    }, delay);
  };
  next();
  setInterval(() => view === "listening" && onLevel(0.15 + Math.random() * 0.75 * Math.abs(Math.sin(Date.now() / 300))), 50);
}

if (inTauri) {
  void bindShell();
  void connect();
} else {
  document.body.style.background = "linear-gradient(160deg, #6b7388, #3d4458)";
  dock.dataset.on = "1";
  W = window.innerWidth;
  H = window.innerHeight;
  S.pv.jump(H / 2);
  void initUiPrefs(onPrefs);
  setView("idle");
  window.addEventListener("pointermove", (e) => onCursor(e.clientX / scaleXY().sx, e.clientY / scaleXY().sy));
  demo();
  render();
  wake();
}

// first frame
S.ph.jump(120);

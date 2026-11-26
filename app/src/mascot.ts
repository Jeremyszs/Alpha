/**
 * Animated plush mascot for Alpha, crafted after OpenBot's fuzzy companions.
 *
 * Visual model:
 *   1. Volumetric plush cushion body (soft feathered silhouette + multi-layered
 *      directional brushed fur across the full surface + fine translucent rim
 *      whiskers), cached per (shape, color, pixelSize) in an offscreen canvas.
 *   2. 3D-projected warm-ivory capsule eyes sitting on a curved pillow surface:
 *      as gaze shifts (lookX, lookY), eyes foreshorten in perspective, tilt
 *      naturally with the head turn, and cast a soft contact shadow into the fur.
 *   3. Spring-driven motion: organic breathing, idle glance-and-tilt moments,
 *      natural single/double blinks, hover winks, audio-reactive listening bounce,
 *      and distinct expressions for every agent state.
 */

import { mix, parseHex, type Rgb, toHex } from "./color";

export type MascotShape =
  | "squircle"
  | "circle"
  | "pebble"
  | "triangle"
  | "hexagon"
  | "pentagon"
  | "capsule"
  | "diamond"
  | "cloud"
  | "square";

export type MascotMood =
  | "idle"
  | "listening"
  | "working"
  | "speaking"
  | "confirm"
  | "done"
  | "stopped"
  | "recording"
  | "watching"
  | "notification";

export const DEFAULT_MASCOT_SHAPE: MascotShape = "squircle";
export const DEFAULT_MASCOT_COLOR = "#2b8fff";

export const MASCOT_SHAPES: { id: MascotShape; name: string }[] = [
  { id: "squircle", name: "Squircle" },
  { id: "circle", name: "Orb" },
  { id: "pebble", name: "Pebble" },
  { id: "triangle", name: "Triangle" },
  { id: "hexagon", name: "Hexagon" },
  { id: "pentagon", name: "Pentagon" },
  { id: "capsule", name: "Capsule" },
  { id: "diamond", name: "Diamond" },
  { id: "cloud", name: "Cloud" },
  { id: "square", name: "Cube" },
];

export const MASCOT_COLORS: { name: string; hex: string }[] = [
  { name: "Sky", hex: "#2b8fff" },
  { name: "Coral", hex: "#ef4444" },
  { name: "Tangerine", hex: "#f97316" },
  { name: "Marigold", hex: "#eab308" },
  { name: "Lime", hex: "#84cc16" },
  { name: "Mint", hex: "#22c55e" },
  { name: "Teal", hex: "#14b8a6" },
  { name: "Cyan", hex: "#06b6d4" },
  { name: "Azure", hex: "#3b82f6" },
  { name: "Navy", hex: "#3b4b9c" },
  { name: "Indigo", hex: "#6366f1" },
  { name: "Violet", hex: "#8b5cf6" },
  { name: "Magenta", hex: "#d946ef" },
  { name: "Pink", hex: "#f472b6" },
  { name: "Berry", hex: "#be123c" },
  { name: "Cocoa", hex: "#8b5e3c" },
  { name: "Sand", hex: "#d6b98c" },
  { name: "Silver", hex: "#a3a3a3" },
];

export function normalizeMascotShape(raw: string | undefined | null): MascotShape {
  const s = (raw ?? "").trim().toLowerCase();
  return MASCOT_SHAPES.some((x) => x.id === s) ? (s as MascotShape) : DEFAULT_MASCOT_SHAPE;
}

// ---------------------------------------------------------------- silhouette geometry

/** Polar radius r(theta) in normalized units (fits comfortably inside canvas with fur margin). */
function shapeRadius(shape: MascotShape, a: number): number {
  const ca = Math.cos(a);
  const sa = Math.sin(a);
  switch (shape) {
    case "circle":
      return 0.375;
    case "squircle": {
      const n = 3.8;
      return 0.375 / (Math.abs(ca) ** n + Math.abs(sa) ** n) ** (1 / n);
    }
    case "square": {
      const n = 5.6;
      return 0.365 / (Math.abs(ca) ** n + Math.abs(sa) ** n) ** (1 / n);
    }
    case "pebble": {
      const ang = a - 0.22;
      const c = Math.cos(ang);
      const s = Math.sin(ang);
      const base = 1 / Math.hypot(c / 0.385, s / 0.33);
      return base * (1 + 0.045 * Math.cos(3 * ang + 0.5));
    }
    case "capsule": {
      const n = 3.6;
      return 1 / (Math.abs(ca / 0.415) ** n + Math.abs(sa / 0.285) ** n) ** (1 / n);
    }
    case "diamond": {
      const ang = a + Math.PI / 4;
      const n = 3.0;
      return 0.35 / (Math.abs(Math.cos(ang)) ** n + Math.abs(Math.sin(ang)) ** n) ** (1 / n);
    }
    case "triangle":
      return polygonRadius(a + Math.PI / 2, 3, 0.365, 0.25);
    case "pentagon":
      return polygonRadius(a + Math.PI / 2, 5, 0.375, 0.16);
    case "hexagon":
      return polygonRadius(a, 6, 0.38, 0.13);
    case "cloud":
      return 0.335 + 0.055 * Math.cos(4 * a) + 0.015 * Math.cos(8 * a);
  }
}

function polygonRadius(a: number, sides: number, scale: number, roundness: number): number {
  const sector = (Math.PI * 2) / sides;
  const local = (((a % sector) + sector) % sector) - sector / 2;
  const sharp = Math.cos(sector / 2) / Math.cos(local);
  const smooth = 1 / (roundness + (1 - roundness) / sharp);
  return scale * (0.86 + 0.14 * smooth) * Math.min(1.14, smooth);
}

function mulberry32(seed: number): () => number {
  let t = seed >>> 0;
  return () => {
    t = (t + 0x6d2b79f5) | 0;
    let r = Math.imul(t ^ (t >>> 15), 1 | t);
    r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r;
    return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
  };
}

function hashStr(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

const cssRgb = ([r, g, b]: Rgb, a = 1) =>
  a >= 1
    ? `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)})`
    : `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)} / ${a.toFixed(3)})`;

// ---------------------------------------------------------------- plush body sprite cache

const bodyCache = new Map<string, HTMLCanvasElement>();

function traceShape(ctx: CanvasRenderingContext2D, shape: MascotShape, cx: number, cy: number, px: number, scale = 1) {
  const N = 160;
  ctx.beginPath();
  for (let i = 0; i <= N; i++) {
    const a = (i / N) * Math.PI * 2;
    const r = shapeRadius(shape, a) * px * scale;
    const x = cx + Math.cos(a) * r;
    const y = cy + Math.sin(a) * r;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.closePath();
}

function getPlushBody(shape: MascotShape, hex: string, px: number): HTMLCanvasElement {
  const key = `${shape}:${hex.toLowerCase()}:${px}`;
  const hit = bodyCache.get(key);
  if (hit) return hit;

  const canvas = document.createElement("canvas");
  canvas.width = px;
  canvas.height = px;
  const ctx = canvas.getContext("2d")!;
  const cx = px / 2;
  const cy = px / 2;

  const baseRgb = parseHex(hex) ?? parseHex(DEFAULT_MASCOT_COLOR)!;
  const softTop = mix(baseRgb, [1, 1, 1], 0.28);
  const brightTip = mix(baseRgb, [1, 1, 1], 0.5);
  const midShade = mix(baseRgb, [0, 0, 0], 0.16);
  const deepShade = mix(baseRgb, [0, 0, 0], 0.36);

  const rand = mulberry32(hashStr(shape) ^ 0x9e3779b9);

  // 1. Soft feathered plush under-halo (eliminates any hard vector edge)
  ctx.save();
  ctx.filter = `blur(${Math.max(1, px * 0.018).toFixed(2)}px)`;
  traceShape(ctx, shape, cx, cy, px, 1.005);
  ctx.fillStyle = cssRgb(baseRgb, 0.92);
  ctx.fill();
  ctx.restore();

  // 2. Dense soft outer fur wisps (two passes: deeper base tufts + fine airy outer tips)
  ctx.lineCap = "round";
  const rimCount = Math.max(220, Math.min(620, Math.round(px * 3.4)));
  for (let i = 0; i < rimCount; i++) {
    const a = (i / rimCount) * Math.PI * 2 + (rand() - 0.5) * 0.035;
    const r = shapeRadius(shape, a) * px;
    const fine = i % 2 === 0;
    const len = px * (fine ? 0.022 + rand() * 0.042 : 0.016 + rand() * 0.026);
    const curl = (rand() - 0.5) * 0.48;
    const x0 = cx + Math.cos(a) * (r - px * 0.03);
    const y0 = cy + Math.sin(a) * (r - px * 0.03);
    const x1 = cx + Math.cos(a + curl * 0.18) * (r + len);
    const y1 = cy + Math.sin(a + curl * 0.18) * (r + len);

    // Soft top-left ambient light vs bottom-right shadow
    const light = 0.5 - 0.5 * Math.cos(a + Math.PI * 0.68);
    const col = light > 0.5
      ? mix(baseRgb, brightTip, (light - 0.5) * 1.15)
      : mix(baseRgb, deepShade, (0.5 - light) * 0.95);
    ctx.strokeStyle = cssRgb(col, fine ? 0.36 + rand() * 0.34 : 0.62 + rand() * 0.28);
    ctx.lineWidth = Math.max(0.6, px * (fine ? 0.007 + rand() * 0.006 : 0.012 + rand() * 0.009));
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  }

  // 3. Soft volumetric cushion fill (matte velvet, no plastic hotspot!)
  ctx.save();
  traceShape(ctx, shape, cx, cy, px, 1);
  const bodyGrad = ctx.createRadialGradient(
    cx - px * 0.1,
    cy - px * 0.16,
    px * 0.05,
    cx + px * 0.03,
    cy + px * 0.06,
    px * 0.48,
  );
  bodyGrad.addColorStop(0, toHex(softTop));
  bodyGrad.addColorStop(0.55, toHex(baseRgb));
  bodyGrad.addColorStop(0.88, toHex(midShade));
  bodyGrad.addColorStop(1, toHex(deepShade));
  ctx.fillStyle = bodyGrad;
  ctx.fill();

  // 4. Clipped full-surface brushed plush fur texture (gives the tactile fluffy look from the reference)
  ctx.clip();

  // Soft pillow rim lighting (bright top edge + subtle lower-right ambient occlusion)
  const topLight = ctx.createLinearGradient(cx - px * 0.15, cy - px * 0.42, cx + px * 0.15, cy + px * 0.42);
  topLight.addColorStop(0, cssRgb(brightTip, 0.32));
  topLight.addColorStop(0.32, cssRgb(softTop, 0.06));
  topLight.addColorStop(0.75, "rgb(0 0 0 / 0)");
  topLight.addColorStop(1, cssRgb(deepShade, 0.28));
  ctx.fillStyle = topLight;
  ctx.fillRect(0, 0, px, px);

  // Multi-layered directional fur fibers across the whole body (flowing gently outward & down)
  const fiberCount = Math.max(260, Math.min(1100, Math.round(px * 5.2)));
  for (let i = 0; i < fiberCount; i++) {
    const ang = rand() * Math.PI * 2;
    const distNorm = Math.sqrt(rand());
    const rad = distNorm * shapeRadius(shape, ang) * px * 0.99;
    const fx = cx + Math.cos(ang) * rad;
    const fy = cy + Math.sin(ang) * rad;

    // Fur flows softly in a swirling organic field
    const swirl = Math.sin(fx * 0.045 + fy * 0.03) * 0.45 + Math.PI * 0.38;
    const dir = swirl + (rand() - 0.5) * 0.85;
    const len = px * (0.022 + rand() * 0.038);
    const isLight = rand() > 0.46;
    const col = isLight ? brightTip : deepShade;
    const alpha = isLight ? 0.075 + rand() * 0.095 : 0.065 + rand() * 0.085;

    ctx.strokeStyle = cssRgb(col, alpha);
    ctx.lineWidth = Math.max(0.55, px * (0.007 + rand() * 0.008));
    ctx.beginPath();
    ctx.moveTo(fx, fy);
    ctx.quadraticCurveTo(
      fx + Math.cos(dir + 0.25) * len * 0.55,
      fy + Math.sin(dir + 0.25) * len * 0.55,
      fx + Math.cos(dir) * len,
      fy + Math.sin(dir) * len,
    );
    ctx.stroke();
  }

  // Subtle fluffy vignette along the inner edge so the pillow feels plump & rounded
  const edgeShade = ctx.createRadialGradient(cx, cy - px * 0.02, px * 0.22, cx, cy, px * 0.44);
  edgeShade.addColorStop(0, "rgb(0 0 0 / 0)");
  edgeShade.addColorStop(0.72, "rgb(0 0 0 / 0)");
  edgeShade.addColorStop(1, cssRgb(deepShade, 0.26));
  ctx.fillStyle = edgeShade;
  ctx.fillRect(0, 0, px, px);

  ctx.restore();

  if (bodyCache.size > 64) {
    const first = bodyCache.keys().next().value;
    if (first) bodyCache.delete(first);
  }
  bodyCache.set(key, canvas);
  return canvas;
}

// ---------------------------------------------------------------- 3D curved-surface eyes

type EyePose = {
  /** -1..1 gaze offset */
  lookX: number;
  lookY: number;
  /** 0.06 (closed) .. 1.3 (wide) height scale per eye */
  leftH: number;
  rightH: number;
  /** width scale per eye */
  leftW: number;
  rightW: number;
  /** happy curved arc (0..1) */
  happy: number;
  /** sad/droopy tilt (0..1) */
  sad: number;
};

function drawEyes(ctx: CanvasRenderingContext2D, size: number, shape: MascotShape, pose: EyePose) {
  const cx = size / 2;
  const cy = size / 2 + (shape === "triangle" ? size * 0.05 : -size * 0.02);

  // Spherical/pillow surface projection:
  // When lookX moves right, the pair shifts right, rotates subtly with the head turn,
  // and the far eye foreshortens (narrower + slightly smaller) just like the OpenBot plushie!
  const spread = shape === "triangle" ? size * 0.088 : shape === "capsule" ? size * 0.128 : size * 0.106;
  const baseW = size * 0.064;
  const baseH = size * 0.132;

  const gx = pose.lookX * size * 0.125;
  const gy = pose.lookY * size * 0.095;
  const turnTilt = pose.lookX * 0.26 * (pose.lookY < 0 ? 1.15 : 0.75);

  const drawOne = (side: -1 | 1, wScale: number, hScale: number) => {
    // Perspective depth factor: eye on the side we're turning toward wraps around the pillow curve
    const wrap = Math.max(0, side * pose.lookX); // 0..1 when turning toward this eye's side
    const foreshorten = 1 - wrap * 0.34;
    const depthScale = 1 - wrap * 0.14;

    // Slight curve Compression so the far eye hugs the contour
    const localSpread = spread * (1 - Math.abs(pose.lookX) * 0.16);
    const ex = cx + side * localSpread + gx;
    const ey = cy + gy - side * pose.lookX * size * 0.018;

    const ew = baseW * wScale * foreshorten;
    const eh = Math.max(size * 0.016, baseH * hScale * depthScale);

    ctx.save();
    ctx.translate(ex, ey);
    ctx.rotate(turnTilt + (pose.sad > 0.05 ? side * -0.22 * pose.sad : 0));

    if (pose.happy > 0.5) {
      // Joyful curved plush eye (^ ^)
      ctx.strokeStyle = "#f6efe3";
      ctx.lineWidth = Math.max(1.8, size * 0.04);
      ctx.lineCap = "round";
      ctx.shadowColor = "rgb(0 0 0 / 0.32)";
      ctx.shadowBlur = size * 0.032;
      ctx.shadowOffsetY = size * 0.016;
      ctx.beginPath();
      ctx.arc(0, size * 0.02, ew * 0.95, Math.PI * 1.14, Math.PI * 1.86);
      ctx.stroke();
      ctx.restore();
      return;
    }

    const rx = ew / 2;
    const ry = eh / 2;
    const r = Math.min(rx, ry);

    // 1. Soft recessed contact shadow into the fur
    ctx.save();
    ctx.fillStyle = "rgb(0 0 0 / 0.24)";
    ctx.filter = `blur(${Math.max(0.8, size * 0.016).toFixed(2)}px)`;
    ctx.beginPath();
    ctx.roundRect(-rx + size * 0.006, -ry + size * 0.018, ew, eh, r);
    ctx.fill();
    ctx.restore();

    // 2. Warm-ivory 3D plush pill eye (creamy matte felt/enamel look)
    const g = ctx.createLinearGradient(-rx * 0.4, -ry, rx * 0.4, ry);
    g.addColorStop(0, "#fdf8ef");
    g.addColorStop(0.55, "#f0e5d2");
    g.addColorStop(1, "#cbbba1");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.roundRect(-rx, -ry, ew, eh, r);
    ctx.fill();

    // 3. Delicate inner top-left rim highlight
    if (eh > size * 0.045) {
      ctx.strokeStyle = "rgb(255 255 255 / 0.55)";
      ctx.lineWidth = Math.max(0.6, size * 0.009);
      ctx.beginPath();
      ctx.roundRect(-rx + 0.5, -ry + 0.5, Math.max(1, ew - 1), Math.max(1, eh - 1), r);
      ctx.stroke();
    }
    ctx.restore();
  };

  drawOne(-1, pose.leftW, pose.leftH);
  drawOne(1, pose.rightW, pose.rightH);
}

// ---------------------------------------------------------------- live controller

export type MascotController = {
  setAppearance: (shape: MascotShape, color: string) => void;
  setMood: (mood: MascotMood) => void;
  setAudioLevel: (level: number) => void;
  setPointer: (clientX: number | null, clientY: number | null) => void;
  triggerWink: () => void;
  setPaused: (paused: boolean) => void;
  destroy: () => void;
};

const reduceMotion = () =>
  typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

export function renderStaticMascot(
  canvas: HTMLCanvasElement,
  shape: MascotShape,
  color: string,
  sizeCss: number,
  mood: MascotMood = "idle",
) {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const px = Math.max(16, Math.round(sizeCss * dpr));
  if (canvas.width !== px || canvas.height !== px) {
    canvas.width = px;
    canvas.height = px;
  }
  const ctx = canvas.getContext("2d")!;
  ctx.clearRect(0, 0, px, px);
  const body = getPlushBody(shape, color, px);
  ctx.drawImage(body, 0, 0, px, px);
  const pose: EyePose =
    mood === "done"
      ? { lookX: 0, lookY: 0, leftH: 1, rightH: 1, leftW: 1, rightW: 1, happy: 1, sad: 0 }
      : mood === "stopped"
        ? { lookX: 0, lookY: 0.2, leftH: 0.55, rightH: 0.55, leftW: 1, rightW: 1, happy: 0, sad: 1 }
        : { lookX: 0.16, lookY: -0.06, leftH: 1, rightH: 1, leftW: 1, rightW: 1, happy: 0, sad: 0 };
  drawEyes(ctx, px, shape, pose);
}

export function createMascot(
  canvas: HTMLCanvasElement,
  opts: { size: number; shape?: MascotShape; color?: string; mood?: MascotMood; interactive?: boolean },
): MascotController {
  let shape: MascotShape = opts.shape ?? DEFAULT_MASCOT_SHAPE;
  let color: string = opts.color ?? DEFAULT_MASCOT_COLOR;
  let mood: MascotMood = opts.mood ?? "idle";
  let audioLevel = 0;
  let pointer: { x: number; y: number } | null = null;
  let paused = false;
  let destroyed = false;
  let raf = 0;
  let lastNow = performance.now();

  // Blink, wink, and playful idle glance state
  let nextBlinkAt = lastNow + 2000 + Math.random() * 2400;
  let blinkUntil = 0;
  let doubleBlinkQueued = false;
  let winkUntil = 0;
  let winkSide: -1 | 1 = 1;
  let nextGlanceAt = lastNow + 1800 + Math.random() * 2600;
  let idleGlanceX = 0;
  let idleGlanceY = 0;

  // Underdamped spring state for organic gaze & squash-and-stretch
  let lookX = 0;
  let lookY = 0;
  let vLookX = 0;
  let vLookY = 0;
  let curLeftH = 1;
  let curRightH = 1;
  let popVel = 0;
  let popScale = 0;

  const drawFrame = (now: number) => {
    raf = 0;
    if (destroyed) return;
    const dt = Math.min(1 / 30, Math.max(0.004, (now - lastNow) / 1000));
    lastNow = now;

    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const px = Math.max(16, Math.round(opts.size * dpr));
    if (canvas.width !== px || canvas.height !== px) {
      canvas.width = px;
      canvas.height = px;
    }
    const ctx = canvas.getContext("2d")!;
    ctx.clearRect(0, 0, px, px);

    const staticMode = reduceMotion();
    const t = now / 1000;

    // 1. Playful idle glances (occasionally looks up-right / left like the reference!)
    if (!staticMode && !pointer && mood === "idle" && now >= nextGlanceAt) {
      if (Math.random() < 0.38) {
        idleGlanceX = 0;
        idleGlanceY = 0;
      } else {
        idleGlanceX = (Math.random() > 0.5 ? 1 : -1) * (0.45 + Math.random() * 0.45);
        idleGlanceY = -0.35 + Math.random() * 0.45;
      }
      nextGlanceAt = now + 2200 + Math.random() * 3000;
    }

    // 2. Target gaze from pointer or mood
    let targetX = idleGlanceX;
    let targetY = idleGlanceY;
    if (!staticMode && pointer) {
      const rect = canvas.getBoundingClientRect();
      if (rect.width > 0) {
        const dx = pointer.x - (rect.left + rect.width / 2);
        const dy = pointer.y - (rect.top + rect.height / 2);
        const dist = Math.hypot(dx, dy) || 1;
        const reach = Math.min(1, dist / 150);
        targetX = (dx / dist) * reach;
        targetY = (dy / dist) * reach;
      }
    } else if (!staticMode) {
      if (mood === "working" || mood === "watching") {
        targetX = Math.sin(t * 2.2) * 0.85;
        targetY = Math.sin(t * 1.1) * 0.22 - 0.14;
      } else if (mood === "listening") {
        targetX = Math.sin(t * 1.4) * 0.18;
        targetY = -0.22;
      } else if (mood === "confirm" || mood === "notification") {
        targetX = Math.sin(t * 1.8) * 0.45;
        targetY = -0.24;
      } else if (mood === "speaking") {
        targetX = Math.sin(t * 2.6) * 0.28;
        targetY = -0.1 + Math.sin(t * 5.2) * 0.1;
      }
    }

    // Spring-step gaze (gives lively cushiony follow with tiny overshoot)
    const kGaze = 95;
    const dGaze = 14;
    vLookX += (kGaze * (targetX - lookX) - dGaze * vLookX) * dt;
    vLookY += (kGaze * (targetY - lookY) - dGaze * vLookY) * dt;
    lookX += vLookX * dt;
    lookY += vLookY * dt;

    // Pop spring (triggered on wink / hover / mood change)
    popVel += (-180 * popScale - 16 * popVel) * dt;
    popScale += popVel * dt;

    // 3. Natural single & occasional double blinks
    if (!staticMode && now >= nextBlinkAt && mood !== "done") {
      blinkUntil = now + 125;
      if (doubleBlinkQueued) {
        doubleBlinkQueued = false;
        nextBlinkAt = now + 2800 + Math.random() * 3400;
      } else if (Math.random() < 0.24) {
        doubleBlinkQueued = true;
        nextBlinkAt = now + 230;
      } else {
        nextBlinkAt = now + 2400 + Math.random() * 3200;
      }
    }
    const blinking = !staticMode && now < blinkUntil;
    const winking = !staticMode && now < winkUntil;

    // 4. Mood-driven eye heights
    let targetLeftH = 1;
    let targetRightH = 1;
    let leftW = 1;
    let rightW = 1;
    let happy = 0;
    let sad = 0;

    switch (mood) {
      case "listening":
        targetLeftH = 1.18 + audioLevel * 0.24;
        targetRightH = 1.18 + audioLevel * 0.24;
        leftW = 1.1;
        rightW = 1.1;
        break;
      case "working":
        targetLeftH = 0.64;
        targetRightH = 0.64;
        leftW = 1.14;
        rightW = 1.14;
        break;
      case "speaking":
        targetLeftH = 0.9 + Math.abs(Math.sin(t * 7.8)) * 0.22;
        targetRightH = 0.9 + Math.abs(Math.sin(t * 7.8)) * 0.22;
        break;
      case "confirm":
      case "notification":
        targetLeftH = 1.18;
        targetRightH = 0.86;
        break;
      case "done":
        happy = 1;
        break;
      case "stopped":
        targetLeftH = 0.54;
        targetRightH = 0.54;
        sad = 1;
        break;
      case "recording":
      case "watching":
        targetLeftH = 1.15;
        targetRightH = 1.15;
        break;
      default:
        break;
    }

    if (blinking) {
      targetLeftH = 0.08;
      targetRightH = 0.08;
    } else if (winking) {
      if (winkSide === 1) targetRightH = 0.09;
      else targetLeftH = 0.09;
    }

    const eyeLerp = Math.min(1, dt * (blinking ? 38 : 16));
    curLeftH += (targetLeftH - curLeftH) * eyeLerp;
    curRightH += (targetRightH - curRightH) * eyeLerp;

    // 5. Body cushion breathing, lean, and squash-and-stretch
    let sx = 1 + popScale * 0.08;
    let sy = 1 - popScale * 0.06;
    let bobY = 0;
    let rot = lookX * 0.075;
    if (!staticMode) {
      if (mood === "working") {
        const pulse = Math.sin(t * 4.4);
        sx += pulse * 0.035;
        sy -= pulse * 0.035;
        bobY = Math.sin(t * 4.4 - 0.8) * px * 0.02;
      } else if (mood === "listening") {
        const lift = 0.025 + audioLevel * 0.09;
        sx -= lift * 0.45;
        sy += lift * 0.7;
        bobY = -audioLevel * px * 0.045;
      } else if (mood === "speaking") {
        const talk = Math.sin(t * 9.5);
        sx += talk * 0.042;
        sy -= talk * 0.042;
        bobY = -Math.abs(talk) * px * 0.024;
      } else if (mood === "confirm" || mood === "notification") {
        const hop = Math.max(0, Math.sin(t * 4.4));
        bobY = -hop * px * 0.04;
        rot += Math.sin(t * 2.2) * 0.06;
      } else if (mood === "done") {
        const joy = Math.abs(Math.sin(t * 5.2));
        bobY = -joy * px * 0.036;
        sx += joy * 0.036;
        sy -= joy * 0.024;
      } else {
        const breath = Math.sin(t * 1.9);
        sx += breath * 0.02;
        sy -= breath * 0.02;
        bobY = Math.sin(t * 1.55) * px * 0.014;
      }
    }

    const body = getPlushBody(shape, color, px);
    ctx.save();
    ctx.translate(px / 2, px / 2 + bobY);
    if (rot) ctx.rotate(rot);
    ctx.scale(sx, sy);
    ctx.translate(-px / 2, -px / 2);
    ctx.drawImage(body, 0, 0, px, px);
    drawEyes(ctx, px, shape, {
      lookX,
      lookY,
      leftH: curLeftH,
      rightH: curRightH,
      leftW,
      rightW,
      happy,
      sad,
    });
    ctx.restore();

    if (!paused && !staticMode) {
      raf = requestAnimationFrame(drawFrame);
    }
  };

  const kick = () => {
    if (destroyed) return;
    if (!raf) {
      lastNow = performance.now();
      raf = requestAnimationFrame(drawFrame);
    }
  };

  const triggerWink = () => {
    winkSide = Math.random() > 0.5 ? 1 : -1;
    winkUntil = performance.now() + 260;
    popVel = 3.2;
    kick();
  };

  const onEnter = () => {
    if (!opts.interactive) return;
    triggerWink();
  };
  const onMove = (ev: PointerEvent) => {
    if (!opts.interactive) return;
    pointer = { x: ev.clientX, y: ev.clientY };
  };
  const onLeave = () => {
    if (!opts.interactive) return;
    pointer = null;
  };

  if (opts.interactive) {
    canvas.addEventListener("pointerenter", onEnter);
    window.addEventListener("pointermove", onMove, { passive: true });
    canvas.addEventListener("pointerleave", onLeave);
  }

  kick();

  return {
    setAppearance(nextShape, nextColor) {
      if (nextShape !== shape || nextColor !== color) popVel = 2.6;
      shape = nextShape;
      color = nextColor;
      kick();
    },
    setMood(nextMood) {
      if (nextMood !== mood) popVel = 2.2;
      mood = nextMood;
      kick();
    },
    setAudioLevel(level) {
      audioLevel = Math.max(0, Math.min(1, level));
    },
    setPointer(x, y) {
      pointer = x === null || y === null ? null : { x, y };
    },
    triggerWink,
    setPaused(nextPaused) {
      paused = nextPaused;
      if (paused && raf) {
        cancelAnimationFrame(raf);
        raf = 0;
      } else if (!paused) {
        kick();
      }
    },
    destroy() {
      destroyed = true;
      if (raf) cancelAnimationFrame(raf);
      if (opts.interactive) {
        canvas.removeEventListener("pointerenter", onEnter);
        window.removeEventListener("pointermove", onMove);
        canvas.removeEventListener("pointerleave", onLeave);
      }
    },
  };
}

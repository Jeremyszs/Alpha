/**
 * Launch animation. Every overlay window plays its own copy:
 *
 *   1. Paint balls hit the screen, sparse at first, then a flurry, until a coverage
 *      pass leaves no gap.
 *   2. On the dock's screen the paint deepens and a greeting is set straight on it.
 *   3. Every splash pulls its streaks in and shrinks into its own dot.
 *   4. The dots flow to the middle of the dock's screen and merge like liquid (a gooey
 *      SVG filter), turning into the dock color. Dots on other screens fly off toward
 *      the dock's screen, and matching dots come in through the shared edge.
 *   5. The merged drop wobbles with each dot it swallows, flies to the dock's wall as a
 *      teardrop, splats flat against it into the tucked strip, and the dock swells out.
 *
 * Click anywhere or press Esc to skip. Reduced motion never plays it.
 */
import "@fontsource-variable/caveat";
import "./intro.css";
import appIconUrl from "../src-tauri/icons/128x128.png";
import { mix, parseHex, type Rgb, toHex } from "./color";

export const BRAND = "Alpha";

/** Apple-like system blues, from deep to pale. */
const PAINT = ["#0a84ff", "#0071e3", "#409cff", "#5ac8fa", "#64d2ff", "#8fd3ff"];
const FLOOD = "#3a9dff";

// Milliseconds from the start. Later phases are driven by the physics, not the clock.
const T = {
  splatEnd: 1300,
  flood: [1100, 1450],
  hello: 1450, // greeting starts
  scrimIn: [1350, 1900],
  hold: 4500, // greeting starts leaving
  scrimOut: [4900, 5400],
  shrinkStart: 4800, // first splash starts shrinking
  shrinkSpread: 700, // last one starts this much later
  shrinkLength: 650,
  incoming: [5000, 5800], // when other screens' dots start toward this one
  give: 18000, // safety stop: only reached if the physics never settles
} as const;

const DROP_R = 22; // radius of the merged drop, CSS px
const GOO_BLUR = 4.5;
const MELT_BLUR = 4.4;
/** Backing-store scale cap for the canvases: the goo blur hides anything finer. */
const MAX_SCALE = 1.5;

export type Rect = { x: number; y: number; w: number; h: number };

export type IntroTarget = {
  /** Centre of the tucked strip, CSS px. */
  x: number;
  y: number;
  /** Strip size: depth away from the wall and band along it. */
  depth: number;
  band: number;
  /** Unit vector pointing out through the wall. */
  out: [number, number];
};

export type IntroOptions = {
  /** This window hosts the dock: greeting, merge and landing happen here. */
  main: boolean;
  dockColor: string;
  sound: boolean;
  /** Other screens: the dock screen's centre, in this window's CSS px (usually off-screen). */
  mainCenter: { x: number; y: number } | null;
  /** Dock screen: the other screens' rectangles in this window's CSS px. */
  others: Rect[];
  target: () => IntroTarget;
  /** The dock's live outline (SVG path in window CSS px) and the offset it is drawn at. */
  dockShape: () => { d: string; dx: number; dy: number };
  /** Put the (still invisible) dock at its final shape so its outline can be read. */
  onEmerge: () => void;
  /** The painted outline now matches the dock: show the real one. */
  onLand: () => void;
  onDone: () => void;
  /** A click on the paint: tell every window to skip. */
  onRequestSkip: () => void;
  /** Slow motion for tuning in the browser preview (1 = real time). */
  slow?: number;
  /** Browser preview only: start this many ms into the animation (stepped mode). */
  from?: number;
  /** Log frame times per stage when the intro ends (also kept on window.__introPerf). */
  perf?: boolean;
};

export type IntroHandle = { skip: () => void };

type Splat = {
  x: number;
  y: number;
  r: number;
  t: number;
  color: string;
  rgb: Rgb;
  gloss: string;
  angle: number;
  shape: number[];
  arms: { a: number; len: number; w: number }[];
  drops: { a: number; d: number; r: number }[];
  baked: boolean;
  /** When it starts shrinking, and the dot radius it ends at. */
  shrinkAt: number;
  dotR: number;
  dotted: boolean;
};

type Dot = {
  x: number;
  y: number;
  vx: number;
  vy: number;
  r: number;
  rgb: Rgb;
  moveAt: number;
  alive: boolean;
};

const rand = (a: number, b: number) => a + Math.random() * (b - a);
const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
const prog = (t: number, [a, b]: readonly [number, number]) => clamp01((t - a) / (b - a));
const easeOutCubic = (k: number) => 1 - (1 - k) ** 3;
const easeInOutCubic = (k: number) => (k < 0.5 ? 4 * k * k * k : 1 - (-2 * k + 2) ** 3 / 2);
const easeOutBack = (k: number) => {
  const c = 1.9;
  return 1 + (c + 1) * (k - 1) ** 3 + c * (k - 1) ** 2;
};
const lerp = (a: number, b: number, k: number) => a + (b - a) * k;
const css = ([r, g, b]: Rgb) => `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)})`;

// ---------------------------------------------------------------- splats

function makeSplats(W: number, H: number): Splat[] {
  const cell = Math.max(W, H) / 5;
  const cols = Math.max(2, Math.round(W / cell));
  const rows = Math.max(2, Math.round(H / cell));
  const spots: { x: number; y: number; r: number }[] = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      spots.push({
        x: ((c + 0.5) * W) / cols + rand(-0.3, 0.3) * cell,
        y: ((r + 0.5) * H) / rows + rand(-0.3, 0.3) * cell,
        r: cell * rand(0.5, 0.82),
      });
    }
  }
  const covered = (x: number, y: number) => spots.some((s) => Math.hypot(x - s.x, y - s.y) < s.r * 0.86);
  const sx = 30;
  const sy = Math.max(12, Math.round((sx * H) / W));
  for (let j = 0; j <= sy; j++) {
    for (let i = 0; i <= sx; i++) {
      const x = (i / sx) * W;
      const y = (j / sy) * H;
      if (!covered(x, y)) spots.push({ x: x + rand(-0.1, 0.1) * cell, y: y + rand(-0.1, 0.1) * cell, r: cell * rand(0.45, 0.62) });
    }
  }
  for (let i = spots.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [spots[i], spots[j]] = [spots[j], spots[i]];
  }
  const big = spots.splice(0, 3).sort((a, b) => b.r - a.r);
  big.forEach((b) => (b.r = Math.max(b.r, cell * 0.78)));
  spots.unshift(...big);
  const n = spots.length;
  const maxR = Math.max(...spots.map((s) => s.r));
  return spots.map((s, i) => {
    const N = 48;
    const ph = [rand(0, 6.3), rand(0, 6.3), rand(0, 6.3)];
    const shape = Array.from({ length: N }, (_, j) => {
      const a = (j / N) * Math.PI * 2;
      return 0.9 + 0.07 * Math.sin(3 * a + ph[0]) + 0.05 * Math.sin(5 * a + ph[1]) + 0.03 * Math.sin(8 * a + ph[2]);
    });
    const color = PAINT[Math.floor(Math.random() * PAINT.length)];
    const rgb = parseHex(color)!;
    return {
      ...s,
      t: T.splatEnd * (i / n) ** 0.72,
      color,
      rgb,
      gloss: toHex(mix(rgb, [1, 1, 1], 0.32)),
      angle: rand(0, Math.PI * 2),
      shape,
      arms: Array.from({ length: Math.floor(rand(4, 9)) }, () => ({ a: rand(0, Math.PI * 2), len: rand(1.15, 1.7), w: rand(0.07, 0.14) })),
      drops: Array.from({ length: Math.floor(rand(3, 8)) }, () => ({ a: rand(0, Math.PI * 2), d: rand(1.15, 1.75), r: rand(0.03, 0.085) })),
      baked: false,
      shrinkAt: T.shrinkStart + Math.random() * T.shrinkSpread,
      dotR: 5 + 3.5 * (s.r / maxR),
      dotted: false,
    };
  });
}

const BLOB_N = 48;
const BLOB_COS = Array.from({ length: BLOB_N }, (_, i) => Math.cos((i / BLOB_N) * Math.PI * 2));
const BLOB_SIN = Array.from({ length: BLOB_N }, (_, i) => Math.sin((i / BLOB_N) * Math.PI * 2));

/** Adds the blob outline as a new subpath (call beginPath first when starting a fresh path). */
function blobPath(ctx: CanvasRenderingContext2D, shape: number[], r: number, flat: number, ox = 0, oy = 0) {
  const N = BLOB_N;
  const px = (i: number) => {
    const j = i % N;
    return ox + BLOB_COS[j] * lerp(shape[j], 1, flat) * r;
  };
  const py = (i: number) => {
    const j = i % N;
    return oy + BLOB_SIN[j] * lerp(shape[j], 1, flat) * r;
  };
  ctx.moveTo((px(0) + px(1)) / 2, (py(0) + py(1)) / 2);
  for (let i = 1; i <= N; i++) {
    const ax = px(i);
    const ay = py(i);
    ctx.quadraticCurveTo(ax, ay, (ax + px(i + 1)) / 2, (ay + py(i + 1)) / 2);
  }
  ctx.closePath();
}

/**
 * k: 0..1 growth after the hit. sh: 0..1 shrink into a dot (streaks pulled in first).
 * Body, streaks and droplets share one colour, so they go out as one path and one fill
 * (every subpath winds the same way, so nonzero filling never punches holes).
 */
function drawSplat(ctx: CanvasRenderingContext2D, s: Splat, k: number, sh = 0) {
  const pull = clamp01(sh / 0.45); // streaks and droplets go back in first
  const body = easeInOutCubic(clamp01((sh - 0.2) / 0.8)); // then the body contracts
  const g = easeOutBack(clamp01(k));
  const radius = lerp(s.r * g, s.dotR, body);
  const impact = 1 - clamp01(k * 1.6);
  ctx.save();
  ctx.translate(s.x, s.y);
  ctx.rotate(s.angle + body * 1.2);
  ctx.scale(1 + 0.5 * impact, 1 - 0.32 * impact);
  ctx.fillStyle = s.color;
  ctx.beginPath();
  blobPath(ctx, s.shape, radius, body);

  const keep = 1 - easeInOutCubic(pull);
  if (keep > 0.01) {
    const reach = easeOutCubic(clamp01(k * 1.2)) * keep;
    const tip = clamp01(k * 2);
    for (const arm of s.arms) {
      const ca = Math.cos(arm.a);
      const sa = Math.sin(arm.a);
      const r0 = radius * 0.8;
      const r1 = r0 + s.r * (arm.len - 0.8) * reach;
      const w = s.r * arm.w * (0.4 + 0.6 * keep);
      const nx = -sa * w;
      const ny = ca * w;
      ctx.moveTo(ca * r0 - nx, sa * r0 - ny);
      ctx.quadraticCurveTo(ca * (r0 + r1) * 0.5 - nx * 0.25, sa * (r0 + r1) * 0.5 - ny * 0.25, ca * r1, sa * r1);
      ctx.quadraticCurveTo(ca * (r0 + r1) * 0.5 + nx * 0.25, sa * (r0 + r1) * 0.5 + ny * 0.25, ca * r0 + nx, sa * r0 + ny);
      ctx.closePath();
      const tr = w * 0.62 * tip;
      if (tr > 0.05) {
        ctx.moveTo(ca * r1 + tr, sa * r1);
        ctx.arc(ca * r1, sa * r1, tr, 0, Math.PI * 2);
      }
    }
    const fly = easeOutCubic(clamp01(k * 1.3)) * keep;
    const grow = clamp01(k * 3) * keep;
    for (const d of s.drops) {
      const dr = d.r * s.r * grow;
      if (dr < 0.05) continue;
      const dx = Math.cos(d.a) * d.d * s.r * fly;
      const dy = Math.sin(d.a) * d.d * s.r * fly;
      ctx.moveTo(dx + dr, dy);
      ctx.arc(dx, dy, dr, 0, Math.PI * 2);
    }
  }
  ctx.fill();

  if (keep > 0.01) {
    ctx.globalAlpha = 0.16 * clamp01(k * 2) * keep;
    ctx.fillStyle = s.gloss;
    ctx.beginPath();
    blobPath(ctx, s.shape, radius * 0.42, body, -radius * 0.22, -radius * 0.26);
    ctx.fill();
  }
  ctx.restore();
}

// ---------------------------------------------------------------- sound

type Sfx = {
  ac: AudioContext;
  splat: (at: number, size: number) => void;
  plip: (size: number) => void;
  blop: (size: number) => void;
  swish: () => void;
  land: () => void;
};

function makeSfx(splats: Splat[]): Sfx | null {
  let ac: AudioContext;
  try {
    ac = new AudioContext();
  } catch {
    return null;
  }
  void ac.resume().catch(() => undefined);
  const master = ac.createGain();
  master.gain.value = 0.32;
  master.connect(ac.destination);
  const noise = ac.createBuffer(1, Math.floor(ac.sampleRate * 0.4), ac.sampleRate);
  const data = noise.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = (Math.random() * 2 - 1) * (1 - i / data.length) ** 2;

  const env = (g: GainNode, at: number, peak: number, attack: number, decay: number) => {
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(peak, at + attack);
    g.gain.exponentialRampToValueAtTime(0.0001, at + attack + decay);
  };
  const tone = (at: number, f0: number, f1: number, sweep: number, peak: number, decay: number, type: OscillatorType = "sine") => {
    const o = ac.createOscillator();
    o.type = type;
    o.frequency.setValueAtTime(f0, at);
    o.frequency.exponentialRampToValueAtTime(f1, at + sweep);
    const g = ac.createGain();
    env(g, at, peak, 0.004, decay);
    o.connect(g).connect(master);
    o.start(at);
    o.stop(at + decay + 0.05);
  };
  const hiss = (at: number, f0: number, f1: number, len: number, peak: number, type: BiquadFilterType = "lowpass", rate = 1) => {
    const src = ac.createBufferSource();
    src.buffer = noise;
    src.playbackRate.value = rate;
    const f = ac.createBiquadFilter();
    f.type = type;
    f.Q.value = type === "bandpass" ? 1.3 : 0.7;
    f.frequency.setValueAtTime(f0, at);
    f.frequency.exponentialRampToValueAtTime(f1, at + len);
    const g = ac.createGain();
    env(g, at, peak, 0.005, len);
    src.connect(f).connect(g).connect(master);
    src.start(at);
    src.stop(at + len + 0.05);
  };

  let lastPlip = 0;
  let lastBlop = 0;
  const sfx: Sfx = {
    ac,
    // A wet hit: filtered noise slap and a soft thump.
    splat: (at, size) => {
      hiss(at, 1800 + 1400 * (1 - size), 280, 0.2, 0.55 + 0.4 * size, "lowpass", rand(0.8, 1.25));
      tone(at, 150 + rand(-20, 20), 55, 0.11, 0.45 * size, 0.14);
    },
    // A splash drawing itself in: a short rising pip.
    plip: (size) => {
      const now = ac.currentTime;
      if (now - lastPlip < 0.035) return;
      lastPlip = now;
      tone(now, 700 + 500 * (1 - size), 1500 + 600 * (1 - size), 0.06, 0.06 + 0.06 * size, 0.08);
    },
    // A droplet joining the drop: the classic water "blop", pitch jumping upward.
    blop: (size) => {
      const now = ac.currentTime;
      if (now - lastBlop < 0.045) return;
      lastBlop = now;
      const base = 260 + 260 * (1 - size) + rand(-30, 30);
      tone(now, base, base * 2.6, 0.05, 0.16 + 0.14 * size, 0.12);
    },
    swish: () => {
      const now = ac.currentTime;
      hiss(now, 350, 2600, 0.6, 0.3, "bandpass", 0.5);
    },
    // Hitting the wall: a deep bloop under a short splash, then two droplet pings.
    land: () => {
      const now = ac.currentTime;
      tone(now, 240, 110, 0.18, 0.4, 0.3);
      hiss(now, 2400, 400, 0.22, 0.4, "lowpass", 1.1);
      tone(now + 0.09, 900, 1900, 0.04, 0.09, 0.08);
      tone(now + 0.16, 1100, 2300, 0.04, 0.07, 0.08);
    },
  };

  // The paint barrage is known up front, so schedule it in one go.
  const t0 = ac.currentTime + 0.05;
  const maxR = Math.max(...splats.map((s) => s.r));
  splats.forEach((s, i) => {
    if (i < 10 || i % 3 === 0) sfx.splat(t0 + s.t / 1000, s.r / maxR);
  });
  return sfx;
}

// ---------------------------------------------------------------- the drop

/** One merged drop with a few surface wobble modes (n = 0 breathing, 2..4 jelly). */
class Drop {
  x: number;
  y: number;
  vx = 0;
  vy = 0;
  R = 0;
  volume = 0;
  readonly A = [0, 0, 0, 0, 0];
  readonly B = [0, 0, 0, 0, 0];
  readonly vA = [0, 0, 0, 0, 0];
  readonly vB = [0, 0, 0, 0, 0];

  constructor(x: number, y: number) {
    this.x = x;
    this.y = y;
  }

  /** Swallow a droplet arriving from angle `a` with relative speed `speed`. */
  absorb(r: number, a: number, speed: number, totalVolume: number) {
    this.volume += r * r;
    this.R = DROP_R * Math.sqrt(Math.min(1, this.volume / totalVolume));
    const kick = Math.min(0.9, (r / Math.max(this.R, 8)) * (0.6 + speed / 900));
    this.vA[0] += kick * 2.2;
    for (let n = 2; n <= 4; n++) {
      const s = kick * (n === 2 ? 5 : n === 3 ? 3.5 : 2.4);
      this.vA[n] += s * Math.cos(n * a);
      this.vB[n] += s * Math.sin(n * a);
    }
  }

  kick(n: number, a: number, amount: number) {
    this.vA[n] += amount * Math.cos(n * a);
    this.vB[n] += amount * Math.sin(n * a);
  }

  step(dt: number) {
    const omega = [16, 0, 15, 21, 27];
    const damp = [6, 0, 4.2, 5, 6];
    for (const n of [0, 2, 3, 4]) {
      this.vA[n] += (-(omega[n] ** 2) * this.A[n] - damp[n] * this.vA[n]) * dt;
      this.vB[n] += (-(omega[n] ** 2) * this.B[n] - damp[n] * this.vB[n]) * dt;
      this.A[n] = Math.max(-0.35, Math.min(0.35, this.A[n] + this.vA[n] * dt));
      this.B[n] = Math.max(-0.35, Math.min(0.35, this.B[n] + this.vB[n] * dt));
    }
  }

  /** Radius at angle θ, with an extra stretch along `dir` (teardrop flight). */
  radius(theta: number, stretch = 0, dir = 0): number {
    let f = 1 + this.A[0];
    for (let n = 2; n <= 4; n++) f += this.A[n] * Math.cos(n * theta) + this.B[n] * Math.sin(n * theta);
    f += stretch * Math.cos(2 * (theta - dir));
    return this.R * Math.max(0.4, f);
  }

  path(ctx: CanvasRenderingContext2D, stretch = 0, dir = 0) {
    const N = 64;
    ctx.beginPath();
    for (let i = 0; i <= N; i++) {
      const th = (i / N) * Math.PI * 2;
      const r = this.radius(th, stretch, dir);
      const x = this.x + Math.cos(th) * r;
      const y = this.y + Math.sin(th) * r;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();
  }
}

// ---------------------------------------------------------------- the greeting

/** Per-letter drip timing: start delay (ms), duration factor, sideways drift (CSS px). */
type Drip = { d: number; s: number; x: number };

/** Words split into letters, so each letter (and the Alpha logo) can melt and drip off-screen. */
function helloHtml(): { html: string; drips: Drip[] } {
  let i = 0;
  const drips: Drip[] = [];
  const tag = () => {
    drips.push({ d: Math.round(rand(0, 420)), s: rand(0.84, 1.22), x: rand(-8, 8) });
    return `style="--i:${i++}"`;
  };
  const logo = `<img class="intro-logo intro-ch" src="${appIconUrl}" alt="" ${tag()} />`;
  const word = (text: string, cls = "") =>
    `<span class="intro-word${cls ? ` ${cls}` : ""}">${[...text]
      .map((ch) => `<span class="intro-ch" ${tag()}>${ch}</span>`)
      .join("")}</span>`;
  const line = (words: string[]) => words.map((w) => word(w)).join(" ");
  const l1 = `<p class="intro-l1">${logo}${line([BRAND, "is", "ready."])}</p>`;
  const l2 = `<p class="intro-l2">${line(["Say", "it,", "then", "watch", "it"])} ${word("work", "intro-write")}${word(".")}</p>`;
  return { html: l1 + l2, drips };
}

/** CSS cubic-bezier(), solved by bisection (cheap enough for a few dozen letters a frame). */
function cubicBezier(x1: number, y1: number, x2: number, y2: number) {
  const f = (a: number, b: number, t: number) => 3 * a * (1 - t) ** 2 * t + 3 * b * (1 - t) * t * t + t ** 3;
  return (x: number) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let lo = 0;
    let hi = 1;
    for (let i = 0; i < 20; i++) {
      const mid = (lo + hi) / 2;
      if (f(x1, x2, mid) < x) lo = mid;
      else hi = mid;
    }
    return f(y1, y2, (lo + hi) / 2);
  };
}

// The drip, keyframe by keyframe (each stretch eased on its own, like a CSS animation): the
// letter sags under surface tension, necks into a teardrop, then falls clear of the bottom edge.
const DRIP_EASE = cubicBezier(0.5, 0.02, 0.85, 0.28);
const DRIP_MS = 1220;
const DRIP_AT = [0, 0.24, 0.46, 1];
const DRIP_X = [0, 0.2, 0.6, 1]; // × the letter's sideways drift
const DRIP_SX = [1, 1.04, 0.84, 0.54];
const DRIP_SY = [1, 1.24, 1.92, 2.85];
const DRIP_EM = [0, 0.14, 0.75]; // fall in em; the last stop is 68vh + 220px

type Glyph = {
  /** Sprite cell in the atlas, backing px. */
  ax: number;
  ay: number;
  /** Row of the bolder copy. */
  fy: number;
  aw: number;
  ah: number;
  /** Layout box on screen, CSS px; the sprite overhangs it by `pad` on every side. */
  x: number;
  y: number;
  w: number;
  h: number;
  pad: number;
  em: number;
  drip: Drip;
  gone: boolean;
};

/**
 * Paint every letter and the logo into one sprite sheet, measured from where they sit on
 * screen, so the melt can run on the GPU instead of filtering live DOM.
 */
function bakeGreeting(hello: HTMLElement, drips: Drip[], S: number): { atlas: HTMLCanvasElement; glyphs: Glyph[] } {
  // Land the entrance first (a preview started with `from` can still be mid-way).
  for (const a of hello.getAnimations({ subtree: true })) a.finish();
  const items = [...hello.querySelectorAll<HTMLElement>(".intro-ch")].map((el, i) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const em = parseFloat(cs.fontSize) || 16;
    return { el, r, cs, em, pad: Math.ceil(em * 0.4), drip: drips[i] ?? { d: 0, s: 1, x: 0 } };
  });
  const maxW = 2048;
  let cx = 0;
  let cy = 0;
  let rowH = 0;
  let width = 1;
  const cells = items.map((it) => {
    const w = Math.ceil((it.r.width + it.pad * 2) * S) + 2;
    const h = Math.ceil((it.r.height + it.pad * 2) * S) + 2;
    if (cx > 0 && cx + w > maxW) {
      cx = 0;
      cy += rowH;
      rowH = 0;
    }
    const cell = { x: cx + 1, y: cy + 1 };
    cx += w;
    rowH = Math.max(rowH, h);
    width = Math.max(width, cx);
    return cell;
  });
  // Two copies of every sprite: as set, and a bolder one below it that fades in as the letters
  // go liquid, so thin strokes survive the blur and the alpha cut instead of breaking apart.
  const sheetH = Math.max(1, cy + rowH);
  const atlas = document.createElement("canvas");
  atlas.width = width;
  atlas.height = sheetH * 2;
  const ctx = atlas.getContext("2d")!;
  const glyphs = items.map((it, i): Glyph => {
    const c = cells[i];
    const { width: w, height: h } = it.r;
    for (const fat of [false, true]) {
      ctx.save();
      ctx.translate(c.x, c.y + (fat ? sheetH : 0));
      ctx.scale(S, S);
      if (it.el instanceof HTMLImageElement) {
        ctx.beginPath();
        ctx.roundRect(it.pad, it.pad, w, h, Math.min(w, h) * 0.24);
        ctx.clip();
        ctx.drawImage(it.el, it.pad, it.pad, w, h);
      } else {
        const text = it.el.textContent ?? "";
        ctx.font = `${it.cs.fontStyle} ${it.cs.fontWeight} ${it.cs.fontSize} ${it.cs.fontFamily}`;
        ctx.fillStyle = it.cs.color;
        ctx.textBaseline = "alphabetic";
        const m = ctx.measureText(text);
        const asc = m.fontBoundingBoxAscent;
        const desc = m.fontBoundingBoxDescent;
        // CSS centres the font's ascent + descent in the line box (half-leading on each side).
        const y = it.pad + (h - (asc + desc)) / 2 + asc;
        ctx.fillText(text, it.pad, y);
        if (fat) {
          ctx.strokeStyle = it.cs.color;
          ctx.lineJoin = "round";
          ctx.lineWidth = it.em * 0.09;
          ctx.strokeText(text, it.pad, y);
        }
      }
      ctx.restore();
    }
    return {
      ax: c.x,
      ay: c.y,
      fy: c.y + sheetH,
      aw: (w + it.pad * 2) * S,
      ah: (h + it.pad * 2) * S,
      x: it.r.left,
      y: it.r.top,
      w,
      h,
      pad: it.pad,
      em: it.em,
      drip: it.drip,
      gone: false,
    };
  });
  return { atlas, glyphs };
}

// ---------------------------------------------------------------- the liquid pass

type Box = { x0: number; y0: number; x1: number; y1: number };
const newBox = (): Box => ({ x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity });
const addBox = (b: Box, x0: number, y0: number, x1: number, y1: number) => {
  if (x0 < b.x0) b.x0 = x0;
  if (y0 < b.y0) b.y0 = y0;
  if (x1 > b.x1) b.x1 = x1;
  if (y1 > b.y1) b.y1 = y1;
};
const boxOrNull = (b: Box) => (b.x1 > b.x0 && b.y1 > b.y0 ? b : null);

/** One shape layer for the liquid pass: drawn crisp, then blurred and cut at an alpha threshold. */
type Layer = { src: HTMLCanvasElement; sigma: number; cut: number; box: Box | null };

type Liquid = {
  /** Blur each layer, cut it at its threshold, stack them (later layers on top). */
  render: (layers: Layer[]) => void;
  dispose: () => void;
};

/** The old gooey SVG filter's alpha cut: A' = 24·A − 10. */
const GOO_CUT = 10 / 24;
const TAPS = 16;

/** Gaussian weights folded into bilinear tap pairs (half the texture reads). */
function kernel(sigma: number) {
  const off = new Float32Array(TAPS);
  const wt = new Float32Array(TAPS);
  if (sigma < 0.2) {
    wt[0] = 1;
    return { off, wt, n: 1, reach: 0 };
  }
  const r = Math.min(2 * TAPS - 2, Math.ceil(sigma * 3));
  const g = Array.from({ length: r + 2 }, (_, i) => (i <= r ? Math.exp(-(i * i) / (2 * sigma * sigma)) : 0));
  let sum = g[0];
  for (let i = 1; i <= r; i++) sum += 2 * g[i];
  wt[0] = g[0] / sum;
  let n = 1;
  for (let i = 1; i <= r; i += 2) {
    const w = g[i] + g[i + 1];
    off[n] = (i * g[i] + (i + 1) * g[i + 1]) / w;
    wt[n] = w / sum;
    n++;
  }
  return { off, wt, n, reach: r };
}

const LIQUID_VS = "attribute vec2 p;varying vec2 uv;void main(){uv=p*.5+.5;gl_Position=vec4(p,0.,1.);}";
const liquidFs = (cut: boolean) => `precision highp float;
varying vec2 uv;
uniform sampler2D tex;
uniform vec2 dir;
uniform float off[${TAPS}];
uniform float wt[${TAPS}];
uniform int n;
uniform float cut;
void main() {
  vec4 c = texture2D(tex, uv) * wt[0];
  for (int i = 1; i < ${TAPS}; i++) {
    if (i >= n) break;
    vec2 o = dir * off[i];
    c += (texture2D(tex, uv + o) + texture2D(tex, uv - o)) * wt[i];
  }
  ${
    cut
      ? // Same as feColorMatrix on unpremultiplied colour: keep the hue, harden the edge.
        "float a = clamp((c.a - cut) * 24.0, 0.0, 1.0); gl_FragColor = c.a > 0.0001 ? vec4(c.rgb / c.a * a, a) : vec4(0.0);"
      : "gl_FragColor = c;"
  }
}`;

/**
 * Gooey liquid on the GPU: a separable Gaussian blur and an alpha cut in WebGL, scissored to
 * where the shapes are. Replaces the SVG filters, which re-rasterised full-screen every frame.
 */
function glLiquid(canvas: HTMLCanvasElement, S: number): Liquid | null {
  const gl = canvas.getContext("webgl", {
    alpha: true,
    premultipliedAlpha: true,
    antialias: false,
    depth: false,
    stencil: false,
    preserveDrawingBuffer: false,
  });
  if (!gl) return null;
  const cw = canvas.width;
  const ch = canvas.height;
  const shader = (type: number, src: string) => {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? "shader");
    return s;
  };
  const program = (cut: boolean) => {
    const p = gl.createProgram()!;
    gl.attachShader(p, shader(gl.VERTEX_SHADER, LIQUID_VS));
    gl.attachShader(p, shader(gl.FRAGMENT_SHADER, liquidFs(cut)));
    gl.bindAttribLocation(p, 0, "p");
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) ?? "program");
    const u = (name: string) => gl.getUniformLocation(p, name);
    return { p, tex: u("tex"), dir: u("dir"), off: u("off"), wt: u("wt"), n: u("n"), cut: u("cut") };
  };
  const blurProg = program(false);
  const cutProg = program(true);

  const buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  const texture = () => {
    const t = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  const srcTex = [texture(), texture()];
  const midTex = texture();
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, cw, ch, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
  const fbo = gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, midTex, 0);
  if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw new Error("liquid framebuffer");
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);

  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  gl.activeTexture(gl.TEXTURE0);
  gl.viewport(0, 0, cw, ch);
  gl.clearColor(0, 0, 0, 0);

  /** Restrict drawing to the layer's shapes plus the blur's reach. GL counts rows from the bottom. */
  const scissor = (b: Box, px: number, py: number) => {
    const x0 = Math.max(0, Math.floor(b.x0 * S - px));
    const x1 = Math.min(cw, Math.ceil(b.x1 * S + px));
    const y0 = Math.max(0, Math.floor(b.y0 * S - py));
    const y1 = Math.min(ch, Math.ceil(b.y1 * S + py));
    if (x1 <= x0 || y1 <= y0) return false;
    gl.scissor(x0, ch - y1, x1 - x0, y1 - y0);
    return true;
  };
  const run = (prog: typeof blurProg, k: ReturnType<typeof kernel>, dx: number, dy: number, cut = 0) => {
    gl.useProgram(prog.p);
    gl.uniform1i(prog.tex, 0);
    gl.uniform2f(prog.dir, dx, dy);
    gl.uniform1fv(prog.off, k.off);
    gl.uniform1fv(prog.wt, k.wt);
    gl.uniform1i(prog.n, k.n);
    gl.uniform1f(prog.cut, cut);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };

  return {
    render(layers) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.disable(gl.SCISSOR_TEST);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.enable(gl.SCISSOR_TEST);
      layers.forEach((L, i) => {
        if (!L.box) return;
        gl.bindTexture(gl.TEXTURE_2D, srcTex[i % srcTex.length]);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, L.src);
        const k = kernel(L.sigma * S);
        const r = k.reach + 2;
        if (k.n > 1) {
          // Horizontal pass into the scratch texture, tall enough for the vertical pass to read.
          if (!scissor(L.box, r, 2 * r)) return;
          gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
          gl.disable(gl.BLEND);
          run(blurProg, k, 1 / cw, 0);
          gl.bindFramebuffer(gl.FRAMEBUFFER, null);
          gl.bindTexture(gl.TEXTURE_2D, midTex);
        }
        if (!scissor(L.box, r, r)) return;
        gl.enable(gl.BLEND);
        run(cutProg, k, 0, 1 / ch, L.cut);
      });
    },
    dispose() {
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}

/** No WebGL: show the shape canvases themselves under the old SVG filters. */
function cssLiquid(gooBlur: Element): Liquid {
  let last = "";
  return {
    render(layers) {
      const v = (Math.round(layers[0].sigma * 4) / 4).toFixed(2);
      if (v !== last) gooBlur.setAttribute("stdDeviation", (last = v));
    },
    dispose() {},
  };
}

// ---------------------------------------------------------------- frame timing

type Bucket = { frames: number; slow: number; worstGap: number; work: number[] };

/** Frame gaps (rAF to rAF) and our own work per frame, grouped by stage. */
function makePerf() {
  const buckets = new Map<string, Bucket>();
  let lastRaf = -1;
  return {
    record(stage: string, now: number, work: number) {
      const gap = lastRaf < 0 ? 0 : now - lastRaf;
      lastRaf = now;
      let b = buckets.get(stage);
      if (!b) buckets.set(stage, (b = { frames: 0, slow: 0, worstGap: 0, work: [] }));
      b.frames++;
      if (gap > 20) b.slow++;
      b.worstGap = Math.max(b.worstGap, gap);
      b.work.push(work);
    },
    report() {
      const pct = (a: number[], q: number) => +a[Math.min(a.length - 1, Math.floor(a.length * q))].toFixed(2);
      const rows = Object.fromEntries(
        [...buckets].map(([k, b]) => {
          const w = [...b.work].sort((x, y) => x - y);
          return [k, { frames: b.frames, "gaps >20ms": b.slow, "worst gap ms": +b.worstGap.toFixed(1), "work p50 ms": pct(w, 0.5), "work p95 ms": pct(w, 0.95), "work max ms": pct(w, 1) }];
        }),
      );
      (window as unknown as { __introPerf: unknown }).__introPerf = rows;
      console.table(rows);
    },
  };
}

// ---------------------------------------------------------------- the run

export function playIntro(opts: IntroOptions): IntroHandle {
  const W = window.innerWidth;
  const H = window.innerHeight;
  // Every canvas is capped at 1.5× backing scale: paint edges stay crisp on HiDPI screens without
  // pushing 4K-sized buffers through the compositor each frame.
  const S = Math.min(window.devicePixelRatio || 1, MAX_SCALE);
  const dockRgb = parseHex(opts.dockColor) ?? [0, 0, 0];

  const root = document.createElement("div");
  root.className = "intro";
  root.setAttribute("aria-hidden", "true");
  // The SVG filters are only the fallback for a WebView without WebGL; the path is used to
  // measure the dock's outline for the morph.
  const gooFilter = (id: string, blur: number) =>
    `<filter id="${id}" x="-10%" y="-20%" width="120%" height="180%" color-interpolation-filters="sRGB">` +
    `<feGaussianBlur in="SourceGraphic" stdDeviation="${blur}"/>` +
    `<feColorMatrix values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 24 -10"/></filter>`;
  root.innerHTML = `<svg class="intro-defs" width="0" height="0" aria-hidden="true">${gooFilter("intro-goo", GOO_BLUR)}${gooFilter("intro-melt", 3)}</svg>`;
  const gooBlurEl = root.querySelector("feGaussianBlur")!;
  const pathEl = document.createElementNS("http://www.w3.org/2000/svg", "path");
  root.querySelector(".intro-defs")!.append(pathEl);

  const sized = () => {
    const c = document.createElement("canvas");
    c.width = Math.round(W * S);
    c.height = Math.round(H * S);
    return c;
  };
  const paintCanvas = sized();
  paintCanvas.className = "intro-paint";
  root.append(paintCanvas);
  const paint = paintCanvas.getContext("2d")!;
  paint.scale(S, S);

  // Shape layers for the liquid pass: dots/drop/dock outline, and the melting greeting. They are
  // drawn crisp off-screen, then blurred and cut together in one WebGL canvas.
  const gooSrc = sized();
  const goo = gooSrc.getContext("2d")!;
  goo.scale(S, S);
  const meltSrc = sized();
  const melt = meltSrc.getContext("2d")!;
  melt.scale(S, S);
  let liquid: Liquid | null = null;
  const liquidCanvas = sized();
  liquidCanvas.className = "intro-liquid";
  try {
    liquid = glLiquid(liquidCanvas, S);
  } catch (err) {
    console.warn("intro: WebGL liquid unavailable, using SVG filters", err);
  }
  if (liquid) {
    root.append(liquidCanvas);
  } else {
    gooSrc.className = "intro-goo-css";
    meltSrc.className = "intro-melt-css";
    root.append(gooSrc, meltSrc);
    liquid = cssLiquid(gooBlurEl);
  }
  const liquidPass = liquid;

  let hello: HTMLDivElement | null = null;
  let drips: Drip[] = [];
  if (opts.main) {
    hello = document.createElement("div");
    hello.className = "intro-hello";
    const greeting = helloHtml();
    hello.innerHTML = greeting.html;
    drips = greeting.drips;
    hello.style.setProperty("--at", `${T.hello}ms`);
    root.append(hello);
  }
  document.body.append(root);

  const bake = sized();
  const bctx = bake.getContext("2d")!;
  bctx.scale(S, S);

  const splats = makeSplats(W, H);
  const sfx = opts.main && opts.sound ? makeSfx(splats) : null;
  const maxR = Math.max(...splats.map((s) => s.r));

  // Where everything goes: the dock screen's centre.
  const M = opts.main ? { x: W / 2, y: H / 2 } : (opts.mainCenter ?? { x: W / 2, y: H * 3 });
  const dots: Dot[] = [];
  // Dots from the other screens, already small, waiting off-screen in their real positions.
  if (opts.main) {
    for (const o of opts.others) {
      const count = Math.max(8, Math.min(22, Math.round((o.w * o.h) / 60000)));
      for (let k = 0; k < count; k++) {
        dots.push({
          x: o.x + rand(0.05, 0.95) * o.w,
          y: o.y + rand(0.05, 0.95) * o.h,
          vx: 0,
          vy: 0,
          r: rand(5, 8),
          rgb: parseHex(PAINT[Math.floor(Math.random() * PAINT.length)])!,
          moveAt: rand(T.incoming[0], T.incoming[1]),
          alive: true,
        });
      }
    }
  }
  const totalVolume =
    splats.reduce((a, s) => a + s.dotR * s.dotR, 0) + dots.reduce((a, d) => a + d.r * d.r, 0);

  let t0 = performance.now();
  let last = t0;
  let raf = 0;
  let finished = false;
  let skipping = false;
  let landed = false;
  let emerged = false;
  let curT = 0;
  const perf = opts.perf ? makePerf() : null;

  type Phase = "paint" | "merge" | "settle" | "fly" | "morph" | "handoff";
  let phase: Phase = "paint";
  let phaseAt = 0;
  let drop: Drop | null = null;
  let trail: { x: number; y: number }[] = [];
  // The morph: every point of the drop's edge springs to its own point on the dock's outline.
  type MorphPt = { sx: number; sy: number; tx: number; ty: number; s: number; v: number; delay: number };
  let morph: MorphPt[] = [];
  let morphAt = 0;
  let gooSigma = GOO_BLUR;

  // The greeting as sprites, baked during the hold and melted on the GPU.
  let atlas: HTMLCanvasElement | null = null;
  let glyphs: Glyph[] = [];
  let greetingBaked = !hello;
  let meltBlur = MELT_BLUR;

  const finish = () => {
    if (finished) return;
    finished = true;
    cancelAnimationFrame(raf);
    root.remove();
    liquidPass.dispose();
    void sfx?.ac.close().catch(() => undefined);
    perf?.report();
    opts.onDone();
  };
  const emerge = () => {
    if (emerged) return;
    emerged = true;
    if (opts.main) opts.onEmerge();
  };
  const land = () => {
    if (landed) return;
    landed = true;
    emerge();
    if (opts.main) opts.onLand();
  };
  const setPhase = (p: Phase, t: number) => {
    phase = p;
    phaseAt = t;
    if (opts.slow && opts.slow > 1) console.log(`[intro] ${p} at ${Math.round(t)}ms`);
  };

  root.addEventListener("pointerdown", () => opts.onRequestSkip());
  hello?.classList.add("on");

  // ---- per-frame pieces

  // The paint only changes while a splash grows or shrinks or the flood/scrim fade; any other
  // frame leaves the canvas untouched so the compositor has nothing to re-upload.
  let paintKey = "";
  const drawPaint = (t: number) => {
    // Flood under the splats while painting; it drains away as the splashes shrink.
    const fl = prog(t, T.flood) * (1 - prog(t, [T.shrinkStart - 100, T.shrinkStart + 350]));
    // Deepens the wet paint under the greeting so white type reads on the pale blues.
    const scrim = 0.72 * easeInOutCubic(prog(t, T.scrimIn)) * (1 - easeInOutCubic(prog(t, T.scrimOut)));
    const baking = t < T.shrinkStart;
    const moving = baking ? splats.some((s) => !s.baked && t >= s.t) : splats.some((s) => !s.dotted);
    const key = `${baking}|${fl.toFixed(4)}|${scrim.toFixed(4)}`;
    if (!moving && key === paintKey) return;
    paintKey = key;

    paint.clearRect(0, 0, W, H);
    if (fl > 0) {
      paint.globalAlpha = fl;
      paint.fillStyle = FLOOD;
      paint.fillRect(0, 0, W, H);
      paint.globalAlpha = 1;
    }
    if (baking) {
      paint.drawImage(bake, 0, 0, W, H);
      for (const s of splats) {
        if (s.baked || t < s.t) continue;
        const k = (t - s.t) / 300;
        if (k >= 1) {
          drawSplat(bctx, s, 1);
          s.baked = true;
        }
        drawSplat(paint, s, Math.min(1, k));
      }
    } else {
      // Shrinking: every splash on its own clock, then it hands over to a dot.
      for (const s of splats) {
        if (s.dotted) continue;
        const sh = clamp01((t - s.shrinkAt) / T.shrinkLength);
        if (sh >= 1) {
          s.dotted = true;
          dots.push({ x: s.x, y: s.y, vx: 0, vy: 0, r: s.dotR, rgb: s.rgb, moveAt: t + rand(40, 220), alive: true });
          sfx?.plip(s.r / maxR);
          continue;
        }
        drawSplat(paint, s, 1, sh);
      }
    }
    if (scrim > 0.001) {
      // Same maths as the old `mix-blend-mode: multiply` layer, without the extra layer.
      paint.globalCompositeOperation = "multiply";
      paint.globalAlpha = scrim;
      paint.fillStyle = "#082a5c";
      paint.fillRect(0, 0, W, H);
      paint.globalAlpha = 1;
      paint.globalCompositeOperation = "source-over";
    }
  };

  // Dots stay paint-blue while they travel and take the dock color as they reach the drop,
  // so the change reads as being absorbed rather than a muddy fade across the screen.
  const dotColor = (d: Dot) => {
    if (!opts.main) return d.rgb;
    const dist = Math.hypot(d.x - M.x, d.y - M.y);
    return mix(d.rgb, dockRgb, easeInOutCubic(1 - clamp01((dist - DROP_R) / 260)));
  };

  const stepDots = (t: number, dt: number) => {
    for (const d of dots) {
      if (!d.alive || t < d.moveAt) continue;
      const dx = M.x - d.x;
      const dy = M.y - d.y;
      const dist = Math.hypot(dx, dy) || 1;
      // Spring toward the centre, a little swirl so paths curve, and drag.
      const k = 11;
      const swirl = 2.4 * Math.min(1, dist / 400);
      d.vx += (k * dx - swirl * dy - 4.6 * d.vx) * dt;
      d.vy += (k * dy + swirl * dx - 4.6 * d.vy) * dt;
      d.x += d.vx * dt;
      d.y += d.vy * dt;
      if (opts.main) {
        const reach = drop ? drop.R + d.r * 0.35 : 4;
        if (Math.hypot(M.x - d.x, M.y - d.y) < reach || (drop && Math.hypot(drop.x - d.x, drop.y - d.y) < reach)) {
          d.alive = false;
          if (!drop) drop = new Drop(M.x, M.y);
          drop.absorb(d.r, Math.atan2(d.y - drop.y, d.x - drop.x), Math.hypot(d.vx, d.vy), totalVolume);
          drop.vx += d.vx * 0.04;
          drop.vy += d.vy * 0.04;
          sfx?.blop(d.r / 8.5);
        }
      } else if (d.x < -60 || d.y < -60 || d.x > W + 60 || d.y > H + 60) {
        d.alive = false; // gone to the dock's screen
      }
    }
  };

  // How much the goo threshold shrinks shapes; drawn this much bigger to make up for it.
  const gooGrow = 1.18;

  /** Dots, drop and morph outline into the goo layer. Returns their bounds, or null if empty. */
  let gooHad = false;
  const drawGoo = (): Box | null => {
    if (gooHad) goo.clearRect(0, 0, W, H);
    const b = newBox();
    for (const d of dots) {
      if (!d.alive) continue;
      if (d.x < -40 || d.y < -40 || d.x > W + 40 || d.y > H + 40) continue;
      const r = d.r * 1.2;
      goo.fillStyle = css(dotColor(d));
      goo.beginPath();
      goo.arc(d.x, d.y, r, 0, Math.PI * 2);
      goo.fill();
      addBox(b, d.x - r, d.y - r, d.x + r, d.y + r);
    }
    goo.fillStyle = css(dockRgb);
    // The drop turning into the dock: a smooth closed curve through the springing points.
    if (morph.length) {
      const P = morph.map((m) => [lerp(m.sx, m.tx, m.s), lerp(m.sy, m.ty, m.s)] as const);
      goo.beginPath();
      const n = P.length;
      goo.moveTo((P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2);
      for (let i = 1; i <= n; i++) {
        const a = P[i % n];
        const c = P[(i + 1) % n];
        goo.quadraticCurveTo(a[0], a[1], (a[0] + c[0]) / 2, (a[1] + c[1]) / 2);
        addBox(b, a[0], a[1], a[0], a[1]);
      }
      goo.closePath();
      goo.fill();
    } else if (drop && drop.R > 0.4) {
      const speed = Math.hypot(drop.vx, drop.vy);
      const dir = Math.atan2(drop.vy, drop.vx);
      const grow = drop.R / DROP_R;
      drop.R *= gooGrow;
      drop.path(goo, phase === "fly" ? Math.min(0.38, speed / 2200) : 0, dir);
      const reach = drop.R * 3.3;
      drop.R /= gooGrow;
      goo.fill();
      addBox(b, drop.x - reach, drop.y - reach, drop.x + reach, drop.y + reach);
      // The tail: lagging beads melt into a teardrop behind a fast drop.
      if (phase === "fly") {
        trail.forEach((p, i) => {
          const r = DROP_R * grow * (0.7 - i * 0.14) * Math.min(1, speed / 700);
          if (r < 1.5) return;
          goo.beginPath();
          goo.arc(p.x, p.y, r, 0, Math.PI * 2);
          goo.fill();
          addBox(b, p.x - r, p.y - r, p.x + r, p.y + r);
        });
      }
    }
    const out = boxOrNull(b);
    gooHad = Boolean(out);
    return out;
  };

  /** The greeting's letters and logo, each on its own drip clock. Returns bounds, or null. */
  let meltHad = false;
  const drawMelt = (t: number): Box | null => {
    if (meltHad) melt.clearRect(0, 0, W, H);
    meltHad = false;
    if (!atlas || t < T.hold) return null;
    const b = newBox();
    const u = t - T.hold;
    const fallTo = 0.68 * H + 220;
    const bold = easeInOutCubic(prog(t, [T.hold, T.hold + 500]));
    for (const g of glyphs) {
      if (g.gone) continue;
      const p = clamp01((u - g.drip.d) / (DRIP_MS * g.drip.s));
      const i = p < DRIP_AT[1] ? 0 : p < DRIP_AT[2] ? 1 : 2;
      const e = DRIP_EASE((p - DRIP_AT[i]) / (DRIP_AT[i + 1] - DRIP_AT[i]));
      const tx = lerp(DRIP_X[i], DRIP_X[i + 1], e) * g.drip.x;
      const ty = lerp(DRIP_EM[i] * g.em, i === 2 ? fallTo : DRIP_EM[i + 1] * g.em, e);
      const sx = lerp(DRIP_SX[i], DRIP_SX[i + 1], e);
      const sy = lerp(DRIP_SY[i], DRIP_SY[i + 1], e);
      // Scaled about the letter's top centre, as `transform-origin: 50% 0` did.
      const ox = g.x + g.w / 2;
      const x0 = ox + tx + (g.x - g.pad - ox) * sx;
      const y0 = g.y + ty - g.pad * sy;
      if (y0 > H) {
        g.gone = true; // fully past the bottom edge
        continue;
      }
      const w = (g.w + g.pad * 2) * sx;
      const h = (g.h + g.pad * 2) * sy;
      melt.drawImage(atlas, g.ax, g.ay, g.aw, g.ah, x0, y0, w, h);
      if (bold > 0.01) {
        melt.globalAlpha = bold;
        melt.drawImage(atlas, g.ax, g.fy, g.aw, g.ah, x0, y0, w, h);
        melt.globalAlpha = 1;
      }
      addBox(b, x0, y0, x0 + w, y0 + h);
    }
    const out = boxOrNull(b);
    meltHad = Boolean(out);
    return out;
  };

  /** Read the dock's final outline and pair each of its points with a point on the drop's edge. */
  const startMorph = () => {
    emerge();
    const d = drop!;
    const shape = opts.dockShape();
    pathEl.setAttribute("d", shape.d);
    const L = pathEl.getTotalLength();
    const N = 140;
    const outline = Array.from({ length: N }, (_, i) => {
      const p = pathEl.getPointAtLength((L * i) / N);
      return { x: p.x + shape.dx, y: p.y + shape.dy };
    });
    const onScreen = outline.filter((p) => p.x >= 0 && p.x <= W && p.y >= 0 && p.y <= H);
    const base = onScreen.length ? onScreen : outline;
    const cx = base.reduce((a, p) => a + p.x, 0) / base.length;
    const cy = base.reduce((a, p) => a + p.y, 0) / base.length;
    morph = outline.map((p) => {
      const a = Math.atan2(p.y - cy, p.x - cx);
      const r = d.radius(a);
      return {
        sx: d.x + Math.cos(a) * r,
        sy: d.y + Math.sin(a) * r,
        tx: p.x,
        ty: p.y,
        s: 0,
        v: 0,
        // The liquid spreads out from where the drop hit, so far points start later.
        delay: Math.hypot(p.x - d.x, p.y - d.y) / 900,
      };
    });
    drop = null;
  };

  // Slow motion (browser preview only) steps a fixed amount per rendered frame, so a throttled
  // or hidden preview still shows every stage instead of skipping ahead on the wall clock.
  const slow = Math.max(1, opts.slow ?? 1);
  let virtual = opts.from ?? 0;
  let manual = false;
  let liquidHad = false;
  const frame = (now: number) => {
    let t: number;
    let dt: number;
    if (slow > 1 || opts.from) {
      dt = 1 / 60 / slow;
      virtual += dt * 1000;
      t = virtual;
    } else {
      t = now - t0;
      dt = Math.min(1 / 30, (now - last) / 1000);
    }
    last = now;
    curT = t;

    // Bake the greeting into sprites while everything holds still, well before it melts.
    if (!greetingBaked && hello && t >= T.hold - 700) {
      greetingBaked = true;
      try {
        ({ atlas, glyphs } = bakeGreeting(hello, drips, S));
        // Small type (a narrow screen) gets a proportionally smaller blur, or it would dissolve.
        meltBlur = Math.min(MELT_BLUR, 0.1 * Math.min(...glyphs.map((g) => g.em)));
      } catch (err) {
        console.warn("intro: could not bake the greeting", err);
      }
    }
    // Hand the greeting from the DOM to the liquid layer in the same frame it starts melting.
    if (hello && t >= T.hold && hello.style.display !== "none") hello.style.display = "none";

    drawPaint(t);

    // Physics in small steps so springs stay stable at any frame rate.
    const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
    for (let i = 0; i < steps; i++) {
      const h = dt / steps;
      stepDots(t, h);
      // Morph points: underdamped springs, each starting when the spreading liquid reaches it.
      for (const m of morph) {
        if ((t - morphAt) / 1000 < m.delay) continue;
        m.v += (52 * (1 - m.s) - 6.2 * m.v) * h; // ~1 s to settle, one soft overshoot
        m.s += m.v * h;
      }
      if (!drop) continue;
      drop.step(h);
      let tx = M.x;
      let ty = M.y;
      let k = 40;
      let c = 7;
      if (phase === "fly") {
        const tg = opts.target();
        tx = tg.x;
        ty = tg.y;
        k = 30 * clamp01((t - phaseAt) / 420); // gather itself before leaping
        c = 7.5;
      }
      drop.vx += (k * (tx - drop.x) - c * drop.vx) * h;
      drop.vy += (k * (ty - drop.y) - c * drop.vy) * h;
      drop.x += drop.vx * h;
      drop.y += drop.vy * h;
    }

    if (phase === "paint" && t >= T.shrinkStart) setPhase("merge", t);

    if (opts.main && drop) {
      const left = dots.some((d) => d.alive) || splats.some((s) => !s.dotted);
      if (phase === "merge" && !left) setPhase("settle", t);
      if (phase === "settle" && t - phaseAt > 700) {
        setPhase("fly", t);
        trail = [];
        const tg = opts.target();
        const ang = Math.atan2(tg.y - drop.y, tg.x - drop.x);
        // Lean back before the leap, and push sideways so the flight bends into an arc.
        drop.kick(2, ang, -2.4);
        const side = Math.random() < 0.5 ? -1 : 1;
        drop.vx += -Math.sin(ang) * 380 * side;
        drop.vy += Math.cos(ang) * 380 * side;
        sfx?.swish();
      }
    }
    if (opts.main) {
      if (phase === "fly" && drop) {
        trail.unshift({ x: drop.x, y: drop.y });
        if (trail.length > 5) trail.length = 5;
        const tg = opts.target();
        const dist = Math.hypot(tg.x - drop.x, tg.y - drop.y);
        if ((dist < DROP_R * 1.2 && t - phaseAt > 250) || t - phaseAt > 1600) {
          startMorph();
          morphAt = t;
          setPhase("morph", t);
          sfx?.land();
        }
      }
      if (phase === "morph") {
        const settled = morph.every((m) => Math.abs(1 - m.s) < 0.012 && Math.abs(m.v) < 0.08);
        if (settled || t - phaseAt > 2200) setPhase("handoff", t);
      }
      if (phase === "handoff") {
        // Sharpen the liquid outline until it is exactly the dock's, then show the real dock.
        const k = easeInOutCubic(prog(t, [phaseAt, phaseAt + 200]));
        gooSigma = GOO_BLUR * (1 - k);
        if (k >= 1) land();
        if (t - phaseAt > 450) return finish();
      }
    }

    // One liquid pass for everything gooey on screen. The greeting goes liquid as its blur
    // ramps up, and its cut eases lower as letters thin out so they stay whole all the way down.
    const gooBox = drawGoo();
    const meltBox = drawMelt(t);
    if (gooBox || meltBox || liquidHad) {
      const ramp = easeInOutCubic(prog(t, [T.hold, T.hold + 360]));
      const thin = easeInOutCubic(prog(t, [T.hold, T.hold + 500]));
      liquidPass.render([
        { src: gooSrc, sigma: gooSigma, cut: GOO_CUT, box: gooBox },
        { src: meltSrc, sigma: meltBlur * ramp, cut: lerp(GOO_CUT, 0.22, thin), box: meltBox },
      ]);
      liquidHad = Boolean(gooBox || meltBox);
    }

    if (!opts.main && t > T.shrinkStart + 400 && splats.every((s) => s.dotted) && !dots.some((d) => d.alive)) return finish();
    if (t > T.give) {
      land();
      return finish();
    }
    if (!manual) raf = requestAnimationFrame(safeFrame);
  };

  const stage = (t: number) =>
    t < T.splatEnd + 300 ? "1 splat" : t < T.hold ? "2 hold" : t < T.hold + 2000 ? "3 melt+shrink" : `4 ${phase}`;

  const safeFrame = (now: number) => {
    const start = performance.now();
    try {
      frame(now);
    } catch (err) {
      // Never leave the dock hidden behind a broken animation.
      console.error("intro failed", err);
      land();
      finish();
    }
    perf?.record(stage(curT), now, performance.now() - start);
  };
  raf = requestAnimationFrame(safeFrame);
  if (slow > 1) {
    // Browser preview only: step the animation by hand, frame by frame.
    (window as unknown as { __introTick: (n: number) => string }).__introTick = (n) => {
      manual = true; // hand-stepping pauses the live loop so a frame can be looked at
      cancelAnimationFrame(raf);
      for (let i = 0; i < n && !finished; i++) frame(performance.now());
      cancelAnimationFrame(raf);
      return `${phase} @ ${Math.round(virtual)}ms`;
    };
    (window as unknown as { __introDbg: () => unknown }).__introDbg = () => ({
      n: morph.length,
      p0: morph[0],
      p50: morph[50],
      d: opts.dockShape().d.slice(0, 90),
      len: pathEl.getTotalLength(),
    });
  }

  return {
    skip() {
      if (skipping || finished) return;
      skipping = true;
      cancelAnimationFrame(raf);
      void sfx?.ac.close().catch(() => undefined);
      root.classList.add("skip");
      land();
      window.setTimeout(finish, 260);
      t0 = 0;
    },
  };
}

/**
 * Dock color system: contrast math, text/dock suggestions, and the full set of
 * dock tokens (seats, hairlines, status colors) derived from two user colors.
 *
 * Perceptual work happens in OKLCH so a lightness step looks the same on every hue;
 * contrast is measured with the WCAG 2 formula because that is what the AA bar uses.
 */

export type Rgb = [number, number, number]; // 0..1 sRGB
type Lch = [number, number, number]; // L 0..1, C, H degrees

export const DEFAULT_DOCK = "#000000";
export const DEFAULT_TEXT = "#ffffff";

/** Swatches offered in Settings. The first pair is the original pitch-black dock. */
export const DOCK_PRESETS: { name: string; dock: string }[] = [
  { name: "Black", dock: "#000000" },
  { name: "Graphite", dock: "#2c2c2e" },
  { name: "Midnight", dock: "#0b1f3a" },
  { name: "Ocean", dock: "#0a84ff" },
  { name: "Sky", dock: "#8fd3ff" },
  { name: "Forest", dock: "#123d2b" },
  { name: "Ember", dock: "#c2410c" },
  { name: "Plum", dock: "#3b1d4a" },
  { name: "Sand", dock: "#e9dfcf" },
  { name: "Paper", dock: "#f5f5f7" },
];

export const TEXT_PRESETS = ["#ffffff", "#f2f2f7", "#c7d7ff", "#111111", "#1d1d1f", "#3a2a12"];

// ---------------------------------------------------------------- parsing

export function parseHex(input: string | undefined | null): Rgb | null {
  if (!input) return null;
  let s = input.trim().replace(/^#/, "");
  if (s.length === 3) s = [...s].map((c) => c + c).join("");
  if (!/^[0-9a-f]{6}$/i.test(s)) return null;
  const n = Number.parseInt(s, 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}

export function normalizeHex(input: string | undefined | null, fallback: string): string {
  const rgb = parseHex(input);
  return rgb ? toHex(rgb) : fallback;
}

export function toHex([r, g, b]: Rgb): string {
  const h = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, "0");
  return `#${h(r)}${h(g)}${h(b)}`;
}

const rgba = ([r, g, b]: Rgb, a: number) =>
  `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)} / ${a})`;

// ---------------------------------------------------------------- WCAG contrast

const lin = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const unlin = (c: number) => (c <= 0.0031308 ? c * 12.92 : 1.055 * c ** (1 / 2.4) - 0.055);

export function luminance([r, g, b]: Rgb): number {
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

export function contrast(a: Rgb, b: Rgb): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

export function contrastHex(a: string, b: string): number {
  const pa = parseHex(a);
  const pb = parseHex(b);
  return pa && pb ? contrast(pa, pb) : 1;
}

/** Plain-language grade for a contrast ratio (WCAG 2 thresholds). */
export function contrastGrade(ratio: number): { label: string; ok: boolean } {
  if (ratio >= 7) return { label: "Excellent", ok: true };
  if (ratio >= 4.5) return { label: "Good", ok: true };
  if (ratio >= 3) return { label: "Large text only", ok: false };
  return { label: "Hard to read", ok: false };
}

// ---------------------------------------------------------------- OKLab / OKLCH

function toOklab([r, g, b]: Rgb): Rgb {
  const R = lin(r), G = lin(g), B = lin(b);
  const l = Math.cbrt(0.4122214708 * R + 0.5363325363 * G + 0.0514459929 * B);
  const m = Math.cbrt(0.2119034982 * R + 0.6806995451 * G + 0.1073969566 * B);
  const s = Math.cbrt(0.0883024619 * R + 0.2817188376 * G + 0.6299787005 * B);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

function fromOklabRaw([L, a, b]: Rgb): Rgb {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [
    unlin(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
    unlin(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
    unlin(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
  ];
}

const inGamut = (c: Rgb) => c.every((v) => v >= -0.0005 && v <= 1.0005);

export function toLch(rgb: Rgb): Lch {
  const [L, a, b] = toOklab(rgb);
  const h = (Math.atan2(b, a) * 180) / Math.PI;
  return [L, Math.hypot(a, b), h < 0 ? h + 360 : h];
}

/** OKLCH to sRGB, reducing chroma until the color fits the sRGB gamut. */
export function fromLch([L, C, H]: Lch): Rgb {
  const rad = (H * Math.PI) / 180;
  let c = C;
  for (let i = 0; i < 40; i++) {
    const out = fromOklabRaw([L, c * Math.cos(rad), c * Math.sin(rad)]);
    if (inGamut(out) || c < 0.001) return out.map((v) => Math.min(1, Math.max(0, v))) as Rgb;
    c *= 0.9;
  }
  return fromOklabRaw([L, 0, 0]).map((v) => Math.min(1, Math.max(0, v))) as Rgb;
}

/** Mix two colors in OKLab; t = 0 gives a, t = 1 gives b. */
export function mix(a: Rgb, b: Rgb, t: number): Rgb {
  const A = toOklab(a);
  const B = toOklab(b);
  return fromOklabRaw([A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t, A[2] + (B[2] - A[2]) * t]).map((v) =>
    Math.min(1, Math.max(0, v)),
  ) as Rgb;
}

/**
 * Nudge a color's lightness, keeping its hue, until it reaches `min` contrast
 * against every background given. Used for icons and status colors on a custom dock.
 */
export function ensureContrast(color: Rgb, backgrounds: Rgb[], min: number): Rgb {
  const worst = (c: Rgb) => Math.min(...backgrounds.map((bg) => contrast(c, bg)));
  if (worst(color) >= min) return color;
  const [L, C, H] = toLch(color);
  const bgLum = luminance(backgrounds[0]);
  // Dark dock: go lighter. Light dock: go darker. Try the natural direction first, then the other.
  const dirs = bgLum < 0.18 ? [1, -1] : [-1, 1];
  let best = color;
  let bestScore = worst(color);
  for (const dir of dirs) {
    for (let step = 1; step <= 50; step++) {
      const l = L + dir * step * 0.02;
      if (l < 0 || l > 1) break;
      const cand = fromLch([l, C, H]);
      const score = worst(cand);
      if (score > bestScore) {
        best = cand;
        bestScore = score;
      }
      if (score >= min) return cand;
    }
  }
  return best;
}

// ---------------------------------------------------------------- suggestions

function bestOf(candidates: Rgb[], against: Rgb): Rgb {
  // Prefer the first candidate (a tinted, on-hue color) when it is comfortably readable,
  // otherwise whichever reads best.
  const ranked = candidates.map((c) => ({ c, r: contrast(c, against) }));
  const tinted = ranked.filter((x) => x.r >= 7);
  if (tinted.length) return tinted[0].c;
  return ranked.sort((a, b) => b.r - a.r)[0].c;
}

/** The text color that reads best on a dock color, lightly tinted toward the dock's hue. */
export function suggestText(dockHex: string): string {
  const dock = parseHex(dockHex) ?? [0, 0, 0];
  const [, C, H] = toLch(dock);
  const tint = Math.min(C * 0.25, 0.03);
  const light = fromLch([0.975, tint, H]);
  const dark = fromLch([0.2, Math.min(C * 0.35, 0.045), H]);
  const order = contrast(light, dock) >= contrast(dark, dock) ? [light, dark] : [dark, light];
  return toHex(bestOf([...order, [1, 1, 1], [0, 0, 0]], dock));
}

/** The dock color that carries a text color best, keeping the text's hue as a faint tint. */
export function suggestDock(textHex: string): string {
  const text = parseHex(textHex) ?? [1, 1, 1];
  const [, C, H] = toLch(text);
  const dark = fromLch([0.17, Math.min(C * 0.45, 0.05), H]);
  const light = fromLch([0.965, Math.min(C * 0.2, 0.025), H]);
  const order = contrast(dark, text) >= contrast(light, text) ? [dark, light] : [light, dark];
  return toHex(bestOf([...order, [0, 0, 0], [1, 1, 1]], text));
}

// ---------------------------------------------------------------- dock theme

const STATUS: Record<string, Rgb> = {
  blue: parseHex("#007cf7")!,
  green: parseHex("#31cf76")!,
  orange: parseHex("#ff9412")!,
  red: parseHex("#ff4a55")!,
  cyan: parseHex("#5ac8fa")!,
};

export type DockTheme = Record<string, string>;

/**
 * Every CSS custom property the dock reads, derived from the two user colors.
 * Icons inherit `--label`; seat backgrounds step from the dock toward the text;
 * status colors keep their hue but are re-lit until they stand out from the dock.
 */
export function deriveTheme(dockHex: string, textHex: string): DockTheme {
  const dock = parseHex(dockHex) ?? [0, 0, 0];
  // The user's pick is honoured even when it reads poorly; Settings warns about it instead.
  const text = parseHex(textHex) ?? [1, 1, 1];
  const dark = luminance(dock) < 0.18;
  const raised = mix(dock, text, dark ? 0.1 : 0.07);
  const hover = mix(dock, text, dark ? 0.17 : 0.12);
  const label2 = ensureContrast(mix(text, dock, 0.12), [dock, raised], 4.5);
  const muted = ensureContrast(mix(text, dock, 0.42), [dock, raised], 4.5);
  const theme: DockTheme = {
    "--dock-fill": toHex(dock),
    "--island": toHex(dock),
    "--raised": toHex(raised),
    "--hover": toHex(hover),
    "--label": toHex(text),
    "--label-2": toHex(label2),
    "--muted": toHex(muted),
    "--fill": rgba(text, 0.08),
    "--hairline": rgba(text, 0.14),
    "--rim": rgba(text, 0.22),
    "--shimmer": rgba(text, 0.28),
  };
  for (const [name, base] of Object.entries(STATUS)) {
    theme[`--${name}`] = toHex(ensureContrast(base, [dock], 3));
  }
  return theme;
}

/**
 * True when the dock sits in the middle of the brightness range (a vivid blue, a pure red),
 * where status colors can only stay readable by going very dark or very light.
 */
export function statusColorsMuted(dockHex: string): boolean {
  const dock = parseHex(dockHex) ?? [0, 0, 0];
  return contrast(dock, [1, 1, 1]) < 4.5 && contrast(dock, [0, 0, 0]) < 7;
}

export function applyTheme(theme: DockTheme, root: HTMLElement = document.documentElement) {
  for (const [k, v] of Object.entries(theme)) root.style.setProperty(k, v);
}

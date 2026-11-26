import "@fontsource-variable/inter/opsz.css";
import "@fontsource-variable/geist";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/figtree";
import "@fontsource-variable/manrope";
import { DEFAULT_DOCK, DEFAULT_TEXT, normalizeHex, suggestText } from "./color";
import { DEFAULT_MASCOT_COLOR, DEFAULT_MASCOT_SHAPE, type MascotShape, normalizeMascotShape } from "./mascot";

/** Interface fonts the user can pick in Settings. The first is the default. */
export const FONT_CHOICES: { id: string; name: string; stack: string }[] = [
  { id: "system", name: "Segoe UI Variable (Windows)", stack: '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif' },
  { id: "inter", name: "Inter", stack: '"Inter Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "geist", name: "Geist", stack: '"Geist Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "dm-sans", name: "DM Sans", stack: '"DM Sans Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "figtree", name: "Figtree", stack: '"Figtree Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "manrope", name: "Manrope", stack: '"Manrope Variable", "Segoe UI", system-ui, sans-serif' },
];

export type UiTheme = "solid" | "liquid-glass";

export type UiPrefs = {
  theme: UiTheme;
  font: string;
  /** The dock slides into its edge when idle. */
  autohide: boolean;
  /** 0 is the primary monitor, then the others left to right. */
  monitor: number;
  /** Dock fill and its text/icon color, as #rrggbb. */
  dockColor: string;
  textColor: string;
  /** Play the paint-splash launch animation, and its sound. */
  intro: boolean;
  introSound: boolean;
  /** Animated plush mascot shape and color on the dock. */
  mascotShape: MascotShape;
  mascotColor: string;
};

export const DEFAULT_PREFS: UiPrefs = {
  theme: "solid",
  font: "system",
  autohide: true,
  monitor: 0,
  dockColor: DEFAULT_DOCK,
  textColor: DEFAULT_TEXT,
  intro: true,
  introSound: true,
  mascotShape: DEFAULT_MASCOT_SHAPE,
  mascotColor: DEFAULT_MASCOT_COLOR,
};

export function normalizeUiTheme(raw: string | undefined | null): UiTheme {
  return (raw ?? "").trim().toLowerCase() === "liquid-glass" ? "liquid-glass" : "solid";
}

export function parsePrefs(values: Record<string, string | undefined>): UiPrefs {
  const theme = normalizeUiTheme(values.DESKAI_UI_THEME);
  const font = FONT_CHOICES.some((f) => f.id === values.DESKAI_UI_FONT) ? (values.DESKAI_UI_FONT as string) : DEFAULT_PREFS.font;
  const monitor = Number.parseInt(values.DESKAI_DOCK_MONITOR ?? "", 10);
  const dockColor = normalizeHex(values.DESKAI_DOCK_COLOR, DEFAULT_DOCK);
  return {
    theme,
    font,
    autohide: values.DESKAI_DOCK_AUTOHIDE !== "0",
    monitor: Number.isFinite(monitor) && monitor >= 0 ? monitor : 0,
    dockColor,
    // "auto" (the default) means: whichever text color reads best on the dock.
    textColor: !values.DESKAI_DOCK_TEXT || values.DESKAI_DOCK_TEXT === "auto"
      ? (dockColor === DEFAULT_DOCK ? DEFAULT_TEXT : suggestText(dockColor))
      : normalizeHex(values.DESKAI_DOCK_TEXT, DEFAULT_TEXT),
    intro: values.DESKAI_UI_INTRO !== "0",
    introSound: values.DESKAI_UI_INTRO_SOUND !== "0",
    mascotShape: normalizeMascotShape(values.DESKAI_MASCOT_SHAPE),
    mascotColor: normalizeHex(values.DESKAI_MASCOT_COLOR, DEFAULT_MASCOT_COLOR),
  };
}

export function applyUiTheme(theme: UiTheme) {
  document.documentElement.dataset.uiTheme = theme;
}

export function applyFont(id: string) {
  const choice = FONT_CHOICES.find((f) => f.id === id) ?? FONT_CHOICES[0];
  document.documentElement.style.setProperty("--font-ui", choice.stack);
}

const inTauri = "__TAURI_INTERNALS__" in window;

/** Load saved preferences, apply the font & theme, and call `onChange` whenever Settings saves new ones. */
export async function initUiPrefs(onChange?: (prefs: UiPrefs) => void): Promise<UiPrefs> {
  let prefs = DEFAULT_PREFS;
  applyFont(prefs.font);
  applyUiTheme(prefs.theme);
  if (!inTauri) return prefs;

  const { invoke } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");
  const loaded = await invoke<{ values: Record<string, string> }>("settings_load").catch(() => null);
  if (loaded) {
    prefs = parsePrefs(loaded.values);
    applyFont(prefs.font);
    applyUiTheme(prefs.theme);
  }
  let rawText = loaded?.values.DESKAI_DOCK_TEXT ?? "auto";
  await listen<Record<string, string>>("ui-settings-changed", (e) => {
    if (e.payload.DESKAI_DOCK_TEXT !== undefined) rawText = e.payload.DESKAI_DOCK_TEXT;
    const merged: Record<string, string | undefined> = {
      DESKAI_UI_THEME: prefs.theme,
      DESKAI_UI_FONT: prefs.font,
      DESKAI_DOCK_AUTOHIDE: prefs.autohide ? "1" : "0",
      DESKAI_DOCK_MONITOR: String(prefs.monitor),
      DESKAI_DOCK_COLOR: prefs.dockColor,
      DESKAI_DOCK_TEXT: rawText,
      DESKAI_UI_INTRO: prefs.intro ? "1" : "0",
      DESKAI_UI_INTRO_SOUND: prefs.introSound ? "1" : "0",
      DESKAI_MASCOT_SHAPE: prefs.mascotShape,
      DESKAI_MASCOT_COLOR: prefs.mascotColor,
      ...e.payload,
    };
    prefs = parsePrefs(merged);
    applyFont(prefs.font);
    applyUiTheme(prefs.theme);
    onChange?.(prefs);
  });
  return prefs;
}

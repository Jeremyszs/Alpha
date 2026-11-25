import "@fontsource-variable/inter/opsz.css";
import "@fontsource-variable/geist";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/figtree";
import "@fontsource-variable/manrope";

/** Interface fonts the user can pick in Settings. The first is the default. */
export const FONT_CHOICES: { id: string; name: string; stack: string }[] = [
  { id: "system", name: "Segoe UI Variable (Windows)", stack: '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif' },
  { id: "inter", name: "Inter", stack: '"Inter Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "geist", name: "Geist", stack: '"Geist Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "dm-sans", name: "DM Sans", stack: '"DM Sans Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "figtree", name: "Figtree", stack: '"Figtree Variable", "Segoe UI", system-ui, sans-serif' },
  { id: "manrope", name: "Manrope", stack: '"Manrope Variable", "Segoe UI", system-ui, sans-serif' },
];

export type UiPrefs = {
  font: string;
  /** The dock slides into its edge when idle. */
  autohide: boolean;
  /** 0 is the primary monitor, then the others left to right. */
  monitor: number;
};

export const DEFAULT_PREFS: UiPrefs = { font: "system", autohide: true, monitor: 0 };

export function parsePrefs(values: Record<string, string | undefined>): UiPrefs {
  const font = FONT_CHOICES.some((f) => f.id === values.DESKAI_UI_FONT) ? (values.DESKAI_UI_FONT as string) : DEFAULT_PREFS.font;
  const monitor = Number.parseInt(values.DESKAI_DOCK_MONITOR ?? "", 10);
  return {
    font,
    autohide: values.DESKAI_DOCK_AUTOHIDE !== "0",
    monitor: Number.isFinite(monitor) && monitor >= 0 ? monitor : 0,
  };
}

export function applyFont(id: string) {
  const choice = FONT_CHOICES.find((f) => f.id === id) ?? FONT_CHOICES[0];
  document.documentElement.style.setProperty("--font-ui", choice.stack);
}

const inTauri = "__TAURI_INTERNALS__" in window;

/** Load saved preferences, apply the font, and call `onChange` whenever Settings saves new ones. */
export async function initUiPrefs(onChange?: (prefs: UiPrefs) => void): Promise<UiPrefs> {
  let prefs = DEFAULT_PREFS;
  applyFont(prefs.font);
  if (!inTauri) return prefs;

  const { invoke } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");
  const loaded = await invoke<{ values: Record<string, string> }>("settings_load").catch(() => null);
  if (loaded) {
    prefs = parsePrefs(loaded.values);
    applyFont(prefs.font);
  }
  await listen<Record<string, string>>("ui-settings-changed", (e) => {
    const merged: Record<string, string | undefined> = {
      DESKAI_UI_FONT: prefs.font,
      DESKAI_DOCK_AUTOHIDE: prefs.autohide ? "1" : "0",
      DESKAI_DOCK_MONITOR: String(prefs.monitor),
      ...e.payload,
    };
    prefs = parsePrefs(merged);
    applyFont(prefs.font);
    onChange?.(prefs);
  });
  return prefs;
}

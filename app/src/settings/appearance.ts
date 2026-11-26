import {
  applyTheme,
  contrastGrade,
  contrastHex,
  deriveTheme,
  DOCK_PRESETS,
  normalizeHex,
  parseHex,
  statusColorsMuted,
  suggestDock,
  suggestText,
  TEXT_PRESETS,
} from "../color";
import { syncOpenColorPicker, toggleColorPicker } from "../color-picker";
import { AudioLines, Check, iconSvg, Mic, Palette, Settings, Square } from "../icons";
import {
  createMascot,
  DEFAULT_MASCOT_COLOR,
  MASCOT_COLORS,
  MASCOT_SHAPES,
  type MascotController,
  type MascotShape,
  normalizeMascotShape,
  renderStaticMascot,
} from "../mascot";
import { applyUiTheme, FONT_CHOICES, normalizeUiTheme } from "../ui-prefs";
import { call, esc, inTauri, labelHtml, set, type SettingsPageModule, state } from "./state";

const DOCK_KEY = "DESKAI_DOCK_COLOR";
const TEXT_KEY = "DESKAI_DOCK_TEXT";
const MASCOT_SHAPE_KEY = "DESKAI_MASCOT_SHAPE";
const MASCOT_COLOR_KEY = "DESKAI_MASCOT_COLOR";

let stageMascot: MascotController | null = null;
let stageCanvasRef: HTMLCanvasElement | null = null;

function mascotConfig(): { shape: MascotShape; color: string } {
  return {
    shape: normalizeMascotShape(state.values[MASCOT_SHAPE_KEY]),
    color: normalizeHex(state.values[MASCOT_COLOR_KEY], DEFAULT_MASCOT_COLOR),
  };
}

/** The dock color, and the text color in effect ("auto" resolved to its suggestion). */
function colors(): { dock: string; text: string; auto: boolean } {
  const dock = normalizeHex(state.values[DOCK_KEY], "#000000");
  const raw = state.values[TEXT_KEY] ?? "auto";
  const auto = raw === "auto" || !parseHex(raw);
  const text = auto ? (dock === "#000000" ? "#ffffff" : suggestText(dock)) : normalizeHex(raw, "#ffffff");
  return { dock, text, auto };
}

function swatch(which: "dock" | "text", color: string, current: string, name?: string): string {
  const pressed = color.toLowerCase() === current.toLowerCase();
  return `<button type="button" class="swatch" data-swatch="${which}" data-color="${color}" style="--sw:${color}"
    aria-pressed="${pressed}" aria-label="${esc(name ?? color)}" title="${esc(name ?? color)}"></button>`;
}

function pickerHtml(which: "dock" | "text", current: string, presets: { color: string; name?: string }[]): string {
  const label = which === "dock" ? "Dock" : "Text and icons";
  return `<div class="picker" data-picker="${which}">
    <div class="picker-head"><span>${label}</span>
      <button type="button" class="suggest" data-suggest="${which}" hidden>
        <span class="suggest-chip"></span><span class="suggest-text"></span></button></div>
    <div class="swatches" role="group" aria-label="${label} presets">
      ${presets.map((p) => swatch(which, p.color, current, p.name)).join("")}
      <button type="button" class="swatch swatch-custom" data-open-picker="${which}" title="Custom color" aria-label="Pick any ${label.toLowerCase()} color" style="--sw:${current}"></button>
      <input class="field hex" data-hex="${which}" value="${current}" maxlength="7" spellcheck="false" aria-label="${label} color code">
    </div>
  </div>`;
}

function mascotStudioHtml(): string {
  const { shape, color } = mascotConfig();
  const colorBtns = MASCOT_COLORS.map((c) => {
    const pressed = c.hex.toLowerCase() === color.toLowerCase();
    return `<button type="button" class="mascot-swatch" data-mascot-color="${c.hex}" style="--sw:${c.hex}"
      aria-pressed="${pressed}" aria-label="${esc(c.name)}" title="${esc(c.name)}"></button>`;
  }).join("");
  const shapeBtns = MASCOT_SHAPES.map((s) => {
    const pressed = s.id === shape;
    return `<button type="button" class="mascot-shape" data-mascot-shape="${s.id}"
      aria-pressed="${pressed}" aria-label="${esc(s.name)}" title="${esc(s.name)}">
      <canvas class="mascot-shape-cv" data-shape-cv="${s.id}" width="72" height="72" aria-hidden="true"></canvas>
    </button>`;
  }).join("");
  return `<div class="row stack mascot-studio">
    <div class="mascot-stage">
      <canvas class="mascot-hero" id="mascot-hero" width="248" height="248" aria-label="Alpha mascot preview"></canvas>
    </div>
    <div class="mascot-colors" role="group" aria-label="Mascot color">${colorBtns}</div>
    <div class="mascot-shapes" role="group" aria-label="Mascot shape">${shapeBtns}</div>
  </div>`;
}

function refreshMascotStudio(): void {
  const root = document.querySelector<HTMLElement>(".mascot-studio");
  if (!root) {
    stageMascot?.destroy();
    stageMascot = null;
    stageCanvasRef = null;
    return;
  }
  const { shape, color } = mascotConfig();
  const hero = root.querySelector<HTMLCanvasElement>("#mascot-hero");
  if (hero) {
    if (stageCanvasRef !== hero) {
      stageMascot?.destroy();
      stageCanvasRef = hero;
      stageMascot = createMascot(hero, { size: 124, shape, color, mood: "idle", interactive: true });
    } else {
      stageMascot?.setAppearance(shape, color);
    }
  }
  root.querySelectorAll<HTMLButtonElement>("[data-mascot-color]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.mascotColor!.toLowerCase() === color.toLowerCase())),
  );
  root.querySelectorAll<HTMLButtonElement>("[data-mascot-shape]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.mascotShape === shape)),
  );
  root.querySelectorAll<HTMLCanvasElement>("[data-shape-cv]").forEach((cv) => {
    const s = normalizeMascotShape(cv.dataset.shapeCv);
    renderStaticMascot(cv, s, color, 36, "idle");
  });
  const pvMascot = document.querySelector<HTMLCanvasElement>("#pv-mascot");
  if (pvMascot) renderStaticMascot(pvMascot, shape, color, 36, "listening");
}

function studioHtml(): string {
  const { dock, text, auto } = colors();
  return `<div class="row stack color-studio">
    <div class="dock-preview" id="dock-preview" aria-label="Preview of the dock">
      <div class="pv-dock">
        <span class="pv-seat pv-listen">${iconSvg(Mic)}</span>
        <span class="pv-seat pv-quiet">${iconSvg(Square, { class: "icon-stop" })}</span>
        <span class="pv-seat pv-quiet">${iconSvg(Settings)}</span>
      </div>
      <div class="pv-card">
        <p class="pv-head"><span class="pv-brand"><canvas class="pv-mascot" id="pv-mascot" width="72" height="72" aria-hidden="true"></canvas><b>Alpha</b></span><span class="pv-state">Listening</span></p>
        <p class="pv-line">Open Notepad and start a new tab</p>
        <p class="pv-status">
          <span class="pv-dot" style="background:var(--green)">${iconSvg(Check)}</span>
          <span class="pv-dot" style="background:var(--orange)"></span>
          <span class="pv-dot" style="background:var(--red)"></span>
          <span class="pv-dot" style="background:var(--cyan)">${iconSvg(AudioLines)}</span>
        </p>
      </div>
    </div>
    <div class="pickers">
      ${pickerHtml("dock", dock, DOCK_PRESETS.map((p) => ({ color: p.dock, name: p.name })))}
      ${pickerHtml("text", text, TEXT_PRESETS.map((c) => ({ color: c })))}
    </div>
    <div class="studio-foot">
      <p class="contrast" id="contrast-readout" aria-live="polite"></p>
      <label class="auto-text"><input class="switch" type="checkbox" role="switch" data-autotext ${auto ? "checked" : ""}>
        <span>Pick the text color for me</span></label>
    </div>
    <p class="studio-note" id="status-note" hidden>On a dock this bright, status colors get much darker so they stay readable. The ring and icon shapes still show each state.</p>
  </div>`;
}

/** Update the studio in place, so an open native color picker is never torn down. */
function refreshStudio(): void {
  const root = document.querySelector<HTMLElement>(".color-studio");
  if (!root) return;
  const { dock, text, auto } = colors();
  const preview = root.querySelector<HTMLElement>("#dock-preview")!;
  applyTheme(deriveTheme(dock, text), preview);

  for (const [which, cur] of [["dock", dock], ["text", text]] as const) {
    root.querySelectorAll<HTMLButtonElement>(`[data-swatch="${which}"]`).forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.color!.toLowerCase() === cur.toLowerCase())),
    );
    const customBtn = root.querySelector<HTMLButtonElement>(`[data-open-picker="${which}"]`);
    if (customBtn) customBtn.style.setProperty("--sw", cur);
    const hex = root.querySelector<HTMLInputElement>(`[data-hex="${which}"]`)!;
    if (document.activeElement !== hex) hex.value = cur;
    syncOpenColorPicker(which, cur);
  }

  // Suggestions, both ways: the best text for this dock, and the best dock for this text.
  const bestText = suggestText(dock);
  const bestDock = suggestDock(text);
  const showSuggest = (which: "dock" | "text", color: string, current: string, other: string) => {
    const btn = root.querySelector<HTMLButtonElement>(`[data-suggest="${which}"]`)!;
    const same = color.toLowerCase() === current.toLowerCase();
    // Only offer a swap when the current pair is weaker than "excellent" and the swap is clearly better.
    const now = contrastHex(current, other);
    const better = contrastHex(color, other) > now + 0.5;
    btn.hidden = same || now >= 7 || !better || (which === "text" && auto);
    btn.dataset.color = color;
    btn.querySelector<HTMLElement>(".suggest-chip")!.style.background = color;
    btn.querySelector<HTMLElement>(".suggest-text")!.textContent =
      `Use ${color} (${contrastHex(color, other).toFixed(1)}:1)`;
  };
  showSuggest("text", bestText, text, dock);
  showSuggest("dock", bestDock, dock, text);

  const ratio = contrastHex(dock, text);
  const grade = contrastGrade(ratio);
  const readout = root.querySelector<HTMLElement>("#contrast-readout")!;
  readout.textContent = `Contrast ${ratio.toFixed(1)}:1, ${grade.label.toLowerCase()}`;
  readout.dataset.ok = grade.ok ? "1" : "0";
  root.querySelector<HTMLElement>("#status-note")!.hidden = !statusColorsMuted(dock);
  const autoBox = root.querySelector<HTMLInputElement>("[data-autotext]")!;
  autoBox.checked = auto;
}

function choose(which: "dock" | "text", color: string): void {
  const hex = normalizeHex(color, "");
  if (!hex) return;
  if (which === "dock") set(DOCK_KEY, hex);
  else set(TEXT_KEY, hex); // picking a text color by hand turns automatic text off
  refreshStudio();
}

export const appearancePage: SettingsPageModule = {
  page: {
    id: "appearance",
    title: "Appearance",
    blurb: "Colors, font, the dock on your screen, and the launch animation.",
    tint: "#8e8e93",
    icon: iconSvg(Palette),
    groups: [
      {
        title: "Theme",
        note: "Switch between crisp solid surfaces and Apple-inspired translucent Liquid Glass with specular rims. Applies live across the dock, chat, command bar, and Settings.",
        fields: [
          {
            kind: "segmented",
            key: "DESKAI_UI_THEME",
            label: "Surface style",
            options: [
              ["solid", "Solid"],
              ["liquid-glass", "Liquid Glass"],
            ],
          },
        ],
      },
      {
        title: "Mascot",
        note: "Pick Alpha's companion shape and color. It lives on your dock, follows your cursor, and reacts to every state.",
        fields: [{ kind: "custom", id: "mascotstudio" }],
      },
      {
        title: "Dock colors",
        note: "Icons follow the text color. Status colors keep their meaning and are re-lit until they stand out from the dock.",
        fields: [{ kind: "custom", id: "colorstudio" }],
      },
      {
        title: "Font",
        note: "Applies to Settings, the dock and the command bar.",
        fields: [
          { kind: "select", key: "DESKAI_UI_FONT", label: "Interface font", options: FONT_CHOICES.map((f) => [f.id, f.name] as [string, string]) },
          { kind: "custom", id: "fontsample" },
        ],
      },
      {
        title: "Dock",
        note: "Drag the curved handle under the dock to move it. Pull it toward another side of the screen and it moves there by itself.",
        fields: [
          { kind: "toggle", key: "DESKAI_DOCK_AUTOHIDE", label: "Hide when idle", hint: "Slides into the screen edge and slides back out when your cursor gets close" },
          { kind: "custom", id: "dockmonitor" },
          { kind: "custom", id: "dockreset" },
        ],
      },
      {
        title: "Launch animation",
        note: "Click anywhere or press Esc to skip it. It never plays when Windows is set to reduce motion.",
        fields: [
          { kind: "toggle", key: "DESKAI_UI_INTRO", label: "Play when the app starts", hint: "Paint covers your screens, says hello, then gathers into the dock" },
          { kind: "toggle", key: "DESKAI_UI_INTRO_SOUND", label: "Splash sound" },
          { kind: "custom", id: "introplay" },
        ],
      },
    ],
  },

  renderCustom(id) {
    if (id === "mascotstudio") return mascotStudioHtml();
    if (id === "colorstudio") return studioHtml();
    if (id === "fontsample") {
      return `<div class="row stack"><p class="font-sample">Open Notepad and start a new tab.<br>Delete 3 files from Downloads? 0123456789</p></div>`;
    }
    if (id === "dockmonitor") {
      const cur = state.values.DESKAI_DOCK_MONITOR ?? "0";
      const list = state.monitorList.length ? state.monitorList : [{ index: 0, primary: true, width: 0, height: 0 }];
      const opts = list.map((m) => {
        const name = m.primary ? "Main display" : `Display ${m.index + 1}`;
        const size = m.width ? ` (${m.width} × ${m.height})` : "";
        return `<option value="${m.index}" ${String(m.index) === cur ? "selected" : ""}>${esc(name + size)}</option>`;
      }).join("");
      const single = list.length <= 1;
      return `<div class="row">${labelHtml("Screen", single ? "Only one display is connected" : "Which display the dock lives on")}<div class="row-control">
        <select class="select" data-key="DESKAI_DOCK_MONITOR" aria-label="Screen for the dock" ${single ? "disabled" : ""}>${opts}</select></div></div>`;
    }
    if (id === "dockreset") {
      return `<div class="row">${labelHtml("Dock position", "Put the dock back on the right edge, centered")}<div class="row-control">
        <button class="btn btn-small" type="button" data-action="dock-reset">Reset position</button></div></div>`;
    }
    if (id === "introplay") {
      return `<div class="row">${labelHtml("Preview", "Plays with your saved settings")}<div class="row-control">
        <button class="btn btn-small" type="button" data-action="intro-play" ${inTauri ? "" : "disabled"}>Play it now</button></div></div>`;
    }
    return undefined;
  },

  afterRender() {
    applyUiTheme(normalizeUiTheme(state.values.DESKAI_UI_THEME));
    refreshStudio();
    refreshMascotStudio();
  },

  onInput(el) {
    if (el instanceof HTMLInputElement && el.dataset.colorInput) {
      choose(el.dataset.colorInput as "dock" | "text", el.value);
      return true;
    }
    if (el instanceof HTMLInputElement && el.dataset.hex) {
      let v = el.value.trim();
      if (v && !v.startsWith("#")) v = `#${v}`;
      el.setAttribute("aria-invalid", String(!/^#[0-9a-f]{6}$/i.test(v)));
      if (/^#[0-9a-f]{6}$/i.test(v)) choose(el.dataset.hex as "dock" | "text", v);
      return true;
    }
    if (el instanceof HTMLInputElement && "autotext" in el.dataset) {
      set(TEXT_KEY, el.checked ? "auto" : colors().text);
      refreshStudio();
      return true;
    }
    return false;
  },

  onClick(t) {
    const mc = t.closest<HTMLButtonElement>("[data-mascot-color]");
    if (mc?.dataset.mascotColor) {
      set(MASCOT_COLOR_KEY, mc.dataset.mascotColor);
      refreshMascotStudio();
      stageMascot?.triggerWink();
      return true;
    }
    const ms = t.closest<HTMLButtonElement>("[data-mascot-shape]");
    if (ms?.dataset.mascotShape) {
      set(MASCOT_SHAPE_KEY, ms.dataset.mascotShape);
      refreshMascotStudio();
      stageMascot?.triggerWink();
      return true;
    }
    if (t.id === "mascot-hero") {
      stageMascot?.triggerWink();
      return true;
    }
    const openPicker = t.closest<HTMLButtonElement>("[data-open-picker]");
    if (openPicker) {
      const which = openPicker.dataset.openPicker as "dock" | "text";
      const cur = which === "dock" ? colors().dock : colors().text;
      toggleColorPicker({
        key: which,
        anchor: openPicker,
        initialHex: cur,
        title: which === "dock" ? "Dock color" : "Text & icon color",
        onChange: (hex) => choose(which, hex),
      });
      return true;
    }
    const sw = t.closest<HTMLButtonElement>("[data-swatch]");
    if (sw) {
      choose(sw.dataset.swatch as "dock" | "text", sw.dataset.color!);
      return true;
    }
    const sug = t.closest<HTMLButtonElement>("[data-suggest]");
    if (sug?.dataset.color) {
      choose(sug.dataset.suggest as "dock" | "text", sug.dataset.color);
      return true;
    }
    const action = t.closest<HTMLButtonElement>("[data-action]")?.dataset.action;
    if (action === "dock-reset") {
      void call("dock_reset").catch(() => undefined);
      return true;
    }
    if (action === "intro-play" && inTauri) {
      void import("@tauri-apps/api/event").then(({ emit }) => emit("intro-play")).catch(() => undefined);
      return true;
    }
    return false;
  },
};

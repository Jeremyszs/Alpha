/**
 * Custom pitch-black HSV color picker popover matching Alpha's Settings aesthetic.
 * Replaces the native Windows/Chromium <input type="color"> popup with a sleek
 * 2D Saturation-Value plane, full-spectrum Hue bar, live HEX + RGB inputs,
 * and optional EyeDropper support.
 */

import { normalizeHex, parseHex, type Rgb, toHex } from "./color";

type Hsv = [h: number, s: number, v: number]; // h: 0..360, s: 0..1, v: 0..1

function rgbToHsv([r, g, b]: Rgb): Hsv {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d > 1e-6) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  const s = max > 1e-6 ? d / max : 0;
  return [h, s, max];
}

function hsvToRgb([h, s, v]: Hsv): Rgb {
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  let r = 0;
  let g = 0;
  let b = 0;
  const sector = Math.floor((((h % 360) + 360) % 360) / 60);
  if (sector === 0) [r, g, b] = [c, x, 0];
  else if (sector === 1) [r, g, b] = [x, c, 0];
  else if (sector === 2) [r, g, b] = [0, c, x];
  else if (sector === 3) [r, g, b] = [0, x, c];
  else if (sector === 4) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return [r + m, g + m, b + m];
}

const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));

type ActivePicker = {
  el: HTMLDivElement;
  anchor: HTMLElement;
  key: string;
  setColor: (hex: string) => void;
  close: () => void;
};

let active: ActivePicker | null = null;

export function closeColorPicker(): void {
  active?.close();
}

export function syncOpenColorPicker(key: string, hex: string): void {
  if (active && active.key === key) {
    active.setColor(hex);
  }
}

export function toggleColorPicker(opts: {
  key: string;
  anchor: HTMLElement;
  initialHex: string;
  title: string;
  onChange: (hex: string) => void;
}): void {
  if (active && active.key === opts.key) {
    active.close();
    return;
  }
  active?.close();

  const initialRgb = parseHex(opts.initialHex) ?? [0, 0, 0];
  let [h, s, v] = rgbToHsv(initialRgb);

  const pop = document.createElement("div");
  pop.className = "cp-popover";
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", opts.title);

  const hasEyeDropper = typeof window !== "undefined" && "EyeDropper" in window;
  pop.innerHTML = `
    <div class="cp-head">
      <span class="cp-title">${opts.title}</span>
      <span class="cp-preview" id="cp-preview"></span>
    </div>
    <div class="cp-sv" id="cp-sv">
      <div class="cp-sv-white"></div>
      <div class="cp-sv-black"></div>
      <span class="cp-thumb" id="cp-sv-thumb"></span>
    </div>
    <div class="cp-hue-row">
      ${hasEyeDropper ? `<button type="button" class="cp-eyedrop" id="cp-eyedrop" title="Pick color from screen" aria-label="Pick color from screen">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m2 22 1-1h3l9-9"/><path d="M3 21v-3l9-9"/><path d="m15 6 3.4-3.4a2.1 2.1 0 1 1 3 3L18 9l.4.4a2.1 2.1 0 1 1-3 3l-3.8-3.8a2.1 2.1 0 1 1 3-3l.4.4Z"/></svg>
      </button>` : ""}
      <div class="cp-hue" id="cp-hue" role="slider" aria-label="Hue" aria-valuemin="0" aria-valuemax="360">
        <span class="cp-hue-thumb" id="cp-hue-thumb"></span>
      </div>
    </div>
    <div class="cp-fields">
      <label class="cp-field cp-field-hex">
        <input class="field cp-input" id="cp-hex" maxlength="7" spellcheck="false" autocomplete="off" aria-label="Hex color">
        <span>HEX</span>
      </label>
      <label class="cp-field">
        <input class="field cp-input" id="cp-r" type="number" min="0" max="255" aria-label="Red">
        <span>R</span>
      </label>
      <label class="cp-field">
        <input class="field cp-input" id="cp-g" type="number" min="0" max="255" aria-label="Green">
        <span>G</span>
      </label>
      <label class="cp-field">
        <input class="field cp-input" id="cp-b" type="number" min="0" max="255" aria-label="Blue">
        <span>B</span>
      </label>
    </div>
  `;

  document.body.append(pop);

  const svEl = pop.querySelector<HTMLElement>("#cp-sv")!;
  const svThumb = pop.querySelector<HTMLElement>("#cp-sv-thumb")!;
  const hueEl = pop.querySelector<HTMLElement>("#cp-hue")!;
  const hueThumb = pop.querySelector<HTMLElement>("#cp-hue-thumb")!;
  const previewEl = pop.querySelector<HTMLElement>("#cp-preview")!;
  const hexInput = pop.querySelector<HTMLInputElement>("#cp-hex")!;
  const rInput = pop.querySelector<HTMLInputElement>("#cp-r")!;
  const gInput = pop.querySelector<HTMLInputElement>("#cp-g")!;
  const bInput = pop.querySelector<HTMLInputElement>("#cp-b")!;
  const eyeBtn = pop.querySelector<HTMLButtonElement>("#cp-eyedrop");

  const renderUi = (skipActiveInput = false) => {
    const rgb = hsvToRgb([h, s, v]);
    const hex = toHex(rgb);
    const pureHue = toHex(hsvToRgb([h, 1, 1]));
    svEl.style.background = pureHue;
    svThumb.style.left = `${(s * 100).toFixed(2)}%`;
    svThumb.style.top = `${((1 - v) * 100).toFixed(2)}%`;
    svThumb.style.background = hex;
    hueThumb.style.left = `${((h / 360) * 100).toFixed(2)}%`;
    hueThumb.style.background = pureHue;
    hueEl.setAttribute("aria-valuenow", String(Math.round(h)));
    previewEl.style.background = hex;
    if (!skipActiveInput || document.activeElement !== hexInput) hexInput.value = hex;
    if (!skipActiveInput || document.activeElement !== rInput) rInput.value = String(Math.round(rgb[0] * 255));
    if (!skipActiveInput || document.activeElement !== gInput) gInput.value = String(Math.round(rgb[1] * 255));
    if (!skipActiveInput || document.activeElement !== bInput) bInput.value = String(Math.round(rgb[2] * 255));
  };

  const emit = () => {
    const hex = toHex(hsvToRgb([h, s, v]));
    renderUi(true);
    opts.onChange(hex);
  };

  const position = () => {
    const ar = opts.anchor.getBoundingClientRect();
    const pr = pop.getBoundingClientRect();
    const pad = 12;
    let left = ar.left + ar.width / 2 - pr.width / 2;
    left = clamp(left, pad, Math.max(pad, window.innerWidth - pr.width - pad));
    let top = ar.bottom + 10;
    if (top + pr.height > window.innerHeight - pad) {
      top = Math.max(pad, ar.top - pr.height - 10);
    }
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
  };

  // Drag SV plane
  const updateSv = (ev: PointerEvent) => {
    const rect = svEl.getBoundingClientRect();
    s = clamp((ev.clientX - rect.left) / rect.width, 0, 1);
    v = clamp(1 - (ev.clientY - rect.top) / rect.height, 0, 1);
    emit();
  };
  svEl.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    svEl.setPointerCapture(ev.pointerId);
    updateSv(ev);
  });
  svEl.addEventListener("pointermove", (ev) => {
    if (ev.buttons & 1 && svEl.hasPointerCapture(ev.pointerId)) updateSv(ev);
  });

  // Drag Hue bar
  const updateHue = (ev: PointerEvent) => {
    const rect = hueEl.getBoundingClientRect();
    h = clamp((ev.clientX - rect.left) / rect.width, 0, 1) * 359.99;
    emit();
  };
  hueEl.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    hueEl.setPointerCapture(ev.pointerId);
    updateHue(ev);
  });
  hueEl.addEventListener("pointermove", (ev) => {
    if (ev.buttons & 1 && hueEl.hasPointerCapture(ev.pointerId)) updateHue(ev);
  });

  // Text & numeric inputs
  hexInput.addEventListener("input", () => {
    let raw = hexInput.value.trim();
    if (raw && !raw.startsWith("#")) raw = `#${raw}`;
    const rgb = parseHex(raw);
    if (!rgb) return;
    [h, s, v] = rgbToHsv(rgb);
    emit();
  });

  const onRgbInput = () => {
    const r = clamp(Number(rInput.value) || 0, 0, 255) / 255;
    const g = clamp(Number(gInput.value) || 0, 0, 255) / 255;
    const b = clamp(Number(bInput.value) || 0, 0, 255) / 255;
    [h, s, v] = rgbToHsv([r, g, b]);
    emit();
  };
  rInput.addEventListener("input", onRgbInput);
  gInput.addEventListener("input", onRgbInput);
  bInput.addEventListener("input", onRgbInput);

  if (eyeBtn && hasEyeDropper) {
    eyeBtn.addEventListener("click", async () => {
      try {
        const EyeDropperCtor = (window as unknown as { EyeDropper: new () => { open: () => Promise<{ sRGBHex: string }> } }).EyeDropper;
        const res = await new EyeDropperCtor().open();
        const hex = normalizeHex(res.sRGBHex, "");
        const rgb = parseHex(hex);
        if (rgb) {
          [h, s, v] = rgbToHsv(rgb);
          emit();
        }
      } catch {
        // user cancelled eyedropper
      }
    });
  }

  const onDocDown = (ev: PointerEvent) => {
    const t = ev.target as Node | null;
    if (!t || pop.contains(t) || opts.anchor.contains(t)) return;
    close();
  };
  const onKey = (ev: KeyboardEvent) => {
    if (ev.key === "Escape") {
      ev.preventDefault();
      close();
    }
  };
  const onScroll = () => position();

  const close = () => {
    if (active?.el !== pop) return;
    active = null;
    document.removeEventListener("pointerdown", onDocDown, true);
    window.removeEventListener("keydown", onKey, true);
    window.removeEventListener("resize", onScroll);
    document.getElementById("content")?.removeEventListener("scroll", onScroll);
    pop.remove();
  };

  renderUi();
  position();
  requestAnimationFrame(() => pop.classList.add("on"));

  document.addEventListener("pointerdown", onDocDown, true);
  window.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", onScroll);
  document.getElementById("content")?.addEventListener("scroll", onScroll, { passive: true });

  active = {
    el: pop,
    anchor: opts.anchor,
    key: opts.key,
    setColor(hex: string) {
      const rgb = parseHex(hex);
      if (!rgb) return;
      [h, s, v] = rgbToHsv(rgb);
      renderUi(true);
    },
    close,
  };
}

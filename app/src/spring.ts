/** Compute a CSS `linear()` easing and settling duration from a damped spring. */
export function springEasing(damping: number, response: number): { easing: string; duration: number } {
  const w = (2 * Math.PI) / response;
  const wd = w * Math.sqrt(Math.max(1e-6, 1 - damping * damping));
  const at = (t: number) =>
    1 - Math.exp(-damping * w * t) * (Math.cos(wd * t) + (damping / Math.sqrt(1 - damping * damping)) * Math.sin(wd * t));

  // Settle where the envelope drops below 0.25%.
  const settle = Math.min(1.6, Math.max(0.35, -Math.log(0.0025) / (damping * w)));
  const steps = 36;
  const points: string[] = [];
  for (let i = 0; i <= steps; i++) {
    const t = (i / steps) * settle;
    const v = i === 0 ? 0 : i === steps ? 1 : at(t);
    points.push(v.toFixed(4));
  }
  return { easing: `linear(${points.join(", ")})`, duration: Math.round(settle * 1000) };
}

/** Spring presets from OpenBot (stiffness and damping, mass 1, seconds). */
export type SpringConfig = { k: number; c: number };
export const SOFT: SpringConfig = { k: 170, c: 19 };
export const SNAPPY: SpringConfig = { k: 320, c: 24 };
export const WOBBLY: SpringConfig = { k: 210, c: 13 };
export const LIQUID_OPEN: SpringConfig = { k: 190, c: 19 };
export const LIQUID_CLOSE: SpringConfig = { k: 280, c: 33 };
export const STRETCH_FOLLOW: SpringConfig = { k: 300, c: 30 };
export const TUCK: SpringConfig = { k: 340, c: 28 };

/** End of the initial slide-out stage in OpenBot's liquid panel emergence. */
export const SLIDE_END = 0.42;

/** Two-stage C1-continuous Hermite curve used by OpenBot's liquid panel morph. */
export function stagedCurve(progress: number, start: number, middle: number, end: number): number {
  const first = (middle - start) / SLIDE_END;
  const second = (end - middle) / (1 - SLIDE_END);
  const limit = Math.min(Math.abs(first), Math.abs(second)) * 3;
  const through = Math.sign(end - start) * Math.min(Math.abs(end - start), limit);
  const hermite = (t: number, from: number, to: number, slopeFrom: number, slopeTo: number, span: number) => {
    const t2 = t * t;
    const t3 = t2 * t;
    return (
      (2 * t3 - 3 * t2 + 1) * from +
      (t3 - 2 * t2 + t) * span * slopeFrom +
      (-2 * t3 + 3 * t2) * to +
      (t3 - t2) * span * slopeTo
    );
  };
  if (progress <= SLIDE_END) return hermite(progress / SLIDE_END, start, middle, 0, through, SLIDE_END);
  if (progress <= 1) {
    return hermite((progress - SLIDE_END) / (1 - SLIDE_END), middle, end, through, second, 1 - SLIDE_END);
  }
  return end + second * (progress - 1);
}

/** A value that chases its target with spring physics, so motion stays continuous when the target changes mid-flight. */
export class Spring {
  v: number;
  t: number;
  vel = 0;
  private k: number;
  private c: number;
  private onRest: (() => void) | null = null;

  constructor(value: number, cfg: SpringConfig, private still = false) {
    this.v = this.t = value;
    this.k = cfg.k;
    this.c = cfg.c;
  }

  to(target: number, cfg?: SpringConfig, onRest?: () => void) {
    this.t = target;
    if (cfg) {
      this.k = cfg.k;
      this.c = cfg.c;
    }
    this.onRest = onRest ?? null;
    if (this.still) {
      this.jump(target);
      const rest = this.onRest;
      this.onRest = null;
      rest?.();
    }
  }

  jump(value: number) {
    this.v = this.t = value;
    this.vel = 0;
    this.onRest = null;
  }

  step(dt: number): boolean {
    const force = -this.k * (this.v - this.t) - this.c * this.vel;
    this.vel += force * dt;
    this.v += this.vel * dt;
    if (Math.abs(this.vel) < 0.01 && Math.abs(this.v - this.t) < 0.005) {
      this.v = this.t;
      this.vel = 0;
      const rest = this.onRest;
      this.onRest = null;
      rest?.();
      return false;
    }
    return true;
  }

  get rest() {
    return Math.abs(this.v - this.t) < 0.005 && Math.abs(this.vel) < 0.01;
  }
}

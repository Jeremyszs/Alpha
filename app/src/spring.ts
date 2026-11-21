/**
 * A damped spring as a CSS `linear()` easing, using Apple's two parameters:
 * damping ratio (1 = no overshoot, lower = bouncier) and response (seconds to
 * reach the target). CSS transitions start from the current on-screen value,
 * so an interrupted morph still redirects smoothly.
 */
export function springEasing(damping: number, response: number): { easing: string; duration: number } {
  const omega = (2 * Math.PI) / response;
  const settle = Math.min(1.6, Math.max(0.35, 4.6 / (damping * omega) || response * 2));
  const at = (t: number) => {
    if (damping >= 1) return 1 - Math.exp(-omega * t) * (1 + omega * t);
    const wd = omega * Math.sqrt(1 - damping * damping);
    const decay = Math.exp(-damping * omega * t);
    return 1 - decay * (Math.cos(wd * t) + ((damping * omega) / wd) * Math.sin(wd * t));
  };
  const steps = 48;
  const points: string[] = [];
  for (let i = 0; i <= steps; i++) {
    const v = i === steps ? 1 : at((i / steps) * settle);
    points.push(v.toFixed(4));
  }
  return { easing: `linear(${points.join(", ")})`, duration: Math.round(settle * 1000) };
}

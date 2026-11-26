import {
  AlarmClock,
  AudioLines,
  Bell,
  Brain,
  Check,
  CircleAlert,
  CircleDot,
  CornerDownLeft,
  Download,
  Eye,
  EyeOff,
  History,
  Info,
  KeyRound,
  Layers,
  Mic,
  Minus,
  Palette,
  Pin,
  Plug,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  TriangleAlert,
  Workflow,
  X,
  type IconNode,
} from "lucide";

export interface IconSvgOptions {
  class?: string;
  fill?: string;
  stroke?: string;
  strokeWidth?: number;
}

/** Render a Lucide IconNode (same icon set as OpenBot's `packages/ui/src/icons.ts`) to an SVG string. */
export function iconSvg(node: IconNode, opts?: IconSvgOptions): string {
  const inner = node
    .map(([tag, attrs]) => {
      const a = Object.entries(attrs)
        .map(([k, v]) => `${k}="${String(v)}"`)
        .join(" ");
      return `<${tag} ${a}/>`;
    })
    .join("");
  const extra = [
    opts?.class ? `class="${opts.class}"` : "",
    opts?.fill !== undefined ? `fill="${opts.fill}"` : "",
    opts?.stroke !== undefined ? `stroke="${opts.stroke}"` : "",
    opts?.strokeWidth !== undefined ? `stroke-width="${opts.strokeWidth}"` : "",
  ]
    .filter(Boolean)
    .join(" ");
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" aria-hidden="true"${extra ? ` ${extra}` : ""}>${inner}</svg>`;
}

export {
  AlarmClock,
  AudioLines,
  Bell,
  Brain,
  Check,
  CircleAlert,
  CircleDot,
  CornerDownLeft,
  Download,
  Eye,
  EyeOff,
  History,
  Info,
  KeyRound,
  Layers,
  Mic,
  Minus,
  Palette,
  Pin,
  Plug,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  TriangleAlert,
  Workflow,
  X,
};

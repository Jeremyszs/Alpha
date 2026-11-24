# Design

Direction (changed 2026-11-21 at the user's request, replacing the earlier "cabin call light"): Apple's own language. The overlay is a Dynamic Island; the edge glow is Apple Intelligence; Settings is macOS System Settings. Familiar on purpose: the user asked for it to feel like Apple's work.

## Overlay (app/index.html, app/src/styles.css)

Always dark, legible over any app.

| Token | Value | Job |
|---|---|---|
| `--island` | #000 | the pill; 0.5px white rim at 14% so black-on-black stays visible |
| `--label` / `--label-2` | #fff / 62% | text |
| `--fill` | rgb(118 118 128 / 0.32) | secondary chip |
| `--blue` | #0a84ff | affirmative chip, ghost cursor |
| `--green` / `--orange` / `--red` | #30d158 / #ff9f0a / #ff453a | done / needs you / stopped glyph discs |
| `--ai-1…6` | #bc82f3 #f5b9ea #8d9fff #ff6778 #ffba71 #c686ff | Siri orb only |
| `--sky-1…4` | #9fd6ff #4fb0ff #7cc5ff #3a9dff | edge glow: light blue (user asked) yet saturated enough to read over white apps |

Motion: one spring for every morph, damping 0.82 and response 0.42 s, generated as a CSS `linear()` curve in `src/spring.ts`. CSS transitions start from the current value, so a morph interrupted by a new state redirects without a jump.

States: idle (10px lens) → listening (orb that swells with mic level, white waveform) → working (spinning orb, one live line, width fits text up to 560px) → confirm (island grows to 380×112, radius 32, question plus "Say No" grey and "Say Yes" blue chips) → speaking → done (green disc, check draws in) → idle. Stopped shows a red stop disc.

Extras: captions as a Live Captions plate under the island; edge glow as a 3px frame of near-identical light blues drifting over 16 s, plus a soft inset-shadow wash that fades inward, whenever the agent acts on or looks at the screen: keyboard, UI Automation, screenshots, browser (fades in over 900 ms); ghost cursor as a blue ring that springs onto the click point 350ms before the click.

Show me marks: a rounded ring (radius 12, or a circle for a point) 6px outside the control, 2.5px stroke plus a dark hairline so it reads on any app, with a 10% wash. Blue (`--blue`) points at where to go; orange (`--orange`) flags something missing or wrong. A black island badge in the top-left corner carries the step number (an orange disc with an exclamation mark for a problem without a number), and a note plate in the caption style sits below the ring, or above it near the screen bottom. Rings spring in with a 110ms stagger, send out two soft pings, and auto-dismiss when clicked, scrolled, when the marked window moves, resizes, or loses focus, after 60 seconds, when the next command starts, or on panic.

## Settings (app/settings.html, app/src/settings.css, app/src/settings.ts)

Follows system light/dark. Sidebar of tinted squircle icons (General gray, Model purple, Voice pink, Listening orange, Privacy blue, Activity indigo, About graphite), grouped inset lists with hairline separators inset 14px, standard controls: text and secure fields, macOS switch (green), segmented control, popup select, slider. Edits gather in a floating save bar ("Revert", "Apply and Restart"); applying writes `.env` and restarts the agent. Test buttons (connection, voice, microphones) talk to the running agent and say they use the applied settings. Activity lists recent commands with expandable steps and one-click Undo.

## Quick Command Bar (app/command.html, app/src/command.css, app/src/command.ts)

A compact 520×64 Spotlight-style dark glass pill centered near the top-third of the primary monitor, opened from the tray menu or `Ctrl+Shift+Space`. Pressing `Enter` sends the typed command and hides immediately so focus returns to the user's app; `Esc` or blur dismisses it.

Type: Inter Variable with optical sizing (`@fontsource-variable/inter/opsz.css`), the closest freely licensed face to SF Pro. Large titles 22px/700 at -0.022em; body 14px; secondary 12.5–13px.

## Rules

- The overlay window is click-through and never takes focus; Settings is an ordinary window.
- A window behind the island shrinks the idle lens to 70% at 45% opacity; true fullscreen hides the overlay.
- Reduced motion: springs become instant, the orb and glow stop rotating, the check appears without drawing.

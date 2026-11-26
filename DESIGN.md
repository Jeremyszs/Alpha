# Design

Direction (changed 2026-11-25 at the user's request, replacing the Apple-style Dynamic Island and System Settings look): a quiet, pitch-black interface in the manner of the OpenBot desktop app. Flat black surfaces, hairline borders, one blue accent, small radii, short springs. Settings is black, the overlay is a dock on a screen edge.

## Tokens

| Token | Value | Job |
|---|---|---|
| canvas / surface / raised | #000 / #0b0b0b / #141414 | window, lists, seats and controls |
| hairline | rgb(255 255 255 / 0.08), 0.12 for fields | borders and row dividers |
| overlay rim | rgb(255 255 255 / 0.22) | outline on the dock and panel so black stays visible on dark apps |
| text / muted | #fff / #979797 (secondary #dcdcdc) | labels |
| `--accent` / `--blue` | #007cf7 | listening, working, primary buttons, switches |
| green / orange / red / cyan | #31cf76 / #ff9412 / #fd2f3b / #5ac8fa | done / needs you / stopped, recording / watching |
| radius | 8 (lists, fields), 14 (command bar), 18 (panel), 22 (dock) | |

Font is a user choice (Settings > Appearance, `DESKAI_UI_FONT`): Segoe UI Variable (default, native on Windows 11), Inter, Geist, DM Sans, Figtree, Manrope. All except the first are bundled with `@fontsource-variable`. The stack is exposed as `--font-ui`; `src/ui-prefs.ts` applies it in every window and updates it live when Settings saves. No negative letter-spacing, which was tuned for Inter only.

## Overlay (app/index.html, app/src/main.ts, app/src/styles.css)

A black tab flush against one screen edge, with three seats (44px circles): Alpha (state ring and glyph, opens the panel), Stop, Settings. Under the tab hangs a short curved hook, the drag handle, drawn outside the tab in the same black. It thickens and reaches toward the dock on hover.

- State shows on the Alpha seat: blue ping while listening, blue spinning arc while working, bars while speaking, orange dot when it needs an answer, green check done, red square stopped, red ring recording, cyan eye watching.
- The panel opens beside the dock (12px gap, radius 18, height follows its content) whenever the agent is listening, working, speaking, asking or reminding, and folds away shortly after. Clicking the Alpha seat pins it open or closes it.
- Drag the hook along the wall and the dock follows, stretching toward the pointer's speed and wobbling back on release. Pull toward another wall (top and bottom included) and the dock retreats into the old wall and comes out of the new one. Edge and position persist in `~/.deskai/dock.json`.
- Auto-hide (on by default, `DESKAI_DOCK_AUTOHIDE`): when idle for about 2 seconds the dock slides into the wall leaving a thin strip with a light outline (so it shows on dark apps too) that grows as the cursor approaches, and slides out when the cursor gets close. On first launch it stays out for 6 seconds so it can be seen.
- Multi-display: `DESKAI_DOCK_MONITOR` picks the display (0 is the main display, then left to right). Only that display's overlay shows the dock. If the chosen display is unplugged, the main display hosts it.
- Springs are the same presets OpenBot uses (soft, snappy, wobbly, liquid open and close, stretch follow, tuck) in `src/spring.ts`.

Click-through: the overlay windows stay click-through. The Rust shell (`start_dock_poll` in `lib.rs`) reads the cursor every 16ms and makes one window clickable only while the cursor is over a rectangle the page reports through `dock_regions` (dock, hook, open panel). While dragging, the whole window is clickable. The same loop sends `dock-cursor` events so the strip can grow without the window taking clicks.

Unchanged: edge glow (3px sky-blue frame plus soft wash while the agent acts on the screen), ghost cursor, and show-me marks (rings, step badges, notes, with the agent taking them down on click, scroll, window move, or after 60 seconds).

## Settings (app/settings.html, app/src/settings.css, app/src/settings.ts)

Pure black (#000), always dark. Sidebar of plain monochrome icons with a flat selected row, flat lists with hairline borders and dividers, blue switches, segmented controls and select menus. Edits gather in a floating save bar. Keys that apply live (shortcuts, font, dock auto-hide, dock display) show "Apply" and never restart the assistant; everything else shows "Apply and Restart". The Appearance page holds the font picker with a live sample, the dock toggle, the display picker and "Reset position".

## Quick Command Bar (app/command.html, app/src/command.css, app/src/command.ts)

520×64 black bar with a hairline rim, a small blue dot that greys out when the agent is not connected, centered near the top third of the primary monitor, opened from the tray menu or `Ctrl+Alt+Space`. `Enter` sends and hides, `Esc` or blur dismisses.

## Rules

- Overlay windows never take focus. The dock is operated by pointer only, so Settings > Appearance > "Reset position" is the recovery path.
- The dock stays above every window, including borderless fullscreen apps (browsers in F11, Electron apps, video players). The shell re-asserts the overlay's always-on-top position every second so an app that later sets itself topmost cannot end up above it. Only exclusive fullscreen games and Windows presentation mode hide the overlay.
- Reduced motion: springs jump to their targets, rings and pings stop.

## Dock colors (app/src/color.ts)

The dock fill (`DESKAI_DOCK_COLOR`) and its text and icon color (`DESKAI_DOCK_TEXT`, `auto` by default) are user choices in Settings > Appearance, applied live. Everything else is derived in OKLCH: seat fill and hover step from the dock toward the text, secondary and muted text are pushed to 4.5:1, hairlines and rims are the text color at 14% and 22%. Status colors (blue, green, orange, red, cyan) keep their hue and are re-lit until they reach 3:1 against the dock; on mid-brightness docks (vivid blue, pure red) they go very dark, and Settings says so. Settings suggests the best text for a dock and the best dock for a text (shown when the pair is under 7:1), and warns in orange under 4.5:1. A hand-picked pair is honoured even when it reads poorly.

## Launch animation (app/src/intro.ts, app/src/intro.css)

Plays on every overlay window at start (`DESKAI_UI_INTRO`, sound `DESKAI_UI_INTRO_SOUND`), about 9 s. Blue paint (Apple system blues) hits each screen, sparse then a flurry, until a coverage pass leaves no gap. On the dock's screen the paint is deepened by a multiply scrim and the greeting is set straight on it, no card: "Alpha is ready." over "Say it, then watch it work.", with "work" handwritten in Caveat in yellow (#ffd60a), the one warm accent against the blue. The letters leave by melting: a goo filter on the greeting whose blur grows while each letter sags, stretches and drips on its own clock. Then every splash pulls its streaks in and shrinks into its own dot; the dots flow to the centre of the dock's screen and merge through a gooey SVG filter (blur plus alpha threshold), taking the dock color as they arrive. Dots on other screens fly off toward the dock's screen while matching dots enter through the shared edge. The merged drop (44px) wobbles with each dot it swallows, flies to the dock on an arc as a teardrop, and pours into the dock as the dock swells out of the wall: the dock's outline is painted in the same liquid so the two merge, the blur is sharpened to zero so the outline matches exactly, and the real dock fades in over it. Sound for every stage (splats, shrink pips, droplet blops, swish, landing) is synthesized with Web Audio. Click anywhere or press Esc (read by the Rust poll, no focus taken) to skip. Never plays under reduced motion. Browser preview: `?screens=2` fakes a second screen, `?slow=4` slows it down.

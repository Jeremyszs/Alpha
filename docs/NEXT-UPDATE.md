# Next update plan

Goal: Deskai does more kinds of work, gets it right more often, and shows you what it means instead of only saying it.

Built in this round: **Phase 1, Show me**. The other phases wait.

## Phase 1: Show me (built now)

Deskai can draw on your screen: a ring around a button, field or area, a numbered step badge, and a short note beside it. Two uses:

- **"Show me how to..." / "walk me through..."**: Deskai teaches instead of doing. It marks step 1, says it, and stops. When you say "next" or "done", it looks again and marks step 2. It only does the steps for you if you ask.
- **"What's missing here?" / "what's wrong with this form?"**: Deskai looks (UI Automation or a screenshot) and marks each problem in orange with a note ("Email is empty").

How a mark finds its place, most accurate first:

1. `id` from `ui_inspect`: the control's real bounds from UI Automation. Exact, no vision needed.
2. `x, y, w, h` in the last screenshot: the model points at what it saw.
3. `target` description: a vision call finds the box ("the Save button").

Pieces:

| Piece | File |
|---|---|
| `mark_screen`, `clear_marks` tools | `agent/src/deskai/tools/marks.py` |
| Marks cleared when a new command starts and on panic | `agent/src/deskai/agent.py` |
| Teach-and-mark rules | `agent/src/deskai/prompt.py` |
| `marks` message on the overlay bridge | `agent/src/deskai/bus.py` |
| Rings, badges and notes drawn on the overlay | `app/index.html`, `app/src/main.ts`, `app/src/styles.css` |

Limits: marks sit on the primary monitor only. They dismiss on a marked-area click, scroll, window move/resize/minimize, sustained focus change, or after 60 seconds. End-to-end voice verification is still pending.

## Phase 2: Accuracy (later)

- Check after acting: after a click or a keypress, read the result (window title, UI tree, page text) before saying "done".
- Send fewer tools per request: pick tool groups by command and foreground app. Today every call sends all 48 tool definitions (about 4k tokens), which costs money and blurs the model's choice.
- Cache-friendly prompt order: fixed rules and tools first, changing context (time, open windows) last, so providers can reuse the prefix.
- Numbered screenshots: draw UI Automation boxes with numbers on the screenshot so the model picks a number instead of guessing pixels.
- Filter background windows (Nahimic, Text Input Host) out of the open-windows list.

## Phase 3: More work (later)

- Multi-monitor: screenshots, clicks and marks on any screen.
- Wait for the user: a "tell me when you're done" step so guided tasks can follow you without you saying "next".
- Clipboard read and write, file search by name and date, window snap and arrange.
- Longer tasks: a short spoken plan for anything over five steps, with progress on the island.

## Phase 4: The app (later)

- Local tool, saved-instruction, and browser bridge hardening is implemented. Live Chrome pairing and approval still need a smoke check.
- A history panel in Settings: what was asked, what was done, and undo where possible.
- Type a command from the tray when talking is not an option.
- Live mic and cloud voice checks that were never verified on real hardware.

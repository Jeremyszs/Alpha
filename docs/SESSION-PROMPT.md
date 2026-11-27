# Reusable Session Prompt

Paste the block below into a new session. It picks the next phase by itself. To run a specific phase, change the first line to `Run Phase <N> from docs/ROADMAP.md.`

```text
Run the next phase of the Deskai roadmap: the first row in the Phase Status Tracker of docs/ROADMAP.md whose status is `Not Started` (Phases 25–36 are the current wave).

Before writing code:
1. Read AGENTS.md, the relevant sections of docs/ARCHITECTURE.md, DESIGN.md if the phase touches UI, the phase's section in docs/ROADMAP.md, and the latest entry in docs/HANDOFF.md (especially Missed / Deferred and Mistakes / Unresolved Issues).
2. Run git status. If there are uncommitted changes from an earlier session, tell me what they are before touching anything.
3. Mark the phase `In Progress` in the tracker, then tell me in a few lines what you're about to build and anything in the spec that no longer matches the code. Then start without waiting, unless the mismatch changes what gets built.

While building:
- Follow the Cross-Cutting Guardrails and the "Second Wave" rules in docs/ROADMAP.md. The overlay never takes focus or clicks; risky actions are confirmed in Python; untrusted text is wrapped; UI Automation runs on COM_POOL.
- For any UI, frontend or copy work, use the impeccable, antislop (plus the relevant antislop-* skills) and design-taste-frontend skills, and stick to DESIGN.md.
- Keep to this one phase. If you notice something worth doing outside it, note it for the handoff instead of doing it.

Before finishing:
1. Run every check: 
   uv run --project agent python -m unittest discover -s agent/tests -v
   cd app; npx tsc --noEmit; npm run build; node --experimental-strip-types --test tests/settings.test.ts
   cargo check --manifest-path app/src-tauri/Cargo.toml (if Rust changed)
2. For UI changes, check them in the browser preview (npm --prefix app run dev) and show me a screenshot. Say plainly what you could not check in the real Tauri window, and don't call visual work done until I've seen it on my screen.
3. Update docs per the table at the top of AGENTS.md (ARCHITECTURE.md, .env.example, DESIGN.md as needed), set the phase to `Done` or `Partial` in the tracker, and append a HANDOFF.md entry using its template. Be honest in Missed / Deferred and Mistakes.
4. Don't commit or push. Give me a proposed commit message and the list of files, and wait for my OK.
```

# CLAUDE.md

This repository's agent instructions and complete architectural reference live in:

1. **`AGENTS.md`** — Operating rules, cross-cutting guardrails, key entrypoints, and verification commands.
2. **`docs/ARCHITECTURE.md`** — Complete technical documentation of all modules, routes, WebSocket messages, 68+ tools, Tauri IPC commands/events, Settings pages, Chrome extension protocol, storage files, and `.env` variables.
3. **`DESIGN.md`** — Visual design tokens, dock physics, color derivation, mascot, Liquid Glass theme, and launch animation.
4. **`docs/ROADMAP.md` & `docs/HANDOFF.md`** — Phase status tracker and session handoff log.

## Mandatory Rule for Every Update

**Always read `AGENTS.md` and the relevant sections of `docs/ARCHITECTURE.md` before editing code.**

**Whenever you update the application** (adding, modifying, or removing features, tools, WebSocket routes, Tauri commands/events, Settings pages, extension handlers, `.env` variables, or storage files), **you MUST update `docs/ARCHITECTURE.md`** (and `AGENTS.md`, `DESIGN.md`, `.env.example`, `docs/ROADMAP.md`, `docs/HANDOFF.md` as applicable) in the same task before finishing. See the update mapping table at the top of `AGENTS.md`.

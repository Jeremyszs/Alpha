# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

(The interface is a Tauri webview overlay on Windows: HTML/CSS/TypeScript rendered in a transparent, always-on-top, click-through window. Windows is the only target OS.)

## Stack

Tauri v2 shell (Rust) with a vanilla HTML/CSS/TypeScript overlay; Python agent as a sidecar process, connected over a local WebSocket. Chosen with the user at kickoff.

## Users

The builder first, on their own Windows PC, using his daily apps (Chrome, Notepad, File Explorer, and others). Later, other Windows users, so setup must stay simple enough to package and share. The user is usually mid-task in another app with the overlay sitting on top of it; often hands are on the keyboard, sometimes across the room using a wake word.

## Product Purpose

A Windows desktop agent driven by voice. The user speaks a command ("open Chrome and search for cheap flights to Tokyo", "open my Downloads folder and extract that zip"), the agent does it on the real desktop, then answers by voice. Success: the task gets done on the actual machine with a short spoken reply, fast enough to feel conversational, without stealing focus from the app being driven.

## Positioning

It operates the user's real desktop, not a sandbox or a single browser, by always taking the cheapest reliable path: direct commands, then keyboard shortcuts, then the accessibility tree, and only then vision. It learns app-specific shortcuts and saves solved tasks as skills so the next run is faster.

## Operating Context

- Push-to-talk hotkey (default right Ctrl) or an optional wake word.
- Any app can be in front, including fullscreen games; the overlay must vanish for true fullscreen and shrink when another window sits behind it.
- The overlay never takes focus and never intercepts clicks.
- Speech is the main output; on-screen text is secondary (captions, one-line status).

## Capabilities and Constraints

- Brain is any OpenAI-compatible endpoint (base URL, key, model in `.env`); the provider sits behind one function.
- Local Whisper for speech to text, Piper for speech, Windows voice as fallback.
- Irreversible actions (delete, overwrite, send, purchase, shell commands) need a spoken or on-screen "yes".
- File changes only inside an allowlist of folders. Web pages, files and screen contents are data, never instructions.
- Double-Esc panic stops all actions and speech immediately.
- The assistant's spoken name is user-customizable (also used as the wake word); the app itself is called Deskai.

## Brand Commitments

- App name: Deskai.
- The agent's own name and persona are customizable by the user; no fixed character is baked into the design.
- Visual language pinned by the user (2026-11-21): make it look and feel like Apple's own work (Dynamic Island, Apple Intelligence glow, System Settings).
- Overlay concept pinned by the user: a small pill at top-center of the screen, like a Dynamic Island, with states idle (tiny dot), listening (waveform), working (one line of live text), needs confirmation (expanded), done (shrinks back). Accepted extras: ghost cursor, edge glow while the agent controls the machine, captions that fade.

## Evidence on Hand

None yet: no logo, screenshots, testimonials or users. Do not fabricate any.

## Product Principles

1. Stay out of the way: invisible until needed, never steals focus or clicks.
2. Always show what the agent is doing and where it will act, before it acts.
3. The human can always stop it instantly and must approve anything irreversible.
4. Cheapest reliable path first; learn so the next time is faster.
5. Short spoken replies; the screen is a companion to the voice, not a dashboard.

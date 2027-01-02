# Clips AI project plan

## Product direction

Keep the model in a planner role and media operations deterministic: local files, FFmpeg/FFprobe, and Faster Whisper own timestamps and rendering. Agents propose and score intervals; the user reviews and approves each clip. The source video stays local unless the user explicitly selects a managed upload path.

This follows the high-level workflow of the [referenced build video](https://www.youtube.com/watch?v=HDTYSwDKfJg&list=PLQFTG2jj2rv8&index=1) (local project workspace, FFmpeg tools, agent planning, editable output) while keeping Clips AI's local-first and Hinglish requirements as the design constraints.

## Current baseline

- [x] GitHub remote is `https://github.com/Harshanhkp24/ai_clips_editor.git`; local `main` tracks `origin/main`.
- [x] Root FastAPI prototype inspects local videos and exports one selected range at a time.
- [x] `services/mcp_media/` exposes FFprobe/FFmpeg and local video-listing tools over stdio.
- [x] Faster Whisper transcription endpoint returns timed SRT plus word timestamps. A 187-second local sample ran with the tiny model.
- [x] Optional OpenRouter free-model discovery is wired; it stays disabled until a local key is configured.
- [x] FFmpeg probe, WAV extraction, and two distinct vertical/horizontal exports passed on a generated 120-second sample.
- [ ] Live OpenRouter calls, Small/Medium/Large-v3 transcription, and Hinglish quality are not yet verified.

## Build phases and acceptance gates

### Phase 1 — Stable local media foundation

- [x] Probe video metadata and audio streams.
- [x] Extract mono 16 kHz WAV.
- [x] Cut one output file per approved interval and support vertical/horizontal output.
- [ ] Validate actual center-crop behavior and subtitle burning with a sample SRT.
- [ ] Test the MCP stdio handshake from a client, not only direct Python tool functions.

**Gate:** probing, extraction, multiple independent clip files, and caption burn work on a user sample.

### Phase 2 — FastAPI + LangGraph processing API

- [x] Move the prototype route code into `services/api/app/` without breaking the root quickstart.
- [x] Add SQLite project, clip, transcript, cache, settings, and progress-log records.
- [x] Implement the typed graph: Hinglish Transcript QC (with Custom Glossary), windowed combined Discovery & Scoring, and caption formatting.
- [x] Validate all model times against transcript segment indices and video duration; retry invalid structured JSON and retain deterministic fallback.
- [x] Add import, process, list/detail, settings, native file-picker, render (`preview`/`final`), caption edit, and HTTP Range byte-stream endpoints.
- [ ] Keep Langfuse disabled without credentials and redact transcript/media data by default (config flag wired; runtime callbacks pending).

**Gate:** a local project can be imported, processed, reviewed through API responses, rendered as separate files, and resumed after API restart.

### Phase 3 — Next.js web UI

- [x] Create `apps/web/` with Next.js 15 App Router and TypeScript.
- [x] Build Clip Studio (`/`), Pipeline Logs (`/#logs`), Library (`/library`), and Settings (`/settings`) pages.
- [x] Add polling, editable clip ranges & `.srt` captions (with Save & Re-burn), inline `9:16`/`16:9` video preview player, scores/reasons, and export links.
- [x] Use reloadable `/?project=[projectId]&clip=[clipId]` links.
- [x] Keep local API calls loopback-only and disclose when transcript text goes to an external LLM provider.

**Gate:** the full local workflow works from the UI without pasting SRT by hand.

### Phase 4 — Tauri desktop shell

- [x] Add Tauri 2 config in `apps/desktop/` pointing at the web dev server (`http://127.0.0.1:4321`) and static bundle path.
- [x] Add `tauri-plugin-dialog`, OS keychain storage (`keyring` crate commands: `set_api_key`, `has_api_key`, `delete_api_key`), and supervised local FastAPI startup/shutdown in `src-tauri/src/main.rs`.
- [ ] Run `npm install` + `npm run dev` inside `apps/desktop/` and verify packaged desktop build end-to-end with static export.

**Gate:** packaged desktop app can select, process, preview, and export a local video offline except for optional model/API downloads.

### Phase 5 — Deployment and operations

- [x] Add production environment template (`deploy/.env.production.example`), Nginx config (`deploy/nginx/clips.conf`), Dockerfiles + Compose (`deploy/docker-compose.yml`), `screen` start/stop/log script (`scripts/vm_start.sh`), and UFW/Certbot guide (`deploy/README.md`).
- [x] Document managed uploads as opt-in with loopback-only internal ports (`8134`, `4321`).
- [ ] Verify deployment on a clean Ubuntu VM with HTTPS and health checks.

**Gate:** clean Ubuntu VM deployment follows documented commands with HTTPS and health checks.

### Phase 6 — Learning and final verification

- [x] Write `LEARNING_GUIDE.md` against actual source files, including the interview questions, iteration log, and trade-offs.
- [ ] Run Python checks, frontend TypeScript/build checks, and the end-to-end media flow on a 2–3 minute user sample.
- [ ] Update README, screenshots, and resume bullets to state only verified capabilities.

**Gate:** a new clone can follow the quickstart and complete the demo without relying on this machine's ignored `.env` or model cache.

## Setup dependencies still outstanding

- **Remote Desktop Commander:** the connected `Harshan` device was reported offline. Restart its existing terminal agent/shortcut and wait for “Device ready” before using that plugin for machine setup. [Official reconnect steps](https://desktopcommander.app/help/troubleshooting/remote-cant-find-computer).
- **OpenRouter:** add a personal key to the ignored local `.env` only if cloud transcript-based discovery is wanted. Free model inference still needs that key.
- **Optional managed mode:** Firebase project credentials, cloud storage, domain, VM, DNS, and TLS are not needed for Local Mode.

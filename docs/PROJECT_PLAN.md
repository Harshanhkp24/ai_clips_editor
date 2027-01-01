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

- [ ] Move the prototype route code into `services/api/app/` without breaking the root quickstart.
- [ ] Add SQLite project, clip, transcript, job, and progress-log records.
- [ ] Implement the typed graph: transcript normalization/QC, chunked clip discovery, scoring, and caption formatting.
- [ ] Validate all model times against transcript evidence and video duration; retry invalid structured outputs and retain deterministic fallback.
- [ ] Add import, process, list/detail, render, and byte-range stream endpoints.
- [ ] Keep Langfuse disabled without credentials and redact transcript/media data by default.

**Gate:** a local project can be imported, processed, reviewed through API responses, rendered as separate files, and resumed after API restart.

### Phase 3 — Next.js web UI

- [ ] Create `apps/web/` with App Router, TypeScript, and Tailwind.
- [ ] Build dashboard, import/configure, processing logs, project/clip workspace, library, and settings pages.
- [ ] Add polling or event streaming, editable clip ranges, playable previews, scores, and export links.
- [ ] Use reloadable `/projects/[projectId]?clip=[clipId]` links.
- [ ] Keep local API calls loopback-only and disclose when transcript text goes to OpenRouter.

**Gate:** the full local workflow works from the UI without pasting SRT by hand.

### Phase 4 — Tauri desktop shell

- [ ] Add Tauri 2 config in `apps/desktop/` and point it at the web build.
- [ ] Add native file picker, output-folder selection, OS keychain storage, and supervised local API/MCP startup.
- [ ] Verify large source files are passed as paths and never copied to a hosted service in Local Mode.

**Gate:** packaged desktop app can select, process, preview, and export a local video offline except for optional model/API downloads.

### Phase 5 — Deployment and operations

- [ ] Add production environment template, Nginx config, screen start/stop/log scripts, and UFW/Certbot guide.
- [ ] Document managed uploads as opt-in and apply upload size, retention, auth, and storage rules.
- [ ] Keep the desktop local API private; only hosted web/API endpoints go behind Nginx.

**Gate:** clean Ubuntu VM deployment follows documented commands with HTTPS and health checks.

### Phase 6 — Learning and final verification

- [ ] Write `LEARNING_GUIDE.md` against actual source files, including the interview questions and trade-offs requested in the product brief.
- [ ] Run Python checks, frontend TypeScript/build checks, and the end-to-end media flow on a 2–3 minute user sample.
- [ ] Update README, screenshots, and resume bullets to state only verified capabilities.

**Gate:** a new clone can follow the quickstart and complete the demo without relying on this machine's ignored `.env` or model cache.

## Setup dependencies still outstanding

- **Remote Desktop Commander:** the connected `Harshan` device was reported offline. Restart its existing terminal agent/shortcut and wait for “Device ready” before using that plugin for machine setup. [Official reconnect steps](https://desktopcommander.app/help/troubleshooting/remote-cant-find-computer).
- **OpenRouter:** add a personal key to the ignored local `.env` only if cloud transcript-based discovery is wanted. Free model inference still needs that key.
- **Optional managed mode:** Firebase project credentials, cloud storage, domain, VM, DNS, and TLS are not needed for Local Mode.

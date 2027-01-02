# Clips AI — Learning & Interview Guide

This guide documents the architecture, real engineering trade-offs, and **Iteration Log** for **Clips AI** so you can walk through every design decision confidently in **AI Engineer** and **Forward Deployed Engineer (FDE)** interviews.

## Core Architecture Principle
Keep the **LLM in a planner role** and **media execution deterministic**:
- Local files, `ffprobe`, `ffmpeg`, and `faster-whisper` own timestamps and video rendering.
- LangGraph + OpenRouter/BYOK LLMs propose, clean, and score clip intervals under strict Pydantic validation with deterministic fallbacks.
- Source video never leaves the device in Local Mode.

---

## Iteration Log: Bottlenecks Found & How We Fixed Them

### 1. Slow 3-Minute Video Processing (Whisper Reload + 3 Sequential LLM Calls)
- **What we observed:** Even on a 3:07 (`187.1s`) video, processing felt slow because (a) Faster Whisper reloaded weights on every run, (b) OpenRouter `:free` models ran in **3 separate sequential stages** (`Transcript QC` → `Clip Discovery` → `Scoring`) compounding queue latency and `429` rate limits, and (c) re-running after tweaking clip preferences repeated full transcription + LLM calls.
- **How we fixed it:**
  - Cached the loaded `WhisperModel` in memory via `@lru_cache(maxsize=2)` with automatic CUDA (`float16`) detection and CPU `int8` fallback (`_load_whisper_model` in `services/api/app/routes/projects.py`).
  - **Combined Clip Discovery + Clip Scoring into one structured JSON call per window** (`clip_discovery_and_scoring_agent` in `services/api/app/agents/pipeline.py`), reducing LLM round-trips from 3 stages to 2 (or 1 when QC is skipped).
  - Added **SQLite caching** (`transcript_cache` and `pipeline_cache` in `services/api/app/core/db.py`) keyed by a fast size+head/tail SHA-256 file fingerprint (`file_fingerprint`) so re-runs and setting tweaks reuse cached transcripts instantly.

### 2. Missing Speech / 10-Second Caption Gap (`00:01:14` → `00:01:24`)
- **What we observed:** On Clip 2 (`00:47–01:34`), captions jumped 10 seconds with missing dialogue, likely due to aggressive Voice Activity Detection (`vad_filter=True`) dropping quieter speech.
- **How we fixed it:**
  - Switched Faster Whisper to `vad_filter=False`, `no_speech_threshold=0.6`, and `condition_on_previous_text=False` (prevents error cascades and dropped soft speech).
  - Added automatic **inter-segment gap auditing** (`> 2.5s`) logged directly into `project_logs` so silent/dropped regions are immediately visible instead of failing silently.

### 3. Hinglish & Technical Jargon Errors in Transcript QC
- **What we observed:** Generic QC missed Indian-accent proper nouns and acronyms (`"BTEC"` → `"B.Tech"`, `"CSC"` → `"CSE"`, `"main name"` → `"main aim"`, university/name spellings).
- **How we fixed it:**
  - Upgraded the Transcript QC prompt with explicit Indian-accent phonetic/acronym examples and Hinglish preservation rules (no translation to pure English, strict 1:1 line count check).
  - Added a **Custom Vocabulary / Glossary** field (both per-project and global in `/settings`) so users can pass names, colleges, companies, and acronyms straight into the QC prompt.
  - Added an **inline editable `.srt` textarea** + **`Save & Re-burn Captions`** button inside each clip card so users can fix any remaining spelling error before final export.

### 4. Slow CPU Rendering During Preview
- **What we observed:** Re-encoding `9:16` video with burned subtitles using the default preset stalled CPU while users were only previewing cuts.
- **How we fixed it:**
  - Added a `quality: "preview" | "final"` option in `RenderRequest` and FFmpeg helpers (`tools.py`): **`preview`** uses `-preset ultrafast -crf 28` for fast iteration, while **`final`** uses `-preset medium -crf 20` for clean social exports.

### 5. Studio UX & Missing Preview Player
- **What we observed:** The single-page prototype lacked inline video playback, editable captions, multi-page navigation, and a Settings view for BYOK providers.
- **How we fixed it:**
  - Added **HTTP Range (`206 Partial Content`) streaming** at `/api/clips/stream/{clip_id}` and `/api/projects/{project_id}/stream`.
  - Embedded a **9:16 vertical phone-frame / 16:9 `<video>` preview player** in each clip card.
  - Added `/library` and `/settings` routes (with BYOK provider selector for OpenRouter, OpenAI, Anthropic, Gemini, and Ollama + **`Test Connection`** endpoint + Custom Glossary + Langfuse flag) and shareable `?project=...&clip=...` URL parameters.
  - Fixed copy polish (`"3 individual candidates"`, dynamic `Video local · LLM via provider` / `100% Local Mode` badge).

---

## Key Interview Talking Points
1. **Why segment-index grounding instead of raw LLM timestamps?** Returning `first_segment` and `last_segment` guarantees clips snap to real sentence boundaries and makes hallucinated out-of-range timestamps impossible.
2. **Why keep deterministic `pacing` alongside AI scores?** Speaking rate (`words/sec`) is objectively measurable from Whisper timestamps; reserving the LLM for semantic judgment (`hook_strength`, `clarity`, `self_containment`) gives the best of both worlds with a zero-cost offline fallback.
3. **Why `int8` + `lru_cache` + SQLite fingerprinting?** Real FDE engineering: solve cold-start latency and repeated user iteration costs before scaling hardware.

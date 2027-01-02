from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import shutil
import time
import uuid
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from services.api.app.agents.pipeline import build_llm, run_pipeline
from services.api.app.core import db
from services.api.app.core.config import (
    APP_MODE,
    FFMPEG_PATH,
    FFPROBE_PATH,
    GROQ_API_KEY,
    GROQ_LLM_MODEL,
    GROQ_WHISPER_MODEL,
    LANGFUSE_ENABLED,
    MODEL_CACHE_DIR,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    OUTPUT_DIR,
    WORK_DIR,
)
from services.api.app.core.schemas import (
    AppSettings,
    AppSettingsUpdate,
    ClipEditRequest,
    ClipRecord,
    ClipSettings,
    HealthResponse,
    LLMTestRequest,
    LLMTestResponse,
    ProcessRequest,
    ProcessResponse,
    ProjectDetailResponse,
    ProjectImportRequest,
    ProjectImportResponse,
    ProjectListResponse,
    ProjectLog,
    ProjectSummary,
    RenderRequest,
    RenderResponse,
)
from services.api.app.media.tools import (
    burn_captions,
    checked_video,
    cut_clip,
    extract_audio,
    file_fingerprint,
    probe_video,
)

router = APIRouter(prefix="/api")

GAP_WARNING_SECONDS = 2.5
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB limit for Render Free demo uploads
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


def _detect_whisper_device() -> tuple[str, str]:
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


@lru_cache(maxsize=2)
def _load_whisper_model(model_name: str):
    from faster_whisper import WhisperModel
    device, compute_type = _detect_whisper_device()
    return WhisperModel(model_name, device=device, compute_type=compute_type, download_root=str(MODEL_CACHE_DIR))


def _runtime_llm_config() -> dict:
    stored = db.get_app_settings()
    default_provider = "groq" if (APP_MODE == "managed" and GROQ_API_KEY) else "openrouter"
    provider = stored.get("llm_provider") or default_provider
    if provider == "groq":
        model = stored.get("llm_model") or GROQ_LLM_MODEL
        api_key = stored.get("api_key") or GROQ_API_KEY
    else:
        model = stored.get("llm_model") or (OPENROUTER_MODEL if provider == "openrouter" else "")
        api_key = stored.get("api_key") or (OPENROUTER_API_KEY if provider == "openrouter" else "")
    return {
        "llm_provider": provider,
        "llm_model": model,
        "api_key": api_key,
        "ollama_base_url": stored.get("ollama_base_url") or "http://127.0.0.1:11434/v1",
        "custom_glossary": stored.get("custom_glossary") or "",
        "default_whisper_model": stored.get("default_whisper_model") or "small",
        "ffmpeg_path": stored.get("ffmpeg_path") or FFMPEG_PATH,
        "ffprobe_path": stored.get("ffprobe_path") or FFPROBE_PATH,
        "output_dir": stored.get("output_dir") or str(OUTPUT_DIR),
        "langfuse_enabled": (stored.get("langfuse_enabled") or str(LANGFUSE_ENABLED)).lower() == "true",
    }


def _summary(row: dict) -> ProjectSummary:
    return ProjectSummary(**{**row, "settings": json.loads(row["settings_json"]) if isinstance(row.get("settings_json"), str) else row["settings"]})


def _detail(project_id: str) -> ProjectDetailResponse:
    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found.")
    return ProjectDetailResponse(
        project=_summary(row),
        logs=[ProjectLog(**log) for log in db.get_logs(project_id)],
        clips=[ClipRecord(**clip) for clip in db.get_clips(project_id)],
        transcript=json.loads(row.get("transcript_json", "[]")),
    )


def _stream_file_range(path: Path, request: Request):
    file_size = path.stat().st_size
    content_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path, media_type=content_type, headers={"Accept-Ranges": "bytes"})

    # Parse single byte range: bytes=start-end
    try:
        units, rng = range_header.strip().split("=", 1)
        if units != "bytes":
            raise ValueError("Unsupported range unit")
        start_str, end_str = rng.split("-", 1)
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else file_size - 1
    except ValueError as exc:
        raise HTTPException(416, "Invalid Range header.") from exc

    start = max(0, start)
    end = min(file_size - 1, end)
    if start > end:
        raise HTTPException(416, "Range not satisfiable.")

    length = end - start + 1

    def iter_bytes(chunk_size: int = 1024 * 512):
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(chunk_size, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
    }
    return StreamingResponse(iter_bytes(), status_code=206, media_type=content_type, headers=headers)


@router.get("/health", response_model=HealthResponse)
async def health():
    cfg = _runtime_llm_config()
    ffmpeg_ok = bool(shutil.which(cfg["ffmpeg_path"]) or Path(cfg["ffmpeg_path"]).is_file())
    ffprobe_ok = bool(shutil.which(cfg["ffprobe_path"]) or Path(cfg["ffprobe_path"]).is_file())
    provider = cfg["llm_provider"]
    llm_ready = provider == "ollama" or bool(cfg["api_key"])
    return HealthResponse(
        status="ok" if ffmpeg_ok and ffprobe_ok else "degraded",
        ffmpeg=ffmpeg_ok,
        ffprobe=ffprobe_ok,
        llm_ready=llm_ready,
        llm_provider=provider if llm_ready else "none",
        llm_model=cfg["llm_model"] or OPENROUTER_MODEL,
        langfuse_enabled=cfg["langfuse_enabled"],
    )


@router.get("/settings", response_model=AppSettings)
async def get_settings():
    cfg = _runtime_llm_config()
    return AppSettings(
        llm_provider=cfg["llm_provider"],
        llm_model=cfg["llm_model"],
        has_api_key=bool(cfg["api_key"]),
        ollama_base_url=cfg["ollama_base_url"],
        default_whisper_model=cfg["default_whisper_model"],
        custom_glossary=cfg["custom_glossary"],
        ffmpeg_path=cfg["ffmpeg_path"],
        ffprobe_path=cfg["ffprobe_path"],
        output_dir=cfg["output_dir"],
        langfuse_enabled=cfg["langfuse_enabled"],
    )


@router.put("/settings", response_model=AppSettings)
async def save_settings(payload: AppSettingsUpdate):
    updates: dict[str, str] = {}
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if key == "api_key":
            # Only overwrite stored key when user explicitly provides a non-empty value.
            if value and value.strip():
                updates["api_key"] = value.strip()
        elif value is not None:
            updates[key] = str(value).lower() if isinstance(value, bool) else str(value)
    db.set_app_settings(updates)
    return await get_settings()


@router.post("/settings/test-llm", response_model=LLMTestResponse)
async def test_llm(payload: LLMTestRequest):
    cfg = _runtime_llm_config()
    provider = payload.llm_provider or cfg["llm_provider"]
    model = payload.llm_model or cfg["llm_model"]
    api_key = (payload.api_key or "").strip() or cfg["api_key"]
    ollama_url = payload.ollama_base_url or cfg["ollama_base_url"]
    if provider != "ollama" and not api_key:
        return LLMTestResponse(ok=False, provider=provider, model=model, message="No API key configured for this provider.")
    test_cfg = {"llm_provider": provider, "llm_model": model, "api_key": api_key, "ollama_base_url": ollama_url}
    t0 = time.perf_counter()
    try:
        llm = build_llm(test_cfg)
        response = await asyncio.to_thread(llm.invoke, "Reply with the single word OK")
        latency_ms = int((time.perf_counter() - t0) * 1000)
        text = str(response.content)[:80].strip()
        return LLMTestResponse(ok=True, provider=provider, model=model, latency_ms=latency_ms, message=f"Connected! Response: {text}")
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return LLMTestResponse(ok=False, provider=provider, model=model, latency_ms=latency_ms, message=f"{type(exc).__name__}: {str(exc)[:220]}")


def _open_native_video_dialog() -> str:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        root.update()
        selected = filedialog.askopenfilename(
            title="Choose a local video file",
            filetypes=[
                ("Video files", "*.mp4 *.mov *.mkv *.webm *.m4v *.avi"),
                ("All files", "*.*"),
            ],
        )
        return selected or ""
    finally:
        root.destroy()


@router.post("/system/pick-video")
async def pick_video():
    """Open a native OS file dialog in Local Mode and return the full path without copying."""
    try:
        selected = await asyncio.to_thread(_open_native_video_dialog)
    except Exception as exc:
        raise HTTPException(501, f"Native file picker is unavailable on this environment ({type(exc).__name__}). Paste the local path instead.") from exc
    return {"path": selected, "cancelled": not bool(selected)}


@router.post("/projects/upload", response_model=ProjectImportResponse, status_code=201)
async def upload_project(file: UploadFile = File(...), settings_json: str = Form(default="{}")):
    """Upload a small demo clip (<= 25 MB) when running on a headless cloud server (no S3 needed)."""
    filename = Path(file.filename or "demo.mp4").name
    suffix = Path(filename).suffix.lower()
    if suffix not in VIDEO_EXTENSIONS:
        raise HTTPException(415, "Supported video types: MP4, MOV, MKV, WebM, M4V, AVI.")
    try:
        parsed_settings = ClipSettings.model_validate(json.loads(settings_json or "{}"))
    except Exception:
        parsed_settings = ClipSettings()

    upload_dir = WORK_DIR / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    destination = upload_dir / f"{uuid.uuid4()}{suffix}"
    written = 0
    try:
        with destination.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Demo upload limit is 25 MB. Use Local Mode / Desktop app for large videos.")
                out.write(chunk)
        metadata = probe_video(destination)
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except RuntimeError as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(422, str(exc)) from exc
    finally:
        await file.close()

    if metadata["duration"] <= 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(422, "Video duration could not be read.")
    if not metadata["audio_codec"]:
        destination.unlink(missing_ok=True)
        raise HTTPException(422, "The video has no audio track to transcribe.")

    timestamp = db.now_iso()
    row = {
        "id": str(uuid.uuid4()),
        "name": Path(filename).stem,
        "source_path": str(destination),
        **metadata,
        "status": "imported",
        "settings": parsed_settings.model_dump(),
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    db.insert_project(row)
    db.add_log(row["id"], "probe", "completed", f"Uploaded demo clip {filename} ({written / (1024 * 1024):.1f} MB); duration {metadata['duration']:.1f}s.")
    return ProjectImportResponse(
        project=ProjectSummary(**row),
        message=f"Uploaded {filename} ({written / (1024 * 1024):.1f} MB). Tip: select Tiny model on free cloud hosting.",
    )


@router.post("/projects", response_model=ProjectImportResponse, status_code=201)
async def import_project(payload: ProjectImportRequest):
    path = checked_video(payload.path)
    try:
        metadata = probe_video(path)
    except RuntimeError as exc:
        raise HTTPException(422, str(exc)) from exc
    if metadata["duration"] <= 0:
        raise HTTPException(422, "Video duration could not be read.")
    if not metadata["audio_codec"]:
        raise HTTPException(422, "The video has no audio track to transcribe.")
    timestamp = db.now_iso()
    row = {
        "id": str(uuid.uuid4()),
        "name": path.stem,
        "source_path": str(path),
        **metadata,
        "status": "imported",
        "settings": payload.settings.model_dump(),
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    db.insert_project(row)
    db.add_log(row["id"], "probe", "completed", f"Inspected {path.name}; duration {metadata['duration']:.1f}s.")
    return ProjectImportResponse(project=ProjectSummary(**row), message="Video imported locally; the source was not uploaded.")


@router.get("/projects", response_model=ProjectListResponse)
async def projects():
    return ProjectListResponse(projects=[_summary(row) for row in db.list_projects()])


@router.get("/projects/{project_id}", response_model=ProjectDetailResponse)
async def project_detail(project_id: str):
    return _detail(project_id)


@router.get("/projects/{project_id}/stream")
async def stream_project_source(project_id: str, request: Request):
    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found.")
    path = checked_video(row["source_path"])
    return _stream_file_range(path, request)


def _transcribe_with_groq(audio_path: Path) -> tuple[str, list[dict]]:
    """Lightweight cloud ASR via Groq Whisper API (0 MB model RAM on Render Free)."""
    from openai import OpenAI

    client = OpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1", timeout=120.0)
    with audio_path.open("rb") as audio_file:
        result = client.audio.transcriptions.create(
            model=GROQ_WHISPER_MODEL,
            file=audio_file,
            response_format="verbose_json",
            timestamp_granularities=["word", "segment"],
        )
    data = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    language = str(data.get("language") or "en")
    all_words = data.get("words") or []
    raw_segments: list[dict] = []
    for seg in data.get("segments") or []:
        s_start = float(seg.get("start", 0.0))
        s_end = float(seg.get("end", 0.0))
        text = str(seg.get("text", "")).strip()
        if not text or s_end <= s_start:
            continue
        seg_words = [
            {
                "start": float(w["start"]),
                "end": float(w["end"]),
                "word": str(w.get("word", "")),
                "probability": None,
            }
            for w in all_words
            if float(w.get("end", 0.0)) > s_start and float(w.get("start", 0.0)) < s_end
        ]
        raw_segments.append({"start": s_start, "end": s_end, "text": text, "words": seg_words})
    return language, raw_segments


async def _process(project_id: str, settings: ClipSettings):
    row = db.get_project(project_id)
    if not row:
        return
    db.update_project(project_id, status="processing", settings_json=json.dumps(settings.model_dump()))
    llm_config = _runtime_llm_config()
    try:
        source_path = Path(row["source_path"])
        fp = await asyncio.to_thread(file_fingerprint, source_path)
        tr_cache_key = f"{fp}:{settings.whisper_model}:novad_v2"
        cached_tr = db.get_cached_transcript(tr_cache_key)

        if cached_tr:
            lang, raw_segments = cached_tr
            db.add_log(project_id, "transcription", "completed", f"Cache hit! Reused {len(raw_segments)} segments ({settings.whisper_model}, {lang}).")
        else:
            db.add_log(project_id, "audio", "running", "Extracting mono 16 kHz audio locally.")
            audio = WORK_DIR / project_id / "audio.wav"
            await asyncio.to_thread(extract_audio, source_path, audio)
            db.add_log(project_id, "audio", "completed", "Audio extraction finished.")

            if GROQ_API_KEY and APP_MODE == "managed":
                db.add_log(project_id, "transcription", "running", f"Transcribing via Groq cloud Whisper ({GROQ_WHISPER_MODEL}, low-RAM Managed Mode).")
                detected_lang, raw_segments = await asyncio.to_thread(_transcribe_with_groq, audio)
                db.set_cached_transcript(tr_cache_key, detected_lang, raw_segments)
                db.add_log(project_id, "transcription", "completed", f"Transcribed {len(raw_segments)} segments via Groq; detected {detected_lang}.")
            elif APP_MODE == "managed" and not GROQ_API_KEY:
                raise RuntimeError("GROQ_API_KEY is not set. Add a free Groq API key on Render to transcribe without exceeding the 512 MB RAM limit.")
            else:
                device, compute_type = _detect_whisper_device()
                db.add_log(project_id, "transcription", "running", f"Loading Faster Whisper {settings.whisper_model} ({device}/{compute_type}, cached in memory).")
                model = await asyncio.to_thread(_load_whisper_model, settings.whisper_model)
                segments_iter, info = await asyncio.to_thread(
                    lambda: model.transcribe(
                        str(audio),
                        word_timestamps=True,
                        vad_filter=False,
                        no_speech_threshold=0.6,
                        condition_on_previous_text=False,
                        beam_size=5,
                    )
                )
                raw_segments = []
                for segment in segments_iter:
                    raw_segments.append({
                        "start": segment.start,
                        "end": segment.end,
                        "text": segment.text,
                        "words": [{"start": word.start, "end": word.end, "word": word.word, "probability": word.probability} for word in (segment.words or [])],
                    })
                db.set_cached_transcript(tr_cache_key, info.language, raw_segments)
                db.add_log(project_id, "transcription", "completed", f"Transcribed {len(raw_segments)} segments; detected {info.language}.")

        # Audit inter-segment gaps > 2.5s so silent/dropped regions are transparent.
        gaps = []
        for prev, curr in zip(raw_segments, raw_segments[1:]):
            gap = float(curr["start"]) - float(prev["end"])
            if gap > GAP_WARNING_SECONDS:
                gaps.append((round(float(prev["end"]), 1), round(float(curr["start"]), 1), round(gap, 1)))
        if gaps:
            preview = ", ".join(f"{a}s–{b}s ({g}s)" for a, b, g in gaps[:5])
            db.add_log(project_id, "transcription", "info", f"Detected {len(gaps)} gap(s) > {GAP_WARNING_SECONDS}s: {preview}")

        # Pipeline cache keyed by transcript + settings + active LLM.
        pipe_sig = hashlib.sha256(
            json.dumps({
                "tr": tr_cache_key,
                "settings": settings.model_dump(),
                "provider": llm_config["llm_provider"] if settings.use_openrouter else "none",
                "model": llm_config["llm_model"] if settings.use_openrouter else "none",
                "glossary": settings.custom_glossary or llm_config["custom_glossary"],
            }, sort_keys=True).encode("utf-8")
        ).hexdigest()[:24]

        cached_pipe = db.get_cached_pipeline(pipe_sig)
        if cached_pipe:
            result = cached_pipe
            db.add_log(project_id, "agents", "info", "Pipeline cache hit! Reused previous discovery & scoring results.")
        else:
            db.add_log(project_id, "agents", "running", "Running Hinglish QC, combined Discovery & Scoring, and Captions.")
            result = await asyncio.to_thread(run_pipeline, raw_segments, settings, float(row["duration"]), llm_config)
            db.set_cached_pipeline(pipe_sig, result)
            for note in result.get("notes", []):
                db.add_log(project_id, "agents", "info", note)

        db.set_transcript(project_id, result["segments"])
        db.replace_clips(project_id, result["clips"])
        db.add_log(project_id, "agents", "completed", f"Created {len(result['clips'])} individual clip candidates.")
        db.update_project(project_id, status="completed")
    except Exception as exc:
        db.add_log(project_id, "pipeline", "failed", f"{type(exc).__name__}: {str(exc)[:350]}")
        db.update_project(project_id, status="failed")


@router.post("/projects/{project_id}/process", response_model=ProcessResponse, status_code=202)
async def process_project(project_id: str, background: BackgroundTasks, payload: ProcessRequest | None = None):
    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found.")
    settings = payload.settings if payload and payload.settings else ClipSettings.model_validate(json.loads(row["settings_json"]))
    if settings.max_duration > row["duration"]:
        settings = settings.model_copy(update={"max_duration": max(settings.min_duration, row["duration"])})
    background.add_task(_process, project_id, settings)
    db.add_log(project_id, "pipeline", "queued", "Local processing queued.")
    return ProcessResponse(project_id=project_id, status="queued", message="Processing runs on this device.")


@router.post("/clips/{clip_id}/render", response_model=RenderResponse)
async def render(clip_id: str, payload: RenderRequest):
    clip = db.get_clip(clip_id)
    if not clip:
        raise HTTPException(404, "Clip not found.")
    project = db.get_project(clip["project_id"])
    if not project:
        raise HTTPException(404, "Project not found.")
    source = checked_video(project["source_path"])
    cfg = _runtime_llm_config()
    out_root = Path(cfg["output_dir"]).expanduser().resolve()
    suffix = "preview" if payload.quality == "preview" else "final"
    destination = out_root / project["id"] / f"{clip_id}_{payload.aspect_ratio.replace(':', 'x')}_{suffix}.mp4"
    try:
        temporary = destination.with_name(destination.stem + ".uncaptioned.mp4")
        await asyncio.to_thread(cut_clip, source, temporary, clip["start_time"], clip["end_time"], payload.aspect_ratio, payload.quality)
        if clip["captions_srt"].strip():
            caption_file = destination.with_suffix(".srt")
            caption_file.write_text(clip["captions_srt"], encoding="utf-8")
            try:
                await asyncio.to_thread(burn_captions, temporary, caption_file, destination, payload.quality)
            finally:
                temporary.unlink(missing_ok=True)
        else:
            temporary.replace(destination)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    db.update_clip_render(clip_id, str(destination))
    updated = db.get_clip(clip_id)
    if not updated:
        raise HTTPException(404, "Clip not found.")
    return RenderResponse(
        clip=ClipRecord(**updated),
        download_url=f"/api/clips/{clip_id}/download",
        stream_url=f"/api/clips/stream/{clip_id}",
    )


@router.patch("/clips/{clip_id}", response_model=ClipRecord)
async def edit_clip(clip_id: str, payload: ClipEditRequest):
    clip = db.get_clip(clip_id)
    if not clip:
        raise HTTPException(404, "Clip not found.")
    changes = payload.model_dump(exclude_unset=True)
    start = changes.get("start_time", clip["start_time"])
    end = changes.get("end_time", clip["end_time"])
    project = db.get_project(clip["project_id"])
    if not project:
        raise HTTPException(404, "Project not found.")
    if start >= end or end > project["duration"]:
        raise HTTPException(422, "Clip time range must be ordered and inside the source video.")
    db.update_clip(clip_id, changes)
    updated = db.get_clip(clip_id)
    if not updated:
        raise HTTPException(404, "Clip not found.")
    return ClipRecord(**updated)


@router.get("/clips/stream/{clip_id}")
async def stream_clip(clip_id: str, request: Request):
    clip = db.get_clip(clip_id)
    if not clip or not clip.get("rendered_path") or not Path(clip["rendered_path"]).is_file():
        raise HTTPException(404, "Rendered clip not found.")
    return _stream_file_range(Path(clip["rendered_path"]), request)


@router.get("/clips/{clip_id}/download")
async def download_clip(clip_id: str):
    clip = db.get_clip(clip_id)
    if not clip or not clip.get("rendered_path") or not Path(clip["rendered_path"]).is_file():
        raise HTTPException(404, "Rendered clip not found.")
    return FileResponse(clip["rendered_path"], media_type="video/mp4", filename=Path(clip["rendered_path"]).name)

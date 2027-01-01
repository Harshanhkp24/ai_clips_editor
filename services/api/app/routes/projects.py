from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse

from services.api.app.agents.pipeline import run_pipeline
from services.api.app.core import db
from services.api.app.core.config import MODEL_CACHE_DIR, OUTPUT_DIR, WORK_DIR
from services.api.app.core.schemas import (
    ClipEditRequest, ClipRecord, ClipSettings, HealthResponse, ProcessRequest, ProcessResponse,
    ProjectDetailResponse, ProjectImportRequest, ProjectImportResponse,
    ProjectListResponse, ProjectLog, ProjectSummary, RenderRequest, RenderResponse,
)
from services.api.app.media.tools import burn_captions, checked_video, cut_clip, extract_audio, probe_video

router = APIRouter(prefix="/api")


def _summary(row: dict) -> ProjectSummary:
    return ProjectSummary(**{**row, "settings": json.loads(row["settings_json"]) if isinstance(row.get("settings_json"), str) else row["settings"]})


def _detail(project_id: str) -> ProjectDetailResponse:
    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found.")
    return ProjectDetailResponse(project=_summary(row), logs=[ProjectLog(**log) for log in db.get_logs(project_id)], clips=[ClipRecord(**clip) for clip in db.get_clips(project_id)], transcript=json.loads(row.get("transcript_json", "[]")))


@router.get("/health", response_model=HealthResponse)
async def health():
    import shutil
    from services.api.app.core.config import FFMPEG_PATH, FFPROBE_PATH, LANGFUSE_ENABLED, OPENROUTER_API_KEY
    return HealthResponse(status="ok" if shutil.which(FFMPEG_PATH) and shutil.which(FFPROBE_PATH) else "degraded", ffmpeg=bool(shutil.which(FFMPEG_PATH)), ffprobe=bool(shutil.which(FFPROBE_PATH)), llm_ready=bool(OPENROUTER_API_KEY), llm_provider="openrouter" if OPENROUTER_API_KEY else "none", langfuse_enabled=LANGFUSE_ENABLED)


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
    from services.api.app.core.db import now_iso
    timestamp = now_iso()
    row = {"id": str(uuid.uuid4()), "name": path.stem, "source_path": str(path), **metadata, "status": "imported", "settings": payload.settings.model_dump(), "created_at": timestamp, "updated_at": timestamp}
    db.insert_project(row)
    db.add_log(row["id"], "probe", "completed", f"Inspected {path.name}; duration {metadata['duration']:.1f}s.")
    return ProjectImportResponse(project=ProjectSummary(**row), message="Video imported locally; the source was not uploaded.")


@router.get("/projects", response_model=ProjectListResponse)
async def projects():
    return ProjectListResponse(projects=[_summary(row) for row in db.list_projects()])


@router.get("/projects/{project_id}", response_model=ProjectDetailResponse)
async def project_detail(project_id: str):
    return _detail(project_id)


async def _process(project_id: str, settings: ClipSettings):
    row = db.get_project(project_id)
    if not row:
        return
    db.update_project(project_id, status="processing", settings_json=json.dumps(settings.model_dump()))
    try:
        db.add_log(project_id, "audio", "running", "Extracting mono 16 kHz audio locally.")
        audio = WORK_DIR / project_id / "audio.wav"
        await asyncio.to_thread(extract_audio, Path(row["source_path"]), audio)
        db.add_log(project_id, "audio", "completed", "Audio extraction finished.")
        db.add_log(project_id, "transcription", "running", f"Loading Faster Whisper {settings.whisper_model}; first model download may take time.")
        from faster_whisper import WhisperModel
        model = await asyncio.to_thread(WhisperModel, settings.whisper_model, "cpu", compute_type="int8", download_root=str(MODEL_CACHE_DIR))
        segments_iter, info = await asyncio.to_thread(lambda: model.transcribe(str(audio), word_timestamps=True, vad_filter=True, beam_size=5))
        raw_segments = []
        for segment in segments_iter:
            raw_segments.append({"start": segment.start, "end": segment.end, "text": segment.text, "words": [{"start": word.start, "end": word.end, "word": word.word, "probability": word.probability} for word in (segment.words or [])]})
        db.add_log(project_id, "transcription", "completed", f"Transcribed {len(raw_segments)} segments; detected {info.language}.")
        db.add_log(project_id, "agents", "running", "Running transcript, clip discovery, scoring, and caption nodes.")
        result = await asyncio.to_thread(run_pipeline, raw_segments, settings, float(row["duration"]))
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
    source = checked_video(project["source_path"])
    destination = OUTPUT_DIR / project["id"] / f"{clip_id}_{payload.aspect_ratio.replace(':', 'x')}.mp4"
    try:
        temporary = destination.with_name(destination.stem + ".uncaptioned.mp4")
        await asyncio.to_thread(cut_clip, source, temporary, clip["start_time"], clip["end_time"], payload.aspect_ratio)
        if clip["captions_srt"].strip():
            caption_file = destination.with_suffix(".srt")
            caption_file.write_text(clip["captions_srt"], encoding="utf-8")
            try:
                await asyncio.to_thread(burn_captions, temporary, caption_file, destination)
            finally:
                temporary.unlink(missing_ok=True)
        else:
            temporary.replace(destination)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    db.update_clip_render(clip_id, str(destination))
    updated = db.get_clip(clip_id)
    return RenderResponse(clip=ClipRecord(**updated), download_url=f"/api/clips/{clip_id}/download")


@router.patch("/clips/{clip_id}", response_model=ClipRecord)
async def edit_clip(clip_id: str, payload: ClipEditRequest):
    clip = db.get_clip(clip_id)
    if not clip:
        raise HTTPException(404, "Clip not found.")
    changes = payload.model_dump(exclude_unset=True)
    start = changes.get("start_time", clip["start_time"])
    end = changes.get("end_time", clip["end_time"])
    project = db.get_project(clip["project_id"])
    if start >= end or end > project["duration"]:
        raise HTTPException(422, "Clip time range must be ordered and inside the source video.")
    db.update_clip(clip_id, changes)
    return ClipRecord(**db.get_clip(clip_id))


@router.get("/clips/{clip_id}/download")
async def download_clip(clip_id: str):
    clip = db.get_clip(clip_id)
    if not clip or not clip.get("rendered_path") or not Path(clip["rendered_path"]).is_file():
        raise HTTPException(404, "Rendered clip not found.")
    return FileResponse(clip["rendered_path"], media_type="video/mp4", filename=Path(clip["rendered_path"]).name)

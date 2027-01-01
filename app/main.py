from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parent / ".env")
OUTPUT_DIR = Path.home() / ".ai-video-editor" / "exports"
app = FastAPI(title="AI Video Editor Local API", version="0.1.0")


class ProbeRequest(BaseModel):
    path: str = Field(min_length=1)


class Segment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1)


class CandidateRequest(BaseModel):
    duration: float = Field(gt=0)
    segments: list[Segment]
    target_seconds: float = Field(default=45, ge=10, le=180)


class RenderRequest(BaseModel):
    path: str = Field(min_length=1)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    name: str = Field(default="clip", min_length=1, max_length=80)


class TranscribeRequest(BaseModel):
    path: str = Field(min_length=1)
    model: str = Field(default="small", pattern=r"^(small|medium|large-v3)$")


class TranscriptWord(BaseModel):
    start: float
    end: float
    text: str
    probability: float | None = None


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: list[TranscriptWord]


class TranscribeResponse(BaseModel):
    language: str
    language_probability: float
    duration: float
    segments: list[TranscriptSegment]
    word_count: int
    srt: str


def executable(name: str) -> str:
    configured = os.getenv(f"{name.upper()}_PATH")
    if configured:
        path = Path(configured).expanduser()
        if path.is_file():
            return str(path)
        raise HTTPException(503, f"Configured {name} path does not exist: {path}")
    found = shutil.which(name)
    if not found:
        raise HTTPException(503, f"{name} is not installed or not on PATH.")
    return found


def checked_media_path(raw_path: str) -> Path:
    path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        raise HTTPException(404, "Video file was not found. Check the path and try again.")
    if path.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}:
        raise HTTPException(415, "Choose a supported video file (MP4, MOV, MKV, WebM, M4V, or AVI).")
    return path


@lru_cache(maxsize=2)
def load_whisper_model(model_name: str):
    from faster_whisper import WhisperModel

    cache_dir = Path.home() / ".cache" / "clips-ai" / "faster-whisper"
    return WhisperModel(
        model_name,
        device=os.getenv("WHISPER_DEVICE", "cpu"),
        compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
        download_root=str(cache_dir),
    )


def srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"


@app.get("/api/health")
def health():
    available = {}
    for name in ("ffmpeg", "ffprobe"):
        try:
            executable(name)
            available[name] = True
        except HTTPException:
            available[name] = False
    return {"status": "ok", "mode": "local", **available}


@app.post("/api/probe")
def probe(request: ProbeRequest):
    path = checked_media_path(request.path)
    command = [executable("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
        data = json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "Video inspection timed out.") from exc
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise HTTPException(422, "FFprobe could not read this video.") from exc
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_tracks = sum(1 for s in streams if s.get("codec_type") == "audio")
    return {
        "path": str(path), "name": path.name,
        "duration": float(data.get("format", {}).get("duration", 0)),
        "size_bytes": path.stat().st_size,
        "width": video.get("width"), "height": video.get("height"),
        "frame_rate": video.get("r_frame_rate"), "video_codec": video.get("codec_name"),
        "audio_tracks": audio_tracks,
    }


@app.post("/api/transcribe", response_model=TranscribeResponse)
def transcribe(request: TranscribeRequest):
    path = checked_media_path(request.path)
    try:
        model = load_whisper_model(request.model)
        segments, info = model.transcribe(str(path), word_timestamps=True, vad_filter=True)
        transcript: list[TranscriptSegment] = []
        srt_blocks: list[str] = []
        word_count = 0
        for index, segment in enumerate(segments, start=1):
            text = segment.text.strip()
            if not text:
                continue
            words = [
                TranscriptWord(
                    start=float(word.start), end=float(word.end), text=word.word,
                    probability=float(word.probability) if word.probability is not None else None,
                )
                for word in (segment.words or [])
            ]
            word_count += len(words)
            item = TranscriptSegment(start=float(segment.start), end=float(segment.end), text=text, words=words)
            transcript.append(item)
            srt_blocks.append(f"{index}\n{srt_timestamp(item.start)} --> {srt_timestamp(item.end)}\n{text}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Local transcription failed: {exc}") from exc

    return TranscribeResponse(
        language=info.language,
        language_probability=float(info.language_probability),
        duration=float(info.duration),
        segments=transcript,
        word_count=word_count,
        srt="\n\n".join(srt_blocks),
    )


@app.post("/api/candidates")
def candidates(request: CandidateRequest):
    if not request.segments:
        raise HTTPException(422, "Add transcript segments with start and end times first.")
    valid = [s for s in request.segments if s.start < s.end and s.start < request.duration]
    if not valid:
        raise HTTPException(422, "No transcript segments fall within the video duration.")
    # Group neighboring transcript segments into readable windows near the requested duration.
    clips: list[dict] = []
    group: list[Segment] = []
    for segment in valid:
        segment_end = min(segment.end, request.duration)
        if group and (segment_end - group[0].start > request.target_seconds or segment.start - group[-1].end > 8):
            clips.append(make_candidate(group, request.duration))
            group = []
        group.append(segment)
    if group:
        clips.append(make_candidate(group, request.duration))
    return {"candidates": clips}


def make_candidate(group: list[Segment], duration: float) -> dict:
    start = max(0, group[0].start - 1.5)
    end = min(duration, group[-1].end + 1.5)
    text = " ".join(s.text.strip() for s in group)
    return {"id": str(uuid.uuid4())[:8], "start": round(start, 2), "end": round(end, 2), "duration": round(end - start, 2), "text": text}


@app.post("/api/render")
def render(request: RenderRequest):
    path = checked_media_path(request.path)
    if request.end <= request.start:
        raise HTTPException(422, "Clip end must be after its start.")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(c for c in request.name if c.isalnum() or c in "-_ ").strip().replace(" ", "_") or "clip"
    output = OUTPUT_DIR / f"{safe_name}_{uuid.uuid4().hex[:8]}.mp4"
    command = [executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-ss", str(request.start), "-i", str(path), "-t", str(request.end - request.start), "-c", "copy", str(output)]
    try:
        subprocess.run(command, capture_output=True, text=True, timeout=300, check=True)
    except subprocess.TimeoutExpired as exc:
        output.unlink(missing_ok=True)
        raise HTTPException(504, "Clip export timed out.") from exc
    except subprocess.CalledProcessError as exc:
        output.unlink(missing_ok=True)
        raise HTTPException(422, f"FFmpeg could not export this range: {exc.stderr[-500:]}") from exc
    return {"path": str(output), "name": output.name}


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

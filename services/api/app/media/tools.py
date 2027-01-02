from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi import HTTPException

from services.api.app.core.config import FFMPEG_PATH, FFPROBE_PATH

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


def checked_video(path_text: str) -> Path:
    path = Path(path_text).expanduser().resolve()
    if not path.is_file():
        raise HTTPException(404, "Video path does not exist or is not a file.")
    if path.suffix.lower() not in VIDEO_SUFFIXES:
        raise HTTPException(415, "Supported video types: MP4, MOV, MKV, WebM, M4V, AVI.")
    return path


def _run(args: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"Could not find executable: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Media command timed out.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError((exc.stderr or "Media command failed")[-2000:]) from exc


def probe_video(path: Path) -> dict:
    result = _run([FFPROBE_PATH, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)], timeout=60)
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("FFprobe returned invalid JSON.") from exc
    streams = payload.get("streams", [])
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), {})
    return {
        "duration": float(payload.get("format", {}).get("duration", 0)),
        "width": video.get("width"), "height": video.get("height"),
        "fps": video.get("avg_frame_rate") or video.get("r_frame_rate"),
        "video_codec": video.get("codec_name"), "audio_codec": audio.get("codec_name"),
    }


def extract_audio(path: Path, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    _run([FFMPEG_PATH, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(output)])
    return output


def file_fingerprint(path: Path) -> str:
    """Fast deterministic fingerprint using size + head/tail chunks (safe for multi-GB videos)."""
    import hashlib
    size = path.stat().st_size
    chunk = 4 * 1024 * 1024
    digest = hashlib.sha256()
    digest.update(str(size).encode("utf-8"))
    with path.open("rb") as handle:
        digest.update(handle.read(chunk))
        if size > chunk:
            handle.seek(max(0, size - chunk))
            digest.update(handle.read(chunk))
    return digest.hexdigest()[:24]


def _encode_args(quality: str) -> list[str]:
    if quality == "preview":
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]


def cut_clip(path: Path, output: Path, start: float, end: float, aspect_ratio: str, quality: str = "preview") -> Path:
    if start < 0 or end <= start:
        raise ValueError("Clip end must be greater than a non-negative start.")
    output.parent.mkdir(parents=True, exist_ok=True)
    args = [FFMPEG_PATH, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(start), "-i", str(path), "-t", str(end - start)]
    if aspect_ratio == "9:16":
        # Crop to portrait, then scale to a predictable Shorts/Reels canvas.
        args += ["-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"]
    elif aspect_ratio != "16:9":
        raise ValueError("aspect_ratio must be 9:16 or 16:9")
    args += [*_encode_args(quality), "-c:a", "aac", "-movflags", "+faststart", str(output)]
    _run(args)
    return output


def burn_captions(video: Path, srt: Path, output: Path, quality: str = "preview") -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    escaped = str(srt.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    _run([FFMPEG_PATH, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vf", f"subtitles='{escaped}':force_style='FontName=Arial,FontSize=18,Outline=2,Shadow=0,Alignment=2,MarginV=100'", *_encode_args(quality), "-c:a", "copy", "-movflags", "+faststart", str(output)])
    return output

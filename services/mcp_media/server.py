"""Local stdio MCP tools for inspecting and rendering user-owned media."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("clips-ai-media")


def _binary(env_name: str, default: str) -> str:
    candidate = os.environ.get(env_name, default)
    resolved = shutil.which(candidate) if not Path(candidate).is_file() else candidate
    if not resolved:
        raise RuntimeError(f"Could not find {candidate}. Install FFmpeg or configure {env_name}.")
    return resolved


def _run(args: list[str]) -> str:
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Command failed ({result.returncode})")
    return result.stdout


@mcp.tool()
def probe_video(path: str) -> dict[str, Any]:
    """Return duration, dimensions, frame rate, codecs, and audio stream details."""
    source = Path(path).expanduser().resolve(strict=True)
    raw = _run([_binary("FFPROBE_PATH", "ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(source)])
    data = json.loads(raw)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    return {"path": str(source), "duration_seconds": float(data.get("format", {}).get("duration", 0)),
            "size_bytes": source.stat().st_size, "width": video.get("width"), "height": video.get("height"),
            "fps": video.get("avg_frame_rate"), "video_codec": video.get("codec_name"),
            "audio_streams": [{"index": s.get("index"), "codec": s.get("codec_name"), "channels": s.get("channels"), "sample_rate": s.get("sample_rate")} for s in audio]}


@mcp.tool()
def extract_audio(path: str, output_path: str) -> dict[str, str]:
    """Extract 16 kHz mono PCM WAV for local transcription."""
    source = Path(path).expanduser().resolve(strict=True)
    destination = Path(output_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    _run([_binary("FFMPEG_PATH", "ffmpeg"), "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(destination)])
    return {"path": str(destination), "format": "wav", "sample_rate": "16000", "channels": "1"}


@mcp.tool()
def cut_clip(path: str, output_path: str, start_seconds: float, end_seconds: float, aspect_ratio: str = "9:16") -> dict[str, Any]:
    """Render one distinct clip. Timestamps are seconds; aspect ratio is 9:16 or 16:9."""
    source = Path(path).expanduser().resolve(strict=True)
    destination = Path(output_path).expanduser().resolve()
    if start_seconds < 0 or end_seconds <= start_seconds:
        raise ValueError("end_seconds must be greater than a non-negative start_seconds")
    if aspect_ratio not in {"9:16", "16:9", "source"}:
        raise ValueError("aspect_ratio must be 9:16, 16:9, or source")
    destination.parent.mkdir(parents=True, exist_ok=True)
    args = [_binary("FFMPEG_PATH", "ffmpeg"), "-nostdin", "-y", "-ss", str(start_seconds), "-i", str(source), "-t", str(end_seconds - start_seconds)]
    if aspect_ratio != "source":
        width, height = ("1080", "1920") if aspect_ratio == "9:16" else ("1920", "1080")
        args += ["-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"]
    args += ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-movflags", "+faststart", str(destination)]
    _run(args)
    return {"path": str(destination), "start_seconds": start_seconds, "end_seconds": end_seconds, "aspect_ratio": aspect_ratio}


@mcp.tool()
def burn_captions(path: str, subtitle_path: str, output_path: str) -> dict[str, str]:
    """Burn an SRT/ASS file into a video, writing a separate output file."""
    source = Path(path).expanduser().resolve(strict=True)
    subtitles = Path(subtitle_path).expanduser().resolve(strict=True)
    destination = Path(output_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    escaped = str(subtitles).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    _run([_binary("FFMPEG_PATH", "ffmpeg"), "-nostdin", "-y", "-i", str(source), "-vf", f"subtitles='{escaped}'", "-c:v", "libx264", "-preset", "fast", "-c:a", "copy", str(destination)])
    return {"path": str(destination)}


@mcp.tool()
def list_local_videos(directory: str, recursive: bool = False) -> list[dict[str, Any]]:
    """List common video files in a user-selected local directory."""
    root = Path(directory).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("directory must be a directory")
    extensions = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
    files = root.rglob("*") if recursive else root.iterdir()
    return [{"path": str(p), "name": p.name, "size_bytes": p.stat().st_size} for p in files if p.is_file() and p.suffix.lower() in extensions]


if __name__ == "__main__":
    mcp.run(transport="stdio")

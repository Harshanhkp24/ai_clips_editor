from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[4]
load_dotenv(PROJECT_ROOT / ".env")


def env_path(name: str, default: Path) -> Path:
    value = os.getenv(name)
    return Path(value).expanduser().resolve() if value else default.expanduser().resolve()


APP_DATA_DIR = env_path("CLIPS_AI_DATA_DIR", Path.home() / ".clips-ai")
DB_PATH = env_path("CLIPS_AI_DB_PATH", APP_DATA_DIR / "clips-ai.sqlite3")
WORK_DIR = env_path("CLIPS_AI_WORK_DIR", APP_DATA_DIR / "work")
OUTPUT_DIR = env_path("OUTPUT_DIR", APP_DATA_DIR / "exports")
MODEL_CACHE_DIR = env_path("WHISPER_CACHE_DIR", Path.home() / ".cache" / "clips-ai" / "faster-whisper")
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8134"))
CORS_ORIGINS = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:4321,http://127.0.0.1:4321").split(",") if origin.strip()]
FFMPEG_PATH = os.getenv("FFMPEG_PATH", "ffmpeg")
FFPROBE_PATH = os.getenv("FFPROBE_PATH", "ffprobe")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")
APP_MODE = os.getenv("APP_MODE", "local").lower()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
GROQ_LLM_MODEL = os.getenv("GROQ_LLM_MODEL", "llama-3.3-70b-versatile")
LANGFUSE_ENABLED = os.getenv("LANGFUSE_ENABLED", "false").lower() == "true"

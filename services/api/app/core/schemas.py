from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AspectRatio = Literal["9:16", "16:9"]
RenderQuality = Literal["preview", "final"]
WhisperModelName = Literal["tiny", "base", "small", "medium", "large-v3"]
LLMProvider = Literal["openrouter", "groq", "openai", "anthropic", "gemini", "ollama"]


class ClipSettings(BaseModel):
    min_duration: float = Field(default=30, ge=10, le=180)
    max_duration: float = Field(default=60, ge=10, le=240)
    aspect_ratio: AspectRatio = "9:16"
    max_clips: int = Field(default=8, ge=1, le=30)
    focus_tags: list[str] = Field(default_factory=list, max_length=12)
    whisper_model: WhisperModelName = "small"
    use_openrouter: bool = False
    custom_glossary: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def validate_duration_range(self):
        if self.min_duration > self.max_duration:
            raise ValueError("min_duration must be less than or equal to max_duration")
        return self


class ProjectImportRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    settings: ClipSettings = Field(default_factory=ClipSettings)


class ProjectSummary(BaseModel):
    id: str
    name: str
    source_path: str
    duration: float
    width: int | None = None
    height: int | None = None
    fps: str | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    status: Literal["imported", "queued", "processing", "completed", "failed"]
    settings: ClipSettings
    created_at: str
    updated_at: str


class ProjectImportResponse(BaseModel):
    project: ProjectSummary
    message: str


class ProcessRequest(BaseModel):
    settings: ClipSettings | None = None


class ProcessResponse(BaseModel):
    project_id: str
    status: str
    message: str


class TranscriptWord(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str
    probability: float | None = Field(default=None, ge=0, le=1)


class TranscriptSegment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1)
    words: list[TranscriptWord] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_order(self):
        if self.start >= self.end:
            raise ValueError("segment start must be before end")
        return self


class ScoreBreakdown(BaseModel):
    hook_strength: int = Field(ge=0, le=100)
    clarity: int = Field(ge=0, le=100)
    self_containment: int = Field(ge=0, le=100)
    pacing: int = Field(ge=0, le=100)
    total: int = Field(ge=0, le=100)
    reason: str = ""


class ClipRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)
    title: str
    hook: str
    summary: str
    transcript: str
    score: ScoreBreakdown
    captions_srt: str = ""
    rendered_path: str | None = None
    status: Literal["suggested", "approved", "rendered"] = "suggested"

    @model_validator(mode="after")
    def validate_order(self):
        if self.start_time >= self.end_time:
            raise ValueError("clip start_time must be before end_time")
        return self


class ProjectLog(BaseModel):
    id: int
    step: str
    status: Literal["queued", "running", "completed", "failed", "info"]
    message: str
    created_at: str


class ProjectDetailResponse(BaseModel):
    project: ProjectSummary
    logs: list[ProjectLog]
    clips: list[ClipRecord]
    transcript: list[TranscriptSegment] = Field(default_factory=list)


class ProjectListResponse(BaseModel):
    projects: list[ProjectSummary]


class RenderRequest(BaseModel):
    aspect_ratio: AspectRatio = "9:16"
    quality: RenderQuality = "preview"


class ClipEditRequest(BaseModel):
    start_time: float | None = Field(default=None, ge=0)
    end_time: float | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=120)
    captions_srt: str | None = Field(default=None, max_length=50000)
    status: Literal["suggested", "approved"] | None = None

    @model_validator(mode="after")
    def at_least_one_change(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one clip field to update.")
        return self


class RenderResponse(BaseModel):
    clip: ClipRecord
    download_url: str
    stream_url: str = ""


class AppSettings(BaseModel):
    llm_provider: LLMProvider = "openrouter"
    llm_model: str = "openrouter/free"
    has_api_key: bool = False
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    default_whisper_model: WhisperModelName = "small"
    custom_glossary: str = ""
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    output_dir: str = ""
    langfuse_enabled: bool = False


class AppSettingsUpdate(BaseModel):
    llm_provider: LLMProvider | None = None
    llm_model: str | None = None
    api_key: str | None = None
    ollama_base_url: str | None = None
    default_whisper_model: WhisperModelName | None = None
    custom_glossary: str | None = None
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    output_dir: str | None = None
    langfuse_enabled: bool | None = None


class LLMTestRequest(BaseModel):
    llm_provider: LLMProvider | None = None
    llm_model: str | None = None
    api_key: str | None = None
    ollama_base_url: str | None = None


class LLMTestResponse(BaseModel):
    ok: bool
    provider: str
    model: str
    latency_ms: int = 0
    message: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    ffmpeg: bool
    ffprobe: bool
    llm_ready: bool
    llm_provider: str
    llm_model: str = "openrouter/free"
    langfuse_enabled: bool

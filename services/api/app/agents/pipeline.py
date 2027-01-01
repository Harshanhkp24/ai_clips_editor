from __future__ import annotations

import json
import re
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError

from services.api.app.core.config import OPENROUTER_API_KEY, OPENROUTER_MODEL
from services.api.app.core.schemas import ClipSettings, ScoreBreakdown, TranscriptSegment, TranscriptWord


class Candidate(TypedDict):
    start_time: float
    end_time: float
    title: str
    hook: str
    summary: str
    transcript: str


class PipelineState(TypedDict, total=False):
    segments: list[dict]
    settings: dict
    duration: float
    candidates: list[Candidate]
    clips: list[dict]


class ClipProposal(BaseModel):
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)
    title: str = Field(min_length=1, max_length=120)
    hook: str = Field(min_length=1, max_length=240)
    summary: str = Field(min_length=1, max_length=500)


class DiscoveryOutput(BaseModel):
    clips: list[ClipProposal] = Field(min_length=1, max_length=30)


class TranscriptCorrection(BaseModel):
    lines: list[str]


def _words_to_segments(raw_segments: list[dict]) -> list[dict]:
    result = []
    for raw in raw_segments:
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        words = []
        for item in raw.get("words", []):
            start, end = float(item.get("start", raw["start"])), float(item.get("end", raw["end"]))
            if end > start:
                words.append({"start": start, "end": end, "text": str(item.get("word", item.get("text", ""))).strip(), "probability": item.get("probability")})
        result.append(TranscriptSegment(start=float(raw["start"]), end=float(raw["end"]), text=text, words=[TranscriptWord(**word) for word in words]).model_dump())
    return result


def transcript_agent(state: PipelineState) -> dict:
    """Clean Whisper output while preserving timestamps and token alignment."""
    segments = _words_to_segments(state.get("segments", []))
    settings = ClipSettings.model_validate(state.get("settings", {}))
    # Hinglish normalization is opt-in because transcript text leaves the device for this call.
    if settings.use_openrouter and OPENROUTER_API_KEY and segments:
        try:
            from langchain_openai import ChatOpenAI
            llm = ChatOpenAI(model=OPENROUTER_MODEL, base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY, temperature=0)
            corrected = llm.with_structured_output(TranscriptCorrection).invoke([
                ("system", "Correct ASR spelling and punctuation in Hinglish (Hindi-English code-switching), Indian-accent English, and technical terms. Keep Hindi in its original script when present. Return exactly one corrected text per input line in the same order. Do not translate, summarize, or change meaning."),
                ("human", json.dumps([segment["text"] for segment in segments], ensure_ascii=False)),
            ])
            lines = corrected.lines if isinstance(corrected, TranscriptCorrection) else TranscriptCorrection.model_validate(corrected).lines
            if len(lines) == len(segments):
                for segment, text in zip(segments, lines):
                    if isinstance(text, str) and text.strip():
                        segment["text"] = text.strip()
        except Exception:
            # Preserve the local Whisper transcript if the optional provider is unavailable.
            pass
    return {"segments": segments}


def _candidate_chunks(segments: list[dict], settings: ClipSettings, duration: float) -> list[Candidate]:
    # Sequential windows with sentence boundaries; never emit one whole-video clip.
    candidates: list[Candidate] = []
    cursor = 0
    while cursor < len(segments) and len(candidates) < settings.max_clips:
        start_idx = cursor
        start_time = float(segments[start_idx]["start"])
        target = min(settings.max_duration, max(settings.min_duration, (settings.min_duration + settings.max_duration) / 2))
        end_idx = start_idx
        while end_idx + 1 < len(segments) and float(segments[end_idx]["end"]) - start_time < target:
            end_idx += 1
        # If the video is short or sparse, accept a valid smaller window; otherwise skip.
        end_time = min(duration, float(segments[end_idx]["end"]))
        if end_time - start_time < min(10.0, settings.min_duration):
            break
        text = " ".join(str(s["text"]).strip() for s in segments[start_idx:end_idx + 1]).strip()
        if text:
            first = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
            words = [word for seg in segments[start_idx:end_idx + 1] for word in seg.get("words", [])]
            candidates.append({"start_time": start_time, "end_time": end_time, "title": (first[:72] or "Clip moment").strip(" .!?"), "hook": first[:180], "summary": text[:450], "transcript": text, "words": words})
        # advance at least one segment and allow slight overlap for natural review options
        cursor = max(start_idx + 1, end_idx + 1)
    return candidates


def clip_discovery_agent(state: PipelineState) -> dict:
    settings = ClipSettings.model_validate(state.get("settings", {}))
    segments = state.get("segments", [])
    duration = float(state.get("duration", 0))
    fallback = _candidate_chunks(segments, settings, duration)
    if settings.use_openrouter and OPENROUTER_API_KEY and segments:
        try:
            from langchain_openai import ChatOpenAI
            llm = ChatOpenAI(model=OPENROUTER_MODEL, base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY, temperature=0)
            output = llm.with_structured_output(DiscoveryOutput).invoke([
                ("system", f"Find distinct, self-contained short-form clips from this transcript. Return multiple clips when the transcript supports them. Use only transcript timestamps. Keep each clip between {settings.min_duration} and {settings.max_duration} seconds, within video duration {duration}. Do not return the whole video as one clip. Give a strong hook, concise title and factual summary. Focus tags: {', '.join(settings.focus_tags) or 'general'}"),
                ("human", json.dumps(segments, ensure_ascii=False)),
            ])
            proposals = output.clips if isinstance(output, DiscoveryOutput) else DiscoveryOutput.model_validate(output).clips
            candidates = []
            for proposal in proposals:
                if proposal.end_time <= proposal.start_time or proposal.end_time > duration + 0.1:
                    continue
                start, end = proposal.start_time, proposal.end_time
                text = " ".join(seg["text"] for seg in segments if seg["start"] < end and seg["end"] > start).strip()
                if text:
                    words = [word for seg in segments if seg["start"] < end and seg["end"] > start for word in seg.get("words", []) if word["end"] > start and word["start"] < end]
                    candidates.append({**proposal.model_dump(), "transcript": text, "words": words})
            if candidates:
                return {"candidates": candidates[:settings.max_clips]}
        except (ValidationError, ValueError, TypeError, Exception):
            # Invalid model intervals fall back to deterministic transcript windows.
            pass
    return {"candidates": fallback}


def clip_scoring_agent(state: PipelineState) -> dict:
    clips = []
    for candidate in state.get("candidates", []):
        text = candidate["transcript"]
        word_count = len(text.split())
        sentence_count = max(1, len(re.findall(r"[.!?]+", text)))
        duration = max(1.0, candidate["end_time"] - candidate["start_time"])
        hook = min(100, 45 + min(35, len(candidate["hook"].split()) * 3) + (12 if "?" in candidate["hook"] else 0))
        clarity = min(96, 48 + min(35, sentence_count * 5) + (10 if word_count else 0))
        self_containment = min(94, 50 + min(35, sentence_count * 6))
        pacing = max(35, min(96, 100 - abs(word_count / duration - 2.2) * 14))
        score = ScoreBreakdown(hook_strength=round(hook), clarity=round(clarity), self_containment=round(self_containment), pacing=round(pacing), total=round(hook * .3 + clarity * .25 + self_containment * .25 + pacing * .2)).model_dump()
        clips.append({"id": str(uuid.uuid4()), **candidate, "score": score, "captions_srt": make_srt(text, candidate["start_time"], candidate["end_time"], candidate.get("words", [])), "status": "suggested"})
    clips.sort(key=lambda item: item["score"]["total"], reverse=True)
    return {"clips": clips}


def make_srt(text: str, start: float, end: float, aligned_words: list[dict] | None = None) -> str:
    aligned_words = aligned_words or []
    if aligned_words:
        rows = []
        for index, group_start in enumerate(range(0, len(aligned_words), 4), 1):
            group = aligned_words[group_start:group_start + 4]
            a, b = max(start, float(group[0]["start"])), min(end, float(group[-1]["end"]))
            if b > a:
                caption = "".join(str(word["text"]) for word in group).strip()
                rows.append(f"{index}\n{_srt_stamp(a)} --> {_srt_stamp(b)}\n{caption}")
        if rows:
            return "\n\n".join(rows) + "\n"
    words = text.split()
    if not words:
        return ""
    # Compact 3-5 word cards. Timing is proportional until word-level Whisper timing is available.
    groups = [words[i:i + 4] for i in range(0, len(words), 4)]
    span = max(0.25, (end - start) / len(groups))
    rows = []
    for index, group in enumerate(groups, 1):
        a, b = start + span * (index - 1), min(end, start + span * index)
        rows.append(f"{index}\n{_srt_stamp(a)} --> {_srt_stamp(b)}\n{' '.join(group)}")
    return "\n\n".join(rows) + "\n"


def _srt_stamp(value: float) -> str:
    millis = int(round(value * 1000))
    hours, remainder = divmod(millis, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, ms = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def build_graph():
    graph = StateGraph(PipelineState)
    graph.add_node("transcript", transcript_agent)
    graph.add_node("discovery", clip_discovery_agent)
    graph.add_node("scoring", clip_scoring_agent)
    # Captions are finalized after scoring as part of the output clip schema.
    graph.add_node("captions", lambda state: {"clips": [{**clip, "captions_srt": clip.get("captions_srt", "")} for clip in state.get("clips", [])]})
    graph.add_edge(START, "transcript")
    graph.add_edge("transcript", "discovery")
    graph.add_edge("discovery", "scoring")
    graph.add_edge("scoring", "captions")
    graph.add_edge("captions", END)
    return graph.compile()


workflow = build_graph()


def run_pipeline(segments: list[dict], settings: ClipSettings, duration: float) -> dict:
    result = workflow.invoke({"segments": segments, "settings": settings.model_dump(), "duration": duration})
    return {"segments": result.get("segments", []), "clips": result.get("clips", [])}

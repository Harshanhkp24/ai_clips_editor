from __future__ import annotations

import json
import re
import uuid
from typing import TypeVar, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError

from services.api.app.core.config import GROQ_API_KEY, GROQ_LLM_MODEL, OPENROUTER_API_KEY, OPENROUTER_MODEL
from services.api.app.core.schemas import ClipSettings, ScoreBreakdown, TranscriptSegment, TranscriptWord

TModel = TypeVar("TModel", bound=BaseModel)

QC_BATCH_SIZE = 40
WINDOW_SECONDS = 600.0
OVERLAP_SECONDS = 90.0


class Candidate(TypedDict, total=False):
    start_time: float
    end_time: float
    title: str
    hook: str
    summary: str
    transcript: str
    words: list[dict]
    ai_scores: dict


class PipelineState(TypedDict, total=False):
    segments: list[dict]
    settings: dict
    duration: float
    llm_config: dict
    candidates: list[Candidate]
    clips: list[dict]
    notes: list[str]


class TranscriptCorrection(BaseModel):
    lines: list[str]


class SegmentClipProposal(BaseModel):
    first_segment: int = Field(ge=0)
    last_segment: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=120)
    hook: str = Field(min_length=1, max_length=240)
    summary: str = Field(min_length=1, max_length=500)
    hook_strength: int | None = Field(default=None, ge=0, le=100)
    clarity: int | None = Field(default=None, ge=0, le=100)
    self_containment: int | None = Field(default=None, ge=0, le=100)
    reason: str = Field(default="", max_length=240)


class DiscoveryOutput(BaseModel):
    clips: list[SegmentClipProposal] = Field(default_factory=list, max_length=20)


def build_llm(llm_config: dict | None = None):
    cfg = llm_config or {}
    provider = (cfg.get("llm_provider") or "openrouter").lower()
    api_key = cfg.get("api_key") or OPENROUTER_API_KEY
    model = cfg.get("llm_model") or OPENROUTER_MODEL
    ollama_url = cfg.get("ollama_base_url") or "http://127.0.0.1:11434/v1"

    if provider == "groq":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=model or GROQ_LLM_MODEL,
            base_url="https://api.groq.com/openai/v1",
            api_key=cfg.get("api_key") or GROQ_API_KEY,
            temperature=0.1,
            timeout=30,
            max_retries=1,
        )
    if provider == "ollama":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model or "qwen2.5:7b", base_url=ollama_url, api_key="ollama", temperature=0.1, timeout=90, max_retries=1)
    if provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model or "gpt-4o-mini", api_key=api_key, temperature=0.1, timeout=60, max_retries=1)
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=model or "claude-3-5-sonnet-latest", api_key=api_key, temperature=0.1, timeout=60, max_retries=1)
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(model=model or "gemini-2.0-flash", google_api_key=api_key, temperature=0.1, timeout=60, max_retries=1)

    from langchain_openai import ChatOpenAI
    return ChatOpenAI(model=model or OPENROUTER_MODEL, base_url="https://openrouter.ai/api/v1", api_key=api_key, temperature=0.1, timeout=60, max_retries=1)


def _llm_available(settings: ClipSettings, llm_config: dict | None) -> bool:
    if not settings.use_openrouter:
        return False
    cfg = llm_config or {}
    provider = (cfg.get("llm_provider") or "openrouter").lower()
    if provider == "groq":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=model or GROQ_LLM_MODEL,
            base_url="https://api.groq.com/openai/v1",
            api_key=cfg.get("api_key") or GROQ_API_KEY,
            temperature=0.1,
            timeout=30,
            max_retries=1,
        )
    if provider == "ollama":
        return True
    if provider == "groq":
        return bool(cfg.get("api_key") or GROQ_API_KEY)
    return bool(cfg.get("api_key") or OPENROUTER_API_KEY)


def _provider_label(llm_config: dict | None) -> str:
    cfg = llm_config or {}
    provider = (cfg.get("llm_provider") or "openrouter").lower()
    model = cfg.get("llm_model") or OPENROUTER_MODEL
    return f"{provider} ({model})"


def _extract_json_text(raw: str) -> str:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start:end + 1]
    return text


def _invoke_json(llm, system_prompt: str, user_prompt: str, schema: type[TModel]) -> TModel:
    messages = [
        ("system", f"{system_prompt}\nReturn ONLY valid JSON matching the requested schema. No markdown or commentary."),
        ("human", user_prompt),
    ]
    last_error: Exception | None = None
    for attempt in range(2):
        response = llm.invoke(messages)
        content = response.content if isinstance(response.content, str) else json.dumps(response.content)
        try:
            payload = json.loads(_extract_json_text(content))
            return schema.model_validate(payload)
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            last_error = exc
            if attempt == 0:
                messages.append(("assistant", content[:1200]))
                messages.append(("human", f"Your JSON was invalid ({type(exc).__name__}). Return ONLY a valid JSON object matching the exact schema."))
    raise ValueError(f"LLM did not return valid {schema.__name__}: {last_error}")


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
                words.append({
                    "start": start,
                    "end": end,
                    "text": str(item.get("word", item.get("text", ""))).strip(),
                    "probability": item.get("probability"),
                })
        result.append(
            TranscriptSegment(
                start=float(raw["start"]),
                end=float(raw["end"]),
                text=text,
                words=[TranscriptWord(**word) for word in words],
            ).model_dump()
        )
    return result


def _sync_corrected_words(segment: dict, corrected_text: str) -> None:
    segment["text"] = corrected_text
    old_words = segment.get("words") or []
    new_tokens = corrected_text.split()
    if old_words and len(new_tokens) == len(old_words):
        for word_obj, token in zip(old_words, new_tokens):
            word_obj["text"] = f" {token}"
    else:
        segment["words"] = []


def transcript_agent(state: PipelineState) -> dict:
    """Clean Whisper ASR output for Hinglish, Indian-accent English, and technical jargon."""
    segments = _words_to_segments(state.get("segments", []))
    settings = ClipSettings.model_validate(state.get("settings", {}))
    llm_config = state.get("llm_config") or {}
    notes = list(state.get("notes", []))

    if not (_llm_available(settings, llm_config) and segments):
        notes.append("Transcript QC: kept local Whisper text (LLM disabled or key missing).")
        return {"segments": segments, "notes": notes}

    glossary = settings.custom_glossary.strip() or (llm_config.get("custom_glossary") or "").strip()
    glossary_block = f" Custom vocabulary / proper nouns (fix phonetic misspellings to match these): {glossary}." if glossary else ""
    corrected_batches = 0
    total_batches = (len(segments) + QC_BATCH_SIZE - 1) // QC_BATCH_SIZE
    try:
        llm = build_llm(llm_config)
        for offset in range(0, len(segments), QC_BATCH_SIZE):
            batch = segments[offset:offset + QC_BATCH_SIZE]
            try:
                result = _invoke_json(
                    llm,
                    (
                        "You are an expert Hinglish and technical-education transcript editor. "
                        "Correct ASR phonetic errors, Indian-accent English mistakes, Hinglish code-switching, and technical/academic acronyms "
                        "(examples: 'BTEC'->'B.Tech', 'CSC'->'CSE', 'main name'->'main aim', 'sequel'->'SQL', 'gill'->'GIL'). "
                        "Keep Hindi in its original script/language when present — do NOT translate to pure English or summarize. "
                        "CRITICAL: Return EXACTLY the same number of lines in the exact same order; never merge or split lines."
                        f"{glossary_block} "
                        'Return JSON: {"lines": ["corrected line 0", ...]}.'
                    ),
                    json.dumps({"lines": [s["text"] for s in batch]}, ensure_ascii=False),
                    TranscriptCorrection,
                )
                if len(result.lines) == len(batch):
                    for seg, line in zip(batch, result.lines):
                        cleaned = line.strip()
                        if cleaned:
                            _sync_corrected_words(seg, cleaned)
                    corrected_batches += 1
            except Exception:
                continue
        notes.append(f"Transcript QC: {_provider_label(llm_config)} corrected {corrected_batches}/{total_batches} batch(es).")
    except Exception as exc:
        notes.append(f"Transcript QC: fell back to local Whisper text ({type(exc).__name__}).")
    return {"segments": segments, "notes": notes}


def _build_candidate(
    segments: list[dict],
    start_idx: int,
    end_idx: int,
    duration: float,
    title: str = "",
    hook: str = "",
    summary: str = "",
    ai_scores: dict | None = None,
) -> Candidate | None:
    if start_idx < 0 or end_idx < start_idx or end_idx >= len(segments):
        return None
    chunk = segments[start_idx:end_idx + 1]
    start_time = max(0.0, float(chunk[0]["start"]))
    end_time = min(duration, float(chunk[-1]["end"]))
    if end_time <= start_time:
        return None
    text = " ".join(str(s["text"]).strip() for s in chunk).strip()
    if not text:
        return None
    first_sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    words = [word for seg in chunk for word in seg.get("words", []) if word["end"] > start_time and word["start"] < end_time]
    candidate: Candidate = {
        "start_time": round(start_time, 2),
        "end_time": round(end_time, 2),
        "title": (title or first_sentence[:72] or "Clip moment").strip(" .!?"),
        "hook": (hook or first_sentence[:180]).strip(),
        "summary": (summary or text[:450]).strip(),
        "transcript": text,
        "words": words,
    }
    if ai_scores:
        candidate["ai_scores"] = ai_scores
    return candidate


def _candidate_chunks(segments: list[dict], settings: ClipSettings, duration: float) -> list[Candidate]:
    """Deterministic fallback sampling evenly across the full video duration."""
    if not segments:
        return []
    target = min(settings.max_duration, max(settings.min_duration, (settings.min_duration + settings.max_duration) / 2))
    all_chunks: list[Candidate] = []
    cursor = 0
    while cursor < len(segments):
        start_idx = cursor
        start_time = float(segments[start_idx]["start"])
        end_idx = start_idx
        while end_idx + 1 < len(segments) and float(segments[end_idx]["end"]) - start_time < target:
            end_idx += 1
        end_time = min(duration, float(segments[end_idx]["end"]))
        if end_time - start_time >= min(10.0, settings.min_duration):
            candidate = _build_candidate(segments, start_idx, end_idx, duration)
            if candidate:
                all_chunks.append(candidate)
        cursor = max(start_idx + 1, end_idx + 1)

    if len(all_chunks) <= settings.max_clips:
        return all_chunks
    step = len(all_chunks) / settings.max_clips
    return [all_chunks[int(i * step)] for i in range(settings.max_clips)]


def _transcript_windows(segments: list[dict], duration: float) -> list[list[tuple[int, dict]]]:
    if not segments:
        return []
    if duration <= WINDOW_SECONDS + OVERLAP_SECONDS:
        return [[(idx, seg) for idx, seg in enumerate(segments)]]
    windows: list[list[tuple[int, dict]]] = []
    stride = max(60.0, WINDOW_SECONDS - OVERLAP_SECONDS)
    win_start = 0.0
    while win_start < duration:
        win_end = win_start + WINDOW_SECONDS
        items = [(idx, seg) for idx, seg in enumerate(segments) if float(seg["end"]) > win_start and float(seg["start"]) < win_end]
        if items:
            windows.append(items)
        if win_end >= duration:
            break
        win_start += stride
    return windows


def _overlaps_existing(candidate: Candidate, chosen: list[Candidate]) -> bool:
    c_start, c_end = candidate["start_time"], candidate["end_time"]
    c_len = max(1.0, c_end - c_start)
    for existing in chosen:
        e_start, e_end = existing["start_time"], existing["end_time"]
        overlap = max(0.0, min(c_end, e_end) - max(c_start, e_start))
        shorter = min(c_len, max(1.0, e_end - e_start))
        if overlap / shorter > 0.35:
            return True
    return False


def clip_discovery_and_scoring_agent(state: PipelineState) -> dict:
    """Combined Discovery + Scoring in ONE structured LLM call per window to cut latency."""
    settings = ClipSettings.model_validate(state.get("settings", {}))
    segments = state.get("segments", [])
    duration = float(state.get("duration", 0))
    llm_config = state.get("llm_config") or {}
    notes = list(state.get("notes", []))
    fallback = _candidate_chunks(segments, settings, duration)

    if not (_llm_available(settings, llm_config) and segments):
        notes.append("Discovery & Scoring: used deterministic full-video chunking.")
        return {"candidates": fallback, "notes": notes}

    windows = _transcript_windows(segments, duration)
    per_window_cap = max(2, min(6, settings.max_clips))
    focus_text = ", ".join(settings.focus_tags) or "high-retention educational insights, clear explanations, Q&A, myth-busting, and key takeaways"
    proposals: list[Candidate] = []
    successful_windows = 0

    try:
        llm = build_llm(llm_config)
        for window in windows:
            compact_lines = [
                f"[{idx} | {seg['start']:.1f}-{seg['end']:.1f}] {seg['text']}"
                for idx, seg in window
            ]
            system_prompt = (
                "You are an expert YouTube Shorts and Instagram Reels editor for educational and Hinglish videos. "
                f"Select up to {per_window_cap} standalone, high-retention clips AND score each in this single pass. "
                "Prefer self-contained micro-lessons: strong opening hook/question, problem->solution or 'aha' insight, and complete ending. "
                "Avoid dangling references like 'as we saw earlier'. "
                f"Each clip MUST be between {settings.min_duration} and {settings.max_duration} seconds long. "
                f"Focus: {focus_text}. "
                "For each clip also provide 0-100 scores for hook_strength, clarity, and self_containment, plus a concise 1-sentence reason. "
                'Return JSON: {"clips": [{"first_segment": 0, "last_segment": 5, "title": "...", "hook": "...", "summary": "...", "hook_strength": 82, "clarity": 85, "self_containment": 80, "reason": "..."}]}.'
            )
            try:
                output = _invoke_json(llm, system_prompt, "\n".join(compact_lines), DiscoveryOutput)
                successful_windows += 1
                valid_indices = {idx for idx, _ in window}
                for item in output.clips:
                    if item.first_segment not in valid_indices or item.last_segment not in valid_indices:
                        continue
                    ai_scores = None
                    if item.hook_strength is not None and item.clarity is not None and item.self_containment is not None:
                        ai_scores = {
                            "hook_strength": item.hook_strength,
                            "clarity": item.clarity,
                            "self_containment": item.self_containment,
                            "reason": item.reason,
                        }
                    candidate = _build_candidate(segments, item.first_segment, item.last_segment, duration, item.title, item.hook, item.summary, ai_scores)
                    if not candidate:
                        continue
                    clip_len = candidate["end_time"] - candidate["start_time"]
                    if clip_len < max(10.0, settings.min_duration * 0.75) or clip_len > settings.max_duration * 1.3:
                        continue
                    if not _overlaps_existing(candidate, proposals):
                        proposals.append(candidate)
            except Exception:
                continue
    except Exception as exc:
        notes.append(f"Discovery & Scoring: {_provider_label(llm_config)} failed ({type(exc).__name__}); used deterministic fallback.")
        return {"candidates": fallback, "notes": notes}

    if proposals:
        notes.append(f"Discovery & Scoring: {_provider_label(llm_config)} found & scored {len(proposals)} candidate(s) in {successful_windows}/{len(windows)} call(s).")
        return {"candidates": proposals, "notes": notes}

    notes.append(f"Discovery & Scoring: 0 valid clips across {len(windows)} window(s); used deterministic fallback.")
    return {"candidates": fallback, "notes": notes}


def _heuristic_score(candidate: Candidate) -> ScoreBreakdown:
    text = candidate["transcript"]
    word_count = len(text.split())
    sentence_count = max(1, len(re.findall(r"[.!?]+", text)))
    duration = max(1.0, candidate["end_time"] - candidate["start_time"])
    hook = min(100, 45 + min(35, len(candidate["hook"].split()) * 3) + (12 if "?" in candidate["hook"] else 0))
    clarity = min(96, 48 + min(35, sentence_count * 5) + (10 if word_count else 0))
    self_containment = min(94, 50 + min(35, sentence_count * 6))
    pacing = max(35, min(96, 100 - abs(word_count / duration - 2.2) * 14))
    total = round(hook * 0.30 + clarity * 0.25 + self_containment * 0.25 + pacing * 0.20)
    return ScoreBreakdown(
        hook_strength=round(hook),
        clarity=round(clarity),
        self_containment=round(self_containment),
        pacing=round(pacing),
        total=total,
        reason="Scored with local pacing and structure heuristics.",
    )


def clip_scoring_agent(state: PipelineState) -> dict:
    """Blends AI scores (from combined discovery call) with deterministic pacing — zero extra LLM calls."""
    settings = ClipSettings.model_validate(state.get("settings", {}))
    clips = []
    for candidate in state.get("candidates", []):
        base = _heuristic_score(candidate)
        ai = candidate.get("ai_scores")
        if ai:
            hook = int(ai["hook_strength"])
            clarity = int(ai["clarity"])
            self_containment = int(ai["self_containment"])
            total = round(hook * 0.30 + clarity * 0.25 + self_containment * 0.25 + base.pacing * 0.20)
            score = ScoreBreakdown(
                hook_strength=hook,
                clarity=clarity,
                self_containment=self_containment,
                pacing=base.pacing,
                total=total,
                reason=ai.get("reason") or "Scored by combined Discovery + Scoring pass.",
            )
        else:
            score = base
        clean_candidate = {k: v for k, v in candidate.items() if k != "ai_scores"}
        clips.append({
            "id": str(uuid.uuid4()),
            **clean_candidate,
            "score": score.model_dump(),
            "captions_srt": "",
            "status": "suggested",
        })

    clips.sort(key=lambda item: item["score"]["total"], reverse=True)
    return {"clips": clips[:settings.max_clips]}


def make_srt(text: str, start: float, end: float, aligned_words: list[dict] | None = None) -> str:
    aligned_words = aligned_words or []
    if aligned_words:
        rows = []
        for index, group_start in enumerate(range(0, len(aligned_words), 4), 1):
            group = aligned_words[group_start:group_start + 4]
            a, b = max(start, float(group[0]["start"])), min(end, float(group[-1]["end"]))
            if b > a:
                caption = " ".join(str(word["text"]).strip() for word in group).strip()
                if caption:
                    rows.append(f"{index}\n{_srt_stamp(a)} --> {_srt_stamp(b)}\n{caption}")
        if rows:
            return "\n\n".join(rows) + "\n"
    words = text.split()
    if not words:
        return ""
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


def captions_agent(state: PipelineState) -> dict:
    clips = []
    for clip in state.get("clips", []):
        srt = make_srt(clip["transcript"], clip["start_time"], clip["end_time"], clip.get("words", []))
        clips.append({**clip, "captions_srt": srt})
    return {"clips": clips}


def build_graph():
    graph = StateGraph(PipelineState)
    graph.add_node("transcript", transcript_agent)
    graph.add_node("discovery", clip_discovery_and_scoring_agent)
    graph.add_node("scoring", clip_scoring_agent)
    graph.add_node("captions", captions_agent)
    graph.add_edge(START, "transcript")
    graph.add_edge("transcript", "discovery")
    graph.add_edge("discovery", "scoring")
    graph.add_edge("scoring", "captions")
    graph.add_edge("captions", END)
    return graph.compile()


workflow = build_graph()


def run_pipeline(segments: list[dict], settings: ClipSettings, duration: float, llm_config: dict | None = None) -> dict:
    result = workflow.invoke({
        "segments": segments,
        "settings": settings.model_dump(),
        "duration": duration,
        "llm_config": llm_config or {},
        "notes": [],
    })
    return {"segments": result.get("segments", []), "clips": result.get("clips", []), "notes": result.get("notes", [])}

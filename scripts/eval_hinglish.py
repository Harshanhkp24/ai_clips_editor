"""Benchmark OpenRouter free models on the Golden Hinglish Test Set."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from services.api.app.agents import pipeline
from services.api.app.core.schemas import ClipSettings

DATASET_PATH = Path(__file__).resolve().parents[1] / "evals" / "golden_hinglish.json"
DEFAULT_MODELS = [
    "google/gemma-4-26b-a4b-it:free",
    "google/gemma-4-31b-it:free",
    "nvidia/nemotron-3.5-lightning:free",
    "openrouter/free",
]


def interval_iou(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    inter = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    union = max(1e-6, max(a_end, b_end) - min(a_start, b_start))
    return inter / union


def evaluate_model(model_id: str, cases: list[dict]) -> dict:
    pipeline.OPENROUTER_MODEL = model_id
    stage_successes = 0
    stage_total = len(cases) * 3  # QC + Discovery + Scoring
    term_hits = 0
    term_total = 0
    ious: list[float] = []
    latencies: list[float] = []

    for case in cases:
        settings = ClipSettings(
            min_duration=case["min_duration"],
            max_duration=case["max_duration"],
            max_clips=3,
            use_openrouter=True,
        )
        t0 = time.perf_counter()
        result = pipeline.run_pipeline(case["segments"], settings, case["duration"])
        latencies.append(time.perf_counter() - t0)

        notes_text = " | ".join(result.get("notes", []))
        if "OpenRouter corrected 1/1" in notes_text:
            stage_successes += 1
        if "Clip Discovery: OpenRouter found" in notes_text:
            stage_successes += 1
        if "Scoring: OpenRouter evaluated" in notes_text:
            stage_successes += 1

        qc_text = " ".join(s["text"] for s in result.get("segments", [])).lower()
        for term in case["expected_terms"]:
            term_total += 1
            if term.lower() in qc_text:
                term_hits += 1

        ideal_start, ideal_end = case["ideal_range"]
        best_iou = max(
            (interval_iou(c["start_time"], c["end_time"], ideal_start, ideal_end) for c in result.get("clips", [])),
            default=0.0,
        )
        ious.append(best_iou)

    return {
        "model": model_id,
        "json_stage_rate": round(100.0 * stage_successes / max(1, stage_total), 1),
        "hinglish_term_rate": round(100.0 * term_hits / max(1, term_total), 1),
        "avg_iou": round(sum(ious) / max(1, len(ious)), 3),
        "good_cut_rate": round(100.0 * sum(1 for x in ious if x >= 0.70) / max(1, len(ious)), 1),
        "avg_latency_sec": round(sum(latencies) / max(1, len(latencies)), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args()

    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))[:args.limit]
    results = []
    for model_id in args.models:
        print(f"Evaluating {model_id} on {len(cases)} Hinglish cases...", flush=True)
        row = evaluate_model(model_id, cases)
        results.append(row)
        print(json.dumps(row), flush=True)

    # Rank by: valid LLM execution first, then Boundary IoU, JSON reliability, Hinglish fidelity, and lower latency.
    ranked = sorted(
        results,
        key=lambda r: (
            r["json_stage_rate"] > 0,
            r["avg_iou"] * 0.45 + (r["json_stage_rate"] / 100) * 0.35 + (r["hinglish_term_rate"] / 100) * 0.20,
            -r["avg_latency_sec"],
        ),
        reverse=True,
    )
    print("\n=== RANKED RESULTS ===")
    for rank, row in enumerate(ranked, 1):
        print(f"#{rank} {row['model']} | JSON={row['json_stage_rate']}% | Hinglish={row['hinglish_term_rate']}% | AvgIoU={row['avg_iou']} (IoU>=0.7: {row['good_cut_rate']}%) | Latency={row['avg_latency_sec']}s")
    if ranked:
        print(f"\nWINNER: {ranked[0]['model']}")


if __name__ == "__main__":
    main()

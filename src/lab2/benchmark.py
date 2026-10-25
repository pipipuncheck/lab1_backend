"""Профилирование и сравнение полного перебора с индексом кандидатов."""

from __future__ import annotations

import json
import random
import statistics
import time
import tracemalloc
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab1.models import Submission
from lab1.parser import parse_submission_line
from lab1.repository import InMemorySubmissionRepository
from lab2.corpus import Corpus, load_corpus
from lab2.models import AnalyzerConfig
from lab2.service import SimilarityService
from lab2.similarity import SimilarityEngine

SEED = 20261025
SIZES = (100, 1000, 5000)
REPEATS = 3


@dataclass(frozen=True)
class SyntheticRecord:
    line: str
    assignment_id: str
    origin: str


def _synthetic_records(corpus: Corpus, size: int) -> list[SyntheticRecord]:
    base = sorted(corpus.repository.list_all(), key=lambda item: item.submission_id)
    records: list[SyntheticRecord] = []
    for index in range(size):
        source = base[index % len(base)]
        payload = {
            "submission_id": f"syn-{index:06d}",
            "student_id": f"syn-student-{index:06d}",
            "assignment_id": source.assignment_id,
            "submitted_at": "2026-10-20T10:00:00+03:00",
            "text": source.text,
            "code": source.code,
            "ai_used": False,
            "ai_declaration": None,
            "family_id": source.family_id,
            "version": 1,
            "provenance": {
                "origin": "original",
                "parent_submission_id": None,
                "derivation_relation": False,
                "uses_template": bool(
                    source.provenance and source.provenance.uses_template
                ),
                "notes": "Синтетическая нагрузочная запись",
            },
        }
        records.append(
            SyntheticRecord(
                line=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                assignment_id=source.assignment_id,
                origin="original",
            )
        )
    return records


def _pipeline(
    records: list[SyntheticRecord],
    assignments,
    config: AnalyzerConfig,
) -> tuple[float, float, int]:
    repository = InMemorySubmissionRepository()
    engine = SimilarityEngine(config)
    features = {}
    tracemalloc.start()
    started = time.perf_counter()
    for record in records:
        submission = parse_submission_line(record.line)
        repository.add_idempotently(submission)
        assignment = assignments[submission.assignment_id]
        features[submission.submission_id] = engine.features(submission, assignment)
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return elapsed, peak / (1024 * 1024), len(features)


def profile_pipeline(
    corpus: Corpus,
    sizes: tuple[int, ...] = SIZES,
    repeats: int = REPEATS,
) -> list[dict[str, Any]]:
    config = AnalyzerConfig(method="token", cache_size=0)
    output: list[dict[str, Any]] = []
    for size in sizes:
        records = _synthetic_records(corpus, size)
        runs = []
        for _ in range(repeats):
            elapsed, peak_mb, count = _pipeline(records, corpus.assignments, config)
            runs.append({"wall_ms": elapsed * 1000.0, "peak_mb": peak_mb, "records": count})
        wall = [run["wall_ms"] for run in runs]
        memory = [run["peak_mb"] for run in runs]
        output.append(
            {
                "records": size,
                "runs": [
                    {"wall_ms": round(run["wall_ms"], 2), "peak_mb": round(run["peak_mb"], 3)}
                    for run in runs
                ],
                "median_ms": round(statistics.median(wall), 2),
                "mean_ms": round(statistics.mean(wall), 2),
                "stdev_ms": round(statistics.pstdev(wall), 2),
                "median_peak_mb": round(statistics.median(memory), 3),
                "max_peak_mb": round(max(memory), 3),
            }
        )
    return output


def _load_service(
    corpus: Corpus,
    records: list[SyntheticRecord],
    config: AnalyzerConfig,
) -> SimilarityService:
    repository = InMemorySubmissionRepository()
    for record in records:
        submission = parse_submission_line(record.line)
        repository.add_idempotently(submission)
    return SimilarityService(repository, corpus.assignments, config)


def run_index_experiment(
    corpus: Corpus,
    sizes: tuple[int, ...] = SIZES,
    queries: int = 8,
    repeats: int = REPEATS,
) -> list[dict[str, Any]]:
    config = AnalyzerConfig(method="hybrid", cache_size=0, max_df_ratio=0.25)
    output: list[dict[str, Any]] = []
    for size in sizes:
        records = _synthetic_records(corpus, size)
        service = _load_service(corpus, records, config)
        index_started = time.perf_counter()
        index_stats = service.ensure_index()
        index_build_ms = (time.perf_counter() - index_started) * 1000.0

        # Запросы — первые сдачи stats-basic; так top-k содержит много
        # однотипных кандидатов, и потеря recall заметна.
        candidates = [
            submission
            for submission in service.repository.list_by_assignment("stats-basic")
        ][:queries]
        query_ids = [submission.submission_id for submission in candidates]

        full_times: list[float] = []
        indexed_times: list[float] = []
        recalls: list[float] = []
        relevant_recalls: list[float] = []
        reductions: list[float] = []
        comparison_counts: list[int] = []
        candidate_counts: list[int] = []
        for _ in range(repeats):
            for query_id in query_ids:
                started = time.perf_counter()
                full = service.compare(
                    query_id, top_k=5, mode="full", include_same_student=False
                )
                full_times.append((time.perf_counter() - started) * 1000.0)
                started = time.perf_counter()
                indexed = service.compare(
                    query_id, top_k=5, mode="indexed", include_same_student=False
                )
                indexed_times.append((time.perf_counter() - started) * 1000.0)
                full_ids = {item.submission_id for item in full.candidates}
                indexed_ids = {item.submission_id for item in indexed.candidates}
                recalls.append(
                    len(full_ids & indexed_ids) / len(full_ids) if full_ids else 1.0
                )
                relevant = {
                    item.submission_id
                    for item in full.candidates
                    if item.score is not None and item.score >= config.review_threshold
                }
                relevant_recalls.append(
                    len(relevant & indexed_ids) / len(relevant) if relevant else 1.0
                )
                reductions.append(
                    1.0 - indexed.candidates_considered / full.comparisons
                    if full.comparisons
                    else 0.0
                )
                comparison_counts.append(full.comparisons)
                candidate_counts.append(indexed.candidates_considered)

        median_full = statistics.median(full_times)
        median_indexed = statistics.median(indexed_times)
        output.append(
            {
                "records": size,
                "queries": len(query_ids),
                "repeats": repeats,
                "index_build_ms": round(index_build_ms, 2),
                "median_full_ms": round(median_full, 3),
                "median_indexed_ms": round(median_indexed, 3),
                "speedup": round(median_full / median_indexed, 2) if median_indexed else None,
                "mean_recall_at_5": round(statistics.mean(recalls), 4),
                "min_recall_at_5": round(min(recalls), 4),
                "mean_recall_relevant": round(statistics.mean(relevant_recalls), 4),
                "min_recall_relevant": round(min(relevant_recalls), 4),
                "mean_candidate_reduction": round(statistics.mean(reductions), 4),
                "median_full_comparisons": int(statistics.median(comparison_counts)),
                "median_indexed_candidates": int(statistics.median(candidate_counts)),
                "index": index_stats,
            }
        )
    return output


def run_benchmark(
    corpus: Corpus | None = None,
    sizes: tuple[int, ...] = SIZES,
    repeats: int = REPEATS,
    report_dir: str | Path = "reports",
) -> dict[str, Any]:
    corpus = corpus or load_corpus("data/corpus")
    random.seed(SEED)
    report = {
        "meta": {
            "seed": SEED,
            "repeats": repeats,
            "sizes": list(sizes),
            "python": "3.13",
            "corpus_submissions": len(corpus.repository),
            "corpus_pairs": len(corpus.pairs),
            "config": AnalyzerConfig(method="hybrid", cache_size=0).model_dump(mode="json"),
        },
        "pipeline": profile_pipeline(corpus, sizes, repeats),
        "index_experiment": run_index_experiment(corpus, sizes, repeats=repeats),
    }
    root = Path(report_dir)
    root.mkdir(parents=True, exist_ok=True)
    (root / "benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report

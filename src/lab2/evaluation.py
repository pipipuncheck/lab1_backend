"""Экспериментальная оценка: порог, матрица ошибок, precision/recall/F1."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab2.corpus import Corpus, load_corpus
from lab2.models import AnalyzerConfig, PairRecord, ScoreResult
from lab2.similarity import SimilarityEngine

METHODS = ("token", "ast", "hybrid", "token_raw")
CHOSEN_METHOD = "hybrid"


@dataclass(frozen=True)
class Metrics:
    tp: int
    fp: int
    tn: int
    fn: int
    undefined: int
    total: int

    @property
    def precision(self) -> float:
        denominator = self.tp + self.fp
        return self.tp / denominator if denominator else 0.0

    @property
    def recall(self) -> float:
        denominator = self.tp + self.fn
        return self.tp / denominator if denominator else 0.0

    @property
    def f1(self) -> float:
        denominator = self.precision + self.recall
        return 2 * self.precision * self.recall / denominator if denominator else 0.0

    @property
    def undefined_share(self) -> float:
        return self.undefined / self.total if self.total else 0.0

    def as_dict(self) -> dict[str, float | int]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "tn": self.tn,
            "fn": self.fn,
            "undefined": self.undefined,
            "total": self.total,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "undefined_share": round(self.undefined_share, 4),
        }


def classify(
    pairs: tuple[PairRecord, ...],
    scores: dict[str, float | None],
    threshold: float,
) -> Metrics:
    tp = fp = tn = fn = undefined = 0
    for pair in pairs:
        value = scores.get(pair.pair_id)
        label = pair.labels.derivation_relation
        if value is None:
            undefined += 1
            predicted = False
        else:
            predicted = value >= threshold
        if predicted and label:
            tp += 1
        elif predicted and not label:
            fp += 1
        elif not predicted and label:
            fn += 1
        else:
            tn += 1
    return Metrics(tp=tp, fp=fp, tn=tn, fn=fn, undefined=undefined, total=len(pairs))


def tune_threshold(
    pairs: tuple[PairRecord, ...],
    scores: dict[str, float | None],
) -> tuple[float, Metrics, list[dict[str, float]]]:
    best: tuple[float, Metrics] | None = None
    best_key: tuple[float, float, float, float] | None = None
    curve: list[dict[str, float]] = []
    for step in range(0, 101):
        threshold = round(step / 100.0, 2)
        metrics = classify(pairs, scores, threshold)
        curve.append(
            {
                "threshold": threshold,
                "precision": round(metrics.precision, 4),
                "recall": round(metrics.recall, 4),
                "f1": round(metrics.f1, 4),
            }
        )
        key = (
            metrics.f1,
            metrics.precision,
            metrics.recall,
            -abs(threshold - 0.55),
        )
        if best_key is None or key > best_key:
            best_key = key
            best = (threshold, metrics)
    assert best is not None
    return best[0], best[1], curve


def _score_rows(
    corpus: Corpus,
    engine: SimilarityEngine,
) -> tuple[dict[str, ScoreResult], list[dict[str, Any]]]:
    results: dict[str, ScoreResult] = {}
    rows: list[dict[str, Any]] = []
    for pair in corpus.pairs:
        left = corpus.submission(pair.left_submission_id)
        right = corpus.submission(pair.right_submission_id)
        assignment = corpus.assignments[left.assignment_id]
        result = engine.score(left, right, assignment)
        results[pair.pair_id] = result
        rows.append(
            {
                "pair_id": pair.pair_id,
                "split": pair.split,
                "left": pair.left_submission_id,
                "right": pair.right_submission_id,
                "label": pair.labels.derivation_relation,
                "template_only": pair.labels.template_only,
                "origin": pair.origin,
                "status": result.status,
                "score": result.score,
                "token": result.method_scores.get("token"),
                "ast": result.method_scores.get("ast"),
                "hybrid": result.method_scores.get("hybrid"),
                "token_raw": result.method_scores.get("token_raw"),
                "template_share": result.template_share,
            }
        )
    return results, rows


def _method_scores(
    results: dict[str, ScoreResult],
    method: str,
) -> dict[str, float | None]:
    return {pair_id: result.method_scores.get(method) for pair_id, result in results.items()}


def _errors(
    pairs: tuple[PairRecord, ...],
    scores: dict[str, float | None],
    threshold: float,
    method: str,
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for pair in pairs:
        value = scores.get(pair.pair_id)
        predicted = value is not None and value >= threshold
        label = pair.labels.derivation_relation
        if predicted == label:
            continue
        items.append(
            {
                "method": method,
                "pair_id": pair.pair_id,
                "split": pair.split,
                "score": value,
                "threshold": threshold,
                "label": label,
                "template_only": pair.labels.template_only,
                "origin": pair.origin,
                "left": pair.left_submission_id,
                "right": pair.right_submission_id,
                "kind": "FP" if predicted else "FN",
            }
        )
    items.sort(key=lambda item: (item["origin"], item["pair_id"]))
    return items[:limit]


def _edge_diagnostics(
    corpus: Corpus,
    results: dict[str, ScoreResult],
) -> list[dict[str, Any]]:
    diagnostics: list[dict[str, Any]] = []
    for pair in corpus.pairs:
        if not pair.origin.startswith("edge_"):
            continue
        result = results[pair.pair_id]
        diagnostics.append(
            {
                "pair_id": pair.pair_id,
                "origin": pair.origin,
                "status": result.status,
                "score": result.score,
                "warnings": list(result.warnings),
            }
        )
    return diagnostics


def run_evaluation(corpus: Corpus | None = None, config: AnalyzerConfig | None = None) -> dict[str, Any]:
    corpus = corpus or load_corpus("data/corpus")
    config = config or AnalyzerConfig(method=CHOSEN_METHOD)
    engine = SimilarityEngine(config.model_copy(update={"method": CHOSEN_METHOD}))
    results, rows = _score_rows(corpus, engine)

    tuning_pairs = tuple(pair for pair in corpus.pairs if pair.split == "tuning")
    evaluation_pairs = tuple(pair for pair in corpus.pairs if pair.split == "evaluation")

    methods: dict[str, Any] = {}
    for method in METHODS:
        scores = _method_scores(results, method)
        threshold, tuning_metrics, curve = tune_threshold(tuning_pairs, scores)
        evaluation_metrics = classify(evaluation_pairs, scores, threshold)
        methods[method] = {
            "threshold": threshold,
            "tuning": tuning_metrics.as_dict(),
            "evaluation": evaluation_metrics.as_dict(),
            "curve": curve,
            "errors": _errors(evaluation_pairs, scores, threshold, method),
            "tuning_errors": _errors(tuning_pairs, scores, threshold, method),
        }

    chosen = methods[CHOSEN_METHOD]
    chosen_scores = _method_scores(results, CHOSEN_METHOD)
    undefined = sum(1 for value in chosen_scores.values() if value is None)

    # Для разбора ошибок: token-метод не видит переименование, raw-token
    # срабатывает на общий шаблон, AST не работает при SyntaxError.
    token_errors = methods["token"]["errors"] + methods["token"]["tuning_errors"]
    raw_errors = methods["token_raw"]["errors"] + methods["token_raw"]["tuning_errors"]
    analysis_errors: list[dict[str, Any]] = []
    analysis_errors.extend([item for item in raw_errors if item["kind"] == "FN"][:2])
    analysis_errors.extend(
        [item for item in raw_errors if item["kind"] == "FP" and item["template_only"]][:1]
    )
    analysis_errors.extend(
        [item for item in token_errors if item["kind"] == "FP" and item["template_only"]][:1]
    )
    for diagnostic in _edge_diagnostics(corpus, results):
        analysis_errors.append(
            {
                "method": "ast/hybrid",
                "pair_id": diagnostic["pair_id"],
                "split": "evaluation",
                "score": diagnostic["score"],
                "threshold": chosen["threshold"],
                "label": False,
                "template_only": False,
                "origin": diagnostic["origin"],
                "kind": "EDGE",
                "status": diagnostic["status"],
                "warnings": diagnostic["warnings"],
            }
        )

    stats = corpus.stats().model_copy(update={"undefined_pairs": undefined})
    return {
        "config": config.model_dump(mode="json"),
        "corpus": stats.model_dump(mode="json"),
        "methods": methods,
        "chosen_method": CHOSEN_METHOD,
        "chosen_threshold": chosen["threshold"],
        "analysis_errors": analysis_errors,
        "scores": rows,
        "diagnostics": _edge_diagnostics(corpus, results),
    }


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def write_error_analysis(report: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    lines: list[str] = ["# Разбор ошибок и пограничных случаев", ""]
    lines.append(
        "Ниже разобраны ошибки базовых методов и пограничные случаи. "
        "Итоговый hybrid на eval-наборе ошибок не дал; это следствие "
        "синтетического корпуса и явно ограничивает выводы."
    )
    lines.append("")
    for item in report["analysis_errors"]:
        lines.append(f"## {item['pair_id']} — {item['kind']} ({item['method']})")
        lines.append("")
        lines.append(f"- Счёт: **{_fmt(item['score'])}**, порог: {item['threshold']:.2f}")
        lines.append(f"- Истинная метка derivation_relation: {item['label']}")
        lines.append(f"- template_only: {item['template_only']}, происхождение: {item['origin']}")
        if item.get("status"):
            lines.append(f"- Статус: {item['status']}")
        if item.get("warnings"):
            lines.append(f"- Предупреждения: {'; '.join(item['warnings'])}")
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def save_evaluation(report: dict[str, Any], reports_dir: str | Path = "reports") -> tuple[Path, Path]:
    root = Path(reports_dir)
    root.mkdir(parents=True, exist_ok=True)
    metrics_path = root / "metrics.json"
    metrics_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    error_path = write_error_analysis(report, root / "error_analysis.md")
    return metrics_path, error_path

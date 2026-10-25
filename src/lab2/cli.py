"""CLI лабораторной работы 2."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lab2.app import build_app
from lab2.benchmark import REPEATS, SIZES, run_benchmark
from lab2.evaluation import run_evaluation, save_evaluation
from lab2.models import AnalyzerConfig


def _config(args: argparse.Namespace) -> AnalyzerConfig:
    payload = {
        "method": args.method,
        "cache_size": args.cache_size,
        "review_threshold": args.threshold,
    }
    return AnalyzerConfig.model_validate(payload)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Анализ сходства сдач (ЛР 2, Backend)")
    parser.add_argument("--data", default="data/corpus", help="Каталог корпуса")
    parser.add_argument("--method", default="hybrid", choices=["token", "ast", "hybrid", "token_raw"])
    parser.add_argument("--threshold", type=float, default=0.55)
    parser.add_argument("--cache-size", type=int, default=256)
    subparsers = parser.add_subparsers(dest="command", required=True)

    corpus = subparsers.add_parser("corpus", help="Показать статистику корпуса")
    corpus.set_defaults(func=_corpus)

    compare = subparsers.add_parser("compare", help="Top-k кандидатов для сдачи")
    compare.add_argument("--submission", required=True)
    compare.add_argument("--top-k", type=int, default=5)
    compare.add_argument("--mode", choices=["full", "indexed"], default="indexed")
    compare.add_argument("--include-same-student", action="store_true")
    compare.set_defaults(func=_compare)

    evaluate = subparsers.add_parser("evaluate", help="Порог, метрики и разбор ошибок")
    evaluate.add_argument("--reports", default="reports")
    evaluate.set_defaults(func=_evaluate)

    benchmark = subparsers.add_parser("benchmark", help="Профилирование и full scan vs index")
    benchmark.add_argument("--sizes", default=",".join(str(size) for size in SIZES))
    benchmark.add_argument("--repeats", type=int, default=REPEATS)
    benchmark.add_argument("--reports", default="reports")
    benchmark.set_defaults(func=_benchmark)

    index = subparsers.add_parser("index", help="Статистика индекса")
    index.set_defaults(func=_index)
    return parser


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _corpus(args: argparse.Namespace) -> int:
    app = build_app(args.data, _config(args))
    _print(app.corpus.stats().model_dump(mode="json"))
    return 0


def _compare(args: argparse.Namespace) -> int:
    app = build_app(args.data, _config(args))
    result = app.service.compare(
        args.submission,
        top_k=args.top_k,
        mode=args.mode,
        include_same_student=args.include_same_student,
    )
    _print(result.model_dump(mode="json"))
    return 0


def _evaluate(args: argparse.Namespace) -> int:
    report = run_evaluation(config=_config(args))
    metrics_path, error_path = save_evaluation(report, args.reports)
    summary = {
        "chosen_method": report["chosen_method"],
        "chosen_threshold": report["chosen_threshold"],
        "evaluation": report["methods"][report["chosen_method"]]["evaluation"],
        "metrics": str(metrics_path),
        "error_analysis": str(error_path),
    }
    _print(summary)
    return 0


def _benchmark(args: argparse.Namespace) -> int:
    sizes = tuple(int(item.strip()) for item in args.sizes.split(",") if item.strip())
    report = run_benchmark(sizes=sizes, repeats=args.repeats, report_dir=args.reports)
    summary = {
        "pipeline": report["pipeline"],
        "index_experiment": report["index_experiment"],
    }
    _print(summary)
    return 0


def _index(args: argparse.Namespace) -> int:
    app = build_app(args.data, _config(args))
    _print(app.service.ensure_index())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

"""Измерения ЛР 3: последовательно vs потоки vs процессы.

Модель нагрузки фиксирована: 20 заданий, 3 повтора, seed 20261203.
I/O-подобная нагрузка — управляемая задержка 50 мс на задание;
CPU-нагрузка — детерминированный перебор простых чисел.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from lab1.models import AnalysisContext, Assignment, Submission

from lab3.adapters import ControlledAnalyzer

SEED = 20261203
JOBS = 20
REPEATS = 3
DELAY = 0.05
CPU_LIMIT = 2000
CONCURRENCY = 3


def cpu_work(limit: int) -> int:
    count = 0
    for number in range(2, limit + 1):
        divisor = 2
        while divisor * divisor <= number:
            if number % divisor == 0:
                break
            divisor += 1
        else:
            count += 1
    return count


def _submission(index: int) -> Submission:
    return Submission(
        submission_id=f"bench-{index}",
        student_id=f"student-{index}",
        assignment_id="bench",
        submitted_at=time.strftime("2026-12-03T00:00:00+00:00"),
        text="",
        code=f"x = {index}\n",
        ai_used=False,
        ai_declaration=None,
        content_hash=f"bench-hash-{index}",
    )


_CONTEXT = AnalysisContext(assignment=Assignment("bench"), metadata={})


def _measure_io(mode: str) -> tuple[float, int]:
    analyzer = ControlledAnalyzer()
    for index in range(JOBS):
        analyzer.configure(f"bench-{index}", delay=DELAY)

    started = time.perf_counter()
    errors = 0
    if mode == "sequential":
        for index in range(JOBS):
            try:
                analyzer.analyze(_submission(index), _CONTEXT)
            except Exception:  # noqa: BLE001
                errors += 1
    else:
        with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
            futures = [
                pool.submit(analyzer.analyze, _submission(index), _CONTEXT)
                for index in range(JOBS)
            ]
            for future in futures:
                try:
                    future.result()
                except Exception:  # noqa: BLE001
                    errors += 1
    return time.perf_counter() - started, errors


def _measure_cpu(mode: str) -> tuple[float, int]:
    started = time.perf_counter()
    errors = 0
    if mode == "sequential":
        for _ in range(JOBS):
            cpu_work(CPU_LIMIT)
    else:
        executor_class = ThreadPoolExecutor if mode == "threads" else ProcessPoolExecutor
        with executor_class(max_workers=CONCURRENCY) as pool:
            futures = [pool.submit(cpu_work, CPU_LIMIT) for _ in range(JOBS)]
            for future in futures:
                try:
                    future.result()
                except Exception:  # noqa: BLE001
                    errors += 1
    return time.perf_counter() - started, errors


def _summarize(workload: str, mode: str, runner) -> dict[str, object]:
    runs: list[dict[str, object]] = []
    for _ in range(REPEATS):
        elapsed, errors = runner(mode)
        runs.append(
            {
                "wall_seconds": round(elapsed, 4),
                "throughput_jobs_per_second": round(JOBS / elapsed, 2),
                "errors": errors,
            }
        )
    times = [float(run["wall_seconds"]) for run in runs]
    return {
        "workload": workload,
        "mode": mode,
        "runs": runs,
        "median_seconds": round(statistics.median(times), 4),
        "mean_seconds": round(statistics.fmean(times), 4),
        "throughput_jobs_per_second": round(JOBS / statistics.median(times), 2),
        "errors": sum(int(run["errors"]) for run in runs),
    }


def run_benchmark(reports_dir: str | Path = "reports") -> dict[str, object]:
    results = [
        _summarize("io_delay_50ms", "sequential", _measure_io),
        _summarize("io_delay_50ms", "threads", _measure_io),
        _summarize("cpu_primes", "sequential", _measure_cpu),
        _summarize("cpu_primes", "threads", _measure_cpu),
        _summarize("cpu_primes", "processes", _measure_cpu),
    ]
    payload = {
        "meta": {
            "seed": SEED,
            "jobs": JOBS,
            "repeats": REPEATS,
            "concurrency": CONCURRENCY,
            "io_delay_seconds": DELAY,
            "cpu_limit": CPU_LIMIT,
            "load_model": (
                "20 независимых заданий; I/O — управляемая задержка 50 мс; "
                "CPU — детерминированный перебор простых чисел до 2000"
            ),
            "python": "3.13",
        },
        "results": results,
        "chosen_mode": "threads",
        "choice_reason": (
            "Для сервисных анализаторов ЛР 1 преобладает короткая CPU-работа и "
            "I/O адаптера: потоки дают выигрыш без IPC и pickling. Для тяжёлого "
            "CPU-перебора процессы обходят GIL; это отдельный режим бенчмарка."
        ),
    }
    destination = Path(reports_dir) / "lab3-benchmark.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), ensure_ascii=False, indent=2))

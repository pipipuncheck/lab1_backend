"""Эксперименты ЛР 4: сценарии отказов, восстановление и сводка.

Запуск: python scripts/lab4_experiments.py
Результат: reports/lab4-experiments.json
"""

from __future__ import annotations

import asyncio
import json
import logging
import selectors
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lab1.models import AnalysisContext, AnalysisReport, Assignment, Evidence, Submission  # noqa: E402
from lab3.errors import PermanentAnalyzerError, TransientAnalyzerError  # noqa: E402
from lab3.models import AnalysisRequest, JobStatus, Principal  # noqa: E402
from lab4.app import build_service  # noqa: E402
from lab4.persistence import Lab4InMemoryStore  # noqa: E402
from lab4.retry import RetryPolicy  # noqa: E402

PRINCIPAL = Principal(role="teacher", subject_id="experiment", assignment_id="exp")
CONTEXT = AnalysisContext(assignment=Assignment("exp"), metadata={})
BASE_TIME = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)


def submission(index: int) -> Submission:
    return Submission(
        submission_id=f"exp-sub-{index}",
        student_id=f"student-{index}",
        assignment_id="exp",
        submitted_at=BASE_TIME,
        text="",
        code=f"x = {index}\n",
        ai_used=False,
        ai_declaration=None,
        content_hash=f"exp-hash-{index}",
    )


class FlakyAnalyzer:
    analyzer_id = "flaky"
    analyzer_version = "1.0.0"

    def __init__(self, fail_times: int, error_type=TransientAnalyzerError) -> None:
        self.fail_times = fail_times
        self.error_type = error_type
        self.calls = 0
        self._lock = threading.Lock()

    def analyze(self, item: Submission, context: AnalysisContext) -> AnalysisReport:
        with self._lock:
            self.calls += 1
            call = self.calls
        if call <= self.fail_times:
            raise self.error_type("временная недоступность")
        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=("ok",),
            evidence=(Evidence(1, 1, "строка"),),
        )


class MixAnalyzer:
    """Каждая пятая сдача падает один раз, затем успешно повторяется."""

    analyzer_id = "mix"
    analyzer_version = "1.0.0"

    def __init__(self, fail_every: int = 5) -> None:
        self.fail_every = fail_every
        self.calls: dict[str, int] = {}
        self._lock = threading.Lock()

    def analyze(self, item: Submission, context: AnalysisContext) -> AnalysisReport:
        with self._lock:
            self.calls[item.submission_id] = self.calls.get(item.submission_id, 0) + 1
            call = self.calls[item.submission_id]
        index = int(item.submission_id.rsplit("-", 1)[-1])
        if call == 1 and index % self.fail_every == 0:
            raise TransientAnalyzerError("временная недоступность")
        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=("ok",),
        )


async def _setup(analyzer, *, max_attempts=3, timeout=1.0, queue_limit=8, fake_delays=True):
    delays: list[float] = []

    async def fake_sleep(value: float) -> None:
        delays.append(value)

    policy = RetryPolicy(
        max_attempts=max_attempts,
        base_delay=0.02,
        max_delay=0.2,
        jitter_ratio=0.2,
        seed=20261210,
        retry_on_timeout=True,
    )
    store = Lab4InMemoryStore()
    service = build_service(
        store,
        {analyzer.analyzer_id: analyzer},
        retry_policy=policy,
        sleep=fake_sleep if fake_delays else None,
        timeout_seconds=timeout,
        queue_limit=queue_limit,
    )
    return service, store, delays


async def _submit(service, store, item, key: str):
    await store.add_submission(item)
    job, _ = await service.submit(
        item.submission_id,
        AnalysisRequest(idempotency_key=key, analyzer_id="flaky" if "flaky" in service._analyzers else "mix", config_hash="cfg"),
        PRINCIPAL,
    )
    await service.executor.wait(job.job_id)
    return job, await store.get_job(job.job_id), await store.list_attempts(job.job_id)


async def scenario_transient_success() -> dict[str, object]:
    analyzer = FlakyAnalyzer(fail_times=2)
    service, store, delays = await _setup(analyzer)
    job, final, attempts = await _submit(service, store, submission(1), "sc-1")
    reports = await store.list_reports("exp-sub-1")
    result = {
        "status": final.status.value,
        "calls": analyzer.calls,
        "attempts": [attempt.status for attempt in attempts],
        "delays_ms": [round(value * 1000, 2) for value in delays],
        "canonical_reports": len(reports),
    }
    await service.executor.stop()
    return result


async def scenario_retry_exhausted() -> dict[str, object]:
    analyzer = FlakyAnalyzer(fail_times=10)
    service, store, delays = await _setup(analyzer, max_attempts=3)
    _job, final, attempts = await _submit(service, store, submission(2), "sc-2")
    result = {
        "status": final.status.value,
        "error_code": final.error_code,
        "calls": analyzer.calls,
        "attempts": [attempt.status for attempt in attempts],
        "delays_ms": [round(value * 1000, 2) for value in delays],
    }
    await service.executor.stop()
    return result


async def scenario_permanent() -> dict[str, object]:
    analyzer = FlakyAnalyzer(fail_times=10, error_type=PermanentAnalyzerError)
    service, store, delays = await _setup(analyzer)
    _job, final, attempts = await _submit(service, store, submission(3), "sc-3")
    result = {
        "status": final.status.value,
        "error_code": final.error_code,
        "calls": analyzer.calls,
        "attempts": [attempt.status for attempt in attempts],
        "delays_ms": delays,
    }
    await service.executor.stop()
    return result


async def scenario_crash_before_save() -> dict[str, object]:
    analyzer = FlakyAnalyzer(fail_times=0)
    service, store, _delays = await _setup(analyzer)
    await store.add_submission(submission(4))
    store.fail_next_report_write = True
    job, _ = await service.submit(
        "exp-sub-4",
        AnalysisRequest(idempotency_key="sc-4", analyzer_id="flaky", config_hash="cfg"),
        PRINCIPAL,
    )
    await service.executor.wait(job.job_id)
    after_crash = await store.get_job(job.job_id)
    reports_before = len(await store.list_reports("exp-sub-4"))
    recovery = await service.startup_recover()
    await service.executor.wait(job.job_id)
    final = await store.get_job(job.job_id)
    attempts = await store.list_attempts(job.job_id)
    result = {
        "after_crash_status": after_crash.status.value,
        "reports_before_recovery": reports_before,
        "recovery": recovery.as_dict(),
        "final_status": final.status.value,
        "canonical_reports": len(await store.list_reports("exp-sub-4")),
        "attempts": [
            {"no": item.attempt_no, "status": item.status, "error": item.error_code}
            for item in attempts
        ],
    }
    await service.executor.stop()
    return result


async def scenario_crash_after_save() -> dict[str, object]:
    analyzer = FlakyAnalyzer(fail_times=0)
    service, store, _delays = await _setup(analyzer)
    job, final, _attempts = await _submit(service, store, submission(5), "sc-5")
    reports = await store.list_reports("exp-sub-5")
    now = datetime.now(timezone.utc)
    await store.complete_success(
        job.job_id, reports[0].payload, reports[0].analyzer_version, now
    )
    recovery = await service.startup_recover()
    result = {
        "status": final.status.value,
        "reports_after_repeat_write": len(await store.list_reports("exp-sub-5")),
        "recovery_scanned": recovery.scanned,
    }
    await service.executor.stop()
    return result


async def scenario_readiness() -> dict[str, object]:
    analyzer = FlakyAnalyzer(fail_times=0)
    service, store, _delays = await _setup(analyzer)
    ready_before = await service.is_ready()
    store.available = False
    ready_after = await service.is_ready()
    await service.executor.stop()
    return {
        "before": {"ready": ready_before[0], "reason": ready_before[1]},
        "database_down": {"ready": ready_after[0], "reason": ready_after[1]},
    }


async def scenario_throughput() -> dict[str, object]:
    analyzer = MixAnalyzer(fail_every=5)
    service, store, _delays = await _setup(
        analyzer, queue_limit=50, fake_delays=False
    )
    items = [submission(index) for index in range(1, 51)]
    for item in items:
        await store.add_submission(item)

    started = time.perf_counter()
    job_ids = []
    for index, item in enumerate(items, start=1):
        job, _ = await service.submit(
            item.submission_id,
            AnalysisRequest(
                idempotency_key=f"load-{index}", analyzer_id="mix", config_hash="cfg"
            ),
            PRINCIPAL,
        )
        job_ids.append(job.job_id)
    outcomes = [await service.executor.wait(job_id) for job_id in job_ids]
    elapsed = time.perf_counter() - started
    summary = await service.summary()
    result = {
        "jobs": len(items),
        "elapsed_seconds": round(elapsed, 4),
        "throughput_jobs_per_second": round(len(items) / elapsed, 2),
        "succeeded": sum(1 for outcome in outcomes if outcome.status == JobStatus.SUCCEEDED),
        "failed": sum(1 for outcome in outcomes if outcome.status == JobStatus.FAILED),
        "summary": summary,
    }
    await service.executor.stop()
    return result


async def run() -> dict[str, object]:
    scenarios = {
        "transient_then_success": await scenario_transient_success(),
        "retry_exhausted": await scenario_retry_exhausted(),
        "permanent_error": await scenario_permanent(),
        "crash_before_save": await scenario_crash_before_save(),
        "crash_after_save": await scenario_crash_after_save(),
        "readiness": await scenario_readiness(),
        "throughput_50_jobs": await scenario_throughput(),
    }
    return {
        "meta": {
            "lab": "4",
            "policy": RetryPolicy(
                max_attempts=3,
                base_delay=0.02,
                max_delay=0.2,
                jitter_ratio=0.2,
                seed=20261210,
            ).describe(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
        "scenarios": scenarios,
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    logging.getLogger("lab4.events").setLevel(logging.CRITICAL)
    loop_factory = lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    payload = asyncio.run(run(), loop_factory=loop_factory)
    destination = ROOT / "reports" / "lab4-experiments.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

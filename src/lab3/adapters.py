"""Адаптеры синхронных анализаторов и управляемый тестовый адаптер."""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass

from lab1.analyzers import Analyzer
from lab1.models import AnalysisContext, AnalysisReport, Evidence, Submission

from lab3.errors import PermanentAnalyzerError, TransientAnalyzerError
from lab3.executor import cancellation_requested


class Lab1AnalyzerAdapter:
    """Тонкая обёртка контракта ЛР 1 под исполнитель ЛР 3."""

    def __init__(self, analyzer: Analyzer) -> None:
        self._analyzer = analyzer
        self.analyzer_id = analyzer.analyzer_id
        self.analyzer_version = analyzer.analyzer_version

    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        return self._analyzer.analyze(submission, context)


@dataclass
class ControlledBehavior:
    delay: float = 0.0
    error: str | None = None
    error_kind: str = "runtime"
    wait_for_release: bool = False
    hang_seconds: float = 0.0
    ignore_cancel: bool = False


class ControlledAnalyzer:
    """Адаптер с управляемыми задержкой, ошибкой, барьером и зависанием.

    Поведение задаётся по submission_id. Для детерминированных тестов
    используйте release-событие, а не случайные sleep.
    """

    analyzer_id = "controlled"
    analyzer_version = "1.0.0"

    def __init__(self) -> None:
        self._behaviors: dict[str, ControlledBehavior] = {}
        self._lock = threading.Lock()
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls: list[str] = []
        self.finished: list[str] = []

    def configure(self, submission_id: str, **kwargs: object) -> None:
        self._behaviors[submission_id] = ControlledBehavior(**kwargs)  # type: ignore[arg-type]

    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        behavior = self._behaviors.get(submission.submission_id, ControlledBehavior())
        with self._lock:
            self.calls.append(submission.submission_id)
        self.started.set()

        def cancelled() -> bool:
            return (not behavior.ignore_cancel) and cancellation_requested()

        # Дробная задержка: отмена проверяется на каждом шаге.
        remaining = behavior.delay
        while remaining > 0 and not cancelled():
            step = min(0.01, remaining)
            time.sleep(step)
            remaining -= step

        if not cancelled() and behavior.wait_for_release:
            while not self.release.is_set() and not cancelled():
                time.sleep(0.005)

        if not cancelled() and behavior.hang_seconds:
            deadline = time.monotonic() + behavior.hang_seconds
            while time.monotonic() < deadline and not cancelled():
                time.sleep(0.005)

        with self._lock:
            self.finished.append(submission.submission_id)
        if cancelled():
            # Cooperative cancellation: поток завершается без orphan-работы.
            raise asyncio.CancelledError()  # type: ignore[name-defined]
        if behavior.error:
            if behavior.error_kind == "transient":
                raise TransientAnalyzerError(behavior.error)
            if behavior.error_kind == "permanent":
                raise PermanentAnalyzerError(behavior.error)
            raise RuntimeError(behavior.error)

        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=("Управляемый адаптер завершил анализ.",),
            score=1.0,
            evidence=(Evidence(1, max(1, len(submission.code.splitlines())), "Весь код"),),
        )

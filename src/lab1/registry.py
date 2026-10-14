"""Реестр фабрик анализаторов и центральный сервис анализа."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from lab1.analyzers import Analyzer
from lab1.models import AnalysisContext, AnalysisReport, Submission


AnalyzerFactory = Callable[[], Analyzer]


class AnalyzerRegistry:
    def __init__(self, factories: Mapping[str, AnalyzerFactory] | None = None) -> None:
        self._factories: dict[str, AnalyzerFactory] = dict(factories or {})

    def register(self, analyzer_id: str, factory: AnalyzerFactory) -> None:
        if not analyzer_id.strip():
            raise ValueError("analyzer_id не должен быть пустым")
        self._factories[analyzer_id] = factory

    def create(self, analyzer_id: str) -> Analyzer:
        try:
            factory = self._factories[analyzer_id]
        except KeyError as exc:
            raise KeyError(f"Неизвестный анализатор: {analyzer_id}") from exc
        return factory()


class AnalysisService:
    def __init__(self, registry: AnalyzerRegistry) -> None:
        self._registry = registry

    def analyze(
        self, analyzer_id: str, submission: Submission, context: AnalysisContext
    ) -> AnalysisReport:
        analyzer = self._registry.create(analyzer_id)
        return analyzer.analyze(submission, context)

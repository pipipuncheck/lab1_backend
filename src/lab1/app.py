"""Сборка зависимостей приложения."""

from lab1.analyzers import LengthAnalyzer, TemplateAnalyzer
from lab1.ingestion import SubmissionIngestionService
from lab1.registry import AnalysisService, AnalyzerRegistry
from lab1.repository import InMemorySubmissionRepository


def build_services() -> tuple[SubmissionIngestionService, AnalysisService]:
    repository = InMemorySubmissionRepository()
    ingestion = SubmissionIngestionService(repository)
    registry = AnalyzerRegistry()
    registry.register("length", LengthAnalyzer)
    registry.register("template", TemplateAnalyzer)
    analysis = AnalysisService(registry)
    return ingestion, analysis

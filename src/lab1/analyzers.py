"""Базовый контракт и детерминированные анализаторы."""

from __future__ import annotations

from typing import Protocol

from lab1.models import AnalysisContext, AnalysisReport, Evidence, Submission


class Analyzer(Protocol):
    analyzer_id: str
    analyzer_version: str

    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        ...


def _nonempty_line_numbers(value: str) -> list[int]:
    return [i for i, line in enumerate(value.splitlines(), start=1) if line.strip()]


class LengthAnalyzer:
    analyzer_id = "length"
    analyzer_version = "1.0.0"

    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        text_lines = _nonempty_line_numbers(submission.text)
        code_lines = _nonempty_line_numbers(submission.code)
        feedback = (
            f"Непустых строк текста: {len(text_lines)}.",
            f"Непустых строк кода: {len(code_lines)}.",
        )
        evidence: list[Evidence] = []
        if text_lines:
            evidence.append(Evidence(min(text_lines), max(text_lines), "Диапазон строк текста"))
        if code_lines:
            evidence.append(Evidence(min(code_lines), max(code_lines), "Диапазон строк кода"))
        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=feedback,
            score=None,
            evidence=tuple(evidence),
        )


class TemplateAnalyzer:
    analyzer_id = "template"
    analyzer_version = "1.0.0"

    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        source_lines = submission.text.splitlines()
        source_lines.extend(submission.code.splitlines())
        allowed = set(context.assignment.allowed_templates)
        matches = [
            (index, line)
            for index, line in enumerate(source_lines, start=1)
            if line in allowed
        ]
        evidence = tuple(
            Evidence(index, index, f"Найдено разрешённое совпадение: {line!r}")
            for index, line in matches
        )
        feedback = (
            f"Найдено точных совпадений с разрешённым шаблоном: {len(matches)}.",
            "Совпадение с перечисленным разрешённым шаблоном само по себе не считается нарушением.",
        )
        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=feedback,
            similarity=(1.0 if matches else 0.0),
            evidence=evidence,
        )

from dataclasses import FrozenInstanceError
import pytest

from lab1.analyzers import LengthAnalyzer, TemplateAnalyzer
from lab1.models import AnalysisContext, Assignment
from lab1.parser import parse_submission_line


def context(templates=()):
    return AnalysisContext(Assignment("assignment-001", allowed_templates=tuple(templates)), {})


def test_length_analyzer_counts_nonempty_lines(valid_line):
    submission = parse_submission_line(valid_line)
    report = LengthAnalyzer().analyze(submission, context())
    assert report.analyzer_id == "length"
    assert report.analyzer_version
    assert report.score is None
    assert "Непустых строк текста: 2." in report.rubric_feedback
    assert "Непустых строк кода: 1." in report.rubric_feedback


def test_template_analyzer_reports_allowed_match(valid_record):
    valid_record["text"] = "hello\nordinary line"
    submission = parse_submission_line(__import__("json").dumps(valid_record))
    report = TemplateAnalyzer().analyze(submission, context(["hello"]))
    assert report.similarity == 1.0
    assert report.evidence[0].line_start == 1
    assert any("разрешён" in item for item in report.rubric_feedback)


def test_template_analyzer_no_match(valid_line):
    report = TemplateAnalyzer().analyze(parse_submission_line(valid_line), context(["absent"]))
    assert report.similarity == 0.0
    assert report.evidence == ()


def test_submission_is_immutable(valid_line):
    submission = parse_submission_line(valid_line)
    with pytest.raises(FrozenInstanceError):
        submission.text = "changed"

from datetime import datetime, timezone

import pytest

from lab1.models import Assignment, Submission
from lab2.features import build_ast_features, build_token_features
from lab2.models import AnalyzerConfig
from lab2.similarity import SimilarityEngine


def _submission(submission_id: str, code: str, assignment_id: str = "stats-basic") -> Submission:
    return Submission(
        submission_id=submission_id,
        student_id=f"student-{submission_id}",
        assignment_id=assignment_id,
        submitted_at=datetime.now(timezone.utc),
        text="",
        code=code,
        ai_used=False,
        ai_declaration=None,
        content_hash=f"hash-{submission_id}-{hash(code)}",
        family_id="test",
        version=1,
    )


def _pair(corpus, pair_id):
    pair = next(item for item in corpus.pairs if item.pair_id == pair_id)
    left = corpus.submission(pair.left_submission_id)
    right = corpus.submission(pair.right_submission_id)
    return pair, left, right


def test_exact_copy_has_score_one(corpus):
    assignment = corpus.assignments["stats-basic"]
    left = corpus.submission("f01-base")
    right = corpus.submission("f01-copy")
    result = SimilarityEngine(AnalyzerConfig(method="hybrid")).score(left, right, assignment)
    assert result.score == 1.0
    assert result.token_score == 1.0
    assert result.ast_score == 1.0


def test_renamed_version_keeps_ast_and_loses_token_overlap(corpus):
    pair, left, right = _pair(corpus, "pair-002")
    assignment = corpus.assignments[left.assignment_id]
    result = SimilarityEngine(AnalyzerConfig(method="hybrid")).score(left, right, assignment)
    assert pair.labels.derivation_relation is True
    assert result.token_score is not None and result.token_score < 0.45
    assert result.ast_score == 1.0
    assert result.score is not None and result.score > result.token_score


def test_template_overlap_is_reported_separately(corpus):
    pair, left, right = _pair(corpus, "pair-031")
    assignment = corpus.assignments[left.assignment_id]
    result = SimilarityEngine(AnalyzerConfig(method="hybrid")).score(left, right, assignment)
    assert pair.labels.template_only is True
    assert result.raw_score is not None
    assert result.score is not None
    assert result.raw_score > result.score
    assert result.template_share > 0.5


def test_empty_submission_is_insufficient_data(corpus):
    pair, left, right = _pair(corpus, "pair-043")
    assignment = corpus.assignments[left.assignment_id]
    result = SimilarityEngine(AnalyzerConfig(method="hybrid")).score(left, right, assignment)
    assert result.score is None
    assert result.status == "insufficient_data"


def test_syntax_error_uses_token_fallback(corpus):
    pair, left, right = _pair(corpus, "pair-044")
    assignment = corpus.assignments[left.assignment_id]
    result = SimilarityEngine(AnalyzerConfig(method="hybrid")).score(left, right, assignment)
    assert result.ast_score is None
    assert result.token_score is not None
    assert result.status == "degraded"
    assert any("SyntaxError" in warning for warning in result.warnings)


def test_comments_do_not_change_token_features():
    assignment = Assignment("a", template_code="")
    first = "x = 1  # один\nprint(x)\n"
    second = "# другой комментарий\nx = 1\nprint(x)\n"
    left = build_token_features(first, assignment)
    right = build_token_features(second, assignment)
    assert left.raw_grams == right.raw_grams


def test_evidence_ranges_are_valid(corpus):
    pair, left, right = _pair(corpus, "pair-002")
    assignment = corpus.assignments[left.assignment_id]
    result = SimilarityEngine(AnalyzerConfig(method="hybrid")).score(left, right, assignment)
    for item in (*result.evidence.left_ranges, *result.evidence.right_ranges):
        assert item.start_line >= 1
        assert item.end_line >= item.start_line


def test_ast_ignores_identifier_names():
    assignment = Assignment("a", template_code="")
    first = "def f(x):\n    return x + 1\n"
    second = "def g(y):\n    return y + 1\n"
    left = build_ast_features(first, assignment)
    right = build_ast_features(second, assignment)
    assert left.status == "ok"
    assert right.status == "ok"
    assert left.grams == right.grams


def test_engine_rejects_different_assignments(corpus):
    assignment = corpus.assignments["stats-basic"]
    left = corpus.submission("f01-base")
    right = corpus.submission("f05-base")
    with pytest.raises(ValueError):
        SimilarityEngine(AnalyzerConfig()).score(left, right, assignment)


def test_engine_rejects_self_match(corpus):
    assignment = corpus.assignments["stats-basic"]
    left = corpus.submission("f01-base")
    with pytest.raises(ValueError):
        SimilarityEngine(AnalyzerConfig()).score(left, left, assignment)

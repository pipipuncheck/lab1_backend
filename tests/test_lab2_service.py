from datetime import datetime, timezone

import pytest

from lab1.models import Submission


def _new_submission(service, submission_id: str, code: str = "x = 1\nprint(x)\n") -> Submission:
    submission = Submission(
        submission_id=submission_id,
        student_id=f"student-{submission_id}",
        assignment_id="stats-basic",
        submitted_at=datetime.now(timezone.utc),
        text="",
        code=code,
        ai_used=False,
        ai_declaration=None,
        content_hash=f"hash-{submission_id}",
        family_id="f-new",
        version=1,
    )
    service.repository.add_idempotently(submission)
    return submission


def test_top_k_excludes_self_and_is_sorted(service):
    result = service.compare("f01-base", top_k=3)
    ids = [item.submission_id for item in result.candidates]
    assert "f01-base" not in ids
    assert len(ids) <= 3
    scores = [item.score for item in result.candidates]
    assert scores == sorted(scores, reverse=True)
    assert all(item.review_required for item in result.candidates if item.score and item.score >= 0.55)


def test_assignment_filter_is_applied(service, corpus):
    result = service.compare("f01-base", top_k=10)
    for candidate in result.candidates:
        assert corpus.submission(candidate.submission_id).assignment_id == "stats-basic"


def test_same_student_version_is_separate(service):
    result = service.compare("f01-base", top_k=10)
    assert "f01-base-v2" in result.same_student_versions
    assert "f01-base-v2" not in {item.submission_id for item in result.candidates}


def test_full_and_indexed_agree_on_first_candidate(service):
    full = service.compare("f01-base", top_k=3, mode="full")
    indexed = service.compare("f01-base", top_k=3, mode="indexed")
    assert full.candidates[0].submission_id == indexed.candidates[0].submission_id
    assert full.candidates[0].score == indexed.candidates[0].score


def test_full_scan_reports_number_of_comparisons(service, corpus):
    result = service.compare("f01-base", top_k=5, mode="full")
    expected = len(corpus.repository.list_by_assignment("stats-basic")) - 2  # self + same student
    assert result.comparisons == expected


def test_cache_is_used(service):
    first = service.compare("f01-base", top_k=3)
    second = service.compare("f01-base", top_k=3)
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert service.cache.stats.hits >= 1


def test_cache_is_invalidated_by_index_update(service):
    service.ensure_index("stats-basic")
    service.compare("f01-base", top_k=3)
    new = _new_submission(service, "f-new")
    service.add_submission_to_index(new)
    result = service.compare("f01-base", top_k=3)
    assert service.cache.stats.stale >= 1
    assert result.index_version >= 2


def test_unknown_submission_raises(service):
    with pytest.raises(KeyError):
        service.compare("missing")


def test_evidence_points_to_source_ranges(service):
    result = service.compare("f01-base", top_k=1)
    evidence = result.candidates[0].evidence
    assert evidence.left_ranges
    assert evidence.right_ranges
    assert all(item.start_line >= 1 for item in evidence.left_ranges)

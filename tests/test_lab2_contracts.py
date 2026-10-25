from lab1.models import Assignment
from lab2.tokenize import tokenize_code


def test_corpus_has_required_volume(corpus):
    stats = corpus.stats()
    assert stats.submissions >= 30
    assert stats.pairs >= 40
    assert stats.assignments == 3
    assert stats.template_pairs >= 5


def test_every_pair_has_two_students_and_same_assignment(corpus):
    for pair in corpus.pairs:
        left = corpus.submission(pair.left_submission_id)
        right = corpus.submission(pair.right_submission_id)
        assert left.student_id != right.student_id
        assert left.assignment_id == right.assignment_id == pair.assignment_id


def test_families_do_not_leak_between_splits(corpus):
    tuning = set()
    evaluation = set()
    for pair in corpus.pairs:
        left = corpus.submission(pair.left_submission_id)
        right = corpus.submission(pair.right_submission_id)
        target = tuning if pair.split == "tuning" else evaluation
        target.update(item.family_id for item in (left, right) if item.family_id)
    assert not tuning & evaluation


def test_provenance_parent_exists(corpus):
    for submission in corpus.repository.list_all():
        if submission.provenance and submission.provenance.parent_submission_id:
            assert corpus.repository.get(submission.provenance.parent_submission_id) is not None
            assert submission.family_id is not None


def test_template_lines_are_marked(corpus):
    base = corpus.submission("f01-base")
    assignment = corpus.assignments[base.assignment_id]
    tokenization = tokenize_code(base.code, assignment)
    assert tokenization.template_lines
    assert any(line == 4 for line in tokenization.template_lines)


def test_assignment_without_template_does_not_hide_logic():
    assignment = Assignment("a", template_code="", template_version="0")
    tokenization = tokenize_code("def main():\n    return 1 + 2\n", assignment)
    assert tokenization.template_lines == frozenset()
    assert tokenization.core_tokens

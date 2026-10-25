from lab2.evaluation import classify, run_evaluation, tune_threshold
from lab2.models import PairLabels, PairRecord


def _pair(pair_id: str, label: bool, split: str = "evaluation") -> PairRecord:
    return PairRecord(
        pair_id=pair_id,
        assignment_id="a",
        left_submission_id=f"{pair_id}-l",
        right_submission_id=f"{pair_id}-r",
        split=split,
        labels=PairLabels(derivation_relation=label),
    )


def test_metrics_math():
    pairs = (_pair("1", True), _pair("2", True), _pair("3", False), _pair("4", False))
    metrics = classify(pairs, {"1": 0.9, "2": 0.2, "3": 0.8, "4": 0.1}, 0.5)
    assert (metrics.tp, metrics.fp, metrics.tn, metrics.fn) == (1, 1, 1, 1)
    assert metrics.precision == 0.5
    assert metrics.recall == 0.5
    assert metrics.f1 == 0.5


def test_undefined_is_counted_separately():
    pairs = (_pair("1", True),)
    metrics = classify(pairs, {"1": None}, 0.5)
    assert metrics.undefined == 1
    assert metrics.fn == 1


def test_threshold_tuning_separates_clear_scores():
    pairs = tuple(_pair(str(index), index < 2, "tuning") for index in range(4))
    scores = {"0": 0.9, "1": 0.8, "2": 0.1, "3": 0.2}
    threshold, metrics, curve = tune_threshold(pairs, scores)
    assert 0.2 < threshold <= 0.8
    assert metrics.f1 == 1.0
    assert len(curve) == 101


def test_evaluation_report_has_required_sections(corpus):
    report = run_evaluation(corpus)
    assert report["corpus"]["submissions"] >= 30
    assert report["corpus"]["pairs"] >= 40
    assert report["corpus"]["undefined_pairs"] == 1
    assert report["chosen_method"] == "hybrid"
    assert 0.0 <= report["chosen_threshold"] <= 1.0
    assert set(report["methods"]) == {"token", "ast", "hybrid", "token_raw"}
    assert len(report["analysis_errors"]) >= 3
    assert report["methods"]["hybrid"]["evaluation"]["f1"] >= 0.9

from lab2.index import TokenIndex


def _grams(*values: str):
    return frozenset((value,) for value in values)


def test_add_remove_update_versions():
    index = TokenIndex("a")
    index.add("one", _grams("x", "y"))
    assert index.version == 1
    assert len(index) == 1
    index.add("two", _grams("y", "z"))
    assert index.version == 2
    index.update("one", _grams("q"))
    assert index.version == 4
    assert index.candidates(_grams("q")).ids == ("one",)
    index.remove("two")
    assert index.version == 5
    assert index.stats()["postings"] == 1


def test_candidates_are_ranked_by_shared_grams():
    index = TokenIndex("a")
    index.add("one", _grams("a", "b", "c"))
    index.add("two", _grams("a", "b"))
    index.add("three", _grams("z"))
    selection = index.candidates(_grams("a", "b", "c"), min_shared=1)
    assert "one" in selection.ids
    assert "two" in selection.ids
    assert "three" not in selection.ids


def test_fallback_returns_all_documents():
    index = TokenIndex("a")
    index.add("one", _grams("a"))
    index.add("two", _grams("b"))
    selection = index.candidates(_grams("missing"))
    assert selection.fallback is True
    assert set(selection.ids) == {"one", "two"}


def test_rare_gram_filter_reduces_candidates():
    index = TokenIndex("a")
    for number in range(10):
        index.add(f"doc-{number}", _grams("common", f"rare-{number}"))
    selection = index.candidates(_grams("common", "rare-3"), max_df_ratio=0.2)
    assert selection.ids == ("doc-3",)


def test_fingerprint_is_stable_for_same_content():
    first = TokenIndex("a")
    second = TokenIndex("a")
    first.add("one", _grams("x", "y"))
    second.add("one", _grams("x", "y"))
    assert first.fingerprint() == second.fingerprint()

from lab2.cache import CacheKey, ComparisonCache
from lab2.models import ComparisonResult


def _result(target: str = "a") -> ComparisonResult:
    return ComparisonResult(
        target_submission_id=target,
        assignment_id="assignment",
        mode="indexed",
        top_k=5,
        threshold=0.55,
    )


def _key(target: str = "a", top_k: int = 5) -> CacheKey:
    return CacheKey(
        target_hash=f"hash-{target}",
        config_hash="config",
        assignment_id="assignment",
        top_k=top_k,
        mode="indexed",
    )


def test_get_put_and_hit_flag():
    cache = ComparisonCache(2)
    cache.put(_key(), 1, _result())
    hit = cache.get(_key(), 1)
    assert hit is not None
    assert hit.cache_hit is True
    assert cache.stats.hits == 1


def test_stale_index_version_is_a_miss():
    cache = ComparisonCache(2)
    cache.put(_key(), 1, _result())
    assert cache.get(_key(), 2) is None
    assert cache.stats.stale == 1


def test_lru_eviction():
    cache = ComparisonCache(2)
    cache.put(_key("a"), 1, _result("a"))
    cache.put(_key("b"), 1, _result("b"))
    cache.get(_key("a"), 1)
    cache.put(_key("c"), 1, _result("c"))
    assert cache.get(_key("b"), 1) is None
    assert cache.get(_key("a"), 1) is not None
    assert cache.stats.evictions == 1


def test_zero_size_disables_cache():
    cache = ComparisonCache(0)
    cache.put(_key(), 1, _result())
    assert cache.get(_key(), 1) is None
    assert len(cache) == 0

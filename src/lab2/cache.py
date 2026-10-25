"""LRU-кеш результатов сравнения с проверкой версии индекса."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

from lab2.models import ComparisonResult


@dataclass(frozen=True)
class CacheKey:
    target_hash: str
    config_hash: str
    assignment_id: str
    top_k: int
    mode: str
    include_same_student: bool = False


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    stale: int = 0
    evictions: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "stale": self.stale,
            "evictions": self.evictions,
        }


class ComparisonCache:
    def __init__(self, maxsize: int = 256) -> None:
        self.maxsize = max(0, maxsize)
        self._items: OrderedDict[CacheKey, tuple[int, ComparisonResult]] = OrderedDict()
        self.stats = CacheStats()

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: CacheKey, index_version: int) -> ComparisonResult | None:
        if self.maxsize == 0:
            self.stats.misses += 1
            return None
        item = self._items.get(key)
        if item is None:
            self.stats.misses += 1
            return None
        stored_version, result = item
        if stored_version != index_version:
            self._items.pop(key, None)
            self.stats.stale += 1
            self.stats.misses += 1
            return None
        self._items.move_to_end(key)
        self.stats.hits += 1
        return result.model_copy(update={"cache_hit": True})

    def put(self, key: CacheKey, index_version: int, result: ComparisonResult) -> None:
        if self.maxsize == 0:
            return
        self._items[key] = (index_version, result.model_copy(update={"cache_hit": False}))
        self._items.move_to_end(key)
        while len(self._items) > self.maxsize:
            self._items.popitem(last=False)
            self.stats.evictions += 1

    def clear(self) -> None:
        self._items.clear()

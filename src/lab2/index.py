"""Версионируемый инвертированный индекс token-граммов.

Индекс не хранит исходный код и не подменяет точное сравнение: он только
сужает множество кандидатов, после чего Jaccard считается полностью.
"""

from __future__ import annotations

import hashlib
import sys
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CandidateSelection:
    ids: tuple[str, ...]
    probed_grams: int
    postings_scanned: int
    fallback: bool = False


@dataclass
class TokenIndex:
    assignment_id: str
    version: int = 0
    _docs: dict[str, frozenset[tuple[str, ...]]] = field(default_factory=dict)
    _postings: dict[tuple[str, ...], set[str]] = field(default_factory=dict)
    _df: Counter[tuple[str, ...]] = field(default_factory=Counter)

    def __len__(self) -> int:
        return len(self._docs)

    @property
    def documents(self) -> tuple[str, ...]:
        return tuple(self._docs)

    def add(self, submission_id: str, grams: frozenset[tuple[str, ...]]) -> None:
        if submission_id in self._docs:
            self.update(submission_id, grams)
            return
        self._docs[submission_id] = grams
        for gram in grams:
            self._postings.setdefault(gram, set()).add(submission_id)
            self._df[gram] += 1
        self.version += 1

    def remove(self, submission_id: str) -> None:
        grams = self._docs.pop(submission_id, None)
        if grams is None:
            return
        for gram in grams:
            postings = self._postings.get(gram)
            if postings is not None:
                postings.discard(submission_id)
                if not postings:
                    self._postings.pop(gram, None)
            self._df[gram] -= 1
            if self._df[gram] <= 0:
                self._df.pop(gram, None)
        self.version += 1

    def update(self, submission_id: str, grams: frozenset[tuple[str, ...]]) -> None:
        if submission_id not in self._docs:
            self.add(submission_id, grams)
            return
        self.remove(submission_id)
        self.add(submission_id, grams)

    def candidates(
        self,
        query_grams: frozenset[tuple[str, ...]],
        *,
        min_shared: int = 1,
        max_df_ratio: float = 0.25,
    ) -> CandidateSelection:
        if not self._docs or not query_grams:
            return CandidateSelection(ids=(), probed_grams=0, postings_scanned=0)

        max_df = max(2, int(max_df_ratio * len(self._docs)))
        informative = [gram for gram in query_grams if 0 < self._df.get(gram, 0) <= max_df]
        if not informative:
            informative = [gram for gram in query_grams if self._df.get(gram, 0) > 0]
        informative.sort(key=lambda gram: self._df.get(gram, 0))

        counts: Counter[str] = Counter()
        postings_scanned = 0
        for gram in informative:
            postings = self._postings.get(gram)
            if not postings:
                continue
            postings_scanned += len(postings)
            counts.update(postings)

        selected = tuple(
            sorted(
                (submission_id for submission_id, count in counts.items() if count >= min_shared),
            )
        )
        if not selected:
            # Консервативный откат: лучше вернуть полный набор, чем потерять
            # кандидата из-за слишком строгого фильтра.
            return CandidateSelection(
                ids=tuple(sorted(self._docs)),
                probed_grams=len(informative),
                postings_scanned=postings_scanned,
                fallback=True,
            )
        return CandidateSelection(
            ids=selected,
            probed_grams=len(informative),
            postings_scanned=postings_scanned,
        )

    def fingerprint(self) -> str:
        digest = hashlib.sha256()
        digest.update(str(self.version).encode("ascii"))
        for submission_id in sorted(self._docs):
            digest.update(submission_id.encode("utf-8"))
            for gram in sorted(self._docs[submission_id]):
                digest.update(repr(gram).encode("utf-8"))
        return digest.hexdigest()[:16]

    def stats(self) -> dict[str, int | float | str]:
        postings = sum(len(value) for value in self._postings.values())
        memory = (
            sys.getsizeof(self._docs)
            + sys.getsizeof(self._postings)
            + sum(sys.getsizeof(key) + sys.getsizeof(value) for key, value in self._postings.items())
        )
        return {
            "assignment_id": self.assignment_id,
            "version": self.version,
            "documents": len(self._docs),
            "grams": len(self._postings),
            "postings": postings,
            "estimated_memory_bytes": memory,
            "fingerprint": self.fingerprint(),
        }

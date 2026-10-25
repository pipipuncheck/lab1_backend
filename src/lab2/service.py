"""Сервис сравнения: top-k, фильтрация по заданию, индекс и кеш.

Сервис зависит от репозитория и доменного движка, но не от CLI, HTTP или
базы данных. Это позволяет позже подключить API-адаптер без переписывания
логики сравнения.
"""

from __future__ import annotations

import time
from collections.abc import Mapping

from lab1.models import Assignment, Submission
from lab1.repository import InMemorySubmissionRepository
from lab2.cache import CacheKey, ComparisonCache
from lab2.index import CandidateSelection, TokenIndex
from lab2.models import (
    AnalyzerConfig,
    CandidateMatch,
    ComparisonMode,
    ComparisonResult,
    ScoreResult,
)
from lab2.similarity import SimilarityEngine


class SimilarityService:
    def __init__(
        self,
        repository: InMemorySubmissionRepository,
        assignments: Mapping[str, Assignment],
        config: AnalyzerConfig | None = None,
        *,
        engine: SimilarityEngine | None = None,
        cache: ComparisonCache | None = None,
    ) -> None:
        self._repository = repository
        self._assignments = dict(assignments)
        self.config = config or AnalyzerConfig()
        self.engine = engine or SimilarityEngine(self.config)
        self.cache = cache if cache is not None else ComparisonCache(self.config.cache_size)
        self._indexes: dict[str, TokenIndex] = {}

    @property
    def repository(self) -> InMemorySubmissionRepository:
        return self._repository

    def _assignment(self, assignment_id: str) -> Assignment:
        try:
            return self._assignments[assignment_id]
        except KeyError as exc:
            raise KeyError(f"Неизвестное задание: {assignment_id}") from exc

    def _index_for(self, assignment_id: str) -> TokenIndex:
        index = self._indexes.get(assignment_id)
        if index is not None:
            return index
        index = TokenIndex(assignment_id=assignment_id)
        assignment = self._assignment(assignment_id)
        for submission in self._repository.list_by_assignment(assignment_id):
            features = self.engine.features(submission, assignment)
            index.add(submission.submission_id, features.token.core_grams)
        self._indexes[assignment_id] = index
        return index

    def ensure_index(self, assignment_id: str | None = None) -> dict[str, dict[str, int | float | str]]:
        if assignment_id is not None:
            return {assignment_id: self._index_for(assignment_id).stats()}
        return {
            key: self._index_for(key).stats()
            for key in sorted(self._assignments)
            if self._repository.list_by_assignment(key)
        }

    def rebuild_index(self, assignment_id: str | None = None) -> None:
        if assignment_id is None:
            self._indexes.clear()
        else:
            self._indexes.pop(assignment_id, None)

    def add_submission_to_index(self, submission: Submission) -> None:
        index = self._indexes.get(submission.assignment_id)
        if index is None:
            return
        assignment = self._assignment(submission.assignment_id)
        features = self.engine.features(submission, assignment)
        existing = self._repository.get(submission.submission_id)
        if existing is None:
            raise KeyError("Сначала сохраните сдачу в репозитории")
        index.update(submission.submission_id, features.token.core_grams)

    def _candidate(self, submission: Submission, result: ScoreResult) -> CandidateMatch:
        return CandidateMatch(
            submission_id=submission.submission_id,
            student_id=submission.student_id,
            family_id=submission.family_id,
            score=result.score,
            review_required=(
                result.score is not None and result.score >= self.config.review_threshold
            ),
            method_scores=result.method_scores,
            evidence=result.evidence,
            warnings=result.warnings,
        )

    def compare(
        self,
        submission_id: str,
        *,
        assignment_id: str | None = None,
        top_k: int = 5,
        mode: ComparisonMode = "indexed",
        include_same_student: bool = False,
    ) -> ComparisonResult:
        started = time.perf_counter()
        target = self._repository.get(submission_id)
        if target is None:
            raise KeyError(f"Сдача не найдена: {submission_id}")
        if assignment_id is not None and assignment_id != target.assignment_id:
            raise ValueError("assignment_id не совпадает с заданием сдачи")
        assignment = self._assignment(target.assignment_id)

        same_student = tuple(
            sorted(
                item.submission_id
                for item in self._repository.list_by_assignment(target.assignment_id)
                if item.student_id == target.student_id and item.submission_id != target.submission_id
            )
        )

        index_version = 0
        selection: CandidateSelection | None = None
        if mode == "indexed":
            index = self._index_for(target.assignment_id)
            index_version = index.version
            features = self.engine.features(target, assignment)
            selection = index.candidates(
                features.token.core_grams,
                min_shared=self.config.min_shared_grams,
                max_df_ratio=self.config.max_df_ratio,
            )
            ids = selection.ids
        else:
            ids = tuple(
                item.submission_id
                for item in self._repository.list_by_assignment(target.assignment_id)
            )

        cache_key = CacheKey(
            target_hash=target.content_hash,
            config_hash=self.config.fingerprint,
            assignment_id=target.assignment_id,
            top_k=top_k,
            mode=mode,
            include_same_student=include_same_student,
        )
        # Репозиторий тоже версионируется: даже в режиме full новая сдача
        # должна инвалидировать старый top-k.
        cache_epoch = self._repository.version + index_version * 1_000_000
        if self.config.cache_size > 0:
            cached = self.cache.get(cache_key, cache_epoch)
            if cached is not None:
                return cached.model_copy(
                    update={
                        "cache_hit": True,
                        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
                    }
                )

        candidates: list[CandidateMatch] = []
        for candidate_id in ids:
            if candidate_id == target.submission_id:
                continue
            other = self._repository.get(candidate_id)
            if other is None or other.assignment_id != target.assignment_id:
                continue
            if not include_same_student and other.student_id == target.student_id:
                continue
            result = self.engine.score(target, other, assignment)
            candidates.append(self._candidate(other, result))

        candidates.sort(
            key=lambda item: (item.score is not None, item.score or 0.0, item.submission_id),
            reverse=True,
        )
        top = tuple(candidates[: max(1, top_k)])
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        comparison = ComparisonResult(
            target_submission_id=target.submission_id,
            assignment_id=target.assignment_id,
            mode=mode,
            top_k=top_k,
            threshold=self.config.review_threshold,
            candidates=top,
            same_student_versions=same_student,
            comparisons=len(candidates),
            candidates_considered=len(ids),
            index_version=index_version,
            elapsed_ms=round(elapsed_ms, 3),
        )
        if self.config.cache_size > 0:
            self.cache.put(cache_key, cache_epoch, comparison)
        return comparison

    def compare_pair(self, left_id: str, right_id: str) -> ScoreResult:
        left = self._repository.get(left_id)
        right = self._repository.get(right_id)
        if left is None or right is None:
            raise KeyError("Одна из сдач не найдена")
        assignment = self._assignment(left.assignment_id)
        return self.engine.score(left, right, assignment)

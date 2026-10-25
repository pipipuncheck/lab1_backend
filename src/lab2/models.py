"""Публичные модели лабораторной работы 2.

Модели специально не зависят от хранилища и транспорта: их можно
сериализовать в JSON, отдать в CLI или в будущий HTTP-адаптер.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ScoreStatus = Literal["ok", "degraded", "insufficient_data", "syntax_error"]
SplitName = Literal["tuning", "evaluation"]
MethodName = Literal["token", "ast", "hybrid", "token_raw"]
ComparisonMode = Literal["full", "indexed"]


class SourceRange(BaseModel):
    """Диапазон строк в исходнике (нумерация с единицы, включительно)."""

    model_config = ConfigDict(frozen=True)

    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def end_not_before_start(self) -> "SourceRange":
        if self.end_line < self.start_line:
            raise ValueError("end_line не может быть меньше start_line")
        return self


class MatchEvidence(BaseModel):
    """Объяснение сходства, привязанное к строкам обоих исходников."""

    model_config = ConfigDict(frozen=True)

    left_ranges: tuple[SourceRange, ...] = ()
    right_ranges: tuple[SourceRange, ...] = ()
    shared_units: int = 0
    template_share: float = Field(default=0.0, ge=0.0, le=1.0)
    explanation: str = ""


class ScoreResult(BaseModel):
    """Результат сравнения одной пары с диагностикой по методам."""

    model_config = ConfigDict(frozen=True)

    score: float | None = Field(default=None, ge=0.0, le=1.0)
    raw_score: float | None = Field(default=None, ge=0.0, le=1.0)
    token_score: float | None = Field(default=None, ge=0.0, le=1.0)
    ast_score: float | None = Field(default=None, ge=0.0, le=1.0)
    template_share: float = Field(default=0.0, ge=0.0, le=1.0)
    status: ScoreStatus = "ok"
    warnings: tuple[str, ...] = ()
    evidence: MatchEvidence = MatchEvidence()
    method_scores: dict[str, float | None] = Field(default_factory=dict)


class PairLabels(BaseModel):
    model_config = ConfigDict(frozen=True)

    derivation_relation: bool
    template_only: bool = False


class PairRecord(BaseModel):
    """Размеченная пара учебного корпуса."""

    model_config = ConfigDict(frozen=True)

    pair_id: str = Field(min_length=1)
    assignment_id: str = Field(min_length=1)
    left_submission_id: str = Field(min_length=1)
    right_submission_id: str = Field(min_length=1)
    split: SplitName
    labels: PairLabels
    origin: str = ""
    notes: str | None = None

    @model_validator(mode="after")
    def different_submissions(self) -> "PairRecord":
        if self.left_submission_id == self.right_submission_id:
            raise ValueError("Пара должна ссылаться на две разные сдачи")
        return self


class AnalyzerConfig(BaseModel):
    """Конфигурация анализатора. Входит в ключ кеша и отчёт эксперимента."""

    model_config = ConfigDict(frozen=True)

    method: MethodName = "hybrid"
    ngram: int = Field(default=3, ge=2, le=8)
    template_aware: bool = True
    review_threshold: float = Field(default=0.55, ge=0.0, le=1.0)
    min_shared_grams: int = Field(default=1, ge=1)
    max_df_ratio: float = Field(default=0.25, gt=0.0, le=1.0)
    cache_size: int = Field(default=256, ge=0)
    ast_block_evidence_limit: int = Field(default=8, ge=1, le=50)

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    @property
    def feature_fingerprint(self) -> str:
        """Конфигурация признаков без порога и размера кеша."""
        payload = {
            "ngram": self.ngram,
            "template_aware": self.template_aware,
            "ast_block_evidence_limit": self.ast_block_evidence_limit,
        }
        text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class CandidateMatch(BaseModel):
    """Кандидат в top-k для заданной сдачи."""

    model_config = ConfigDict(frozen=True)

    submission_id: str
    student_id: str
    family_id: str | None = None
    score: float | None = None
    review_required: bool = False
    method_scores: dict[str, float | None] = Field(default_factory=dict)
    evidence: MatchEvidence = MatchEvidence()
    warnings: tuple[str, ...] = ()


class ComparisonResult(BaseModel):
    """Результат запроса top-k. Не содержит доступа к хранилищу."""

    model_config = ConfigDict(frozen=True)

    target_submission_id: str
    assignment_id: str
    mode: ComparisonMode
    top_k: int = Field(ge=1)
    threshold: float = Field(ge=0.0, le=1.0)
    candidates: tuple[CandidateMatch, ...] = ()
    same_student_versions: tuple[str, ...] = ()
    comparisons: int = 0
    candidates_considered: int = 0
    index_version: int = 0
    elapsed_ms: float = 0.0
    cache_hit: bool = False


class CorpusStats(BaseModel):
    submissions: int
    assignments: int
    families: int
    students: int
    pairs: int
    tuning_pairs: int
    evaluation_pairs: int
    template_pairs: int
    derivation_pairs: int
    undefined_pairs: int = 0

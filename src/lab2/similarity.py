"""Сравнение признаков и сборка объяснения сходства."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from lab1.models import Assignment, Submission
from lab2.features import ASTFeatures, PairFeatures, TokenFeatures, build_pair_features
from lab2.models import AnalyzerConfig, MatchEvidence, ScoreResult, SourceRange

RangeList = tuple[SourceRange, ...]


def jaccard(left: frozenset[tuple[str, ...]], right: frozenset[tuple[str, ...]]) -> float | None:
    if not left and not right:
        return None
    union = left | right
    if not union:
        return None
    return len(left & right) / len(union)


def _merge_lines(lines: list[int], limit: int = 10) -> RangeList:
    if not lines:
        return ()
    ordered = sorted(set(lines))
    ranges: list[SourceRange] = []
    start = previous = ordered[0]
    for line in ordered[1:]:
        if line == previous + 1:
            previous = line
            continue
        ranges.append(SourceRange(start_line=start, end_line=previous))
        start = previous = line
    ranges.append(SourceRange(start_line=start, end_line=previous))
    return tuple(ranges[:limit])


def _token_evidence(
    left: TokenFeatures,
    right: TokenFeatures,
    *,
    use_core: bool = True,
    limit: int = 10,
) -> tuple[MatchEvidence, int]:
    left_grams = left.core_grams if use_core else left.raw_grams
    right_grams = right.core_grams if use_core else right.raw_grams
    left_positions = left.core_positions if use_core else left.raw_positions
    right_positions = right.core_positions if use_core else right.raw_positions
    shared = sorted(left_grams & right_grams, key=lambda gram: left_positions.get(gram, 10**9))
    left_lines = [left_positions[gram] for gram in shared if gram in left_positions]
    right_lines = [right_positions[gram] for gram in shared if gram in right_positions]
    evidence = MatchEvidence(
        left_ranges=_merge_lines(left_lines, limit),
        right_ranges=_merge_lines(right_lines, limit),
        shared_units=len(shared),
        explanation=(
            f"Совпало {len(shared)} token-грамм."
            if shared
            else "Общих token-граммов после исключения шаблона нет."
        ),
    )
    return evidence, len(shared)


def _ast_evidence(
    left: ASTFeatures,
    right: ASTFeatures,
    left_lines_total: int,
    right_lines_total: int,
    limit: int = 10,
) -> tuple[MatchEvidence, int]:
    right_blocks = {block.fingerprint: block for block in right.blocks}
    matched = [
        (block, right_blocks[block.fingerprint])
        for block in left.blocks
        if block.fingerprint in right_blocks
    ][:limit]
    if matched:
        left_ranges = _merge_lines(
            [line for block, _ in matched for line in (block.start_line, block.end_line)], limit
        )
        right_ranges = _merge_lines(
            [line for _, block in matched for line in (block.start_line, block.end_line)], limit
        )
        return (
            MatchEvidence(
                left_ranges=left_ranges,
                right_ranges=right_ranges,
                shared_units=len(matched),
                explanation=f"Совпали нормализованные блоки: {len(matched)}.",
            ),
            len(matched),
        )
    shared = len(left.grams & right.grams)
    return (
        MatchEvidence(
            left_ranges=(SourceRange(start_line=1, end_line=max(1, left_lines_total)),),
            right_ranges=(SourceRange(start_line=1, end_line=max(1, right_lines_total)),),
            shared_units=shared,
            explanation="Совпавших целых блоков нет; показан общий диапазон исходников.",
        ),
        shared,
    )


def _hybrid_score(token: float | None, ast_score: float | None) -> float | None:
    if token is None and ast_score is None:
        return None
    if token is None:
        return ast_score
    if ast_score is None:
        return token
    # AST подтверждает переименование, но не должен сам по себе «вытягивать»
    # пару с очень низким лексическим сходством.
    return max(token, ast_score * (0.70 + 0.30 * token))


@dataclass(frozen=True)
class _Prepared:
    left: PairFeatures
    right: PairFeatures


class SimilarityEngine:
    """Доменный движок сравнения. Не знает о хранилище, CLI и HTTP."""

    def __init__(self, config: AnalyzerConfig) -> None:
        self.config = config
        self._feature_cache: dict[tuple[str, str, str], PairFeatures] = {}

    def _template_fingerprint(self, assignment: Assignment) -> str:
        payload = (
            assignment.template_code
            + "\x1f"
            + assignment.template_version
            + "\x1f"
            + "\x1f".join(assignment.allowed_templates)
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def features(self, submission: Submission, assignment: Assignment) -> PairFeatures:
        key = (
            submission.content_hash,
            self._template_fingerprint(assignment),
            self.config.feature_fingerprint,
        )
        cached = self._feature_cache.get(key)
        if cached is not None:
            return cached
        prepared = build_pair_features(
            submission.code,
            assignment,
            ngram=self.config.ngram,
            block_limit=self.config.ast_block_evidence_limit,
            include_ast=self.config.method in {"ast", "hybrid"},
        )
        self._feature_cache[key] = prepared
        return prepared

    def clear_cache(self) -> None:
        self._feature_cache.clear()

    @property
    def feature_cache_size(self) -> int:
        return len(self._feature_cache)

    def score(self, left: Submission, right: Submission, assignment: Assignment) -> ScoreResult:
        if left.assignment_id != right.assignment_id:
            raise ValueError("Сравниваются сдачи разных заданий")
        if left.submission_id == right.submission_id:
            raise ValueError("Self-match запрещён")
        prepared = _Prepared(
            left=self.features(left, assignment),
            right=self.features(right, assignment),
        )
        return self._score_prepared(left, right, prepared)

    def _score_prepared(self, left: Submission, right: Submission, prepared: _Prepared) -> ScoreResult:
        left_token = prepared.left.token
        right_token = prepared.right.token
        left_ast = prepared.left.ast
        right_ast = prepared.right.ast

        if not left_token.raw_grams or not right_token.raw_grams:
            raw_score = None
        else:
            raw_score = jaccard(left_token.raw_grams, right_token.raw_grams)
        if not left_token.core_grams or not right_token.core_grams:
            core_score = None
        else:
            core_score = jaccard(left_token.core_grams, right_token.core_grams)
        token_score = core_score if self.config.template_aware else raw_score
        if not left_ast.grams or not right_ast.grams:
            ast_score = None
        else:
            ast_score = jaccard(left_ast.grams, right_ast.grams)
        hybrid = _hybrid_score(token_score, ast_score)
        raw_shared = len(left_token.raw_grams & right_token.raw_grams)
        core_shared = len(left_token.core_grams & right_token.core_grams)
        template_share = 1.0 - (core_shared / raw_shared) if raw_shared else 0.0

        method_scores = {
            "token": token_score,
            "ast": ast_score,
            "hybrid": hybrid,
            "token_raw": raw_score,
        }
        score = method_scores[self.config.method]

        warnings: list[str] = []
        for item in (left_token, right_token):
            warnings.extend(item.warnings)
        if left_ast.error:
            warnings.append(f"Слева: {left_ast.error}")
        if right_ast.error:
            warnings.append(f"Справа: {right_ast.error}")
        if score is None:
            if self.config.method == "ast" and (
                left_ast.status == "syntax_error" or right_ast.status == "syntax_error"
            ):
                status = "syntax_error"
            else:
                status = "insufficient_data"
        elif (
            left_token.status == "degraded"
            or right_token.status == "degraded"
            or left_ast.status == "syntax_error"
            or right_ast.status == "syntax_error"
        ):
            status = "degraded"
        else:
            status = "ok"

        chosen = "ast" if (ast_score is not None and (token_score is None or ast_score >= token_score)) else "token"
        if self.config.method == "token_raw":
            chosen = "token"
        if chosen == "ast":
            evidence, units = _ast_evidence(
                left_ast,
                right_ast,
                left.code.count("\n") + 1,
                right.code.count("\n") + 1,
                limit=self.config.ast_block_evidence_limit,
            )
        else:
            evidence, units = _token_evidence(
                left_token,
                right_token,
                use_core=self.config.template_aware and self.config.method != "token_raw",
            )
        evidence = evidence.model_copy(update={"template_share": round(template_share, 4)})

        if score is None:
            explanation = "Недостаточно признаков: пустой код или пустое объединение токенов."
            evidence = evidence.model_copy(update={"explanation": explanation})

        return ScoreResult(
            score=score,
            raw_score=raw_score,
            token_score=token_score,
            ast_score=ast_score,
            template_share=round(template_share, 4),
            status=status,  # type: ignore[arg-type]
            warnings=tuple(dict.fromkeys(warnings)),
            evidence=evidence,
            method_scores=method_scores,
        )

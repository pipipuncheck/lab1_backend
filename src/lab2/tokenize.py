"""Токенизация Python-кода с отдельным учётом разрешённого шаблона.

Комментарии, переводы строк, отступы и служебные токены не участвуют в
признаках. Строки шаблона помечаются отдельно и по умолчанию исключаются
из основного сходства, чтобы общий каркас задания не выглядел копированием.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass
from typing import Literal

from lab1.models import Assignment

TokenStatus = Literal["ok", "degraded"]

_SKIP_TYPES = {
    tokenize.ENCODING,
    tokenize.ENDMARKER,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.COMMENT,
}

_FALLBACK_PATTERN = re.compile(r"[A-Za-z_]\w*|\d+(?:\.\d+)?|[^\s]")


@dataclass(frozen=True)
class CodeToken:
    kind: str
    value: str
    line: int
    column: int
    template: bool


@dataclass(frozen=True)
class Tokenization:
    tokens: tuple[CodeToken, ...]
    template_lines: frozenset[int]
    status: TokenStatus = "ok"
    warnings: tuple[str, ...] = ()

    @property
    def core_tokens(self) -> tuple[CodeToken, ...]:
        return tuple(token for token in self.tokens if not token.template)

    @property
    def template_token_count(self) -> int:
        return sum(1 for token in self.tokens if token.template)


def _normalise_literal(value: str) -> str:
    """Строковые литералы сравниваются по значению, а не по кавычкам."""
    if len(value) >= 2 and value[0] in {"'", '"'}:
        try:
            parsed = ast.literal_eval(value)
        except (SyntaxError, ValueError):
            return value
        if isinstance(parsed, (str, bytes, int, float, complex, bool, type(None))):
            return f"literal:{parsed!r}"
    return value


def _raw_tokenize(code: str) -> tuple[list[tokenize.TokenInfo], str | None]:
    tokens: list[tokenize.TokenInfo] = []
    reader = io.StringIO(code).readline
    try:
        for token in tokenize.generate_tokens(reader):
            if token.type in _SKIP_TYPES:
                continue
            if token.type == tokenize.ERRORTOKEN and not token.string.strip():
                continue
            tokens.append(token)
    except (tokenize.TokenError, IndentationError, SyntaxError) as exc:
        return tokens, f"tokenize: {exc}"
    return tokens, None


def _line_signature(token_infos: list[tokenize.TokenInfo]) -> tuple[str, ...]:
    values: list[str] = []
    for token in token_infos:
        if token.type in _SKIP_TYPES:
            continue
        value = _normalise_literal(token.string) if token.type == tokenize.STRING else token.string
        values.append(f"{tokenize.tok_name[token.type]}:{value}")
    return tuple(values)


def _template_signatures(assignment: Assignment) -> set[tuple[str, ...]]:
    signatures: set[tuple[str, ...]] = set()
    if assignment.template_code.strip():
        infos, _ = _raw_tokenize(assignment.template_code)
        by_line: dict[int, list[tokenize.TokenInfo]] = {}
        for token in infos:
            by_line.setdefault(token.start[0], []).append(token)
        for line_tokens in by_line.values():
            signature = _line_signature(line_tokens)
            if signature:
                signatures.add(signature)
    for allowed in assignment.allowed_templates:
        infos, _ = _raw_tokenize(allowed)
        signature = _line_signature(infos)
        if signature:
            signatures.add(signature)
    return signatures


def _fallback_tokens(code: str, template_signatures: set[tuple[str, ...]]) -> Tokenization:
    """Лексический запасной вариант для кода, который не проходит tokenize."""
    lines = code.splitlines()
    template_lines: set[int] = set()
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # В запасном режиме сравниваем нормализованные строки без отступов.
        candidate = tuple(
            f"NAME:{match.group(0)}" if match.group(0)[0].isalpha() or match.group(0)[0] == "_"
            else f"OP:{match.group(0)}"
            for match in _FALLBACK_PATTERN.finditer(stripped)
        )
        if candidate in template_signatures:
            template_lines.add(number)

    tokens: list[CodeToken] = []
    for number, line in enumerate(lines, start=1):
        for match in _FALLBACK_PATTERN.finditer(line):
            value = match.group(0)
            if value.startswith("#"):
                break
            kind = "NAME" if value[0].isalpha() or value[0] == "_" else "OP"
            if value[0].isdigit():
                kind = "NUMBER"
            tokens.append(
                CodeToken(
                    kind=kind,
                    value=value,
                    line=number,
                    column=match.start(),
                    template=number in template_lines,
                )
            )
    return Tokenization(
        tokens=tuple(tokens),
        template_lines=frozenset(template_lines),
        status="degraded",
        warnings=("Код не прошёл tokenize; использован лексический запасной режим.",),
    )


def tokenize_code(code: str, assignment: Assignment) -> Tokenization:
    """Разобрать код и пометить строки, совпавшие с разрешённым шаблоном."""
    if not code.strip():
        return Tokenization(tokens=(), template_lines=frozenset())

    signatures = _template_signatures(assignment)
    raw_tokens, error = _raw_tokenize(code)
    if error is not None:
        return _fallback_tokens(code, signatures)

    by_line: dict[int, list[tokenize.TokenInfo]] = {}
    for token in raw_tokens:
        by_line.setdefault(token.start[0], []).append(token)

    template_lines = {
        line
        for line, line_tokens in by_line.items()
        if _line_signature(line_tokens) in signatures
    }

    tokens = tuple(
        CodeToken(
            kind=tokenize.tok_name[token.type],
            value=(
                _normalise_literal(token.string)
                if token.type == tokenize.STRING
                else token.string
            ),
            line=token.start[0],
            column=token.start[1],
            template=token.start[0] in template_lines,
        )
        for token in raw_tokens
    )
    return Tokenization(tokens=tokens, template_lines=frozenset(template_lines))

"""Признаки кода: token 3-граммы и нормализованное AST-представление."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Iterable, Iterator

from lab1.models import Assignment
from lab2.tokenize import CodeToken, tokenize_code


@dataclass(frozen=True)
class ASTBlock:
    """Нормализованный блок функции/класса для evidence."""

    label: str
    start_line: int
    end_line: int
    fingerprint: str


@dataclass(frozen=True)
class TokenFeatures:
    raw_grams: frozenset[tuple[str, ...]]
    core_grams: frozenset[tuple[str, ...]]
    raw_positions: dict[tuple[str, ...], int] = field(default_factory=dict)
    core_positions: dict[tuple[str, ...], int] = field(default_factory=dict)
    token_count: int = 0
    core_token_count: int = 0
    template_token_count: int = 0
    status: str = "ok"
    warnings: tuple[str, ...] = ()

    @property
    def template_ratio(self) -> float:
        return self.template_token_count / self.token_count if self.token_count else 0.0


@dataclass(frozen=True)
class ASTFeatures:
    grams: frozenset[tuple[str, ...]]
    positions: dict[tuple[str, ...], int] = field(default_factory=dict)
    blocks: tuple[ASTBlock, ...] = ()
    node_count: int = 0
    status: str = "ok"
    error: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class PairFeatures:
    token: TokenFeatures
    ast: ASTFeatures


def _grams(tokens: Iterable[CodeToken], ngram: int) -> tuple[frozenset[tuple[str, ...]], dict[tuple[str, ...], int]]:
    tokens_list = list(tokens)
    positions: dict[tuple[str, ...], int] = {}
    for index in range(0, len(tokens_list) - ngram + 1):
        gram = tuple(token.value for token in tokens_list[index : index + ngram])
        # Позиция грамма — строка первого вхождения, нужна для evidence.
        positions.setdefault(gram, tokens_list[index].line)
    return frozenset(positions), positions


def build_token_features(code: str, assignment: Assignment, ngram: int = 3) -> TokenFeatures:
    tokenization = tokenize_code(code, assignment)
    raw_grams, raw_positions = _grams(tokenization.tokens, ngram)
    core_grams, core_positions = _grams(tokenization.core_tokens, ngram)
    return TokenFeatures(
        raw_grams=raw_grams,
        core_grams=core_grams,
        raw_positions=raw_positions,
        core_positions=core_positions,
        token_count=len(tokenization.tokens),
        core_token_count=len(tokenization.core_tokens),
        template_token_count=tokenization.template_token_count,
        status=tokenization.status,
        warnings=tokenization.warnings,
    )


def _all_template(node: ast.AST, template_lines: set[int]) -> bool:
    lineno = getattr(node, "lineno", None)
    if lineno is None:
        return False
    end_lineno = getattr(node, "end_lineno", None) or lineno
    return all(line in template_lines for line in range(lineno, end_lineno + 1))


class _NameNormalizer(ast.NodeTransformer):
    """Имена заменяются в порядке первого появления: v0, v1, ..."""

    def __init__(self) -> None:
        self.mapping: dict[str, str] = {}

    def _name(self, value: str) -> str:
        if value not in self.mapping:
            self.mapping[value] = f"v{len(self.mapping)}"
        return self.mapping[value]

    def visit_Name(self, node: ast.Name) -> ast.AST:
        node.id = self._name(node.id)
        return node

    def visit_arg(self, node: ast.arg) -> ast.AST:
        node.arg = self._name(node.arg)
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.name = self._name(node.name)
        self.generic_visit(node)
        return node

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        node.name = self._name(node.name)
        self.generic_visit(node)
        return node

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        node.name = self._name(node.name)
        self.generic_visit(node)
        return node


def _node_label(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return f"Name:{node.id}"
    if isinstance(node, ast.arg):
        return f"arg:{node.arg}"
    if isinstance(node, ast.FunctionDef):
        return f"FunctionDef:{node.name}"
    if isinstance(node, ast.AsyncFunctionDef):
        return f"AsyncFunctionDef:{node.name}"
    if isinstance(node, ast.ClassDef):
        return f"ClassDef:{node.name}"
    if isinstance(node, ast.Attribute):
        return f"Attribute:{node.attr}"
    if isinstance(node, ast.Constant):
        return f"Constant:{type(node.value).__name__}"
    return type(node).__name__


def _walk_without_template(node: ast.AST, template_lines: set[int]) -> Iterator[ast.AST]:
    if _all_template(node, template_lines):
        return
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _walk_without_template(child, template_lines)


def _ast_grams(labels: list[str], ngram: int) -> tuple[frozenset[tuple[str, ...]], dict[tuple[str, ...], int]]:
    positions: dict[tuple[str, ...], int] = {}
    for index in range(0, len(labels) - ngram + 1):
        gram = tuple(labels[index : index + ngram])
        positions.setdefault(gram, 0)
    return frozenset(positions), positions


def build_ast_features(
    code: str,
    assignment: Assignment,
    ngram: int = 3,
    block_limit: int = 8,
) -> ASTFeatures:
    if not code.strip():
        return ASTFeatures(grams=frozenset(), status="insufficient_data", error="Пустой исходник")

    tokenization = tokenize_code(code, assignment)
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        message = f"SyntaxError: {exc.msg} (строка {exc.lineno})" if exc.lineno else f"SyntaxError: {exc.msg}"
        return ASTFeatures(grams=frozenset(), status="syntax_error", error=message)

    normalizer = _NameNormalizer()
    normalizer.visit(tree)
    ast.fix_missing_locations(tree)

    template_lines = set(tokenization.template_lines)
    nodes = list(_walk_without_template(tree, template_lines))
    labels = [_node_label(node) for node in nodes]
    grams, _ = _ast_grams(labels, ngram)
    positions = {gram: 0 for gram in grams}

    # Позиции граммов: строка первого узла, входящего в грамм.
    kept_nodes = [node for node in nodes if getattr(node, "lineno", None) is not None]
    for index in range(0, len(nodes) - ngram + 1):
        gram = tuple(labels[index : index + ngram])
        if gram in positions and positions[gram] == 0:
            line_node = next(
                (node for node in nodes[index : index + ngram] if getattr(node, "lineno", None)),
                None,
            )
            if line_node is not None:
                positions[gram] = line_node.lineno

    blocks: list[ASTBlock] = []
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if getattr(node, "lineno", None) is None:
                continue
            end = getattr(node, "end_lineno", node.lineno)
            fingerprint = ast.dump(node, include_attributes=False, annotate_fields=False)
            blocks.append(
                ASTBlock(
                    label=type(node).__name__,
                    start_line=node.lineno,
                    end_line=end,
                    fingerprint=fingerprint,
                )
            )
            if len(blocks) >= block_limit:
                break

    return ASTFeatures(
        grams=grams,
        positions=positions,
        blocks=tuple(blocks),
        node_count=len(nodes),
    )


def build_pair_features(
    code: str,
    assignment: Assignment,
    ngram: int = 3,
    block_limit: int = 8,
    include_ast: bool = True,
) -> PairFeatures:
    return PairFeatures(
        token=build_token_features(code, assignment, ngram),
        ast=(
            build_ast_features(code, assignment, ngram, block_limit)
            if include_ast
            else ASTFeatures(grams=frozenset(), status="skipped")
        ),
    )

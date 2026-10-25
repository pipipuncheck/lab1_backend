"""Сборка зависимостей ЛР 2 без глобального состояния."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lab2.corpus import Corpus, load_corpus
from lab2.models import AnalyzerConfig
from lab2.service import SimilarityService


@dataclass(frozen=True)
class Lab2App:
    corpus: Corpus
    service: SimilarityService


def build_app(data_dir: str | Path = "data/corpus", config: AnalyzerConfig | None = None) -> Lab2App:
    corpus = load_corpus(data_dir)
    service = SimilarityService(corpus.repository, corpus.assignments, config or AnalyzerConfig())
    return Lab2App(corpus=corpus, service=service)

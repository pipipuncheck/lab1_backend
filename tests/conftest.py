import json
import shutil
import uuid
from pathlib import Path

import pytest

from lab2.corpus import load_corpus
from lab2.models import AnalyzerConfig
from lab2.service import SimilarityService
from lab2.similarity import SimilarityEngine

# В ограниченном окружении каталог pytest tmp_path получает ACL, который
# запрещает запись. Используем обычный каталог workspace без режима 0700.
_TMP_ROOT = Path(__file__).resolve().parents[1] / ".tmp"
_TMP_ROOT.mkdir(exist_ok=True)
_CORPUS_DIR = Path(__file__).resolve().parents[1] / "data" / "corpus"


@pytest.fixture
def tmp_path():
    path = _TMP_ROOT / f"lab2-test-{uuid.uuid4().hex}"
    path.mkdir()
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session")
def corpus():
    return load_corpus(_CORPUS_DIR)


@pytest.fixture
def config():
    return AnalyzerConfig(method="hybrid", cache_size=64)


@pytest.fixture
def engine(config):
    return SimilarityEngine(config)


@pytest.fixture
def service(corpus, config):
    return SimilarityService(corpus.repository, corpus.assignments, config)


@pytest.fixture
def valid_record():
    return {
        "submission_id": "sub-001",
        "student_id": "student-001",
        "assignment_id": "assignment-001",
        "submitted_at": "2026-10-14T10:00:00+03:00",
        "text": "Первый абзац\n\nВторой абзац",
        "code": "print('hello')\n",
        "ai_used": False,
        "ai_declaration": None,
    }


@pytest.fixture
def valid_line(valid_record):
    return json.dumps(valid_record, ensure_ascii=False)

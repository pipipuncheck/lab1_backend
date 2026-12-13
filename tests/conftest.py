import asyncio
import json
import os
import selectors
import shutil
import socket
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from lab1.analyzers import LengthAnalyzer
from lab1.models import AnalysisContext, Assignment, Submission
from lab2.corpus import load_corpus
from lab2.models import AnalyzerConfig
from lab2.service import SimilarityService
from lab2.similarity import SimilarityEngine
from lab3.adapters import ControlledAnalyzer, Lab1AnalyzerAdapter
from lab3.api import create_app
from lab3.app import DEFAULT_DSN
from lab3.auth import TokenEntry, StaticTokenAuth
from lab3.executor import JobExecutor
from lab3.models import AnalysisJob, JobStatus
from lab3.persistence import Base, InMemoryJobStore
from lab3.service import AnalysisJobService
from lab4.app import build_service
from lab4.logging import StructuredLogger
from lab4.persistence import Lab4InMemoryStore
from lab4.retry import RetryPolicy


class _SelectorLoopPolicy(asyncio.DefaultEventLoopPolicy):
    """psycopg async не работает с ProactorEventLoop на Windows."""

    def new_event_loop(self):
        return asyncio.SelectorEventLoop(selectors.SelectSelector())


asyncio.set_event_loop_policy(_SelectorLoopPolicy())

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


# --- ЛР 3 ---------------------------------------------------------------

@pytest.fixture
def controlled():
    return ControlledAnalyzer()


@pytest.fixture
def lab3_tokens():
    return {
        "tok-student-1": TokenEntry(role="student", subject_id="student-1"),
        "tok-student-2": TokenEntry(role="student", subject_id="student-2"),
        "tok-teacher-1": TokenEntry(
            role="teacher", subject_id="teacher-1", assignment_id="assignment-demo"
        ),
        "tok-teacher-2": TokenEntry(
            role="teacher", subject_id="teacher-2", assignment_id="other-assignment"
        ),
    }


@pytest.fixture
def lab3_auth(lab3_tokens):
    return StaticTokenAuth(lab3_tokens)


@pytest.fixture
def lab3_submission():
    return Submission(
        submission_id="lab3-sub-1",
        student_id="student-1",
        assignment_id="assignment-demo",
        submitted_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
        text="Текст сдачи",
        code="x = 1\nprint(x)\n",
        ai_used=False,
        ai_declaration=None,
        content_hash="hash-lab3-1",
    )


@pytest.fixture
def lab3_context():
    return AnalysisContext(
        assignment=Assignment(assignment_id="assignment-demo"), metadata={}
    )


@pytest.fixture
def lab3_job_factory():
    def make(job_id: str, submission_id: str = "lab3-sub-1", analyzer_id: str = "controlled"):
        return AnalysisJob(
            job_id=job_id,
            submission_id=submission_id,
            submission_hash="hash-lab3-1",
            analyzer_id=analyzer_id,
            config_hash="cfg-1",
            idempotency_key=f"idem-{job_id}",
            payload_fingerprint="fp-1",
            status=JobStatus.PENDING,
            attempt_no=1,
            created_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
        )

    return make


@pytest.fixture
def lab3_app_factory(controlled, lab3_auth):
    def factory(*, concurrency_limit=3, queue_limit=4, timeout_seconds=1.0):
        store = InMemoryJobStore()
        analyzers = {
            "controlled": controlled,
            "length": Lab1AnalyzerAdapter(LengthAnalyzer()),
        }
        executor = JobExecutor(
            analyzers,
            concurrency_limit=concurrency_limit,
            queue_limit=queue_limit,
            timeout_seconds=timeout_seconds,
        )
        service = AnalysisJobService(store, executor, analyzers)
        executor.set_callbacks(service.on_start, service.on_complete)
        return create_app(service, lab3_auth)

    return factory


@pytest_asyncio.fixture
async def sql_session_factory():
    """Изолированная схема в реальном PostgreSQL (LAB3_DATABASE_URL)."""
    dsn = os.getenv("LAB3_DATABASE_URL", DEFAULT_DSN)
    url = make_url(dsn)
    host = url.host or "127.0.0.1"
    port = url.port or 5432
    try:
        with socket.create_connection((host, port), timeout=1.0):
            pass
    except OSError as exc:
        pytest.skip(f"PostgreSQL {host}:{port} недоступен: {exc}")
    engine = create_async_engine(
        dsn, pool_pre_ping=True, connect_args={"connect_timeout": 3}
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
    except (OperationalError, OSError) as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL недоступен: {type(exc).__name__}: {exc}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


# --- ЛР 4 ---------------------------------------------------------------

@pytest.fixture
def lab4_store():
    return Lab4InMemoryStore()


@pytest.fixture
def lab4_retry():
    return RetryPolicy(
        max_attempts=3,
        base_delay=0.01,
        max_delay=0.04,
        jitter_ratio=0.2,
        seed=4242,
        retry_on_timeout=True,
    )


@pytest.fixture
def lab4_service_factory(controlled, lab3_auth):
    def factory(
        *,
        store=None,
        analyzers=None,
        policy=None,
        sleep=None,
        assignments=None,
        concurrency_limit=3,
        queue_limit=4,
        timeout_seconds=1.0,
        logger=None,
    ):
        resolved_store = store if store is not None else Lab4InMemoryStore()
        resolved_analyzers = analyzers if analyzers is not None else {
            "controlled": controlled,
            "length": Lab1AnalyzerAdapter(LengthAnalyzer()),
        }
        service = build_service(
            resolved_store,
            resolved_analyzers,
            assignments=assignments,
            concurrency_limit=concurrency_limit,
            queue_limit=queue_limit,
            timeout_seconds=timeout_seconds,
            retry_policy=policy,
            logger=logger or StructuredLogger("lab4.events"),
            sleep=sleep,
        )
        return service, resolved_store

    return factory


@pytest.fixture
def lab4_app_factory(lab3_auth):
    from lab4.api import create_app

    def factory(service, *, recover_on_startup=False, recovery_mode="requeue"):
        return create_app(
            service,
            lab3_auth,
            recover_on_startup=recover_on_startup,
            recovery_mode=recovery_mode,
        )

    return factory

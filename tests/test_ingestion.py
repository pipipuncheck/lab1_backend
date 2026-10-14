import json
import pytest

from lab1.errors import SubmissionConflictError
from lab1.ingestion import SubmissionIngestionService
from lab1.repository import InMemorySubmissionRepository, IngestStatus


def test_accepts_new_submission(valid_line):
    repo = InMemorySubmissionRepository()
    result = SubmissionIngestionService(repo).ingest_line(valid_line)
    assert result.status is IngestStatus.ACCEPTED
    assert len(repo) == 1


def test_same_content_is_duplicate(valid_line):
    repo = InMemorySubmissionRepository()
    service = SubmissionIngestionService(repo)
    service.ingest_line(valid_line)
    result = service.ingest_line(valid_line)
    assert result.status is IngestStatus.DUPLICATE
    assert len(repo) == 1


def test_same_id_different_content_conflicts(valid_record):
    repo = InMemorySubmissionRepository()
    service = SubmissionIngestionService(repo)
    service.ingest_line(json.dumps(valid_record))
    changed = dict(valid_record, text="Другое содержимое")
    with pytest.raises(SubmissionConflictError):
        service.ingest_line(json.dumps(changed))
    assert len(repo) == 1
    assert repo.get("sub-001").text == valid_record["text"]

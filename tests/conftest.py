import json
import pytest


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

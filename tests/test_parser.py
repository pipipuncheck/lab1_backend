import json
import pytest

from lab1.errors import InvalidJSONError, SchemaValidationError
from lab1.parser import parse_submission_line


def test_valid_submission(valid_line):
    submission = parse_submission_line(valid_line)
    assert submission.submission_id == "sub-001"
    assert len(submission.content_hash) == 64


def test_broken_json_is_format_error():
    with pytest.raises(InvalidJSONError):
        parse_submission_line('{"submission_id":')


@pytest.mark.parametrize("change", [
    {"student_id": ""},
    {"student_id": 42},
    {"unknown_field": "not allowed"},
    {"submitted_at": "2026-10-14T10:00:00"},
])
def test_schema_errors(valid_record, change):
    record = dict(valid_record)
    record.update(change)
    with pytest.raises(SchemaValidationError):
        parse_submission_line(json.dumps(record))


def test_root_must_be_object():
    with pytest.raises(SchemaValidationError):
        parse_submission_line("[]")


def test_input_is_not_mutated(valid_record):
    before = dict(valid_record)
    parse_submission_line(json.dumps(valid_record))
    assert valid_record == before


def test_ai_declaration_required_when_ai_used(valid_record):
    valid_record["ai_used"] = True
    valid_record["ai_declaration"] = None
    # Требование наличия непустой декларации явно проверяется отдельным валидатором.
    from lab1.models import SubmissionInput
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        SubmissionInput.model_validate(valid_record)

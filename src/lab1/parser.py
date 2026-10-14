"""Безопасный разбор JSON и преобразование в доменную модель."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import ValidationError

from lab1.errors import InvalidJSONError, SchemaValidationError
from lab1.models import Submission, SubmissionInput


def _canonical_hash(data: dict[str, Any]) -> str:
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_submission_line(line: str) -> Submission:
    """Разобрать одну JSON-строку, проверить схему и вернуть доменную сдачу."""
    try:
        raw = json.loads(line)
    except (json.JSONDecodeError, TypeError) as exc:
        raise InvalidJSONError("invalid_json", "$", f"Некорректный JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise SchemaValidationError("schema_error", "$", "Корнем JSON должен быть объект")

    try:
        validated = SubmissionInput.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(part) for part in first.get("loc", ())) or "$"
        message = first.get("msg", "Ошибка валидации")
        raise SchemaValidationError("schema_error", field, message) from exc

    # Хешируется нормализованная модель, а не исходный словарь: порядок ключей не важен.
    normalized = validated.model_dump(mode="json")
    digest = _canonical_hash(normalized)
    return Submission.from_input(validated, digest)

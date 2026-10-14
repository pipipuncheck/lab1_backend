"""CLI для пакетного импорта JSONL."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from lab1.errors import SubmissionError
from lab1.ingestion import SubmissionIngestionService
from lab1.repository import InMemorySubmissionRepository, IngestStatus
from lab1.sources import JSONLSource


def import_file(path: str | Path) -> dict[str, Any]:
    repository = InMemorySubmissionRepository()
    service = SubmissionIngestionService(repository)
    accepted: list[dict[str, Any]] = []
    duplicate: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for line_number, line in JSONLSource(path):
        try:
            result = service.ingest_line(line)
            item = {
                "line": line_number,
                "submission_id": result.submission.submission_id,
            }
            if result.status is IngestStatus.ACCEPTED:
                accepted.append(item)
            else:
                duplicate.append(item)
        except SubmissionError as exc:
            errors.append({
                "line": line_number,
                "code": exc.issue.code,
                "field": exc.issue.field,
                "message": exc.issue.message,
            })
        except Exception as exc:  # защита пакетного импорта от непредвиденной ошибки строки
            errors.append({
                "line": line_number,
                "code": "processing_error",
                "field": "$",
                "message": str(exc),
            })

    return {"accepted": accepted, "duplicate": duplicate, "errors": errors}


def main() -> None:
    parser = argparse.ArgumentParser(description="Импорт лабораторных сдач из JSONL")
    parser.add_argument("path", help="Путь к JSONL-файлу")
    args = parser.parse_args()
    print(json.dumps(import_file(args.path), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Источники сдач: JSONL и in-memory."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any


class JSONLSource:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def __iter__(self) -> Iterator[tuple[int, str]]:
        # Контекстный менеджер гарантирует закрытие файла даже при исключении.
        with self.path.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if line.strip():
                    yield line_number, line


class InMemorySource:
    def __init__(self, records: Iterable[str | dict[str, Any]]) -> None:
        self._records = tuple(
            item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
            for item in records
        )

    def __iter__(self) -> Iterator[tuple[int, str]]:
        for line_number, line in enumerate(self._records, start=1):
            yield line_number, line

"""Тестовый auth-адаптер: непрозрачные токены из локальной конфигурации.

Это учебная аутентификация, а не управление аккаунтами. Токены не хранятся
в репозитории: они передаются через env LAB3_AUTH_TOKENS (JSON-объект).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Protocol

from lab3.models import Principal


class AuthAdapter(Protocol):
    def authenticate(self, token: str | None) -> Principal | None: ...


@dataclass(frozen=True)
class TokenEntry:
    role: str
    subject_id: str
    assignment_id: str | None = None


class StaticTokenAuth:
    """Фиксированные токены → student/teacher. Без обращения к БД."""

    def __init__(self, entries: dict[str, TokenEntry]) -> None:
        self._entries = dict(entries)

    def authenticate(self, token: str | None) -> Principal | None:
        if not token:
            return None
        entry = self._entries.get(token)
        if entry is None:
            return None
        return Principal(
            role=entry.role,  # type: ignore[arg-type]
            subject_id=entry.subject_id,
            assignment_id=entry.assignment_id,
        )


def auth_from_env() -> StaticTokenAuth:
    raw = os.environ.get("LAB3_AUTH_TOKENS", "{}")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("LAB3_AUTH_TOKENS должен быть JSON-объектом") from exc
    entries: dict[str, TokenEntry] = {}
    for token, value in data.items():
        entries[token] = TokenEntry(
            role=value["role"],
            subject_id=value["subject_id"],
            assignment_id=value.get("assignment_id"),
        )
    return StaticTokenAuth(entries)

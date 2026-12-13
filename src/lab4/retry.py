"""Политика безопасных повторов: max_attempts, exponential backoff, jitter.

Классификация намеренно консервативная: повторяются только явные
``TransientAnalyzerError`` и (по флагу) тайм-ауты. Всё остальное считается
permanent: неверная схема, недопустимый код и ошибки конфигурации не должны
повторяться автоматически.

Jitter детерминирован seed-ом, поэтому тесты и эксперименты воспроизводимы
без monkeypatch случайности.
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass, field
from typing import Any

from lab3.errors import PermanentAnalyzerError, TransientAnalyzerError

TRANSIENT = "transient"
PERMANENT = "permanent"


def classify_error(exc: BaseException) -> str:
    """Вернуть transient/permanent для исключения анализатора."""
    if isinstance(exc, TransientAnalyzerError):
        return TRANSIENT
    if isinstance(exc, PermanentAnalyzerError):
        return PERMANENT
    # Неизвестная ошибка не повторяется: безопаснее остановиться и разобрать.
    return PERMANENT


@dataclass
class RetryPolicy:
    """Ограниченные повторы с экспоненциальной задержкой и jitter."""

    max_attempts: int = 3
    base_delay: float = 0.05
    max_delay: float = 1.0
    jitter_ratio: float = 0.2
    seed: int = 20261210
    retry_on_timeout: bool = True
    _random: random.Random = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts >= 1 required")
        if self.base_delay < 0 or self.max_delay < 0:
            raise ValueError("delays must be non-negative")
        if not 0 <= self.jitter_ratio <= 1:
            raise ValueError("jitter_ratio must be in [0, 1]")
        self._random = random.Random(self.seed)

    def is_retryable(self, exc: BaseException) -> bool:
        return classify_error(exc) == TRANSIENT

    def delay(self, attempt_no: int) -> float:
        """Задержка перед повтором после попытки ``attempt_no`` (1-based)."""
        if attempt_no < 1:
            raise ValueError("attempt_no >= 1 required")
        raw = min(self.max_delay, self.base_delay * (2 ** (attempt_no - 1)))
        jitter = raw * self.jitter_ratio * self._random.random()
        return round(raw + jitter, 6)

    def describe(self) -> dict[str, Any]:
        return {
            "max_attempts": self.max_attempts,
            "base_delay": self.base_delay,
            "max_delay": self.max_delay,
            "jitter_ratio": self.jitter_ratio,
            "seed": self.seed,
            "retry_on_timeout": self.retry_on_timeout,
            "policy": "exponential_backoff_with_seeded_jitter",
        }


def policy_from_env() -> RetryPolicy:
    """Политика из окружения; значения по умолчанию безопасны для демо."""
    return RetryPolicy(
        max_attempts=int(os.getenv("LAB4_MAX_ATTEMPTS", "3")),
        base_delay=float(os.getenv("LAB4_RETRY_BASE_DELAY", "0.05")),
        max_delay=float(os.getenv("LAB4_RETRY_MAX_DELAY", "1.0")),
        jitter_ratio=float(os.getenv("LAB4_RETRY_JITTER", "0.2")),
        seed=int(os.getenv("LAB4_RETRY_SEED", "20261210")),
        retry_on_timeout=os.getenv("LAB4_RETRY_TIMEOUT", "1") != "0",
    )

# Лабораторная работа 1 — Backend

Реализация основного уровня траектории Backend: приём и валидация сдач, in-memory репозиторий, JSONL/in-memory источники, два расширяемых анализатора.

## Требования

- Python 3.10+
- Pydantic 2
- pytest (для тестов)

## Установка

```bash
python -m venv .venv

python -m pip install -e ".[dev]"
```

## Тесты

```bash
pytest -q
```

## Импорт JSONL

```bash
lab1-import data/submissions.jsonl
```

Команда печатает JSON с массивами `accepted`, `duplicate` и `errors`. Для запуска без установки entry point:

```bash
python -m lab1.cli data/submissions.jsonl
```

## Архитектура

- `SubmissionInput` — строгая Pydantic-схема входных данных.
- `Submission` — неизменяемая доменная модель.
- `SubmissionIngestionService` — сервис приёма, не зависит от HTTP.
- `InMemorySubmissionRepository` — хранит принятые сдачи и обеспечивает идемпотентность.
- `JSONLSource` и `InMemorySource` — источники строк с номерами строк.
- `Analyzer` — Protocol-контракт; `LengthAnalyzer` и `TemplateAnalyzer` — реализации.
- `AnalyzerRegistry` — реестр фабрик; `AnalysisService` не знает конкретные классы.
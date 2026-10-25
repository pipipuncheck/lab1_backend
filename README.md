# Лабораторная работа 2 — Backend

Расширение проекта ЛР 1: анализ сходства сдач, учебный корпус с
происхождением примеров, top-k сервис, token- и AST-методы, версионируемый
индекс, кеш и воспроизводимая оценка качества.

## Что добавлено к ЛР 1

- `lab1.models.Submission` расширена `family_id`, `version`, `provenance`;
  `Assignment` — кодом разрешённого шаблона и его версией.
- `lab2.tokenize` — токенизация без комментариев и служебных токенов,
  отдельное распознавание строк шаблона.
- `lab2.features` — token 3-граммы и нормализованное AST-представление.
- `lab2.similarity` — Jaccard, evidence, гибридный score.
- `lab2.service` — top-k, фильтр `assignment_id`, self-match, повторные
  версии студента, кеш.
- `lab2.index` — инвертированный индекс с версиями и инкрементальными
  правками.
- `lab2.evaluation` — порог, confusion matrix, precision/recall/F1,
  undefined share, разбор ошибок.
- `lab2.benchmark` — профилирование 100/1000/5000 записей и сравнение
  полного перебора с индексом.
- Учебный корпус: `data/corpus/` — 33 сдачи, 44 размеченные пары,
  3 задания, 10 семейств решений + 2 edge-случая.

## Быстрый старт

```bash
python -m venv .venv
python -m pip install -e ".[dev]"

pytest -q
python -m lab2.cli corpus
python -m lab2.cli compare --submission f01-base --top-k 5 --mode indexed
python -m lab2.cli evaluate --reports reports
python -m lab2.cli benchmark --sizes 100,1000,5000 --repeats 3 --reports reports
```

Если пакет не установлен, задайте `PYTHONPATH=src` (PowerShell:
`$env:PYTHONPATH="$PWD\src"`).

## Корпус

`data/corpus/assignments.json` содержит три задания и разрешённые шаблоны.
`submissions.jsonl` — сдачи с `family_id`, `version` и `provenance`.
`pairs.jsonl` — пары с метками `derivation_relation` и `template_only` и
признаком `split` (`tuning`/`evaluation`).

Семейства не пересекаются между split. В корпусе есть точные копии,
переименование с переформатированием, общий шаблон, независимые решения,
пустая сдача и `SyntaxError`. Корпус синтетический, реальные работы
студентов не использовались.

Пересобрать корпус:

```bash
python scripts/generate_corpus.py
```

## Архитектура

```
CLI / будущий HTTP
        │
SimilarityService ──── ComparisonCache (LRU + index_version)
        │
SimilarityEngine
   ├── token 3-граммы (с вычитанием шаблона)
   └── AST-нормализация
        │
InMemorySubmissionRepository ← JSONL-корпус (ЛР 1)
        │
TokenIndex (version, postings, add/remove/update)
```

`SimilarityService` не знает о файлах, HTTP и CLI: зависимости приходят через
конструктор. `lab2.app.build_app` — композиционный корень. Это позволяет
подключить FastAPI/ORM позже без изменения доменной логики.

## Методы и конфигурация

- `token` — Jaccard по core 3-граммам; шаблон вычтен.
- `ast` — Jaccard по 3-граммам нормализованных типов AST-узлов.
- `hybrid` — `max(token, ast × (0.70 + 0.30 × token))`, по умолчанию.
- `token_raw` — диагностический baseline без вычитания шаблона.

Порог `review_required` настраивается в `AnalyzerConfig.review_threshold`;
для hybrid на учебном корпусе выбран 0.55. Кеш ключуется хешем сдачи,
fingerprint конфигурации и версией индекса; при обновлении индекса старые
записи инвалидируются.

## Результаты

- 61 тест проходит.
- Hybrid на eval: precision=1.0, recall=1.0, F1=1.0, undefined=1/23.
- Полный перебор vs индекс: ускорение 3.20× / 3.97× / 4.06× на
  100/1000/5000 записей; сокращение кандидатов ≈81 %; recall значимых
  кандидатов 1.0.
- Пиковая память конвейера: 3.0 / 29.9 / 148.8 МБ.

Подробный отчёт: [reports/lab2-report.md](reports/lab2-report.md),
[reports/lab2-report.docx](reports/lab2-report.docx),
[reports/lab2-report.pdf](reports/lab2-report.pdf). Машиночитаемые
результаты — `reports/metrics.json`, `reports/benchmark.json`, разбор
ошибок — `reports/error_analysis.md`.

## Структура

```
src/lab1/        приём и доменная модель ЛР 1
src/lab2/        признаки, сервис, индекс, кеш, оценка, CLI
data/corpus/     учебный корпус
scripts/         генератор корпуса, графики, сборка отчёта
tests/           контракты, признаки, сервис, индекс, кеш, оценка, CLI
reports/         отчёт, метрики, графики
```

## Ограничения

Корпус синтетический и малый; метрики 1.0 не переносятся на реальный поток.
Score — сигнал для ручного разбора, а не доказательство нарушения.
AST-нормализация не понимает семантические переписывания. Индекс и
хранилище in-memory; HTTP/ORM не входят в основной вариант Backend.

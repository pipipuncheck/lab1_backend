# Лабораторные работы 1–4 — Backend

Текущий релиз: **release-1.0** (ЛР 4 — надёжность, восстановление, ручной
разбор и воспроизводимый релиз). Ниже сохранены разделы ЛР 3 и ЛР 2:
их код, теги (`stage-a`, `lab-2`, `lab-3`) и отчёты остаются в истории.

## ЛР 4: надёжность и релиз

Траектория **Backend**, основной уровень. Добавлено:

- `lab4.retry` — `permanent`/`transient` ошибки, `max_attempts`,
  экспоненциальный backoff и детерминированный jitter (`seed`);
  по умолчанию повторяются только `TransientAnalyzerError` и тайм-ауты;
- `lab3.executor` — наблюдаемые попытки (`on_attempt_start/end`), повторы,
  защита от отмены завершающей записи;
- `lab4.persistence` — таблицы `analysis_attempts` и `teacher_decisions`,
  идемпотентная запись канонического отчёта, `ping`, восстановление;
- `lab4.service` — startup-восстановление `queued`/`running` job, решения
  преподавателя, обратная связь студенту, сводка диагностики;
- `lab4.logging` — JSON-журнал с белым списком полей
  (`correlation_id`, `job_id`, `attempt_no`, `status`, `duration_ms`,
  `error_code`, `analyzer_version`); код сдачи, токены и секреты не пишутся;
- `lab4.api` — отдельные `/health/live` и `/health/ready`, маршруты решений,
  `GET /jobs/{id}/attempts`, `GET /diagnostics/summary`;
- Dockerfile, Compose (API + PostgreSQL), миграции и healthchecks;
- тесты отказов, восстановления, доступа, журналов и PostgreSQL-контрактов.

### Отказы и восстановление

| Ситуация | Поведение |
|---|---|
| `TransientAnalyzerError` | повтор до `max_attempts`, задержка `base·2^(n-1)` + jitter |
| `PermanentAnalyzerError`, неизвестная ошибка | без повтора, `failed` |
| тайм-аут | повтор по флагу; запись результата идемпотентна |
| исчерпание попыток | `error_code=retry_exhausted`, история попыток сохранена |
| crash после вычисления до сохранения | startup-проход пишет `interrupted`-попытку и ставит job заново |
| crash после сохранения до подтверждения | канонический отчёт уже один; дубль не создаётся |

Startup-проход выполняет один экземпляр сервиса; worker остаётся в том же
процессе. Ограничение: очередь не распределённая, второй экземпляр не должен
одновременно восстанавливать те же job.

### Запуск ЛР 4

```bash
# 1. Локальные секреты (файл .env не коммитится)
cp .env.example .env   # PowerShell: Copy-Item .env.example .env
# замените POSTGRES_PASSWORD и LAB3_AUTH_TOKENS

# 2. Релиз целиком
docker compose up --build
curl http://127.0.0.1:8000/health/live
curl http://127.0.0.1:8000/health/ready

# 3. Без Docker (PostgreSQL на 55432)
$env:LAB3_DATABASE_URL='postgresql+psycopg://lab3:lab3@127.0.0.1:55432/lab3'
$env:LAB3_AUTH_TOKENS='{"student-token":{"role":"student","subject_id":"student-1"},"teacher-token":{"role":"teacher","subject_id":"teacher-1","assignment_id":"assignment-demo"}}'
# Важно: явно ставим src первым в sys.path, если в окружении уже установлен
# другой пакет lab1/lab3 (editable-копия из другой лабораторной).
$env:PYTHONPATH="$PWD\src"
alembic upgrade head
python -m pytest -q
python scripts/lab4_demo.py          # reports/lab4-demo.md
python scripts/lab4_experiments.py   # reports/lab4-experiments.json
python -m uvicorn lab4.server:app --factory
```

CLI диагностики: `python -m lab4.cli summary`, `python -m lab4.cli attempts
<job_id> --assignment assignment-demo`, `python -m lab4.cli decide ...`.
В Docker `PYTHONPATH` не нужен: пакет устанавливается в образ из `src/`.

Полный отчёт: [reports/lab4-report.md](reports/lab4-report.md).
Сценарии отказов: [reports/lab4-experiments.json](reports/lab4-experiments.json).

---

## ЛР 3: исполнитель и состояние


Траектория **Backend**, основной уровень + углубление (уникальное
ограничение idempotency_key и тест гонки). Что добавлено:

- `lab3.models` — `AnalysisJob` (job_id, submission_id, submission_hash,
  analyzer_id, config_hash, status, attempt_no, timestamps), `AnalysisRequest`,
  `Principal`;
- `lab3.executor` — asyncio-очередь с `concurrency_limit`/`queue_limit`,
  тайм-аут, отмена до старта и во время выполнения, `ThreadPoolExecutor` для
  синхронного `analyze`, `CancelledError` не проглатывается;
- `lab3.adapters` — управляемый тестовый адаптер (задержка, барьер, ошибка,
  зависание) и обёртка анализаторов ЛР 1;
- `lab3.persistence` — SQLAlchemy/PostgreSQL и in-memory хранилища с одним
  контрактом; `report + succeeded` пишутся в одной транзакции;
- `lab3.service` — постановка, опрос, отмена, idempotency, attempt_no и
  восстановление незавершённых попыток после рестарта;
- `lab3.api` — FastAPI: `POST /submissions`, `POST /submissions/{id}/analysis`,
  `GET /jobs/{id}`, `GET /submissions/{id}/reports`, `POST /jobs/{id}/cancel`;
- `lab3.auth` — тестовый auth-адаптер с непрозрачными токенами из
  `LAB3_AUTH_TOKENS`; student видит свою сдачу, teacher — своё задание;
  недоступный объект отдаётся как 404;
- Alembic-миграция `migrations/versions/0001_initial.py`.

Политика ошибок — **collect-errors**: один упавший адаптер не теряет
результаты остальных заданий. Незавершённые (`pending`/`running`) задания
после рестарта получают `failed` с кодом `interrupted_by_restart`, история
сохраняется. Очередь находится в одном процессе и не durable — это явно
указанное ограничение основного уровня.

### Запуск ЛР 3

```bash
# PostgreSQL (Docker)
docker run -d --name lab3-pg -e POSTGRES_USER=lab3 -e POSTGRES_PASSWORD=lab3 \
  -e POSTGRES_DB=lab3 -p 55432:5432 postgres:17

# Токены — из локальной конфигурации, шаблон в config/auth.example.json
$env:LAB3_DATABASE_URL='postgresql+psycopg://lab3:lab3@127.0.0.1:55432/lab3'
$env:LAB3_AUTH_TOKENS='{"student-token":{"role":"student","subject_id":"student-1"},"teacher-token":{"role":"teacher","subject_id":"teacher-1","assignment_id":"assignment-demo"}}'

alembic upgrade head
python -m pip install -e ".[dev]"
pytest -q
uvicorn lab3.server:app --factory
python -m lab3.benchmark
```

Проверки (76 тестов): лимит 3 на 20 заданиях, переполнение очереди,
отмена до старта и во время выполнения, тайм-аут, ошибка адаптера,
идемпотентность и конфликт нагрузки, гонка за один ключ (уникальное
ограничение БД), rollback, чтение после перезапуска, чужие отчёты и
teacher другого задания.

Подробный отчёт: [reports/lab3-report.md](reports/lab3-report.md),
измерения — `reports/lab3-benchmark.json`.

---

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
src/lab2/        признаки, сервис, индекс, кеш, оценка, CLI (ЛР 2)
src/lab3/        исполнитель, API, хранилище, auth, бенчмарк (ЛР 3)
src/lab4/        повторы, восстановление, решения, диагностика, релиз (ЛР 4)
data/corpus/     учебный корпус ЛР 2
config/          шаблон локальной конфигурации токенов
migrations/      Alembic-схема ЛР 3–4
scripts/         генератор корпуса, графики, отчёты, демо и эксперименты ЛР 4
tests/           контракты ЛР 1–4 и интеграционные тесты API
reports/         отчёты, метрики, графики, бенчмарк, демо и сценарии отказов
Dockerfile       образ API с миграциями и healthcheck
docker-compose.yml  API + PostgreSQL, секреты из .env
```

## Ограничения

Корпус синтетический и малый; метрики 1.0 не переносятся на реальный поток.
Score — сигнал для ручного разбора, а не доказательство нарушения.
AST-нормализация не понимает семантические переписывания. Индекс и
хранилище in-memory; HTTP/ORM не входят в основной вариант Backend.

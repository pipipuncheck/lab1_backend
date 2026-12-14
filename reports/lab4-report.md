# Отчёт — лабораторная работа № 4

**Тема:** надёжность интеллектуального сервиса и релиз  
**Траектория:** Backend  
**Уровень:** основной  
**Выполнил:** студент группы М8О-204СВ-26 Мунтяну Алексей  
**Дата:** 13.12.2026  
**Версия:** release-1.0, git-теги `lab4-stage-a`, `lab-4`, `release-1.0`

## 1. Связь с ЛР 1–3

ЛР 4 не переписывает предыдущие работы. Переиспользуются доменная модель
`Submission`, анализаторы `LengthAnalyzer`/`TemplateAnalyzer`, исполнитель
`JobExecutor`, сервис заданий, SQLAlchemy-хранилище и HTTP-адаптер ЛР 3.
Новый пакет `lab4` добавляет классификацию отказов, повторы, восстановление,
наблюдаемость, решения преподавателя и релизную упаковку.

## 2. Архитектура

```
Docker Compose
  ├── api (uvicorn lab4.server:app --factory)
  │     FastAPI + correlation middleware
  │       ├── Lab4Service (quests, recovery, decisions, summary)
  │       │     ├── JobExecutor (asyncio, retries, attempts)
  │       │     │     └── ThreadPoolExecutor → lab1 analyzers
  │       │     └── Lab4Store
  │       │           ├── Lab4InMemoryStore (тесты/демо)
  │       │           └── Lab4SqlStore (PostgreSQL)
  │       └── /health/live, /health/ready
  └── db (postgres:17, healthcheck pg_isready)
```

Сервис не знает о FastAPI. HTTP-слой проверяет токен, вызывает сервис и
переводит доменные ошибки в статусы. Композиционный корень —
`lab4.app.build_app`; глобального контейнера нет.

## 3. Классификация ошибок и повторы

| Класс | Пример | Повтор |
|---|---|---|
| `PermanentAnalyzerError` | неверная схема, недопустимый код, ошибка конфигурации | нет |
| `TransientAnalyzerError` | временная недоступность адаптера/сети | да, до `max_attempts` |
| неизвестное исключение | дефект кода | нет (консервативно) |
| тайм-аут | внешняя операция не подтверждена | да, по флагу `retry_on_timeout` |

Политика `lab4.retry.RetryPolicy`:

```
delay(n) = min(max_delay, base_delay · 2^(n−1)) · (1 + jitter_ratio · U[0,1))
```

`U` берётся из `random.Random(seed)`, поэтому тесты и измерения
воспроизводимы без monkeypatch. По умолчанию: `max_attempts=3`,
`base_delay=0.05`, `max_delay=1.0`, `jitter_ratio=0.2`, seed `20261210`.
Значения переопределяются переменными `LAB4_MAX_ATTEMPTS`,
`LAB4_RETRY_BASE_DELAY`, `LAB4_RETRY_MAX_DELAY`, `LAB4_RETRY_JITTER`,
`LAB4_RETRY_SEED`, `LAB4_RETRY_TIMEOUT`.

При исчерпании попыток задание получает `error_code=retry_exhausted`;
диагностические коды каждой попытки остаются в `analysis_attempts`.
Тайм-аут не отменяет уже запущенную внешнюю операцию, поэтому запись
канонического отчёта идемпотентна: у job не больше одного отчёта
(ограничение `analysis_reports.job_id UNIQUE` и проверка существующего
отчёта в `complete_success`).

## 4. Восстановление после crash

Startup-проход выполняется до приёма запросов (`lifespan`). Режимы:

- `LAB4_RECOVERY_MODE=requeue` (по умолчанию) — `pending`/`running` job
  возвращаются в очередь, история попыток сохраняется;
- `fail` — политика ЛР 3: незавершённая попытка получает
  `interrupted_by_restart`.

| Точка остановки | Состояние в БД | Действие после старта |
|---|---|---|
| после постановки, до старта | `pending` | диагностическая попытка `interrupted` + повторная постановка |
| после вычисления, до сохранения | `running`, отчёта нет | попытка `interrupted` (`phase=before_save`) + повторная постановка |
| после сохранения, до подтверждения | `succeeded`, отчёт есть | job не входит в незавершённые; повторный запрос с тем же ключом возвращает тот же job, дубль отчёта не создаётся |

Номер попытки продолжается, а не начинается с 1: `attempt_offset` в
исполнителе. Поэтому после восстановления история выглядит как
`1 succeeded → 2 interrupted → 3 succeeded`, без перезаписи.

Ограничение: startup-проход рассчитан на **один экземпляр** сервиса, worker
находится в том же процессе. Очередь не распределённая; при нескольких
репликах нужен внешний координатор или outbox (углублённый уровень).

## 5. Схема данных

```
submissions(submission_id PK, student_id, assignment_id, ..., content_hash)
analysis_jobs(job_id PK, submission_id FK, analyzer_id, config_hash,
              idempotency_key UNIQUE, status, attempt_no,
              created_at, started_at, finished_at, error_code, error_message)
analysis_reports(report_id PK, job_id FK UNIQUE, analyzer_id,
                 analyzer_version, payload JSON, created_at)
analysis_attempts(attempt_id PK, job_id FK, attempt_no,
                  analyzer_id, analyzer_version, status,
                  started_at, finished_at, duration_ms,
                  error_code, error_message, diagnostics JSON,
                  UNIQUE(job_id, attempt_no))
teacher_decisions(decision_id PK, report_id FK, teacher_id,
                  outcome, rationale, created_at)
```

Миграции: `0001_initial`, `0002_reliability_and_decisions`.

Переходы job:

| Событие | Статус |
|---|---|
| постановка | `pending` |
| получение семафора | `running` |
| успех | `succeeded` (отчёт и статус в одной транзакции) |
| permanent-ошибка / исчерпание | `failed` |
| отмена | `cancelled` |
| тайм-аут | `timed_out` |
| рестарт в режиме `requeue` | снова `pending`, попытка `interrupted` |
| рестарт в режиме `fail` | `failed`, `interrupted_by_restart` |

## 6. Наблюдаемость

Каждое событие — JSON с белым списком полей. Пишутся `correlation_id`
(заголовок `X-Correlation-ID` или сгенерированный), `job_id`,
`submission_id`, `attempt_no`, `status`, `duration_ms`, `error_code`,
`analyzer_id`, `analyzer_version`, `report_id`, `decision_id`, `teacher_id`,
`outcome`, `retry_delay_ms`, `method`, `path`, `http_status`.

Полный код сдачи, текст, токены, заголовки `Authorization` и секреты не
входят в схему события и отбрасываются, даже если передать их в fields.
`error_message` в журнал не пишется (только `error_code`). Тест
`test_lab4_logging.py` подставляет секрет в ошибку анализатора и проверяет,
что он не попал в журнал.

Пример события:

```json
{"event":"attempt_finished","timestamp":"2026-12-13T19:36:33+00:00",
 "correlation_id":"cor-...","job_id":"job-...","attempt_no":2,
 "status":"succeeded","duration_ms":7,"error_code":null,
 "analyzer_id":"controlled"}
```

Сводка `GET /diagnostics/summary` (teacher) и `python -m lab4.cli summary`:
число job по статусам, число попыток, число повторов и job с повторами,
время обработки (avg/median/p95/max), коды ошибок. Отдельная платформа
мониторинга не требуется; формат совместим с любым JSON-коллектором.

## 7. Readiness и liveness

| Маршрут | Что проверяет | Поведение |
|---|---|---|
| `/health/live` | жив ли процесс | 200 `alive` всегда, пока event loop отвечает |
| `/health/ready` | БД (`SELECT 1`), остановка executor | 200 `ready` или 503 `not_ready` + причина |

При недоступной БД liveness остаётся 200, readiness — 503
`database_unavailable`. Ошибка commit и недоступность БД на маршрутах
возвращают 503 `dependency_unavailable`; запрос можно безопасно повторить,
idempotency-ключ и уникальные ограничения не создают дублей. Подключение к
БД ограничено по времени (`LAB4_DB_CONNECT_TIMEOUT`, по умолчанию 3 с),
поэтому readiness и CLI завершаются ошибкой быстро, а не ждут системный
тайм-аут; `python -m lab4.cli summary` печатает JSON с `status: error` и
кодом возврата 1.

## 8. Решения преподавателя

`TeacherDecision` хранится отдельно от `AnalysisReport`:
`decision_id`, `report_id`, `teacher_id`, `outcome`, `rationale`,
`created_at`. Допустимые outcome: `no_issue`, `needs_clarification`,
`policy_violation`.

- решение создаёт только роль `teacher`; анализатор не имеет такого кода
  пути (`test_analyzer_does_not_create_teacher_decision`);
- `policy_violation` требует непустое `rationale`; score его не заполняет —
  проверка есть и в Pydantic-схеме, и в сервисе;
- два решения сохраняются как история (append-only), порядок по `created_at`;
- студент не может принять решение; преподаватель другого задания получает
  404, как и для несуществующего отчёта;
- студент получает `GET /submissions/{id}/feedback`: свой отчёт и последнее
  разрешённое решение; полная история решений доступна только преподавателю.

Сквозной сценарий: `python scripts/lab4_demo.py` → `reports/lab4-demo.md`
(студент + AI-декларация → анализ → основания → два решения → обратная
связь → сводка).

## 9. Эксперименты и измерения

Скрипт `python scripts/lab4_experiments.py`, результат —
`reports/lab4-experiments.json`, seed `20261210`, in-memory хранилище.
Это воспроизводимые сценарии отказов, а не обещание production-пропускной
способности.

| Сценарий | Результат |
|---|---|
| transient ×2, затем успех | 3 вызова, задержки 23.33 и 42.41 мс, 1 канонический отчёт |
| исчерпание повторов | 3 попытки, `failed`, `retry_exhausted` |
| permanent-ошибка | 1 вызов, без задержки, `permanent_analyzer_error` |
| crash до сохранения | `running` + 0 отчётов → recovery `requeued=1` → `succeeded`, 1 отчёт, попытки `succeeded/interrupted/succeeded` |
| crash после сохранения | повторная запись → 1 отчёт; новый startup-проход `scanned=0` |
| БД недоступна | `ready` → `not_ready / database_unavailable`, liveness не меняется |
| 50 job, каждая 5-я падает один раз | 60 попыток, 10 повторов, 50 успехов, 0 ошибок, 0.1508 с, 331.58 job/s |

Проверки: `python -m pytest -q` — **98 passed, 10 skipped** в окружении без
PostgreSQL. Пропущены только SQL-тесты, которым нужен реальный PostgreSQL;
они запускаются при заданном `LAB3_DATABASE_URL` и в Compose.

## 10. Релиз

```bash
cp .env.example .env       # Windows: Copy-Item .env.example .env
# заменить POSTGRES_PASSWORD и LAB3_AUTH_TOKENS
docker compose up --build
```

- `Dockerfile`: python:3.12-slim, установка пакета, миграции при старте,
  uvicorn `lab4.server:app --factory`.
- `docker-compose.yml`: API + PostgreSQL 17, том БД, `depends_on:
  service_healthy`, healthcheck БД `pg_isready`, healthcheck API
  `/health/ready`; секреты только через окружение/`.env`.
- `.env` в `.gitignore`; `.env.example` содержит только заполнители.
- Проверка конфигурации: `docker compose --env-file .env.example config -q`
  завершилась с кодом 0.
- В окружении выполнения этой работы Docker daemon не запущен, поэтому
  `docker compose up --build` здесь не выполнялся; локально проверены
  миграции через SQLAlchemy-метаданные, API через ASGI-тесты и сборка
  Compose-конфигурации. Для приёмки нужен запуск по README в чистом
  окружении с Docker — команды и ожидаемый результат приведены выше.

## 11. Обязательные проверки

| Проверка | Где |
|---|---|
| crash до сохранения и после сохранения | `test_lab4_recovery.py`, `lab4_experiments.py` |
| исчерпание повторов | `test_retry_exhaustion_is_explicit` |
| permanent-ошибка без повтора | `test_permanent_error_is_not_retried` |
| недоступная БД | `test_database_unavailable_then_request_retry_succeeds`, readiness-тест |
| ошибка commit и повтор запроса | `test_commit_error_is_503_and_retry_is_idempotent`, `test_lab4_sql.py` |
| повторная запись результата | `test_crash_after_save_does_not_duplicate_canonical_report` |
| отсутствие секретов в логах | `test_logs_contain_required_fields_and_no_secrets` |
| анализатор не создаёт TeacherDecision | `test_analyzer_does_not_create_teacher_decision` |
| чужой не читает отчёт и не принимает решение | `test_teacher_decision_route_and_access_boundaries`, тесты ЛР 3 |
| policy_violation без rationale | `test_policy_violation_requires_nonempty_rationale`, API-тест |

## 12. Ограничения

- Один экземпляр сервиса и один worker в процессе; очередь не
  распределённая. Для нескольких реплик нужен outbox/durable queue —
  углублённый уровень, здесь не реализован.
- Startup-восстановление не повторяет внешнюю операцию, если неизвестно,
  завершилась ли она; идемпотентность обеспечивается только записью
  канонического отчёта. Внешние побочные эффекты анализаторов должны быть
  идемпотентны сами.
- Auth учебный: фиксированные непрозрачные токены из окружения, без
  управления аккаунтами, ротации и scopes.
- Нет безопасного исполнения кода студента: анализаторы читают текст, но
  не запускают его. Это важно не называть production-системой.
- Score и similarity — сигнал для ручного разбора, а не доказательство
  нарушения; outcome присваивает только преподаватель.
- Метрики получены на синтетической in-memory нагрузке. ~330 job/s не
  переносится на реальный поток и PostgreSQL; медиана времени обработки
  около нуля из-за отсутствия I/O в демо-анализаторе.
- SQL-тесты и Compose требуют PostgreSQL/Docker; без них 10 тестов
  пропускаются, а не считаются пройденными.
- Docker-образ в этом окружении не собирался (daemon недоступен);
  конфигурация Compose проверена статически.

## 13. Воспроизводимость

```bash
$env:PYTHONPATH="$PWD\src"   # если в окружении есть другой editable-пакет lab1/lab3
python -m pytest -q
python scripts/lab4_demo.py
python scripts/lab4_experiments.py
docker compose --env-file .env.example config -q
```

Ожидаемо: 98 passed / 10 skipped без PostgreSQL; демо создаёт
`reports/lab4-demo.md`; эксперименты — `reports/lab4-experiments.json`;
`compose config` завершается кодом 0. `PYTHONPATH` нужен только локально:
скрипты сами добавляют `src/`, а в Docker пакет устанавливается в образ.
Для полного прогона с БД:

```bash
$env:LAB3_DATABASE_URL='postgresql+psycopg://lab3:lab3@127.0.0.1:55432/lab3'
alembic upgrade head
python -m pytest -q
```

## 14. Локальное изменение для защиты

Пример расширения, которое не ломает контракт: добавить новый временный
код ошибки провайдера (`RateLimitedError(TransientAnalyzerError)`) и
проверить, что политика повторяет его, а в журнале появляется
`error_code=rate_limited`. Классификация уже открыта для подклассов
`TransientAnalyzerError`; тест добавляется в `test_lab4_retry.py` без
изменения исполнителя и API.

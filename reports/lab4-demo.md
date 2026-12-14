# Демонстрационный сценарий ЛР 4

Сгенерировано `python scripts/lab4_demo.py` на in-memory хранилище.
В релизном режиме те же маршруты работают с PostgreSQL из Compose.

## 1. Студент отправляет работу и AI-декларацию

`POST /submissions` → **201**

```json
{
  "status": "accepted",
  "submission": {
    "submission_id": "demo-submission-1",
    "student_id": "student-1",
    "assignment_id": "assignment-demo",
    "submitted_at": "2026-12-10T10:00:00+00:00",
    "text": "Разбор задачи и выводы.\nВторой абзац с объяснением.",
    "code": "def solve(values):\n    return sorted(values)\n",
    "ai_used": true,
    "ai_declaration": "ИИ помог проверить синтаксис и подсказал тестовые примеры.",
    "content_hash": "3684ac6cd96ec4d0e42d65c496dc3a08bd03f4b77a45b64f9bec33bd744f6525",
    "family_id": null,
    "version": 1,
    "provenance": null
  }
}
```

## 2. Анализатор строит отчёт

`POST .../analysis` → **202**, job `job-d2eef4ae5c904d9ca048cffe47dcd83f`, статус `succeeded`

```json
{
  "analyzer_id": "length",
  "analyzer_version": "1.0.0",
  "rubric_feedback": [
    "Непустых строк текста: 2.",
    "Непустых строк кода: 2."
  ],
  "score": null,
  "similarity": null,
  "evidence": [
    {
      "line_start": 1,
      "line_end": 2,
      "explanation": "Диапазон строк текста"
    },
    {
      "line_start": 1,
      "line_end": 2,
      "explanation": "Диапазон строк кода"
    }
  ]
}
```

## 3. Преподаватель читает основания

История решений до разбора: **0** (анализатор решение не создаёт).

## 4. Границы доступа

Студент → **403** `teacher_required`; чужой преподаватель → **404** (объект не раскрывается).

## 5. policy_violation требует rationale

Пустой rationale → **422** (схема/предметная проверка).

## 6. Два решения сохраняются как история

Созданы решения **201/201**, в истории **2** записи:

```json
[
  {
    "decision_id": "dec-5ef92f6347c74e85be863772069b0845",
    "report_id": "rep-aac5d8754c9e4983a1d57893f69ccb44",
    "teacher_id": "teacher-1",
    "outcome": "needs_clarification",
    "rationale": "Нужно уточнить, какие фрагменты кода сгенерированы ИИ.",
    "created_at": "2026-12-14T17:20:24.218537+00:00"
  },
  {
    "decision_id": "dec-8acb2ab031e74fdfbb94e60a1a5415df",
    "report_id": "rep-aac5d8754c9e4983a1d57893f69ccb44",
    "teacher_id": "teacher-1",
    "outcome": "no_issue",
    "rationale": "Декларация дополнена, замечаний нет.",
    "created_at": "2026-12-14T17:20:24.221740+00:00"
  }
]
```

## 7. Студент получает отчёт и разрешённую обратную связь

```json
[
  {
    "report": {
      "report_id": "rep-aac5d8754c9e4983a1d57893f69ccb44",
      "job_id": "job-d2eef4ae5c904d9ca048cffe47dcd83f",
      "analyzer_id": "length",
      "analyzer_version": "1.0.0",
      "payload": {
        "analyzer_id": "length",
        "analyzer_version": "1.0.0",
        "rubric_feedback": [
          "Непустых строк текста: 2.",
          "Непустых строк кода: 2."
        ],
        "score": null,
        "similarity": null,
        "evidence": [
          {
            "line_start": 1,
            "line_end": 2,
            "explanation": "Диапазон строк текста"
          },
          {
            "line_start": 1,
            "line_end": 2,
            "explanation": "Диапазон строк кода"
          }
        ]
      },
      "created_at": "2026-12-14T17:20:24.206905+00:00"
    },
    "decision": {
      "decision_id": "dec-8acb2ab031e74fdfbb94e60a1a5415df",
      "report_id": "rep-aac5d8754c9e4983a1d57893f69ccb44",
      "teacher_id": "teacher-1",
      "outcome": "no_issue",
      "rationale": "Декларация дополнена, замечаний нет.",
      "created_at": "2026-12-14T17:20:24.221740+00:00"
    }
  }
]
```

## 8. Сводка диагностики

```json
{
  "summary": {
    "jobs_total": 1,
    "jobs_by_status": {
      "pending": 0,
      "running": 0,
      "succeeded": 1,
      "failed": 0,
      "cancelled": 0,
      "timed_out": 0
    },
    "attempts_total": 1,
    "retries": 0,
    "retried_jobs": 0,
    "processing_ms": {
      "avg": 1.0,
      "median": 1,
      "p95": 1.0,
      "max": 1
    },
    "error_codes": {}
  },
  "retry_policy": {
    "max_attempts": 3,
    "base_delay": 0.05,
    "max_delay": 1.0,
    "jitter_ratio": 0.2,
    "seed": 20261210,
    "retry_on_timeout": true,
    "policy": "exponential_backoff_with_seeded_jitter"
  }
}
```

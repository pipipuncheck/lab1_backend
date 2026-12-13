"""Сквозной демонстрационный сценарий ЛР 4 (без PostgreSQL).

Студент отправляет работу и AI-декларацию → анализатор строит отчёт →
преподаватель читает основания и сохраняет решение → студент получает
отчёт и разрешённую обратную связь. История решений append-only.

Запуск: python scripts/lab4_demo.py
Результат: reports/lab4-demo.md
"""

from __future__ import annotations

import asyncio
import json
import logging
import selectors
import sys
from pathlib import Path

import httpx
from httpx import ASGITransport

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lab1.analyzers import LengthAnalyzer  # noqa: E402
from lab3.adapters import Lab1AnalyzerAdapter  # noqa: E402
from lab3.auth import StaticTokenAuth, TokenEntry  # noqa: E402
from lab4.api import create_app  # noqa: E402
from lab4.app import build_service, load_assignments  # noqa: E402
from lab4.persistence import Lab4InMemoryStore  # noqa: E402
from lab4.retry import RetryPolicy  # noqa: E402

AUTH = StaticTokenAuth(
    {
        "student-token": TokenEntry(role="student", subject_id="student-1"),
        "teacher-token": TokenEntry(
            role="teacher", subject_id="teacher-1", assignment_id="assignment-demo"
        ),
        "other-teacher-token": TokenEntry(
            role="teacher", subject_id="teacher-2", assignment_id="other-assignment"
        ),
    }
)

SUBMISSION = {
    "submission_id": "demo-submission-1",
    "student_id": "student-1",
    "assignment_id": "assignment-demo",
    "submitted_at": "2026-12-10T10:00:00+00:00",
    "text": "Разбор задачи и выводы.\nВторой абзац с объяснением.",
    "code": "def solve(values):\n    return sorted(values)\n",
    "ai_used": True,
    "ai_declaration": "ИИ помог проверить синтаксис и подсказал тестовые примеры.",
}


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def scenario() -> tuple[list[str], dict[str, object]]:
    lines: list[str] = []
    store = Lab4InMemoryStore()
    service = build_service(
        store,
        {"length": Lab1AnalyzerAdapter(LengthAnalyzer())},
        assignments=load_assignments(ROOT / "data" / "assignments.json"),
        retry_policy=RetryPolicy(max_attempts=3, seed=20261210),
    )
    app = create_app(service, AUTH, recover_on_startup=False)
    summary: dict[str, object] = {}

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://demo"
    ) as http:
        lines.append("## 1. Студент отправляет работу и AI-декларацию\n")
        response = await http.post(
            "/submissions", json=SUBMISSION, headers=headers("student-token")
        )
        lines.append(f"`POST /submissions` → **{response.status_code}**\n")
        lines.append(
            "```json\n" + json.dumps(response.json(), ensure_ascii=False, indent=2) + "\n```\n"
        )

        lines.append("## 2. Анализатор строит отчёт\n")
        started = await http.post(
            "/submissions/demo-submission-1/analysis",
            json={
                "idempotency_key": "demo-key-1",
                "analyzer_id": "length",
                "config_hash": "demo-cfg",
            },
            headers=headers("student-token"),
        )
        job_id = started.json()["job"]["job_id"]
        await service.executor.wait(job_id)
        job = (await http.get(f"/jobs/{job_id}", headers=headers("student-token"))).json()
        lines.append(
            f"`POST .../analysis` → **{started.status_code}**, job `{job_id}`, "
            f"статус `{job['job']['status']}`\n"
        )

        reports = (
            await http.get(
                "/submissions/demo-submission-1/reports",
                headers=headers("student-token"),
            )
        ).json()["reports"]
        report = reports[0]
        lines.append(
            "```json\n"
            + json.dumps(report["payload"], ensure_ascii=False, indent=2)
            + "\n```\n"
        )

        lines.append("## 3. Преподаватель читает основания\n")
        decisions = (
            await http.get(
                f"/reports/{report['report_id']}/decisions",
                headers=headers("teacher-token"),
            )
        ).json()["decisions"]
        lines.append(
            f"История решений до разбора: **{len(decisions)}** (анализатор решение не создаёт).\n"
        )

        lines.append("## 4. Границы доступа\n")
        student_decision = await http.post(
            f"/reports/{report['report_id']}/decisions",
            json={"outcome": "no_issue", "rationale": "Студент не решает."},
            headers=headers("student-token"),
        )
        foreign = await http.post(
            f"/reports/{report['report_id']}/decisions",
            json={"outcome": "no_issue", "rationale": "Чужое задание."},
            headers=headers("other-teacher-token"),
        )
        lines.append(
            f"Студент → **{student_decision.status_code}** "
            f"`{student_decision.json()['code']}`; чужой преподаватель → "
            f"**{foreign.status_code}** (объект не раскрывается).\n"
        )

        lines.append("## 5. policy_violation требует rationale\n")
        invalid = await http.post(
            f"/reports/{report['report_id']}/decisions",
            json={"outcome": "policy_violation", "rationale": "   "},
            headers=headers("teacher-token"),
        )
        lines.append(
            f"Пустой rationale → **{invalid.status_code}** (схема/предметная проверка).\n"
        )

        lines.append("## 6. Два решения сохраняются как история\n")
        first = await http.post(
            f"/reports/{report['report_id']}/decisions",
            json={
                "outcome": "needs_clarification",
                "rationale": "Нужно уточнить, какие фрагменты кода сгенерированы ИИ.",
            },
            headers=headers("teacher-token"),
        )
        second = await http.post(
            f"/reports/{report['report_id']}/decisions",
            json={
                "outcome": "no_issue",
                "rationale": "Декларация дополнена, замечаний нет.",
            },
            headers=headers("teacher-token"),
        )
        history = (
            await http.get(
                f"/reports/{report['report_id']}/decisions",
                headers=headers("teacher-token"),
            )
        ).json()["decisions"]
        lines.append(
            f"Созданы решения **{first.status_code}/{second.status_code}**, "
            f"в истории **{len(history)}** записи:\n\n"
            "```json\n"
            + json.dumps(history, ensure_ascii=False, indent=2)
            + "\n```\n"
        )

        lines.append("## 7. Студент получает отчёт и разрешённую обратную связь\n")
        feedback = (
            await http.get(
                "/submissions/demo-submission-1/feedback",
                headers=headers("student-token"),
            )
        ).json()["feedback"]
        lines.append(
            "```json\n" + json.dumps(feedback, ensure_ascii=False, indent=2) + "\n```\n"
        )

        lines.append("## 8. Сводка диагностики\n")
        diagnostics = (
            await http.get("/diagnostics/summary", headers=headers("teacher-token"))
        ).json()
        summary = diagnostics
        lines.append(
            "```json\n" + json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n```\n"
        )

    await service.executor.stop()
    return lines, summary


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    logging.getLogger("lab4.events").setLevel(logging.WARNING)
    loop_factory = lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    lines, _summary = asyncio.run(scenario(), loop_factory=loop_factory)
    header = (
        "# Демонстрационный сценарий ЛР 4\n\n"
        "Сгенерировано `python scripts/lab4_demo.py` на in-memory хранилище.\n"
        "В релизном режиме те же маршруты работают с PostgreSQL из Compose.\n\n"
    )
    destination = ROOT / "reports" / "lab4-demo.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(header + "\n".join(lines), encoding="utf-8")
    print(header + "\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CLI ЛР 4: диагностика, история решений и восстановление."""

from __future__ import annotations

import argparse
import asyncio
import json
import selectors
import sys

from lab3.models import Principal

from lab4.app import build_app
from lab4.logging import safe_error
from lab4.models import DecisionOutcome, TeacherDecisionInput


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


async def _run(args: argparse.Namespace) -> int:
    bundle = build_app(recover_on_startup=False)
    service = bundle.service
    try:
        try:
            if args.command == "summary":
                _print(
                    {
                        "summary": await service.summary(),
                        "retry_policy": service.retry_description(),
                    }
                )
            elif args.command == "recover":
                report = await service.startup_recover(args.mode)
                for job in await service.store.list_jobs():
                    if job.status.value in {"pending", "running"}:
                        await service.executor.wait(job.job_id)
                _print(report.as_dict())
            elif args.command == "attempts":
                principal = Principal(
                    role="teacher", subject_id="cli", assignment_id=args.assignment
                )
                await service.get_job(args.job_id, principal)
                attempts = await service._lab4_store.list_attempts(args.job_id)
                _print([attempt.as_dict() for attempt in attempts])
            elif args.command == "decisions":
                principal = Principal(
                    role="teacher", subject_id="cli", assignment_id=args.assignment
                )
                decisions = await service.list_decisions(args.report_id, principal)
                _print([decision.as_dict() for decision in decisions])
            elif args.command == "decide":
                principal = Principal(
                    role="teacher", subject_id="cli", assignment_id=args.assignment
                )
                decision = await service.decide(
                    args.report_id,
                    TeacherDecisionInput(
                        outcome=DecisionOutcome(args.outcome), rationale=args.rationale
                    ),
                    principal,
                )
                _print(decision.as_dict())
            elif args.command == "feedback":
                principal = Principal(
                    role="teacher", subject_id="cli", assignment_id=args.assignment
                )
                _print(await service.feedback(args.submission, principal))
            else:
                return 2
        except Exception as exc:  # БД/сеть: короткий JSON вместо трейсбека
            _print(
                {
                    "status": "error",
                    "error": type(exc).__name__,
                    "message": safe_error(exc),
                }
            )
            return 1
    finally:
        await service.executor.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lab4")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("summary", help="сводка по статусам, времени и повторам")

    recover = sub.add_parser("recover", help="выполнить startup-восстановление")
    recover.add_argument("--mode", choices=["requeue", "fail"], default="requeue")

    attempts = sub.add_parser("attempts", help="история попыток job")
    attempts.add_argument("job_id")
    attempts.add_argument("--assignment", required=True)

    decisions = sub.add_parser("decisions", help="история решений по отчёту")
    decisions.add_argument("report_id")
    decisions.add_argument("--assignment", required=True)

    decide = sub.add_parser("decide", help="сохранить решение преподавателя")
    decide.add_argument("report_id")
    decide.add_argument("--assignment", required=True)
    decide.add_argument("--outcome", required=True, choices=[o.value for o in DecisionOutcome])
    decide.add_argument("--rationale", default="")

    feedback = sub.add_parser("feedback", help="отчёт и последнее решение для сдачи")
    feedback.add_argument("submission")
    feedback.add_argument("--assignment", required=True)

    args = parser.parse_args(argv)
    loop_factory = lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    return asyncio.run(_run(args), loop_factory=loop_factory)


if __name__ == "__main__":
    sys.exit(main())

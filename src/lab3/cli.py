"""Минимальный CLI ЛР 3: тестовый адаптер поверх сервисного слоя."""

from __future__ import annotations

import argparse
import asyncio
import json
import selectors
import sys
from pathlib import Path

from lab1.models import SubmissionInput
from pydantic import ValidationError

from lab3.app import build_app
from lab3.models import AnalysisRequest, Principal


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


async def _run(args: argparse.Namespace) -> int:
    bundle = build_app(recover_on_startup=False)
    service = bundle.service
    try:
        if args.command == "ingest":
            for line in Path(args.file).read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    data = SubmissionInput.model_validate_json(line)
                except ValidationError as exc:
                    _print({"status": "error", "errors": exc.errors()})
                    continue
                status, submission = await service.ingest(data)
                _print({"status": status.value, "submission_id": submission.submission_id})
        elif args.command == "submit":
            principal = Principal(role="teacher", subject_id="cli", assignment_id=args.assignment)
            job, created = await service.submit(
                args.submission,
                AnalysisRequest(
                    idempotency_key=args.key,
                    analyzer_id=args.analyzer,
                    config_hash=args.config_hash,
                ),
                principal,
            )
            await service.executor.wait(job.job_id)
            final = await service.get_job(job.job_id, principal)
            _print({"created": created, "job": final.as_dict()})
        elif args.command == "status":
            principal = Principal(role="teacher", subject_id="cli", assignment_id=args.assignment)
            job = await service.get_job(args.job_id, principal)
            _print(job.as_dict())
        elif args.command == "report":
            principal = Principal(role="teacher", subject_id="cli", assignment_id=args.assignment)
            reports = await service.get_reports(args.submission, principal)
            _print([report.as_dict() for report in reports])
        elif args.command == "cancel":
            principal = Principal(role="teacher", subject_id="cli", assignment_id=args.assignment)
            job = await service.cancel(args.job_id, principal)
            _print(job.as_dict())
        else:
            return 2
    finally:
        await service.executor.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lab3")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="загрузить JSONL сдач")
    ingest.add_argument("file")

    submit = sub.add_parser("submit", help="поставить задание на анализ")
    submit.add_argument("submission")
    submit.add_argument("--key", required=True)
    submit.add_argument("--analyzer", default="length")
    submit.add_argument("--config-hash", default="default")
    submit.add_argument("--assignment", required=True)

    status = sub.add_parser("status")
    status.add_argument("job_id")
    status.add_argument("--assignment", required=True)

    report = sub.add_parser("report")
    report.add_argument("submission")
    report.add_argument("--assignment", required=True)

    cancel = sub.add_parser("cancel")
    cancel.add_argument("job_id")
    cancel.add_argument("--assignment", required=True)

    args = parser.parse_args(argv)
    loop_factory = lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    return asyncio.run(_run(args), loop_factory=loop_factory)


if __name__ == "__main__":
    sys.exit(main())

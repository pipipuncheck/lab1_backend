"""Загрузка учебного корпуса через потоковые JSONL-источники."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from lab1.errors import SubmissionError
from lab1.models import Assignment, Submission
from lab1.parser import parse_submission_line
from lab1.repository import InMemorySubmissionRepository
from lab1.sources import JSONLSource
from lab2.models import CorpusStats, PairRecord


class CorpusError(RuntimeError):
    """Корпус не соответствует ожидаемому контракту."""


@dataclass(frozen=True)
class Corpus:
    data_dir: Path
    assignments: dict[str, Assignment]
    repository: InMemorySubmissionRepository
    pairs: tuple[PairRecord, ...]

    def submission(self, submission_id: str) -> Submission:
        item = self.repository.get(submission_id)
        if item is None:
            raise CorpusError(f"Нет сдачи {submission_id!r}")
        return item

    def stats(self) -> CorpusStats:
        submissions = self.repository.list_all()
        families = {item.family_id for item in submissions if item.family_id}
        students = {item.student_id for item in submissions}
        template_pairs = sum(1 for pair in self.pairs if pair.labels.template_only)
        derivation_pairs = sum(1 for pair in self.pairs if pair.labels.derivation_relation)
        tuning = sum(1 for pair in self.pairs if pair.split == "tuning")
        return CorpusStats(
            submissions=len(submissions),
            assignments=len(self.assignments),
            families=len(families),
            students=len(students),
            pairs=len(self.pairs),
            tuning_pairs=tuning,
            evaluation_pairs=len(self.pairs) - tuning,
            template_pairs=template_pairs,
            derivation_pairs=derivation_pairs,
        )


def load_assignments(path: str | Path) -> dict[str, Assignment]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise CorpusError("assignments.json должен содержать объект")
    assignments: dict[str, Assignment] = {}
    for assignment_id, payload in raw.items():
        if not isinstance(payload, dict):
            raise CorpusError(f"Задание {assignment_id!r}: ожидался объект")
        assignments[assignment_id] = Assignment(
            assignment_id=assignment_id,
            requirements=tuple(payload.get("requirements", ())),
            allowed_templates=tuple(payload.get("allowed_templates", ())),
            template_code=payload.get("template_code", ""),
            template_version=str(payload.get("template_version", "1")),
        )
    return assignments


def load_submissions(path: str | Path) -> InMemorySubmissionRepository:
    repository = InMemorySubmissionRepository()
    errors: list[str] = []
    for line_number, line in JSONLSource(path):
        try:
            submission = parse_submission_line(line)
            repository.add_idempotently(submission)
        except SubmissionError as exc:
            errors.append(f"строка {line_number}: {exc.issue.code}: {exc.issue.message}")
    if errors:
        raise CorpusError("Ошибки корпуса:\n" + "\n".join(errors))
    return repository


def load_pairs(path: str | Path) -> tuple[PairRecord, ...]:
    pairs: list[PairRecord] = []
    for line_number, line in JSONLSource(path):
        try:
            pairs.append(PairRecord.model_validate_json(line))
        except Exception as exc:  # pydantic ValidationError с понятным контекстом
            raise CorpusError(f"Пара в строке {line_number}: {exc}") from exc
    return tuple(pairs)


def validate_corpus(corpus: Corpus) -> None:
    families_by_split: dict[str, set[str]] = {"tuning": set(), "evaluation": set()}
    for pair in corpus.pairs:
        left = corpus.repository.get(pair.left_submission_id)
        right = corpus.repository.get(pair.right_submission_id)
        if left is None or right is None:
            raise CorpusError(f"{pair.pair_id}: ссылка на несуществующую сдачу")
        if left.assignment_id != pair.assignment_id or right.assignment_id != pair.assignment_id:
            raise CorpusError(f"{pair.pair_id}: assignment_id не совпадает со сдачами")
        if left.student_id == right.student_id:
            raise CorpusError(f"{pair.pair_id}: пара должна быть от разных студентов")
        for submission in (left, right):
            if submission.family_id:
                families_by_split[pair.split].add(submission.family_id)
    intersection = families_by_split["tuning"] & families_by_split["evaluation"]
    if intersection:
        raise CorpusError(f"Семейства попали в оба split: {sorted(intersection)}")


def load_corpus(data_dir: str | Path) -> Corpus:
    root = Path(data_dir)
    assignments = load_assignments(root / "assignments.json")
    repository = load_submissions(root / "submissions.jsonl")
    pairs = load_pairs(root / "pairs.jsonl")
    corpus = Corpus(
        data_dir=root,
        assignments=assignments,
        repository=repository,
        pairs=pairs,
    )
    validate_corpus(corpus)
    return corpus

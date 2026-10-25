"""Генератор учебного корпуса ЛР 2.

Корпус синтетический: исходные решения написаны для лабораторной работы,
варианты получены точным копированием, переименованием/переформатированием.
Никакие реальные работы студентов не используются.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

ASSIGNMENTS = {
    "stats-basic": {
        "requirements": [
            "Прочитать целые числа из stdin",
            "Вывести count, sum, min, max, mean",
            "Обработать пустой ввод",
        ],
        "allowed_templates": [],
        "template_version": "1.0",
        "template_code": '''import sys

def read_numbers():
    text = sys.stdin.read()
    return [int(part) for part in text.split()]

def main():
    numbers = read_numbers()
    print(numbers)

if __name__ == "__main__":
    main()
''',
    },
    "text-frequency": {
        "requirements": [
            "Прочитать текст из stdin",
            "Посчитать частоты слов",
            "Вывести top-5 с сортировкой по частоте и слову",
        ],
        "allowed_templates": [],
        "template_version": "1.0",
        "template_code": '''import sys

def read_text():
    return sys.stdin.read()

def main():
    text = read_text()
    print(text)

if __name__ == "__main__":
    main()
''',
    },
    "inventory": {
        "requirements": [
            "Реализовать Inventory.add и Inventory.total",
            "Поддержать несколько позиций и повторное добавление",
            "Показать демонстрационный сценарий",
        ],
        "allowed_templates": [],
        "template_version": "1.0",
        "template_code": '''import sys

class Inventory:
    def __init__(self):
        self.items = []

    def add(self, name, quantity):
        pass

    def total(self):
        return 0

def main():
    inventory = Inventory()
    inventory.add("pen", 3)
    print(inventory.total())

if __name__ == "__main__":
    main()
''',
    },
}

BASE_SOURCES = {
    "f01": '''import sys

def read_numbers():
    text = sys.stdin.read()
    return [int(part) for part in text.split()]

def main():
    numbers = read_numbers()
    if not numbers:
        print("no data")
        return
    total = 0
    smallest = numbers[0]
    largest = numbers[0]
    for value in numbers:
        total += value
        if value < smallest:
            smallest = value
        if value > largest:
            largest = value
    mean = total / len(numbers)
    print(f"count={len(numbers)} sum={total} min={smallest} max={largest} mean={mean:.2f}")

if __name__ == "__main__":
    main()
''',
    "f02": '''import sys

def read_numbers():
    text = sys.stdin.read()
    return [int(part) for part in text.split()]

def main():
    numbers = read_numbers()
    if len(numbers) == 0:
        print("no data")
        return
    total = sum(numbers)
    print("count=%d sum=%d min=%d max=%d mean=%.2f" % (len(numbers), total, min(numbers), max(numbers), total / len(numbers)))

if __name__ == "__main__":
    main()
''',
    "f03": '''def summarize(values):
    if not values:
        return None
    ordered = sorted(values)
    return len(ordered), sum(ordered), ordered[0], ordered[-1], sum(ordered) / len(ordered)

def parse(raw):
    return [int(item) for item in raw.split()]

def main():
    raw = input()
    result = summarize(parse(raw))
    if result is None:
        print("empty")
    else:
        print(result)

main()
''',
    "f04": '''import statistics

def load():
    data = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        data.extend(int(x) for x in line.split())
    return data

def report(values):
    if not values:
        print("empty")
        return
    print(len(values), sum(values), min(values), max(values), round(statistics.mean(values), 2))

report(load())
''',
    "f05": '''import re
import sys

def read_text():
    return sys.stdin.read()

def main():
    text = read_text().lower()
    words = re.findall(r"[a-zа-я]+", text)
    counts = {}
    for word in words:
        counts[word] = counts.get(word, 0) + 1
    top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    for word, count in top:
        print(word, count)

if __name__ == "__main__":
    main()
''',
    "f06": '''import sys

def read_text():
    return sys.stdin.read()

def main():
    text = read_text()
    words = []
    current = ""
    for char in text.lower():
        if char.isalpha():
            current += char
        elif current:
            words.append(current)
            current = ""
    if current:
        words.append(current)
    table = {}
    for word in words:
        table[word] = table.get(word, 0) + 1
    ordered = sorted(table, key=lambda word: (-table[word], word))
    for word in ordered[:5]:
        print(word, table[word])

if __name__ == "__main__":
    main()
''',
    "f07": '''import sys
from collections import Counter

def read_text():
    return sys.stdin.read()

def main():
    text = read_text()
    words = []
    for chunk in text.lower().replace(".", " ").replace(",", " ").split():
        if chunk.isalpha():
            words.append(chunk)
    counter = Counter(words)
    for word, amount in sorted(counter.items(), key=lambda pair: (-pair[1], pair[0]))[:5]:
        print(f"{word}: {amount}")

if __name__ == "__main__":
    main()
''',
    "f08": '''from dataclasses import dataclass

@dataclass
class Item:
    name: str
    quantity: int

class Inventory:
    def __init__(self):
        self.items = []

    def add(self, name, quantity):
        self.items.append(Item(name, quantity))

    def remove(self, name, quantity):
        for item in self.items:
            if item.name == name:
                item.quantity -= quantity
                break

    def total(self):
        return sum(item.quantity for item in self.items)

def main():
    inventory = Inventory()
    inventory.add("pen", 3)
    inventory.add("book", 2)
    inventory.remove("pen", 1)
    print(inventory.total())

if __name__ == "__main__":
    main()
''',
    "f09": '''from collections import defaultdict

class Inventory:
    def __init__(self):
        self.items = []

    def add(self, name, quantity):
        found = False
        for item in self.items:
            if item[0] == name:
                item[1] += quantity
                found = True
                break
        if not found:
            self.items.append([name, quantity])

    def total(self):
        result = 0
        for name, quantity in self.items:
            result += quantity
        return result

def main():
    inventory = Inventory()
    inventory.add("pen", 3)
    inventory.add("book", 2)
    inventory.add("pen", 1)
    print(inventory.total())

if __name__ == "__main__":
    main()
''',
    "f10": '''def build_inventory(entries):
    result = {}
    for name, amount in entries:
        result[name] = result.get(name, 0) + amount
    return result

def total(stock):
    return sum(stock.values())

def main():
    stock = build_inventory([("pen", 3), ("book", 2), ("pen", 1)])
    print(total(stock))

main()
''',
}

FAMILY_ASSIGNMENT = {
    "f01": "stats-basic",
    "f02": "stats-basic",
    "f03": "stats-basic",
    "f04": "stats-basic",
    "f05": "text-frequency",
    "f06": "text-frequency",
    "f07": "text-frequency",
    "f08": "inventory",
    "f09": "inventory",
    "f10": "inventory",
}

FAMILY_SPLIT = {
    "f01": "tuning",
    "f02": "tuning",
    "f03": "evaluation",
    "f04": "evaluation",
    "f05": "tuning",
    "f06": "evaluation",
    "f07": "evaluation",
    "f08": "tuning",
    "f09": "tuning",
    "f10": "evaluation",
}

TEMPLATE_FAMILIES = {"f01", "f02", "f05", "f06", "f07", "f08", "f09"}


class _Renamer(ast.NodeTransformer):
    def __init__(self, protected: set[str]) -> None:
        self.protected = protected
        self.mapping: dict[str, str] = {}

    def _rename(self, value: str) -> str:
        if value in self.protected:
            return value
        if value not in self.mapping:
            self.mapping[value] = f"renamed_{len(self.mapping)}"
        return self.mapping[value]

    def visit_Name(self, node: ast.Name) -> ast.AST:
        node.id = self._rename(node.id)
        return node

    def visit_arg(self, node: ast.arg) -> ast.AST:
        node.arg = self._rename(node.arg)
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.name = self._rename(node.name)
        self.generic_visit(node)
        return node

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        node.name = self._rename(node.name)
        self.generic_visit(node)
        return node


def _template_names(template_code: str) -> set[str]:
    tree = ast.parse(template_code)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def _renamed(code: str, template_code: str) -> str:
    tree = ast.parse(code)
    _Renamer(_template_names(template_code)).visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree) + "\n"


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def build_corpus() -> tuple[list[dict], list[dict], list[dict]]:
    submissions: list[dict] = []
    variants: dict[tuple[str, str], str] = {}
    student_ids: dict[tuple[str, str], str] = {}
    for family, code in BASE_SOURCES.items():
        assignment_id = FAMILY_ASSIGNMENT[family]
        template_code = ASSIGNMENTS[assignment_id]["template_code"]
        uses_template = family in TEMPLATE_FAMILIES
        renamed = _renamed(code, template_code)
        variants[(family, "base")] = code
        variants[(family, "copy")] = code
        variants[(family, "renamed")] = renamed
        for variant_index, variant in enumerate(("base", "copy", "renamed"), start=1):
            submission_id = f"{family}-{variant}"
            student_id = f"student-{family}-{variant}"
            student_ids[(family, variant)] = student_id
            origin = {"base": "original", "copy": "exact_copy", "renamed": "renamed"}[variant]
            provenance = {
                "origin": origin,
                "parent_submission_id": f"{family}-base" if variant != "base" else None,
                "derivation_relation": variant != "base",
                "uses_template": uses_template,
                "notes": (
                    "Точная копия исходного решения"
                    if variant == "copy"
                    else "Переименование идентификаторов и переформатирование через ast.unparse"
                    if variant == "renamed"
                    else "Исходное решение семьи"
                ),
            }
            submissions.append(
                {
                    "submission_id": submission_id,
                    "student_id": student_id,
                    "assignment_id": assignment_id,
                    "submitted_at": f"2026-10-{15 + variant_index:02d}T10:00:00+03:00",
                    "text": "Синтетический пример для ЛР 2.",
                    "code": variants[(family, variant)],
                    "ai_used": False,
                    "ai_declaration": None,
                    "family_id": family,
                    "version": 1,
                    "provenance": provenance,
                }
            )

    # Повторная версия того же студента: не должна попадать в top-k как плагиат.
    submissions.append(
        {
            "submission_id": "f01-base-v2",
            "student_id": student_ids[("f01", "base")],
            "assignment_id": "stats-basic",
            "submitted_at": "2026-10-18T12:00:00+03:00",
            "text": "Повторная версия той же сдачи.",
            "code": BASE_SOURCES["f01"].replace(
                'print(f"count={len(numbers)} sum={total} min={smallest} max={largest} mean={mean:.2f}")',
                'print(f"count={len(numbers)} sum={total} min={smallest} max={largest} mean={mean:.3f}")',
            ),
            "ai_used": False,
            "ai_declaration": None,
            "family_id": "f01",
            "version": 2,
            "provenance": {
                "origin": "original",
                "parent_submission_id": "f01-base",
                "derivation_relation": False,
                "uses_template": True,
                "notes": "Повторная версия того же студента",
            },
        }
    )

    submissions.append(
        {
            "submission_id": "edge-empty",
            "student_id": "student-edge-empty",
            "assignment_id": "stats-basic",
            "submitted_at": "2026-10-19T10:00:00+03:00",
            "text": "Пустая сдача для проверки недостатка данных.",
            "code": "",
            "ai_used": False,
            "ai_declaration": None,
            "family_id": "f-edge-empty",
            "version": 1,
            "provenance": {
                "origin": "edge_case",
                "parent_submission_id": None,
                "derivation_relation": False,
                "uses_template": False,
                "notes": "Пустой код",
            },
        }
    )
    submissions.append(
        {
            "submission_id": "edge-broken",
            "student_id": "student-edge-broken",
            "assignment_id": "stats-basic",
            "submitted_at": "2026-10-19T10:05:00+03:00",
            "text": "Сдача с синтаксической ошибкой.",
            "code": "def broken():\n    return 1 +\n",
            "ai_used": False,
            "ai_declaration": None,
            "family_id": "f-edge-broken",
            "version": 1,
            "provenance": {
                "origin": "edge_case",
                "parent_submission_id": None,
                "derivation_relation": False,
                "uses_template": False,
                "notes": "SyntaxError в AST, tokenize работает",
            },
        }
    )

    pairs: list[dict] = []
    pair_index = 0

    def add_pair(left: str, right: str, split: str, derivation: bool, template_only: bool, origin: str) -> None:
        nonlocal pair_index
        pair_index += 1
        assignment_id = next(
            item["assignment_id"] for item in submissions if item["submission_id"] == left
        )
        pairs.append(
            {
                "pair_id": f"pair-{pair_index:03d}",
                "assignment_id": assignment_id,
                "left_submission_id": left,
                "right_submission_id": right,
                "split": split,
                "labels": {
                    "derivation_relation": derivation,
                    "template_only": template_only,
                },
                "origin": origin,
                "notes": None,
            }
        )

    for family in BASE_SOURCES:
        split = FAMILY_SPLIT[family]
        for left_variant, right_variant in (("base", "copy"), ("base", "renamed"), ("copy", "renamed")):
            add_pair(
                f"{family}-{left_variant}",
                f"{family}-{right_variant}",
                split,
                True,
                False,
                "within_family",
            )

    cross_families = [
        ("f01", "f02", "tuning", True),
        ("f08", "f09", "tuning", True),
        ("f03", "f04", "evaluation", False),
        ("f06", "f07", "evaluation", True),
    ]
    for left_family, right_family, split, template_only in cross_families:
        for left_variant, right_variant in (
            ("base", "base"),
            ("copy", "renamed"),
            ("renamed", "copy"),
        ):
            add_pair(
                f"{left_family}-{left_variant}",
                f"{right_family}-{right_variant}",
                split,
                False,
                template_only,
                "cross_family_template" if template_only else "cross_family_independent",
            )

    add_pair("f03-base", "edge-empty", "evaluation", False, False, "edge_empty")
    add_pair("f03-copy", "edge-broken", "evaluation", False, False, "edge_syntax")

    return submissions, pairs, []


def main() -> None:
    out = ROOT / "data" / "corpus"
    out.mkdir(parents=True, exist_ok=True)
    submissions, pairs, _ = build_corpus()
    (out / "assignments.json").write_text(
        json.dumps(ASSIGNMENTS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_jsonl(out / "submissions.jsonl", submissions)
    _write_jsonl(out / "pairs.jsonl", pairs)
    print(
        json.dumps(
            {
                "submissions": len(submissions),
                "pairs": len(pairs),
                "assignments": len(ASSIGNMENTS),
                "output": str(out),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

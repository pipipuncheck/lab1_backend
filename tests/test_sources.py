import json

from lab1.sources import InMemorySource, JSONLSource


def test_in_memory_source_yields_line_numbers(valid_line):
    assert list(InMemorySource([valid_line])) == [(1, valid_line)]


def test_jsonl_source_reads_lines(tmp_path, valid_line):
    path = tmp_path / "submissions.jsonl"
    path.write_text(valid_line + "\n\n" + '{"bad":\n', encoding="utf-8")
    rows = list(JSONLSource(path))
    assert [number for number, _ in rows] == [1, 3]

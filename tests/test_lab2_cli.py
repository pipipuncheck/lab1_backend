import json

from lab2.cli import main


def test_cli_corpus(capsys):
    assert main(["corpus"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["submissions"] >= 30
    assert payload["pairs"] >= 40


def test_cli_compare(capsys):
    assert main(["compare", "--submission", "f01-base", "--top-k", "2"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["target_submission_id"] == "f01-base"
    assert len(payload["candidates"]) == 2
    assert payload["candidates"][0]["submission_id"] != "f01-base"


def test_cli_index(capsys):
    assert main(["index"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "stats-basic" in payload
    assert payload["stats-basic"]["documents"] > 0

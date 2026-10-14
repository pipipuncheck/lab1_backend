from lab1.analyzers import LengthAnalyzer, TemplateAnalyzer
from lab1.models import AnalysisContext, Assignment
from lab1.parser import parse_submission_line
from lab1.sources import InMemorySource, JSONLSource


def test_sources_share_line_contract(tmp_path, valid_line):
    path = tmp_path / "data.jsonl"
    path.write_text(valid_line + "\n", encoding="utf-8")
    sources = [InMemorySource([valid_line]), JSONLSource(path)]
    for source in sources:
        rows = list(source)
        assert len(rows) == 1
        line_number, line = rows[0]
        assert line_number == 1
        submission = parse_submission_line(line)
        ctx = AnalysisContext(Assignment(submission.assignment_id, allowed_templates=("print('hello')",)), {})
        for analyzer in (LengthAnalyzer(), TemplateAnalyzer()):
            report = analyzer.analyze(submission, ctx)
            assert report.analyzer_id
            assert report.analyzer_version
            for evidence in report.evidence:
                assert evidence.line_start >= 1
                assert evidence.line_end >= evidence.line_start

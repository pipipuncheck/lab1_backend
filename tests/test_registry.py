from lab1.analyzers import LengthAnalyzer
from lab1.models import AnalysisContext, Assignment
from lab1.parser import parse_submission_line
from lab1.registry import AnalysisService, AnalyzerRegistry


class CustomAnalyzer:
    analyzer_id = "custom"
    analyzer_version = "1.0"

    def analyze(self, submission, context):
        from lab1.models import AnalysisReport
        return AnalysisReport(self.analyzer_id, self.analyzer_version, rubric_feedback=("custom",))


def test_registry_can_add_analyzer_without_changing_service(valid_line):
    registry = AnalyzerRegistry()
    registry.register("length", LengthAnalyzer)
    registry.register("custom", CustomAnalyzer)
    service = AnalysisService(registry)
    report = service.analyze(
        "custom",
        parse_submission_line(valid_line),
        AnalysisContext(Assignment("assignment-001"), {}),
    )
    assert report.rubric_feedback == ("custom",)

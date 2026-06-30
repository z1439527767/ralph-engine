"""Diagnosis organ — code repair, self-testing, heal validation."""
from src.engine.code_repair import CodeRepairer
from src.engine.heal_validator import HealValidator
from src.engine.selftest import TestRunner
from src.engine.gap_analyzer import GapAnalyzer

__all__ = ["CodeRepairer", "HealValidator", "TestRunner", "GapAnalyzer", "DiagnosisOrgan"]


class DiagnosisOrgan:
    """Diagnoses problems, repairs code, runs tests, validates fixes."""

    def __init__(self):
        self.repairer = CodeRepairer()
        self.validator = HealValidator()
        self.tester = TestRunner()
        self.gap_analyzer = GapAnalyzer()

    def diagnose(self, filepath: str, error: str):
        return self.repairer.diagnose(filepath, error)

    def repair(self, plan) -> dict:
        return self.repairer.execute(plan)

    def validate_heal(self, heal_result: dict) -> bool:
        return self.validator.validate(heal_result) if hasattr(self.validator, 'validate') else True

    def run_tests(self, path: str = "src/tests/") -> str:
        return self.tester.run(path) if hasattr(self.tester, 'run') else "tests not available"

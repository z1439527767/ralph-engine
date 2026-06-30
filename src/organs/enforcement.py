"""Enforcement organ — gates, verification, compliance, conventions.

DETERMINISTIC code. Not prompts. The LLM cannot see, modify, or bypass this.
All enforcement decisions flow through this organ.
"""
from src.enforce.compliance import ComplianceTracker
from src.enforce.consequence import record as consequence_record
from src.enforce.conventions import ConventionChecker, lint_all, lint_file
from src.enforce.gates import GateResult, PostGate, PreGate
from src.enforce.scorer import RiskScorer
from src.enforce.verify import AutoVerify

__all__ = [
    "PreGate", "PostGate", "GateResult", "AutoVerify",
    "ComplianceTracker", "ConventionChecker", "lint_all", "lint_file",
    "RiskScorer", "consequence_record",
    "EnforcementOrgan",
]


class EnforcementOrgan:
    """All enforcement gates unified into one checkpoint.

    Tool call flow:
        PreGate.check()  → block / ask / allow
        Execute tool
        PostGate.check() → verify / warn / record
        AutoVerify       → syntax + references
        Compliance       → cross-session state
    """

    def __init__(self):
        self.pregate = PreGate()
        self.postgate = PostGate()
        self.verifier = AutoVerify()
        self.compliance = ComplianceTracker()
        self.risk = RiskScorer()
        self.convention_checker = ConventionChecker()

    def check_before(self, tool_name: str, tool_input: dict) -> GateResult:
        """Pre-execution gate. Returns GateResult (allow/deny/ask)."""
        return self.pregate.check(tool_name, tool_input)

    def check_after(self, tool_name: str, tool_input: dict, result: str) -> GateResult:
        """Post-execution gate. Verifies tool output is safe and correct."""
        return self.postgate.check(tool_name, tool_input, result)

    def verify_edit(self, tool_name: str, tool_input: dict) -> str | None:
        """Verify a Write/Edit: syntax + cross-references. Returns warning or None."""
        return self.verifier.check(tool_name, tool_input)

    def lint(self, filepath: str = "") -> list:
        """Run convention checks. If filepath is empty, scans all src/."""
        if filepath:
            return lint_file(filepath)
        return lint_all()

    def record_violation(self, tool_name: str, reason: str, filepath: str = "",
                         severity: str = "blocked", command: str = ""):
        """Record an enforcement consequence for cross-session tracking."""
        consequence_record("enforcement", tool_name, reason, filepath, severity,
                          command=command)

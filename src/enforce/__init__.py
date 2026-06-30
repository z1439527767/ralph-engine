"""
enforce — Deterministic enforcement layer.

This is the HEART of Ralph Engine. Every tool call passes through here.
The LLM never sees this code. It cannot be bypassed, forgotten, or argued with.

Architecture:
  tool_call → pre_gate() → [allowed?] → execute() → verify() → post_gate() → result
                   ↓ BLOCK              ↓ ERROR       ↓ REJECT
"""

from .brain_gate import BrainGate, BrainGateResult, heartbeat_check_brain  # noqa: F401
from .compliance import ComplianceTracker  # noqa: F401
from .consequence import record as consequence_record
from .consequence import report as consequence_report
from .consequence import summary_tag as consequence_summary
from .conventions import ConventionChecker, ConventionViolation, lint_all, lint_file, lint_summary
from .gates import GateResult, PostGate, PreGate
from .verify import AutoVerify

__all__ = [
    "AutoVerify",
    "BrainGate",
    "BrainGateResult",
    "ComplianceTracker",
    "ConventionChecker",
    "ConventionViolation",
    "GateResult",
    "PostGate",
    "PreGate",
    "consequence_record",
    "consequence_report",
    "consequence_summary",
    "heartbeat_check_brain",
    "lint_all",
    "lint_file",
    "lint_summary",
]

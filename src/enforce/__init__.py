"""
enforce — Deterministic enforcement layer.

This is the HEART of Ralph Engine. Every tool call passes through here.
The LLM never sees this code. It cannot be bypassed, forgotten, or argued with.

Architecture:
  tool_call → pre_gate() → [allowed?] → execute() → verify() → post_gate() → result
                   ↓ BLOCK              ↓ ERROR       ↓ REJECT
"""

from .gates import PreGate, PostGate, GateResult
from .verify import AutoVerify
from .compliance import ComplianceTracker
from .conventions import ConventionChecker, ConventionViolation, lint_all, lint_file, lint_summary
from .consequence import record as consequence_record, report as consequence_report, summary_tag as consequence_summary

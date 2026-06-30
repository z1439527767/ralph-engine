"""
severity.py -- Unified Severity Taxonomy.

All engine modules MUST use this single severity scale.
No more CRITICAL vs critical vs high_friction confusion.

Levels (ordered, lowest to highest):
  MINIMAL  = 1  — negligible, safe to ignore
  LOW      = 2  — noticeable but not urgent
  MEDIUM   = 3  — requires attention
  HIGH     = 4  — serious, needs prompt action
  CRITICAL = 5  — blocking, must fix now

Conversion helpers:
  from_risk_score(0-100)      → for scorer.py
  from_friction_score(0.0-1.0)→ for friction.py
  from_gap_score(0.0-1.0)     → for gap_analyzer.py

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

from enum import IntEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Callable


class Severity(IntEnum):
    """Unified severity level. Higher = more severe."""
    MINIMAL = 1
    LOW = 2
    MEDIUM = 3
    HIGH = 4
    CRITICAL = 5

    def __str__(self) -> str:
        return self.name

    @property
    def label(self) -> str:
        """Human-readable label."""
        return self.name

    @property
    def emoji(self) -> str:
        return {
            Severity.MINIMAL: "⚪",
            Severity.LOW: "🟢",
            Severity.MEDIUM: "🟡",
            Severity.HIGH: "🟠",
            Severity.CRITICAL: "🔴",
        }[self]

    @property
    def is_blocking(self) -> bool:
        """Should this severity block an action?"""
        return self >= Severity.HIGH

    @property
    def needs_review(self) -> bool:
        """Does this require human review?"""
        return self >= Severity.MEDIUM


# ── Conversion from domain-specific scores ──

def from_risk_score(score: float) -> Severity:
    """Convert scorer.py risk score (0-100) to unified Severity.

    scorer.py thresholds:
      >= 85 → CRITICAL, >= 65 → HIGH, >= 35 → MEDIUM, >= 15 → LOW, else MINIMAL
    """
    if score >= 85:
        return Severity.CRITICAL
    if score >= 65:
        return Severity.HIGH
    if score >= 35:
        return Severity.MEDIUM
    if score >= 15:
        return Severity.LOW
    return Severity.MINIMAL


def from_friction_score(score: float) -> Severity:
    """Convert friction.py friction_score (0.0-1.0) to unified Severity.

    friction.py verdicts:
      >= 0.5 → high_friction (HIGH), >= 0.3 → moderate (MEDIUM),
      >= 0.15 → mild (LOW), else clean (MINIMAL)
    """
    if score >= 0.5:
        return Severity.HIGH
    if score >= 0.3:
        return Severity.MEDIUM
    if score >= 0.15:
        return Severity.LOW
    return Severity.MINIMAL


def from_gap_score(score: float) -> Severity:
    """Convert gap_analyzer domain competence score (0.0-1.0) to unified Severity.

    gap_analyzer thresholds:
      score < 0.25 → CRITICAL, < 0.40 → HIGH, < 0.55 → MEDIUM, else LOW
    Note: gap score is INVERTED — lower score = worse gap.
    """
    if score < 0.25:
        return Severity.CRITICAL
    if score < 0.40:
        return Severity.HIGH
    if score < 0.55:
        return Severity.MEDIUM
    return Severity.LOW


# ── Comparison helper (cross-module) ──

def max_severity(*severities: Severity) -> Severity:
    """Return the highest severity from multiple sources."""
    if not severities:
        return Severity.MINIMAL
    return max(severities)


def combine_severity(
    *scores_and_converters: tuple[float, "Callable[[float], Severity]"]
) -> Severity:
    """Combine multiple domain scores into a single unified severity.

    Each arg is (score, converter_fn). Returns the max severity.
    """
    sevs = [conv(score) for score, conv in scores_and_converters]
    return max_severity(*sevs) if sevs else Severity.MINIMAL

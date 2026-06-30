"""Severity bone — risk and impact scoring."""
from abc import ABC, abstractmethod


class SeverityScorerBone(ABC):
    """Score the severity of issues, errors, and changes."""

    @abstractmethod
    def score(self, context: dict) -> float:
        """Return 0.0 (safe) to 1.0 (critical)."""
        ...

    @abstractmethod
    def label(self, score: float) -> str:
        """Convert score to P0/P1/P2/P3 label."""
        ...

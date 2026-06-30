"""Learning organ — black hole absorption, propagation, friction analysis.

Captures lessons from every session, propagates fixes across the codebase,
detects friction patterns that need addressing.
"""
from src.engine.black_hole import absorb, recall
from src.engine.coverage_map import CoverageMap
from src.engine.exploration_memory import ExplorationMemory
from src.engine.friction import (
    Blackboard,
    FailurePredictor,
    FrictionDetector,
    ImmuneSystem,
    PreCommitPipeline,
    SalienceGate,
)
from src.engine.propagate import PatternFix, auto_scan, propagate, register_builtin

__all__ = [
    "absorb", "recall", "PatternFix", "propagate", "auto_scan", "register_builtin",
    "FrictionDetector", "Blackboard", "FailurePredictor", "PreCommitPipeline",
    "ImmuneSystem", "SalienceGate", "ExplorationMemory", "CoverageMap",
    "LearningOrgan",
]


class LearningOrgan:
    """Absorbs lessons, detects friction, propagates fixes.

    Composes:
    - black_hole: persistent cross-session memory (absorb/recall)
    - FrictionDetector: identifies user frustration patterns
    - Blackboard: inter-agent message passing
    - FailurePredictor (pre-mortem): assumes failure → finds root causes
    - ImmuneSystem: blocks known-dangerous operations
    - PreCommitPipeline: validates changes before git commit
    - propagate: spreads fixes across the codebase
    """

    def __init__(self):
        self.friction = FrictionDetector()
        self.blackboard = Blackboard()
        self.premortem = FailurePredictor()
        self.precommit = PreCommitPipeline()
        self.immune = ImmuneSystem()
        self.salience = SalienceGate()
        self.exploration = ExplorationMemory()
        self.coverage = CoverageMap()

    def absorb_lesson(self, summary: str, fix: str, category: str = "code",
                      severity: str = "medium"):
        """Persist a lesson for future sessions."""
        absorb(
            summary=summary[:150],
            fix=fix[:200],
            category=category,
            severity=severity,
            source="learning_organ",
        )

    def recall_lessons(self, min_severity: str = "high", limit: int = 10) -> list[dict]:
        """Recall persistent lessons from past sessions."""
        return recall(severity=min_severity, limit=limit) or []

    def detect_friction(self, user_input: str) -> dict:
        """Analyze user input for friction signals."""
        return self.friction.detect(user_input) if hasattr(self.friction, 'detect') else {}

    def pre_mortem(self, operation: str, context: dict) -> dict:
        """Assume failure → enumerate causes → risk scores → verdict."""
        return self.premortem.analyze(operation, context)

    def immune_check(self, command: str) -> dict:
        """Check a command against the immune system."""
        return self.immune.full_check(command) if hasattr(self.immune, 'full_check') else {"safe": True}

    def propagate_fixes(self) -> list[dict]:
        """Scan for patterns that need to be propagated across the codebase."""
        return auto_scan() or []

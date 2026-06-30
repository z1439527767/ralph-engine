"""Coordination organ — multi-agent, storm research, deep thinking."""
from src.engine.matrix import FileClaims, MatrixOrchestrator, SpecialistGenome, TaskDAG
from src.engine.meta_inspect import AutoCoordinator
from src.engine.storm import Grounder, GroundResult
from src.engine.think import Metacognition, ThinkCycle, ThinkEngine

__all__ = ["MatrixOrchestrator", "TaskDAG", "FileClaims", "SpecialistGenome",
           "Grounder", "GroundResult", "ThinkEngine", "ThinkCycle", "Metacognition",
           "AutoCoordinator", "CoordinationOrgan"]


class CoordinationOrgan:
    """Orchestrates multi-agent work, deep thinking, and task decomposition."""

    def __init__(self):
        self.matrix = MatrixOrchestrator()
        self.coordinator = AutoCoordinator()
        self.grounder = Grounder()
        self.thinker = ThinkEngine()
        self.meta = Metacognition()

    def decompose(self, task: str) -> list[str]:
        return self.matrix.decompose(task) if hasattr(self.matrix, 'decompose') else [task]

    def ground_claims(self, text: str):
        return self.grounder.ground(text) if hasattr(self.grounder, 'ground') else None

    def think_deep(self, question: str, budget: int = 3):
        return self.thinker.analyze(question, budget=budget)

"""Autonomy organ — self-governance, task queue, neural routing.

Composes autonomous decision-making: what to do next, how to route,
whether to continue or stop.
"""
from src.engine.autonomy import (
    AnomalyDetector,
    AutonomousLoop,
    HebbianRouter,
    PriorityQueue,
    SelfGovernor,
)
from src.engine.goal_engine import GoalEngine
from src.engine.motivation import MotivationEngine

__all__ = [
    "PriorityQueue", "HebbianRouter", "AnomalyDetector", "SelfGovernor",
    "AutonomousLoop", "GoalEngine", "MotivationEngine",
    "AutonomyOrgan",
]


class AutonomyOrgan:
    """Decides what Ralph does next — without waiting for user input.

    Composes:
    - PriorityQueue: ranked task backlog (P0→P5)
    - HebbianRouter: learned tool-call chains (success→reinforce, fail→weaken)
    - AutonomousLoop: background daemon that finds work during idle
    - SelfGovernor: stop conditions, circuit breakers, energy management
    - GoalEngine: high-level goal decomposition
    - MotivationEngine: intrinsic drive signals
    """

    def __init__(self):
        self.task_queue = PriorityQueue()
        self.hebbian = HebbianRouter()
        self.anomaly = AnomalyDetector()
        self.governor = SelfGovernor()
        self.goals = GoalEngine()
        self.motivation = MotivationEngine()

    def next_task(self) -> str | None:
        """Get the highest-priority pending task. Returns None if queue empty."""
        tasks = self.task_queue.pop()
        return tasks[0] if tasks else None

    def reinforce_chain(self, tools: list[str], success: bool):
        """Reinforce or weaken a tool call chain (Hebbian learning)."""
        if success:
            self.hebbian.reinforce(tools, 1.0)
        else:
            self.hebbian.weaken(tools)

    def should_continue(self, turn_count: int) -> bool:
        """Should the current task loop continue?"""
        # Governor check: circuit breaker, energy, stop signals
        if hasattr(self.governor, 'check'):
            return self.governor.check(turn_count)
        return turn_count < 60

    def detect_anomaly(self, event: str) -> dict:
        """Check if an event pattern is anomalous."""
        return self.anomaly.analyze(event) if hasattr(self.anomaly, 'analyze') else {}

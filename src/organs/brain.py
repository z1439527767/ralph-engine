"""Brain organ — emotion, intuition, error memory, interoception.

Composes the brain subsystems into a unified cognitive layer.
All brain signals flow through here before reaching the LLM.
"""
from src.engine.brain import (
    AutonomousActivation,
    AutonomyEngine,
    CompetenceMastery,
    ConceptMatrix,
    ConnectionEngine,
    EmergentInsight,
    ErrorDB,
    ExplorationMap,
    Interoception,
    IntrinsicMotivation,
    Intuition,
    ProactiveCheckin,
)

__all__ = [
    "ErrorDB", "Interoception", "Intuition", "ConceptMatrix",
    "IntrinsicMotivation", "ExplorationMap", "ConnectionEngine",
    "AutonomyEngine", "ProactiveCheckin", "AutonomousActivation",
    "CompetenceMastery", "EmergentInsight",
    "BrainOrgan",
]


class BrainOrgan:
    """Unified brain: emotion detection → intuition → error lookup → motivation.

    All cognitive signals pass through this organ. It coordinates:
    - ErrorDB: persistent error knowledge with recurrence detection
    - Interoception: internal state monitoring (stress, focus, energy)
    - Intuition: pattern-matching from past experience
    - Motivation: intrinsic drive (curiosity, competence, autonomy)
    """

    def __init__(self):
        self.error_db = ErrorDB()
        self.intero = Interoception()
        self.intuition = Intuition()
        self.motivation = IntrinsicMotivation()
        self.concepts = ConceptMatrix()
        self.exploration = ExplorationMap()
        self.connections = ConnectionEngine()
        self.autonomy_engine = AutonomyEngine()
        self.proactive = ProactiveCheckin()
        self.autonomous = AutonomousActivation()
        self.competence = CompetenceMastery()
        self.insight = EmergentInsight()

    def process(self, user_input: str) -> dict:
        """Full cognitive pipeline: input → signals → summary."""
        return {
            "emotion": self.intero.state,
            "intuition": self.intuition.predict(user_input[:80]),
            "motivation": self.motivation.state if hasattr(self.motivation, 'state') else {},
        }

    def record_error(self, tool_name: str, error_msg: str):
        """Record an error in ErrorDB and interoception."""
        self.error_db.add(tool_name, error_msg)
        self.intero.record_event("error", error_msg[:200])

    def learn_pattern(self, trigger: str, outcome: str):
        """Learn a trigger→outcome pattern for future intuition."""
        self.intuition.learn(trigger, outcome)

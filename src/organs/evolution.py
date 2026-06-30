"""Evolution organ — self-healing, modification, crystallization, routing.

Applies mutations, learns from outcomes, crystallizes successful patterns
into permanent skills. The engine's improvement loop runs here.
"""
from src.engine.adversarial_evolve import AdversarialAgent
from src.engine.competitive_evolution import CompetitionEngine
from src.engine.evolution_loop import EvolutionLoop
from src.engine.evolve import (
    ModelRouter,
    SelfEvolution,
    SelfHealer,
    SelfModify,
    SkillCrystallizer,
)

__all__ = [
    "SelfHealer", "SelfModify", "SkillCrystallizer", "SelfEvolution",
    "ModelRouter", "CompetitionEngine", "AdversarialAgent", "EvolutionLoop",
    "EvolutionOrgan",
]


class EvolutionOrgan:
    """Self-improvement engine: heal → modify → crystallize → route.

    Composes:
    - SelfHealer: automatic bug fixing (diagnose → apply → verify → rollback)
    - SelfModify: structural code changes (refactor, extract, rename)
    - SkillCrystallizer: converts repeated tasks into permanent skills
    - ModelRouter: selects optimal LLM model per task complexity
    - Competition/Adversarial: validates changes through adversarial review
    """

    def __init__(self):
        self.healer = SelfHealer()
        self.modify = SelfModify()
        self.crystallizer = SkillCrystallizer()
        self.evolution = SelfEvolution()
        self.router = ModelRouter()
        self.competition = CompetitionEngine()
        self.adversarial = AdversarialAgent()
        self.loop = EvolutionLoop()

    def heal(self, filepath: str, error_msg: str) -> dict:
        """Attempt automatic repair. Returns {fixed: bool, action: str}."""
        return self.healer.heal(filepath, error_msg)

    def route_model(self, task: str) -> dict:
        """Select the best model for this task. Returns {model, tier, reason}."""
        return self.router.route(task)

    def crystallize(self, pattern_name: str, steps: list) -> bool:
        """Convert a repeated task pattern into a permanent skill."""
        return self.crystallizer.crystallize(pattern_name, steps)

    def challenge(self) -> list[str]:
        """Run adversarial review on recent changes."""
        try:
            self.adversarial.challenge(self.evolution)
            return ["adversarial review completed"]
        except Exception as e:
            return [f"adversarial review failed: {e}"]

    def evolve(self, turn_count: int):
        """Run one evolution tick: analyze patterns, suggest improvements."""
        if turn_count % 5 == 0:
            return self.loop.tick() if hasattr(self.loop, 'tick') else []
        return []

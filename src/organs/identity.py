"""Identity organ — personal KB, decision archive, design intent, codex."""
from src.engine.codex_engraver import CodexEngraver
from src.engine.decision_archive import DecisionArchive
from src.engine.design_intent import DesignIntent
from src.engine.personal_kb import PersonalKB

__all__ = ["PersonalKB", "DecisionArchive", "CodexEngraver", "DesignIntent", "IdentityOrgan"]


class IdentityOrgan:
    """Knows who Ralph is: past decisions, design philosophy, personal knowledge."""

    def __init__(self):
        self.personal = PersonalKB()
        self.decisions = DecisionArchive()
        self.design = DesignIntent()
        self.codex = CodexEngraver()

    def record_decision(self, context: str, choice: str, reason: str):
        self.decisions.record(context, choice, reason) if hasattr(self.decisions, 'record') else None

    def query_decisions(self, query: str) -> list:
        return self.decisions.search(query) if hasattr(self.decisions, 'search') else []

"""Knowledge organ — graph + personal KB + gap analysis."""
from src.engine.gap_analyzer import GapAnalyzer
from src.engine.knowledge import KnowledgeGraph
from src.engine.personal_kb import PersonalKB

__all__ = ["KnowledgeGraph", "PersonalKB", "GapAnalyzer", "KnowledgeOrgan"]


class KnowledgeOrgan:
    """Unified knowledge: graph (errors→causes→fixes) + personal KB + gap detection."""

    def __init__(self):
        self.graph = KnowledgeGraph()
        self.graph.seed_if_empty()
        self.personal = PersonalKB()
        self.gaps = GapAnalyzer()

    def context_prompt(self) -> str:
        parts = [self.graph.generate_context_prompt()]
        if hasattr(self.personal, 'context_injection'):
            parts.append(self.personal.context_injection(""))
        return "\n\n".join(p for p in parts if p)

    def find_gaps(self) -> list:
        return self.gaps.analyze() or []

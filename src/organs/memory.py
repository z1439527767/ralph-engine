"""Memory organ — project memory, consolidation, distillation, auto-learning.

Manages all memory layers: project-specific, cross-project, consolidated patterns.
"""
from src.engine.auto_learner import AutoLearner
from src.engine.consolidator import MemoryConsolidator
from src.engine.distillation import DistillationPipeline
from src.engine.memory import CrossProjectMemory, ProjectMemory
from src.engine.pattern_distiller import PatternDistiller

__all__ = [
    "ProjectMemory", "CrossProjectMemory", "MemoryConsolidator",
    "DistillationPipeline", "AutoLearner", "PatternDistiller",
    "MemoryOrgan",
]


class MemoryOrgan:
    """All memory operations unified: store, retrieve, consolidate, distill.

    Composes:
    - ProjectMemory: file-based project memory (one project = one directory)
    - CrossProjectMemory: patterns shared across projects
    - MemoryConsolidator: merges related memories, removes stale
    - DistillationPipeline: extracts principles from raw memories
    - AutoLearner: gap detection → web search → knowledge ingestion
    - PatternDistiller: finds recurring patterns across sessions
    """

    def __init__(self):
        self.project = ProjectMemory()
        self.cross = CrossProjectMemory()
        self.consolidator = MemoryConsolidator()
        self.distillation = DistillationPipeline()
        self.auto_learner = AutoLearner()
        self.patterns = PatternDistiller()

    def store(self, key: str, value: str, scope: str = "project"):
        """Store a memory. scope: 'project' or 'cross'."""
        if scope == "cross":
            self.cross.set(key, value) if hasattr(self.cross, 'set') else None
        else:
            self.project.set(key, value) if hasattr(self.project, 'set') else None

    def recall(self, key: str) -> str | None:
        """Recall a memory, checking project first, then cross-project."""
        val = self.project.get(key) if hasattr(self.project, 'get') else None
        if val:
            return val
        return self.cross.get(key) if hasattr(self.cross, 'get') else None

    def consolidate(self):
        """Merge related memories, remove stale entries, re-score."""
        self.consolidator.run() if hasattr(self.consolidator, 'run') else None

    def distill(self) -> list[str]:
        """Extract principles from raw memories. Returns list of insights."""
        return self.distillation.run() if hasattr(self.distillation, 'run') else []

    def learn_gap(self, topic: str) -> str | None:
        """Auto-learn: search web for missing knowledge."""
        return self.auto_learner.learn(topic) if hasattr(self.auto_learner, 'learn') else None

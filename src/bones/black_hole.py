"""Black hole bone — knowledge absorption and recall."""
from abc import ABC, abstractmethod


class BlackHoleBone(ABC):
    """Absorb experiences, recall relevant ones later."""

    @abstractmethod
    def absorb(self, summary: str, fix: str, category: str = "general",
               severity: str = "medium", source: str = "", fingerprints: str = ""):
        """Store an experience for future recall."""
        ...

    @abstractmethod
    def recall(self, query: str, limit: int = 5) -> list[dict]:
        """Find relevant past experiences."""
        ...

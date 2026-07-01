"""Knowledge bone — graph-based knowledge storage and retrieval."""
from abc import ABC, abstractmethod


class KnowledgeGraphBone(ABC):
    """Entity-relationship graph: nodes, edges, causal chains, temporal analysis."""

    @abstractmethod
    def add_node(self, node_type: str, label: str, data: dict | None = None) -> str:
        """Add a node, return its id."""
        ...

    @abstractmethod
    def find_nodes(self, node_type: str | None = None, query: str | None = None) -> list[dict]:
        """Search nodes by type and/or text query."""
        ...

    @abstractmethod
    def touch_edge(self, edge_id: str) -> bool:
        """Record a hit on an edge (successful use of this knowledge)."""
        ...

    @abstractmethod
    def suggest_fix(self, error_msg: str) -> str:
        """Suggest a fix for a known error pattern."""
        ...

    @abstractmethod
    def find_causal_chains(self, start_error: str | None = None) -> list[list[str]]:
        """Find root-cause → error → fix chains."""
        ...

    @abstractmethod
    def find_analogous_cases(self, problem: str) -> list[dict]:
        """Find similar problems solved in the past."""
        ...

    @abstractmethod
    def learn_from_code(self, filepath: str):
        """Index a source file: imports, classes, functions."""
        ...

    @abstractmethod
    def stats(self) -> dict:
        """Return {total_nodes, node_types, total_edges, edge_types, density}."""
        ...

    @abstractmethod
    def save(self):
        """Persist to disk."""
        ...

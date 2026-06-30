"""Efficiency organ — token budget, context cache, cost optimization."""
from src.engine.context_preserver import ContextPreserver
from src.engine.cost import CostTracker
from src.engine.efficiency import ContextCache, ContextOptimizer, CostOptimizer, TokenBudget

__all__ = ["CostTracker", "TokenBudget", "ContextCache", "ContextOptimizer",
           "CostOptimizer", "ContextPreserver", "EfficiencyOrgan"]


class EfficiencyOrgan:
    """Manages token budget, context caching, and cost optimization."""

    def __init__(self):
        self.budget = TokenBudget()
        self.cache = ContextCache()
        self.optimizer = ContextOptimizer()
        self.cost = CostOptimizer()
        self.tracker = CostTracker()
        self.preserver = ContextPreserver()

    def estimate_tokens(self, messages: list) -> int:
        return self.budget.estimate_input(messages)

    def get_cache(self, tool_name: str, key: dict) -> str | None:
        return self.cache.get(tool_name, key)

    def set_cache(self, tool_name: str, key: dict, value: str):
        self.cache.set(tool_name, key, value)

    def save_context(self, messages: list):
        self.preserver.save(messages) if hasattr(self.preserver, 'save') else None

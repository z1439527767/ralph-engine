"""Core organ — the central nervous system. Every other organ plugs into this.

This is NOT a re-export. It composes the engine core into a unified entry point
that other organs can attach to via dependency injection.
"""
from src.engine.config import MODEL, PROJECT_ROOT, STATE_DIR
from src.engine.core import Ralph, call_llm, execute_tool, save_session

__all__ = [
    "Ralph", "execute_tool", "call_llm", "save_session",
    "PROJECT_ROOT", "STATE_DIR", "MODEL",
    "CoreOrgan",
]


class CoreOrgan:
    """Orchestrates all organs. Each organ plugs into this via attach()."""

    def __init__(self, ralph: Ralph):
        self.ralph = ralph
        self._organs: dict[str, object] = {}

    def attach(self, name: str, organ: object):
        """Plug an organ into the core."""
        self._organs[name] = organ
        setattr(self, name, organ)

    def get(self, name: str):
        """Get an attached organ by name."""
        return self._organs.get(name)

    @property
    def all_organs(self) -> list[str]:
        return sorted(self._organs.keys())

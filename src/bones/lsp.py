"""LSP bone — Language Server Protocol symbol index."""
from abc import ABC, abstractmethod


class SymbolIndexBone(ABC):
    """Code symbol index for go-to-definition, find-references."""

    @abstractmethod
    def build(self, root_dir: str | None = None):
        """Index all source files in a directory."""
        ...

    @abstractmethod
    def find_definition(self, symbol: str) -> list[str]:
        """Find where a symbol is defined."""
        ...

    @abstractmethod
    def find_references(self, symbol: str) -> list[str]:
        """Find all references to a symbol."""
        ...

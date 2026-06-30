"""Config bone — engine configuration that the LLM cannot modify."""
from abc import ABC, abstractmethod
from pathlib import Path


class ConfigBone(ABC):
    """Read-only config. Values set by code, not by LLM prompt."""

    @abstractmethod
    def get(self, key: str, default=None):
        """Get a config value."""
        ...

    @property
    @abstractmethod
    def model(self) -> str:
        """Active model name."""
        ...

    @property
    @abstractmethod
    def project_root(self) -> Path:
        """Project root directory."""
        ...

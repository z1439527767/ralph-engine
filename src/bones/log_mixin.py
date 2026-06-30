"""Log mixin bone — structured logging for all engine components."""
from abc import ABC, abstractmethod


class LogMixinBone(ABC):
    """Structured logging that every engine module can use."""

    @abstractmethod
    def _log(self, event: str, detail: str, level: str = "info"):
        """Log an event with level: debug, info, warn, error."""
        ...

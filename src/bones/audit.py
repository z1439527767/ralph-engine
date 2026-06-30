"""Audit bone — immutable event log for tool calls, errors, file changes."""
from abc import ABC, abstractmethod


class AuditBone(ABC):
    """Append-only audit trail. Used for debugging and evolution analysis."""

    @abstractmethod
    def log_tool_call(self, tool_name: str, tool_input: dict, result: str, elapsed_ms: float):
        """Record a tool execution."""
        ...

    @abstractmethod
    def log_file_change(self, filepath: str, action: str):
        """Record a file modification."""
        ...

    @abstractmethod
    def log_error(self, error_type: str, message: str, filepath: str = ""):
        """Record an error occurrence."""
        ...

    @abstractmethod
    def recent(self, limit: int = 20) -> list[dict]:
        """Get recent audit entries."""
        ...

"""Tools bone — external tool execution interface."""
from abc import ABC, abstractmethod


class ToolRegistryBone(ABC):
    """Registry of available tools the LLM can call."""

    @abstractmethod
    def get_schema(self, tool_name: str) -> dict | None:
        """Return the JSON Schema for a tool."""
        ...

    @abstractmethod
    def list_tools(self) -> list[str]:
        """Return all registered tool names."""
        ...

    @abstractmethod
    def execute(self, tool_name: str, tool_input: dict) -> str:
        """Execute a tool and return its result."""
        ...

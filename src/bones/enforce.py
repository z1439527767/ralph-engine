"""Enforce bone — deterministic execution gates. LLM cannot bypass."""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class GateResult:
    allowed: bool = True
    reason: str = ""


class PreGateBone(ABC):
    """Pre-execution gate: blocks dangerous operations before they run."""

    @abstractmethod
    def check(self, tool_name: str, tool_input: dict) -> GateResult:
        """Check if a tool call should be allowed. Returns GateResult."""
        ...


class PostGateBone(ABC):
    """Post-execution gate: records state, triggers verification."""

    @abstractmethod
    def verify(self, tool_name: str, tool_input: dict, result: str):
        """Record and verify after tool execution."""
        ...


class AutoVerifyBone(ABC):
    """Syntax verification after every Write/Edit."""

    @abstractmethod
    def check_syntax(self, filepath: str) -> bool:
        """Run py_compile/PSParser/JSON parse. Returns True if clean."""
        ...

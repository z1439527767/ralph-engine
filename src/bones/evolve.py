"""Evolve bone — self-healing, self-modification, skill crystallization."""
from abc import ABC, abstractmethod


class SelfHealerBone(ABC):
    """Auto-fix common issues: syntax, encoding, references."""

    @abstractmethod
    def heal(self, filepath: str, error_msg: str) -> dict:
        """Attempt to auto-heal a file. Returns {fixed: bool, action: str}."""
        ...


class SelfModifyBone(ABC):
    """Safe self-code modification with backup, syntax check, auto-rollback."""

    @abstractmethod
    def mutate(self, filepath: str, old: str, new: str, reason: str) -> dict:
        """Apply a self-modification with full safety net.
        Returns {success: bool, backup: str, error: str}."""
        ...

    @abstractmethod
    def get_recent_mutations(self, limit: int = 10) -> list[dict]:
        """Recent self-modifications for audit."""
        ...


class SkillCrystallizerBone(ABC):
    """Same task 3+ times → auto-generate reusable skill."""

    @abstractmethod
    def crystallize(self, task_pattern: str, solution: str) -> str | None:
        """Create or update a skill. Returns skill id or None."""
        ...

    @property
    @abstractmethod
    def skills(self) -> dict:
        """Return {skill_id: {name, usage_count, success_rate, ...}}."""
        ...


class ModelRouterBone(ABC):
    """Route simple tasks to fast/cheap model, complex tasks to strong model."""

    @abstractmethod
    def route(self, task: str) -> dict:
        """Return {model, tier, reason}."""
        ...

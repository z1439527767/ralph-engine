"""Brain bone — error memory, internal state, intuition."""
from abc import ABC, abstractmethod


class ErrorDBBone(ABC):
    """Persistent error knowledge base with recurrence detection."""

    @abstractmethod
    def add(self, error_type: str, message: str):
        """Record an error occurrence."""
        ...

    @abstractmethod
    def get_recurring(self, min_count: int = 3) -> list[dict]:
        """Find error patterns that have repeated >= min_count times."""
        ...

    @abstractmethod
    def find_similar(self, error_msg: str) -> list[dict]:
        """Find past errors similar to this one."""
        ...


class InteroceptionBone(ABC):
    """Internal state monitoring: stress, focus, energy, token pressure."""

    @abstractmethod
    def record_event(self, event_type: str, detail: str):
        """Record an internal event."""
        ...

    @property
    @abstractmethod
    def state(self) -> dict:
        """Return {stress, focus, energy, ...}."""
        ...


class IntuitionBone(ABC):
    """Pattern-matching from past experience. N repetitions → auto-suggestion."""

    @abstractmethod
    def learn(self, trigger: str, outcome: str):
        """Record a trigger→outcome pair."""
        ...

    @abstractmethod
    def predict(self, trigger: str) -> str | None:
        """Predict outcome for a given trigger."""
        ...

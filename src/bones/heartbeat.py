"""Heartbeat bone — autonomous health monitoring and idle exploration."""
from abc import ABC, abstractmethod


class HealthMonitorBone(ABC):
    """Periodic system health checks."""

    @abstractmethod
    def run_all(self) -> list[dict]:
        """Run all health checks. Returns [{type, severity, detail}, ...]."""
        ...

    @abstractmethod
    def summary(self) -> str:
        """One-line health status."""
        ...

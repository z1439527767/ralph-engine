"""DB bone — persistent key-value storage layer."""
from abc import ABC, abstractmethod


class DatabaseBone(ABC):
    """Simple persistent store. Backed by SQLite."""

    @abstractmethod
    def get(self, key: str, default=None):
        """Get a value by key."""
        ...

    @abstractmethod
    def set(self, key: str, value):
        """Set a key-value pair. Persisted immediately."""
        ...

    @abstractmethod
    def delete(self, key: str) -> bool:
        """Remove a key. Returns True if it existed."""
        ...

    @abstractmethod
    def keys(self, prefix: str = "") -> list[str]:
        """List all keys, optionally filtered by prefix."""
        ...

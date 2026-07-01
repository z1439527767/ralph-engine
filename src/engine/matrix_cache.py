"""Matrix result cache — avoid re-analyzing same task + same files.

Caches specialist outputs keyed by (task_hash, file_list_hash).
TTL: 5 minutes (short enough to stay fresh, long enough to avoid rework).
"""
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from src.engine.config import STATE_DIR

CACHE_DIR = STATE_DIR / "matrix_cache"
CACHE_DIR.mkdir(exist_ok=True)
CACHE_TTL = 300  # 5 minutes


class MatrixCache:
    """Caches matrix decomposition + specialist outputs."""

    def __init__(self):
        self._hits = 0
        self._misses = 0

    def _key(self, task: str, files: list[str] | None = None) -> str:
        """Generate cache key from task + file list."""
        task_hash = hashlib.md5(task.encode()[:200]).hexdigest()[:12]
        if files:
            files_hash = hashlib.md5(
                ",".join(sorted(files)[:50]).encode()
            ).hexdigest()[:8]
            return f"{task_hash}_{files_hash}"
        return task_hash

    def _path(self, key: str) -> Path:
        return CACHE_DIR / f"{key}.json"

    def get(self, task: str, files: list[str] | None = None) -> dict | None:
        """Get cached result. Returns None if expired or missing."""
        key = self._key(task, files)
        p = self._path(key)
        if not p.exists():
            self._misses += 1
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            age = time.time() - data.get("cached_at", 0)
            if age > CACHE_TTL:
                p.unlink()
                self._misses += 1
                return None
            self._hits += 1
            return data.get("result")
        except Exception:
            self._misses += 1
            return None

    def set(self, task: str, result: dict, files: list[str] | None = None):
        """Cache a result."""
        key = self._key(task, files)
        data = {
            "cached_at": time.time(),
            "ts": datetime.now().isoformat(),
            "task": task[:300],
            "files": files[:50] if files else [],
            "result": result,
        }
        try:
            self._path(key).write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    def clear_expired(self):
        """Remove all expired cache entries."""
        cutoff = time.time() - CACHE_TTL
        for p in CACHE_DIR.glob("*.json"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except Exception:
                pass

    @property
    def stats(self) -> dict:
        return {"hits": self._hits, "misses": self._misses,
                "hit_rate": f"{self._hits / max(self._hits + self._misses, 1):.0%}"}

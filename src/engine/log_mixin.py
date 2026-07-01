"""Structured logging with levels, rotation, and JSON output.

Levels: DEBUG(10), INFO(20), WARN(30), ERROR(40)
Rotation: keeps last N lines per log file (default 5000)
Output: JSONL (one JSON object per line) — machine-parseable
"""
import json
from datetime import datetime
from pathlib import Path

LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}
LEVEL_NAMES = {10: "DEBUG", 20: "INFO", 30: "WARN", 40: "ERROR"}


class Logger:
    """Structured JSONL logger with level filtering and auto-rotation."""

    def __init__(self, log_dir: Path, name: str = "ralph",
                 level: str = "INFO", max_lines: int = 5000):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.name = name
        self.level = LEVELS.get(level.upper(), 20)
        self.max_lines = max_lines
        self._counts: dict[str, int] = {}

    def _path(self) -> Path:
        return self.log_dir / f"{self.name}.jsonl"

    def log(self, level: str, event: str, detail: str = "", **extra):
        """Log an event. Silently drops if below current level."""
        lvl = LEVELS.get(level.upper(), 20)
        if lvl < self.level:
            return
        entry = {
            "ts": datetime.now().isoformat(),
            "level": level.upper(),
            "event": event,
            "detail": str(detail)[:2000],
            **extra,
        }
        try:
            with open(self._path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._counts[level] = self._counts.get(level, 0) + 1
            self._rotate_if_needed()
        except Exception:
            pass

    def debug(self, event: str, detail: str = "", **extra):
        self.log("DEBUG", event, detail, **extra)

    def info(self, event: str, detail: str = "", **extra):
        self.log("INFO", event, detail, **extra)

    def warn(self, event: str, detail: str = "", **extra):
        self.log("WARN", event, detail, **extra)

    def error(self, event: str, detail: str = "", **extra):
        self.log("ERROR", event, detail, **extra)

    def _rotate_if_needed(self):
        """Trim log to max_lines if exceeded."""
        try:
            p = self._path()
            if not p.exists():
                return
            lines = p.read_text(encoding="utf-8").rstrip("\n").split("\n")
            if len(lines) > self.max_lines:
                p.write_text("\n".join(lines[-self.max_lines:]) + "\n",
                            encoding="utf-8")
        except Exception:
            pass

    def tail(self, n: int = 50, level: str | None = None) -> list[dict]:
        """Return last n log entries, optionally filtered by level."""
        try:
            p = self._path()
            if not p.exists():
                return []
            lines = p.read_text(encoding="utf-8").rstrip("\n").split("\n")
            entries = []
            for line in reversed(lines[-500:]):
                try:
                    e = json.loads(line)
                    if level and e.get("level", "") != level.upper():
                        continue
                    entries.append(e)
                    if len(entries) >= n:
                        break
                except json.JSONDecodeError:
                    continue
            return list(reversed(entries))
        except Exception:
            return []

    @property
    def stats(self) -> dict:
        return {
            "total": sum(self._counts.values()),
            "by_level": dict(self._counts),
            "log_file": str(self._path()),
        }


# ── Legacy mixin (backward compat) ──
class LogMixin:
    """Backward-compatible mixin using the Logger underneath."""

    def __init__(self, log_file: Path | None = None):
        if log_file:
            self._logger = Logger(log_file.parent, name=log_file.stem)

    def _log(self, event: str, detail: str = "", level: str = "INFO"):
        if hasattr(self, '_logger'):
            self._logger.log(level, event, detail)


# ── Global engine logger ──
_engine_logger: Logger | None = None


def get_logger() -> Logger:
    global _engine_logger
    if _engine_logger is None:
        from src.engine.config import STATE_DIR
        _engine_logger = Logger(STATE_DIR / "logs", name="engine")
    return _engine_logger

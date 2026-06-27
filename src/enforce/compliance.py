"""
compliance.py — Persistent compliance tracking.

State survives sessions. The LLM can't reset or modify it.
This is the engine's "conscience" — it remembers every unreviewed edit.
"""
import json
from pathlib import Path
from datetime import datetime

from src.config import STATE_DIR


class ComplianceTracker:
    """Tracks enforcement state. Saves to disk. LLM has zero access."""

    def __init__(self):
        self.edit_count: int = 0
        self.total_edits: int = 0
        self.total_reviews: int = 0
        self.last_thinking: bool = False
        self.last_grep: bool = False
        self.read_files: set = set()
        self.edited_files: list = []
        self.errors: list = []
        self._load()

    def _file(self) -> Path:
        return STATE_DIR / 'compliance.json'

    def _load(self):
        """Load state from disk."""
        f = self._file()
        if not f.exists():
            return

        try:
            d = json.loads(f.read_text())
            self.edit_count = d.get('edit_count', 0)
            self.total_edits = d.get('total_edits', 0)
            self.total_reviews = d.get('total_reviews', 0)
            self.last_thinking = d.get('last_thinking', False)
            self.read_files = set(d.get('read_files', []))
            self.errors = d.get('errors', [])
        except Exception:
            pass

    def save(self):
        """Persist state to disk."""
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(json.dumps({
            'edit_count': self.edit_count,
            'total_edits': self.total_edits,
            'total_reviews': self.total_reviews,
            'last_thinking': self.last_thinking,
            'read_files': list(self.read_files),
            'errors': self.errors[-50:],
            'updated': datetime.now().isoformat()
        }, indent=2))

    def mark_read(self, filepath: str):
        """Mark a file as read."""
        self.read_files.add(filepath)

    def add_error(self, tool: str, msg: str):
        """Record an error."""
        self.errors.append({
            'tool': tool,
            'msg': msg[:200],
            'ts': datetime.now().isoformat()
        })
        # Keep last 50
        self.errors = self.errors[-50:]
        self.save()

    def audit(self) -> list[str]:
        """Run compliance audit, return violations."""
        violations = []

        if self.edit_count >= 5:
            violations.append(
                f"WARNING: {self.edit_count} edits without review. "
                "Spawn adversarial-reviewer subagent."
            )

        if self.edit_count >= 10:
            violations.append(
                "HARD-BLOCK: 10+ edits without review. Engine may block further edits."
            )

        if not self.last_thinking and self.edit_count > 0:
            violations.append(
                "NOTE: Thinking mode not used. Complex tasks benefit from it."
            )

        # Check for repeated errors
        error_msgs = [e['msg'][:50] for e in self.errors]
        for msg in set(error_msgs):
            count = error_msgs.count(msg)
            if count >= 3:
                violations.append(
                    f"PATTERN: Same error {count}x — '{msg}...'. Write a prevention rule."
                )

        return violations

    @property
    def summary(self) -> str:
        """Human-readable compliance summary."""
        errors_today = sum(
            1 for e in self.errors
            if datetime.fromisoformat(e['ts']).date() == datetime.now().date()
        )
        return (
            f"Edits: {self.edit_count} unreviewed / {self.total_edits} total | "
            f"Reviews: {self.total_reviews} | "
            f"Errors: {errors_today} today / {len(self.errors)} total | "
            f"Read: {len(self.read_files)} files"
        )

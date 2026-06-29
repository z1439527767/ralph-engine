"""
heal_validator.py — SelfHeal audit trail + anti-amplification safety.

SelfHealer fixes are recorded as causal chains. If a fix doesn't resolve
the error, evolution strengthens the "causes" edge — building a feedback
loop that amplifies bad fixes.

This validator breaks the loop:
  1. Tracks every healer action (file, type, success/failure)
  2. After 3+ failed repeats of the same fix → marks COUNTERPRODUCTIVE
  3. Gate G3 (CAUSAL) queries this before injecting causal chain context
  4. Counterproductive fixes are excluded from evolution context

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from collections import defaultdict
import json

from src.config import STATE_DIR

VALIDATOR_DIR = STATE_DIR / "heal_validator"
VALIDATOR_DIR.mkdir(exist_ok=True)


@dataclass
class HealRecord:
    filepath: str
    action: str
    fixed: bool
    error_msg: str = ""
    ts: str = ""
    turn: int = 0


class HealValidator:
    """
    Tracks SelfHealer actions to prevent evolution from amplifying bad fixes.

    If the same fix is applied to the same file 3+ times without resolving
    the error, it is marked COUNTERPRODUCTIVE. Causal chains referencing
    this fix are excluded from gate G3 context injection.

    This breaks the loop:
      error -> heal(strip BOM) -> record fix -> evolution reinforces
      -> same error -> heal(strip BOM again) -> evolution strengthens
      -> (repeat 3x) -> VALIDATOR INTERVENES
      -> "strip BOM" marked counterproductive for this file
      -> G3 causal chain excludes this fix
      -> Evolution stops recommending it
    """

    def __init__(self):
        self._state_file = VALIDATOR_DIR / "state.json"
        self._log_file = VALIDATOR_DIR / "heal_log.jsonl"

        # { filepath: [HealRecord, ...] }
        self._records: dict[str, list[HealRecord]] = defaultdict(list)

        # (filepath, action) -> marked counterproductive
        self._counterproductive: set[tuple[str, str]] = set()

        # Stats
        self._total_heals: int = 0
        self._total_blocked: int = 0
        self._repetition_threshold: int = 3

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                raw_records = d.get("records", {})
                for fp, recs in raw_records.items():
                    self._records[fp] = [HealRecord(**r) for r in recs]
                self._counterproductive = set(tuple(t) for t in d.get("counterproductive", []))
                self._total_heals = d.get("total_heals", 0)
                self._total_blocked = d.get("total_blocked", 0)
            except Exception:
                pass

    def save(self):
        raw_records = {}
        for fp, recs in self._records.items():
            raw_records[fp] = [
                {
                    "filepath": r.filepath,
                    "action": r.action,
                    "fixed": r.fixed,
                    "error_msg": r.error_msg[:200],
                    "ts": r.ts,
                    "turn": r.turn,
                }
                for r in recs[-20:]  # keep last 20 per file
            ]
        self._state_file.write_text(
            json.dumps(
                {
                    "records": raw_records,
                    "counterproductive": [list(t) for t in self._counterproductive],
                    "total_heals": self._total_heals,
                    "total_blocked": self._total_blocked,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    def _log(self, event: str, detail: str = ""):
        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": datetime.now().isoformat(),
                            "event": event,
                            "detail": detail,
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass

    # ═══ Recording ═══

    def record_heal(
        self,
        filepath: str,
        action: str,
        fixed: bool,
        error_msg: str = "",
        turn: int = 0,
    ):
        """
        Record a SelfHealer action. Called by core.py when auto-heal fires.

        Args:
            filepath: the file that was healed
            action: what the healer did (e.g. "stripped UTF-8 BOM")
            fixed: did the heal actually fix the problem?
            error_msg: the error that triggered the heal
            turn: session turn number
        """
        key = str(filepath)
        record = HealRecord(
            filepath=key,
            action=action,
            fixed=fixed,
            error_msg=error_msg[:300],
            ts=datetime.now().isoformat(),
            turn=turn,
        )

        self._records[key].append(record)
        if len(self._records[key]) > 30:
            self._records[key] = self._records[key][-20:]

        self._total_heals += 1

        # ── Check for counterproductive pattern ──
        if not fixed:
            same_actions = [r for r in self._records[key] if r.action == action and not r.fixed]
            if len(same_actions) >= self._repetition_threshold:
                pair = (key, action)
                if pair not in self._counterproductive:
                    self._counterproductive.add(pair)
                    self._total_blocked += 1
                    self._log(
                        "counterproductive",
                        f"{action} on {key} failed {len(same_actions)}x — marked COUNTERPRODUCTIVE",
                    )

        self.save()

    # ═══ Queries ═══

    def is_counterproductive(self, filepath: str, action: str) -> bool:
        """Should this fix be blocked/excluded from evolution context?"""
        return (str(filepath), action) in self._counterproductive

    def should_block_repeat(self, filepath: str, action: str) -> bool:
        """Is this fix about to be repeated for the Nth time with no success?"""
        key = str(filepath)
        same_failures = [
            r for r in self._records.get(key, []) if r.action == action and not r.fixed
        ]
        return len(same_failures) >= self._repetition_threshold - 1

    def get_counterproductive_for_file(self, filepath: str) -> list[str]:
        """Get all counterproductive actions for a file."""
        key = str(filepath)
        return [action for (fp, action) in self._counterproductive if fp == key]

    def file_stats(self, filepath: str) -> dict:
        """Get healing statistics for a file."""
        key = str(filepath)
        recs = self._records.get(key, [])
        total = len(recs)
        successful = sum(1 for r in recs if r.fixed)
        failed = total - successful
        blocked = len(self.get_counterproductive_for_file(key))

        return {
            "file": key,
            "total_heals": total,
            "successful": successful,
            "failed": failed,
            "blocked_actions": blocked,
            "success_rate": (successful / max(1, total)),
        }

    def reset_file(self, filepath: str):
        """Reset tracking for a file (e.g., after manual fix)."""
        key = str(filepath)
        self._records.pop(key, None)
        to_remove = {(k, a) for (k, a) in self._counterproductive if k == key}
        self._counterproductive -= to_remove
        self.save()

    # ═══ Gate Integration ═══

    def causal_chain_override(self, error_msg: str) -> str | None:
        """
        Check if this error has a counterproductive fix in its history.

        If so, return a warning message for Gate G3 context injection.
        If not, return None (no override).
        """
        for fp, action in self._counterproductive:
            if any(word in error_msg.lower() for word in action.lower().split() if len(word) >= 3):
                return (
                    f"[heal:COUNTERPRODUCTIVE] The fix '{action}' on "
                    f"'{fp}' has failed {self._repetition_threshold}+ times "
                    f"without resolving the error. DO NOT REPEAT THIS FIX. "
                    f"Try a fundamentally different approach."
                )
        return None

    # ═══ Rendering ═══

    def render(self) -> str:
        lines = [
            "  HEAL VALIDATOR (Anti-Amplification)",
            "  " + "-" * 40,
            f"  Total heals: {self._total_heals}",
            f"  Blocked actions: {self._total_blocked}",
            f"  Threshold: {self._repetition_threshold} failures",
        ]

        if self._counterproductive:
            lines.append("  Counterproductive fixes (excluded from evolution):")
            for fp, action in sorted(self._counterproductive):
                recs = self._records.get(fp, [])
                fails = [r for r in recs if r.action == action and not r.fixed]
                lines.append(f"    {Path(fp).name}: {action} (failed {len(fails)}x)")

        return "\n".join(lines)

    def render_compact(self) -> str:
        return f"[HealVal:{self._total_heals} heals, {self._total_blocked} blocked]"

    def render_context(self) -> str:
        """Context for LLM injection."""
        if not self._counterproductive:
            return ""
        parts = ["[heal:blocked] The following fixes are COUNTERPRODUCTIVE:"]
        for fp, action in sorted(self._counterproductive):
            parts.append(f"  - {action} on {Path(fp).name}")
        return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════

_validator_instance: HealValidator | None = None


def get_validator() -> HealValidator:
    global _validator_instance
    if _validator_instance is None:
        _validator_instance = HealValidator()
    return _validator_instance

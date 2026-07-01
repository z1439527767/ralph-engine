"""
selfheal.py — Ralph's Self-Preservation System (SPS).

A minimal, deterministic, un-bypassable layer that prevents the agent
from crashing, looping, or degrading into uselessness.

Inspired by Reflexion (Shinn et al. 2023) — verbal episodic memory for
self-correction — and mini-swe-agent's radical simplicity principle.

Design philosophy:
  "The layer that saves the agent from itself must be simpler than
   the agent. If it can break, it's not a safety layer."

Five mechanisms, all mechanical:
  1. DEAD-MAN SWITCH  — counter since last productive output
  2. LOOP DETECTOR     — hash-chain of repeated actions
  3. ERROR ORACLE      — proactive error DB lookup before each tool call
  4. GRACEFUL DEGRADE  — strategy fallback when stuck
  5. CHECKPOINT/RECOVER — snapshot state for fast recovery
"""

import hashlib
import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from src.engine.code_repair import CodeRepairer
from src.engine.config import STATE_DIR, safe_read_text

SPS_DIR = STATE_DIR / "selfheal"
SPS_DIR.mkdir(exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# 1. DEAD-MAN SWITCH
# ═══════════════════════════════════════════════════════════════════


class DeadManSwitch:
    """Counts tool calls since last productive output (Write/Edit/SafeEdit).

    If the agent reads forever without producing, this trips and forces
    a decision: either produce output now, or explain why not.
    """

    def __init__(self, warn_at: int = 20, block_at: int = 35):
        self.warn_at = warn_at
        self.block_at = block_at
        self._count = 0
        self._tripped = False
        self._lock = threading.Lock()
        self._history: list[dict] = []
        self.trip_count = 0

    def tick(self, tool_name: str, tool_input: dict) -> dict | None:
        """Called before each tool call. Returns a warning/block dict or None."""
        with self._lock:
            is_write = tool_name in ("Write", "Edit", "SafeEdit")

            if is_write:
                self._count = 0
                self._tripped = False
                return None

            self._count += 1

            self._history.append(
                {
                    "count": self._count,
                    "tool": tool_name,
                    "ts": time.time(),
                }
            )
            if len(self._history) > 200:
                self._history = self._history[-100:]

            # BLOCK
            if self._count >= self.block_at:
                if not self._tripped:
                    self._tripped = True
                    self.trip_count += 1
                return {
                    "level": "block",
                    "reason": (
                        f"DEAD-MAN: {self._count} reads/watches since "
                        f"last output. You are not producing anything."
                    ),
                    "action": (
                        "STOP reading. Use Write or Edit NOW. "
                        "If you have nothing to write, explain why "
                        "and ask the user what they want."
                    ),
                }

            # WARN every 5 calls after threshold
            if self._count >= self.warn_at and self._count % 5 == 0:
                return {
                    "level": "warn",
                    "reason": (
                        f"DEAD-MAN: {self._count} calls since last write. Block at {self.block_at}."
                    ),
                    "action": "Start producing soon.",
                }

            return None

    def reset(self):
        with self._lock:
            self._count = 0
            self._tripped = False

    @property
    def count(self) -> int:
        return self._count

    @property
    def is_tripped(self) -> bool:
        return self._tripped


# ═══════════════════════════════════════════════════════════════════
# 2. LOOP DETECTOR
# ═══════════════════════════════════════════════════════════════════


class LoopDetector:
    """Detects when the agent is stuck repeating the same action.

    Uses a sliding window of action hashes. If the same hash appears
    3+ times consecutively (or 4+ in a window of 6), it's a loop.

    Hash built from: tool_name + file_path + pattern + query + command.
    Intentionally coarse — catches variants, not just exact repeats.
    """

    def __init__(self, window: int = 8, same_threshold: int = 3):
        self.window = window
        self.same_threshold = same_threshold
        self._hashes: deque[str] = deque(maxlen=window)
        self._lock = threading.Lock()
        self.loop_count = 0

    @staticmethod
    def _hash(tool_name: str, tool_input: dict) -> str:
        parts = [tool_name]
        if "file_path" in tool_input:
            parts.append(tool_input["file_path"])
        if "pattern" in tool_input:
            parts.append(tool_input["pattern"])
        if "query" in tool_input:
            parts.append(tool_input["query"])
        if "command" in tool_input:
            parts.append(tool_input["command"][:80])
        if "old_string" in tool_input:
            parts.append(tool_input["old_string"][:60])
        raw = "|".join(parts)
        return hashlib.md5(raw.encode()).hexdigest()[:10]

    def check(self, tool_name: str, tool_input: dict) -> dict | None:
        """Check if this call is part of a loop. Returns warning or None."""
        with self._lock:
            h = self._hash(tool_name, tool_input)
            self._hashes.append(h)

            recent = list(self._hashes)

            # Consecutive repeats
            if len(recent) >= self.same_threshold:
                last_n = recent[-self.same_threshold :]
                if len(set(last_n)) == 1:
                    self.loop_count += 1
                    return {
                        "level": "block",
                        "reason": (
                            f"LOOP: Same action {self.same_threshold}x "
                            f"consecutively. Tool: {tool_name}"
                        ),
                        "action": (
                            "You are repeating yourself. This means: "
                            "1) The approach is not working — try a "
                            "DIFFERENT strategy. "
                            "2) Or you do not understand the problem — "
                            "re-read the task. "
                            "3) Or the tool is broken — use a different tool."
                        ),
                    }

            # Frequency check in window
            if len(recent) >= 6:
                window6 = recent[-6:]
                counts = {}
                for x in window6:
                    counts[x] = counts.get(x, 0) + 1
                if max(counts.values()) >= 4:
                    self.loop_count += 1
                    return {
                        "level": "warn",
                        "reason": (
                            f"LOOP-PATTERN: Repeated action detected "
                            f"({max(counts.values())}x in last 6 calls). "
                            "You may be stuck in a subtask."
                        ),
                        "action": ("Consider whether you are making progress or just spinning."),
                    }

            return None

    def reset(self):
        with self._lock:
            self._hashes.clear()


# ═══════════════════════════════════════════════════════════════════
# 3. ERROR ORACLE
# ═══════════════════════════════════════════════════════════════════


class ErrorOracle:
    """Proactive error prevention: before a tool call, check if this
    exact pattern has failed before. If so, inject the known fix.

    This is the Reflexion mechanism — verbal episodic memory that
    prevents repeating known mistakes.
    """

    def __init__(self):
        self._db_file = SPS_DIR / "oracle.json"
        self._patterns: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._load()

    def _load(self):
        if self._db_file.exists():
            try:
                self._patterns = json.loads(safe_read_text(self._db_file))
            except Exception:
                self._patterns = {}

    def _save(self):
        self._db_file.write_text(json.dumps(self._patterns, indent=2))

    def record_error(
        self,
        tool_name: str,
        tool_input: dict,
        error_msg: str,
        fix: str = "",
    ):
        """Record a failure pattern for future prevention."""
        with self._lock:
            key_parts = [tool_name]
            if "file_path" in tool_input:
                key_parts.append(Path(tool_input["file_path"]).name)
            if "url" in tool_input:
                key_parts.append(tool_input["url"][:120])
            if "query" in tool_input:
                key_parts.append(tool_input["query"][:100])
            if "pattern" in tool_input:
                key_parts.append(tool_input["pattern"][:80])
            if "command" in tool_input:
                key_parts.append(tool_input["command"][:60])

            sig = "|".join(key_parts)
            h = hashlib.md5(sig.encode()).hexdigest()[:12]

            entry = {
                "tool": tool_name,
                "signature": sig[:200],
                "error": error_msg[:300],
                "fix": fix[:300],
                "count": self._patterns.get(h, {}).get("count", 0) + 1,
                "last_seen": datetime.now().isoformat(),
                "first_seen": self._patterns.get(h, {}).get(
                    "first_seen", datetime.now().isoformat()
                ),
            }

            self._patterns[h] = entry

            if len(self._patterns) > 500:
                sorted_keys = sorted(
                    self._patterns.keys(),
                    key=lambda k: self._patterns[k].get("last_seen", ""),
                    reverse=True,
                )
                self._patterns = {k: self._patterns[k] for k in sorted_keys[:300]}

            self._save()

    def record_success(self, tool_name: str, tool_input: dict):
        """Reset oracle counter when a previously-failing operation succeeds.

        Prevents permanent blocking: when a known error pattern is fixed
        and the tool returns OK, the oracle entry for that signature
        is cleared so future calls are not blocked.
        """
        with self._lock:
            key_parts = [tool_name]
            if "file_path" in tool_input:
                key_parts.append(Path(tool_input["file_path"]).name)
            if "url" in tool_input:
                key_parts.append(tool_input["url"][:120])
            if "query" in tool_input:
                key_parts.append(tool_input["query"][:100])
            if "pattern" in tool_input:
                key_parts.append(tool_input["pattern"][:80])
            if "command" in tool_input:
                key_parts.append(tool_input["command"][:60])
            sig = "|".join(key_parts)
            h = hashlib.md5(sig.encode()).hexdigest()[:12]
            if h in self._patterns:
                del self._patterns[h]
                self._save()

    def consult(self, tool_name: str, tool_input: dict) -> str | None:
        """Before a tool call, check if this pattern failed before.

        Returns a warning string with the known fix, or None.
        """
        with self._lock:
            key_parts = [tool_name]
            if "file_path" in tool_input:
                key_parts.append(Path(tool_input["file_path"]).name)
            if "url" in tool_input:
                key_parts.append(tool_input["url"][:120])
            if "query" in tool_input:
                key_parts.append(tool_input["query"][:100])
            if "pattern" in tool_input:
                key_parts.append(tool_input["pattern"][:80])
            if "command" in tool_input:
                key_parts.append(tool_input["command"][:60])

            sig = "|".join(key_parts)
            h = hashlib.md5(sig.encode()).hexdigest()[:12]

            if h in self._patterns:
                p = self._patterns[h]
                if p["count"] >= 2:
                    return (
                        f"Oracle: This pattern failed {p['count']}x. "
                        f"Last error: {p['error'][:150]}. "
                        + (f"Known fix: {p['fix'][:150]}" if p["fix"] else "")
                    )
                elif p["count"] == 1:
                    return (
                        f"Oracle: Similar call failed before. "
                        f"Error: {p['error'][:150]}. Proceed with caution."
                    )

            return None

    def get_for_context(self) -> str:
        """Generate context injection: recent failures to avoid."""
        with self._lock:
            if not self._patterns:
                return ""

            repeated = {h: p for h, p in self._patterns.items() if p["count"] >= 2}
            if not repeated:
                return ""

            recent = sorted(
                repeated.values(),
                key=lambda p: p.get("last_seen", ""),
                reverse=True,
            )[:5]

            lines = ["[oracle] Previously repeated failures — AVOID THESE:"]
            for p in recent:
                line = f"  - {p['tool']}: {p['error'][:120]}"
                if p["fix"]:
                    line += f" [FIX: {p['fix'][:100]}]"
                lines.append(line)
            return "\n".join(lines)

    def stats(self) -> dict:
        with self._lock:
            return {
                "patterns": len(self._patterns),
                "repeated": sum(1 for p in self._patterns.values() if p["count"] >= 2),
            }


# ═══════════════════════════════════════════════════════════════════
# 4. GRACEFUL DEGRADATION
# ═══════════════════════════════════════════════════════════════════


class GracefulDegrade:
    """When the agent keeps failing, switch to simpler strategies.

    Levels:
      L3: Full matrix + storm + parallel agents
      L2: Storm research + single-pass LLM
      L1: Direct single-pass LLM, no research
      L0: Ask the user for guidance

    After N consecutive failures at a level, degrade.
    After M successes, promote back.
    """

    LEVELS = {
        3: "full (matrix+storm)",
        2: "research-only (storm, no matrix)",
        1: "direct (single pass)",
        0: "ask-user",
    }

    def __init__(self, degrade_after: int = 3, promote_after: int = 2):
        self.degrade_after = degrade_after
        self.promote_after = promote_after
        self._level = 3
        self._consecutive_failures = 0
        self._consecutive_successes = 0
        self._lock = threading.Lock()

    def record_failure(self) -> bool:
        """Returns True if level was degraded."""
        with self._lock:
            self._consecutive_failures += 1
            self._consecutive_successes = 0

            if self._consecutive_failures >= self.degrade_after and self._level > 0:
                self._level -= 1
                self._consecutive_failures = 0
                return True
        return False

    def record_success(self) -> bool:
        """Returns True if level was promoted."""
        with self._lock:
            self._consecutive_successes += 1
            self._consecutive_failures = 0

            if self._consecutive_successes >= self.promote_after and self._level < 3:
                self._level += 1
                self._consecutive_successes = 0
                return True
        return False

    @property
    def level(self) -> int:
        return self._level

    @property
    def label(self) -> str:
        return self.LEVELS.get(self._level, "unknown")

    def should_use_matrix(self) -> bool:
        return self._level >= 3

    def should_use_storm(self) -> bool:
        return self._level >= 2

    def should_ask_user(self) -> bool:
        return self._level == 0

    def status(self) -> dict:
        with self._lock:
            return {
                "level": self._level,
                "label": self.label,
                "consecutive_failures": self._consecutive_failures,
                "consecutive_successes": self._consecutive_successes,
            }

    def reset(self):
        with self._lock:
            self._level = 3
            self._consecutive_failures = 0
            self._consecutive_successes = 0


# ═══════════════════════════════════════════════════════════════════
# 5. CHECKPOINT / RECOVERY
# ═══════════════════════════════════════════════════════════════════


class Checkpoint:
    """Periodic state snapshot for fast recovery.

    Every N tool calls, saves the last 10 messages + metadata.
    If the agent crashes into a loop, this is the recovery point.
    """

    def __init__(self, interval_calls: int = 10):
        self.interval = interval_calls
        self._call_count = 0
        self._file = SPS_DIR / "checkpoint.json"
        self._lock = threading.Lock()

    def maybe_checkpoint(self, messages_snapshot: list[dict]):
        """Called every N tool calls. Saves minimal recovery snapshot."""
        with self._lock:
            self._call_count += 1
            if self._call_count % self.interval != 0:
                return

            snapshot = {
                "ts": datetime.now().isoformat(),
                "call_count": self._call_count,
                "messages_tail": (messages_snapshot[-10:] if messages_snapshot else []),
                "message_count": len(messages_snapshot),
            }

            try:
                self._file.write_text(
                    json.dumps(snapshot, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception:
                pass

    def recover(self) -> list[dict] | None:
        """Return the last checkpoint's message tail, or None."""
        if self._file.exists():
            try:
                data = json.loads(safe_read_text(self._file))
                return data.get("messages_tail", [])
            except Exception:
                pass
        return None

    def reset(self):
        with self._lock:
            self._call_count = 0
            if self._file.exists():
                try:
                    self._file.unlink()
                except Exception:
                    pass


# ═══════════════════════════════════════════════════════════════════
# Self-Preservation System — unified manager
# ═══════════════════════════════════════════════════════════════════


class SelfPreservation:
    """Unified self-preservation manager.

    Usage per tool call:
        sps = SelfPreservation()

        # Before tool call
        block = sps.pre_check(tool_name, tool_input)
        if block:
            return block

        # After tool call
        sps.post_check(tool_name, tool_input, result, messages)

        # Inject context
        ctx = sps.context_injection()
    """

    def __init__(self):
        self.deadman = DeadManSwitch(warn_at=20, block_at=35)
        self.looper = LoopDetector(window=8, same_threshold=3)
        self.oracle = ErrorOracle()
        self.degrader = GracefulDegrade(degrade_after=3, promote_after=2)
        self.checkpoint = Checkpoint(interval_calls=10)
        self.ruff = CodeRepairer()  # ruff_safe_fix merged into CodeRepairer

    def pre_check(self, tool_name: str, tool_input: dict) -> str | None:
        """Run all pre-execution self-preservation checks.

        Returns a block message if the call should be aborted, or None.
        """
        # 1. Dead-man switch
        dm = self.deadman.tick(tool_name, tool_input)
        if dm and dm["level"] == "block":
            return f"[SPS:DEADMAN] {dm['reason']}\n{dm['action']}"

        # 2. Loop detection
        lp = self.looper.check(tool_name, tool_input)
        if lp and lp["level"] == "block":
            return f"[SPS:LOOP] {lp['reason']}\n{lp['action']}"

        # 3. Degrade → ask user
        if self.degrader.should_ask_user():
            return (
                "[SPS:DEGRADE] Too many consecutive failures. "
                "Strategy degraded to L0. Ask the user for guidance."
            )

        return None

    def post_check(
        self,
        tool_name: str,
        tool_input: dict,
        result: str,
        messages: list[dict] | None = None,
    ):
        """After tool execution: learn + checkpoint + update degrade."""
        is_error = result.startswith("ERROR:") or result.startswith("FAILED:")

        if is_error:
            degraded = self.degrader.record_failure()
            self.oracle.record_error(tool_name, tool_input, result)
            if degraded:
                # Degrade also resets loop detector to break the cycle
                self.looper.reset()
        else:
            self.degrader.record_success()

        if messages:
            self.checkpoint.maybe_checkpoint(messages)

    def context_injection(self) -> str:
        """Generate context string to inject before LLM calls."""
        parts = []

        oracle_ctx = self.oracle.get_for_context()
        if oracle_ctx:
            parts.append(oracle_ctx)

        if self.deadman.count >= self.deadman.warn_at:
            remaining = self.deadman.block_at - self.deadman.count
            parts.append(
                f"[SPS] DEAD-MAN: {self.deadman.count} calls since "
                f"last write. {remaining} until block. Produce output now."
            )

        if self.degrader.level < 3:
            parts.append(
                f"[SPS] DEGRADE: L{self.degrader.level} "
                f"({self.degrader.label}). Simplified strategy active."
            )

        return "\n".join(parts) if parts else ""

    def status(self) -> str:
        dms = f"DeadMan: {self.deadman.count}c"
        if self.deadman.is_tripped:
            dms += " [TRIPPED]"

        loops = f"Loops: {self.looper.loop_count}"

        os_ = self.oracle.stats()
        oracle_s = f"Oracle: {os_['patterns']}p/{os_['repeated']}r"

        dgs = self.degrader.status()
        degrade_s = (
            f"Degrade: L{dgs['level']} "
            f"f={dgs['consecutive_failures']} "
            f"s={dgs['consecutive_successes']}"
        )

        return f"[SPS] {dms} | {loops} | {oracle_s} | {degrade_s}"

    def short_status(self) -> str:
        parts = []
        if self.deadman.is_tripped:
            parts.append("DEADMAN")
        elif self.deadman.count >= self.deadman.warn_at:
            parts.append(f"DM:{self.deadman.count}")
        if self.degrader.level < 3:
            parts.append(f"DG:L{self.degrader.level}")
        if self.looper.loop_count > 0:
            parts.append(f"LOOP:{self.looper.loop_count}")
        if parts:
            return "[SPS:" + ",".join(parts) + "]"
        return "[SPS:OK]"

    def reset(self):
        self.deadman.reset()
        self.looper.reset()
        self.degrader.reset()
        self.checkpoint.reset()


# ── Hook registration ──
RALPH_HOOKS = {
    "on_post_tool": (
        90,
        lambda tn, ti, result: (
            ErrorOracle().record_error(tn, ti, result)
            if result.startswith("ERROR:") else None
        ),
    ),
}

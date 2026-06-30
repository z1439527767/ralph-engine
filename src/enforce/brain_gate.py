"""
brain_gate.py — Cognitive-layer enforcement gate.

Enforces runtime health of BONE-layer brain components:
  - detect_emotion() → must return a valid EMOTION_PATTERNS key or "FLOW"
  - Interoception  → stress/focus/energy in valid [0.0, 1.0] ranges
  - ErrorDB        → data file not corrupted, loadable JSON
  - Intuition      → patterns file not corrupted, valid structure

Part of the deterministic enforcement layer. Brain components cannot
be trusted unless they pass BrainGate validation on every cycle.

Architecture:
  brain_gate.BrainGate  ←  HeartbeatScheduler.tick() (periodic health)
  brain_gate.BrainGate  ←  core.py _build_context()  (pre-turn validation)

Registered prevention rule → ComplianceTracker won't nag.
"""

import json
from datetime import datetime
from typing import Any, Optional

from src.engine.config import safe_read_text

from .prevention_registry import register_prevention_rule

# ── Prevention Rule Registration ──
# Ensures ComplianceTracker.audit() recognizes that brain failures
# already have a prevention gate deployed.
_BRAIN_GATE_RULE = register_prevention_rule(
    rule_id="brain-cognitive-gate",
    description=(
        "BrainGate validates brain.py components (detect_emotion, Interoception, "
        "ErrorDB, Intuition) on every heartbeat cycle and pre-turn. "
        "Catches stale/corrupt state, invalid return values, and file corruption."
    ),
    prefixes=[
        "BRAIN-GATE:",
        "EMOTION-INVALID:",
        "INTERO-STALE:",
        "ERRORDB-CORRUPT:",
        "INTUITION-CORRUPT:",
        "BRAIN-COMPONENT-FAIL:",
    ],
    regexes=[
        r"brain.*component.*fail",
        r"detect_emotion.*invalid",
        r"Interoception.*stale|corrupt",
        r"ErrorDB.*corrupt",
        r"Intuition.*corrupt",
    ],
)

# ── Valid emotion labels (from EMOTION_PATTERNS keys + "FLOW") ──
_VALID_EMOTIONS = frozenset({
    "URGENT", "CONFUSED", "FRUSTRATED", "CURIOUS",
    "CONFIDENT", "TIRED", "FLOW",
})

# ── Interoception validity bounds ──
_INTERO_BOUNDS = {
    "stress": (0.0, 1.0),
    "focus": (0.0, 1.0),
    "energy": (0.0, 1.0),
    "attention_span": (1, 120),  # 1–120 turns
}

# ── Maximum staleness for interoception state (hours) ──
_INTERO_MAX_STALE_HOURS = 24.0


class BrainGateResult:
    """Result of a single brain component check."""

    def __init__(self, component: str, passed: bool, detail: str = "",
                 severity: str = "P1"):
        self.component = component
        self.passed = passed
        self.detail = detail
        self.severity = severity

    def to_finding(self) -> Optional[dict]:
        """Convert to heartbeat-compatible finding dict. Returns None if passed."""
        if self.passed:
            return None
        return {
            "type": "brain_gate_failure",
            "severity": self.severity,
            "component": self.component,
            "detail": self.detail,
        }

    def __repr__(self) -> str:
        status = "PASS" if self.passed else f"FAIL [{self.severity}]"
        return f"BrainGate({self.component}: {status} {self.detail})"


class BrainGate:
    """Cognitive-layer enforcement gate.

    Validates that all BONE-layer brain components are healthy
    before the engine relies on their output.

    Usage:
        gate = BrainGate()
        results = gate.check_all(ralph_instance)
        if any(not r.passed for r in results):
            ... handle degraded brain ...
    """

    def __init__(self):
        self.last_check: Optional[datetime] = None
        self._failure_counts: dict[str, int] = {}
        self._first_failure: dict[str, datetime] = {}

    # ═══ Individual checks ═══

    @staticmethod
    def check_emotion(text: str = "test") -> BrainGateResult:
        """Validate detect_emotion() returns a legal label."""
        try:
            from src.engine.brain import detect_emotion
            result = detect_emotion(text)
            if result not in _VALID_EMOTIONS:
                return BrainGateResult(
                    "detect_emotion", False,
                    f"Returned invalid label: '{result}' "
                    f"(expected one of {sorted(_VALID_EMOTIONS)})",
                    "P0",
                )
            return BrainGateResult("detect_emotion", True)
        except Exception as exc:
            return BrainGateResult(
                "detect_emotion", False,
                f"Exception during detection: {exc}",
                "P0",
            )

    @staticmethod
    def check_interoception(intero: Optional[Any] = None) -> BrainGateResult:
        """Validate Interoception state is within legal bounds and not stale."""
        try:
            from src.engine.brain import Interoception

            if intero is None:
                intero = Interoception()

            state = intero.state

            # Check each field is in valid range
            for field, (lo, hi) in _INTERO_BOUNDS.items():
                val = state.get(field)
                if val is None:
                    return BrainGateResult(
                        "Interoception", False,
                        f"Missing field '{field}' in state",
                        "P1",
                    )
                if not (lo <= val <= hi):
                    return BrainGateResult(
                        "Interoception", False,
                        f"Field '{field}'={val} out of bounds [{lo}, {hi}]",
                        "P1",
                    )

            # Check staleness: _event_log should have recent entries
            event_log = getattr(intero, '_event_log', [])
            if event_log:
                last_ts_str = event_log[-1].get("ts", "")
                try:
                    last_ts = datetime.fromisoformat(last_ts_str)
                    age_hours = (datetime.now() - last_ts).total_seconds() / 3600
                    if age_hours > _INTERO_MAX_STALE_HOURS:
                        return BrainGateResult(
                            "Interoception", False,
                            f"State stale: last event {age_hours:.1f}h ago "
                            f"(max {_INTERO_MAX_STALE_HOURS}h)",
                            "P2",
                        )
                except (ValueError, TypeError):
                    pass  # can't parse timestamp, skip staleness check

            return BrainGateResult("Interoception", True)
        except Exception as exc:
            return BrainGateResult(
                "Interoception", False,
                f"Exception during check: {exc}",
                "P1",
            )

    @staticmethod
    def check_error_db(error_db: Optional[Any] = None) -> BrainGateResult:
        """Validate ErrorDB data file integrity and structure."""
        try:
            from src.engine.brain import ErrorDB

            if error_db is None:
                error_db = ErrorDB()

            db_file = getattr(error_db, '_db_file', None)
            if db_file is None:
                return BrainGateResult(
                    "ErrorDB", False,
                    "Missing _db_file attribute",
                    "P1",
                )

            if db_file.exists():
                content = safe_read_text(db_file)
                if content is None:
                    return BrainGateResult(
                        "ErrorDB", False,
                        f"Cannot read error DB file: {db_file}",
                        "P1",
                    )
                try:
                    data = json.loads(content)
                    if not isinstance(data, list):
                        return BrainGateResult(
                            "ErrorDB", False,
                            f"Corrupt format: expected JSON list, got {type(data).__name__}",
                            "P0",
                        )
                    # Check each entry has required fields
                    for i, entry in enumerate(data):
                        if not isinstance(entry, dict):
                            return BrainGateResult(
                                "ErrorDB", False,
                                f"Entry {i} is not a dict: {type(entry).__name__}",
                                "P0",
                            )
                        if "message" not in entry and "type" not in entry:
                            return BrainGateResult(
                                "ErrorDB", False,
                                f"Entry {i} missing required fields (type/message)",
                                "P1",
                            )
                except json.JSONDecodeError as je:
                    return BrainGateResult(
                        "ErrorDB", False,
                        f"Corrupt JSON: {je}",
                        "P0",
                    )

            # Check _errors in-memory list is consistent
            errors = getattr(error_db, '_errors', None)
            if errors is not None and not isinstance(errors, list):
                return BrainGateResult(
                    "ErrorDB", False,
                    f"_errors is not a list: {type(errors).__name__}",
                    "P1",
                )

            return BrainGateResult("ErrorDB", True)
        except Exception as exc:
            return BrainGateResult(
                "ErrorDB", False,
                f"Exception during check: {exc}",
                "P1",
            )

    @staticmethod
    def check_intuition(intuition: Optional[Any] = None) -> BrainGateResult:
        """Validate Intuition patterns file integrity and structure."""
        try:
            from src.engine.brain import Intuition

            if intuition is None:
                intuition = Intuition()

            patterns_file = getattr(intuition, '_intuition_file', None)
            if patterns_file is None:
                return BrainGateResult(
                    "Intuition", False,
                    "Missing _intuition_file attribute",
                    "P1",
                )

            if patterns_file.exists():
                content = safe_read_text(patterns_file)
                if content is None:
                    return BrainGateResult(
                        "Intuition", False,
                        f"Cannot read intuition file: {patterns_file}",
                        "P1",
                    )
                try:
                    data = json.loads(content)
                    if not isinstance(data, dict):
                        return BrainGateResult(
                            "Intuition", False,
                            f"Corrupt format: expected JSON dict, got {type(data).__name__}",
                            "P0",
                        )
                    # Validate structure: each value should have "outcomes" and "total"
                    for key, val in data.items():
                        if not isinstance(val, dict):
                            return BrainGateResult(
                                "Intuition", False,
                                f"Pattern '{key[:60]}' value is not a dict: {type(val).__name__}",
                                "P1",
                            )
                        if "outcomes" not in val and "total" not in val:
                            return BrainGateResult(
                                "Intuition", False,
                                f"Pattern '{key[:60]}' missing outcomes/total fields",
                                "P1",
                            )
                except json.JSONDecodeError as je:
                    return BrainGateResult(
                        "Intuition", False,
                        f"Corrupt JSON: {je}",
                        "P0",
                    )

            # Check in-memory _patterns
            patterns = getattr(intuition, '_patterns', None)
            if patterns is not None and not isinstance(patterns, dict):
                return BrainGateResult(
                    "Intuition", False,
                    f"_patterns is not a dict: {type(patterns).__name__}",
                    "P1",
                )

            return BrainGateResult("Intuition", True)
        except Exception as exc:
            return BrainGateResult(
                "Intuition", False,
                f"Exception during check: {exc}",
                "P1",
            )

    # ═══ Aggregated checks ═══

    def check_all(self, ralph_instance: Optional[Any] = None) -> list[BrainGateResult]:
        """Run all brain component checks.

        Args:
            ralph_instance: Optional Ralph instance. If provided, uses its
                            .intero, .error_db, .intuition directly.
                            Otherwise creates standalone instances.

        Returns:
            List of BrainGateResult, one per component.
            Empty list = no failures. Check .passed on each.
        """
        self.last_check = datetime.now()
        results: list[BrainGateResult] = []

        intero = getattr(ralph_instance, 'intero', None) if ralph_instance else None
        error_db = getattr(ralph_instance, 'error_db', None) if ralph_instance else None
        intuition = getattr(ralph_instance, 'intuition', None) if ralph_instance else None

        # 1. Emotion detection
        r_emotion = self.check_emotion()
        results.append(r_emotion)

        # 2. Interoception
        r_intero = self.check_interoception(intero)
        results.append(r_intero)

        # 3. ErrorDB
        r_errors = self.check_error_db(error_db)
        results.append(r_errors)

        # 4. Intuition
        r_intuition = self.check_intuition(intuition)
        results.append(r_intuition)

        # Track failure counts
        for r in results:
            if not r.passed:
                self._failure_counts[r.component] = (
                    self._failure_counts.get(r.component, 0) + 1
                )
                if r.component not in self._first_failure:
                    self._first_failure[r.component] = datetime.now()

        return results

    def to_heartbeat_findings(self, results: list[BrainGateResult]) -> list[dict]:
        """Convert check_all() results to heartbeat-compatible finding dicts."""
        findings = []
        for r in results:
            f = r.to_finding()
            if f:
                findings.append(f)
        return findings

    @property
    def summary(self) -> str:
        """Human-readable summary of last check."""
        if not self.last_check:
            return "[brain-gate] No checks run yet."
        total_failures = sum(self._failure_counts.values())
        parts = [
            f"[brain-gate] Last check: {self.last_check.strftime('%H:%M:%S')}",
            f"  Failures: {total_failures} total",
        ]
        for comp, count in self._failure_counts.items():
            first = self._first_failure.get(comp)
            first_str = first.strftime('%H:%M') if first else '?'
            parts.append(f"    {comp}: {count}x (first: {first_str})")
        return "\n".join(parts)


# ── Singleton for module-level access ──
_brain_gate_instance: Optional[BrainGate] = None


def get_brain_gate() -> BrainGate:
    """Get or create the singleton BrainGate instance."""
    global _brain_gate_instance
    if _brain_gate_instance is None:
        _brain_gate_instance = BrainGate()
    return _brain_gate_instance


# ── Heartbeat integration helper ──
def heartbeat_check_brain(ralph_instance: Optional[Any] = None) -> list[dict]:
    """Run BrainGate checks and return heartbeat-compatible findings.

    Designed to be called from HeartbeatScheduler.tick() or
    HealthMonitor.run_all().

    Args:
        ralph_instance: Optional Ralph instance for live checks.

    Returns:
        List of finding dicts (empty if all pass).
    """
    gate = get_brain_gate()
    results = gate.check_all(ralph_instance)
    return gate.to_heartbeat_findings(results)

"""
prevention_registry.py — Central registry: prevention rules → error patterns.

Prevention rules in gates.py register the error patterns they prevent here.
ComplianceTracker.audit() queries this registry before nagging about writing
prevention rules. Closes the detection↔prevention synchronization loop.

Architecture:
  gates.py ──register──▶ PreventionRegistry
  compliance.py ──query──▶ PreventionRegistry.is_resolved()
  auto_learner ──auto_register──▶ PreventionRegistry (NEW: Loop 5)

Both modules import this singleton. No circular dependency.

Auto-registration (Loop 5 — Consequences→Prevention):
  auto_learner.analyze_consequences() detects recurring patterns in
  consequences.jsonl and calls PreventionRegistry.auto_register().
  Auto-rules persist to disk so they survive restarts.
"""
import json
import re

from src.engine.config import STATE_DIR, safe_read_text

# ── Auto-rule persistence ──
_AUTO_RULES_DIR = STATE_DIR / "auto_prevention_rules"
_AUTO_RULES_FILE = _AUTO_RULES_DIR / "auto_rules.json"

# ── Threshold for auto-registration: same reason must appear ≥ N times
#    in consequences.jsonl before a prevention rule is created.
AUTO_RULE_MIN_OCCURRENCES = 10

# ── Window: only consider consequences from last N hours
AUTO_RULE_WINDOW_HOURS = 24


class PreventionRule:
    """A single prevention rule with its covered error patterns."""

    def __init__(self, rule_id: str, description: str):
        self.rule_id = rule_id
        self.description = description
        self.patterns: list[str] = []
        self.regex_patterns: list[re.Pattern] = []

    def covers(self, error_msg: str) -> bool:
        """Check if this rule covers the given error message."""
        for prefix in self.patterns:
            if error_msg.startswith(prefix):
                return True
        for pat in self.regex_patterns:
            if pat.search(error_msg):
                return True
        return False


class _PreventionRegistry:
    """Singleton registry of all deployed prevention rules.

    Supports both manual registration (gates.py at import time) and
    auto-registration (auto_learner detects recurring patterns in
    consequences.jsonl and creates rules here).
    """

    def __init__(self):
        self._rules: dict[str, PreventionRule] = {}
        # Auto-rules: track which patterns have been auto-registered
        # Maps normalized_reason → rule_id (for dedup)
        self._auto_rules: dict[str, str] = {}
        self._load_auto_rules()

    # ── Persistence ───────────────────────────────────────────

    def _load_auto_rules(self):
        """Load auto-registered rules from disk. Survives restarts."""
        try:
            if _AUTO_RULES_FILE.exists():
                data = json.loads(safe_read_text(str(_AUTO_RULES_FILE)))
                for entry in data.get("rules", []):
                    rule_id = entry["rule_id"]
                    rule = PreventionRule(rule_id, entry.get("description", ""))
                    for prefix in entry.get("prefixes", []):
                        rule.patterns.append(prefix)
                    for pat_str in entry.get("regexes", []):
                        try:
                            rule.regex_patterns.append(re.compile(pat_str, re.IGNORECASE))
                        except re.error:
                            pass
                    self._rules[rule_id] = rule
                    for sig in entry.get("signatures", []):
                        self._auto_rules[sig] = rule_id
        except Exception:
            pass

    def _save_auto_rules(self):
        """Persist auto-registered rules to disk."""
        try:
            _AUTO_RULES_DIR.mkdir(parents=True, exist_ok=True)
            rules_data = []
            seen_ids = set()
            for sig, rule_id in self._auto_rules.items():
                if rule_id in seen_ids:
                    continue
                seen_ids.add(rule_id)
                rule = self._rules.get(rule_id)
                if rule:
                    rules_data.append({
                        "rule_id": rule.rule_id,
                        "description": rule.description,
                        "prefixes": rule.patterns,
                        "regexes": [p.pattern for p in rule.regex_patterns],
                        "signatures": [
                            s for s, rid in self._auto_rules.items()
                            if rid == rule_id
                        ],
                    })
            _AUTO_RULES_FILE.write_text(
                json.dumps({"rules": rules_data, "version": 1}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    # ── Manual registration ───────────────────────────────────

    def register(self, rule_id, description, prefixes=None, regexes=None):
        if rule_id in self._rules:
            return self._rules[rule_id]
        rule = PreventionRule(rule_id, description)
        for p in (prefixes or []):
            rule.patterns.append(p)
        for r in (regexes or []):
            try:
                rule.regex_patterns.append(re.compile(r, re.IGNORECASE))
            except re.error:
                pass
        self._rules[rule_id] = rule
        return rule

    # ── Auto-registration (Loop 5: Consequences→Prevention) ───

    def auto_register(self, reason_pattern: str, count: int,
                      gate: str = "", tool: str = "",
                      severity: str = "medium") -> str | None:
        """Auto-create a prevention rule from a recurring enforcement pattern.

        Called by auto_learner when the same reason appears ≥ AUTO_RULE_MIN_OCCURRENCES
        times in consequences.jsonl within the window.

        Args:
            reason_pattern: Normalized reason string (file paths stripped)
            count: How many times this pattern occurred
            gate: Which gate produced the blocks (e.g. 'pregate')
            tool: Which tool was blocked (e.g. 'Write')
            severity: Severity level for the auto-rule

        Returns:
            rule_id if a new rule was created, None if already exists or skipped
        """
        # Normalize the pattern for dedup
        sig = self._normalize_signature(reason_pattern)
        if sig in self._auto_rules:
            return None  # Already auto-registered

        # Skip patterns that are too generic (single words, very short)
        if len(sig) < 10:
            return None

        # Skip patterns already covered by existing manual rules
        if self.is_resolved(reason_pattern):
            self._auto_rules[sig] = "already-covered"
            self._save_auto_rules()
            return None

        # Create a deterministic rule_id from the signature
        import hashlib
        rule_id = f"auto-{hashlib.md5(sig.encode()).hexdigest()[:12]}"

        # Build a descriptive label
        short_desc = reason_pattern[:80]
        description = (
            f"Auto-generated from {count}x '{short_desc}' "
            f"blocks (gate={gate}, tool={tool})"
        )

        # Create the rule — prefix matching on the normalized reason
        rule = PreventionRule(rule_id, description)
        # Use the first 50 chars as a prefix for efficient matching
        rule.patterns.append(reason_pattern[:80])
        # Also add a broader signature for fuzzy matching
        rule.patterns.append(sig[:60])

        # Try to extract key substrings for regex matching
        key_phrases = self._extract_key_phrases(reason_pattern)
        for phrase in key_phrases:
            try:
                rule.regex_patterns.append(
                    re.compile(re.escape(phrase), re.IGNORECASE)
                )
            except re.error:
                pass

        self._rules[rule_id] = rule
        self._auto_rules[sig] = rule_id
        self._save_auto_rules()

        return rule_id

    def _normalize_signature(self, reason: str) -> str:
        """Normalize a reason string into a stable signature for dedup."""
        s = reason.strip()
        # Strip file paths
        s = re.sub(r'[A-Za-z]:[/\\][\w/\\\.\-]+', '<FILE>', s)
        s = re.sub(r'/\w+(?:/\w+)*\.\w+', '<FILE>', s)
        # Collapse whitespace
        s = re.sub(r'\s+', ' ', s)
        # Trim to a reasonable length
        return s[:120]

    def _extract_key_phrases(self, reason: str) -> list[str]:
        """Extract key phrases from a reason for regex-based matching."""
        phrases = []
        # Split on common delimiters
        parts = re.split(r'[:\-\—,;]+', reason)
        for part in parts:
            part = part.strip()
            if 3 <= len(part) <= 60:
                phrases.append(part)
        # Also extract quoted phrases
        quoted = re.findall(r'["\']([^"\']{4,60})["\']', reason)
        phrases.extend(quoted)
        return phrases[:5]

    def is_auto_registered(self, reason: str) -> bool:
        """Check if a reason pattern already has an auto-rule."""
        sig = self._normalize_signature(reason)
        return sig in self._auto_rules

    def auto_rule_count(self) -> int:
        """Number of auto-registered rules."""
        return len(set(self._auto_rules.values()) - {"already-covered"})

    # ── Query ─────────────────────────────────────────────────

    def is_resolved(self, error_msg: str) -> bool:
        msg_stripped = error_msg.strip()
        for rule in self._rules.values():
            if rule.covers(msg_stripped):
                return True
        return False

    def list_rules(self) -> list[dict]:
        results = []
        for r in self._rules.values():
            is_auto = any(
                rid == r.rule_id
                for rid in self._auto_rules.values()
            )
            results.append({
                "rule_id": r.rule_id,
                "description": r.description,
                "prefixes": r.patterns,
                "regex_count": len(r.regex_patterns),
                "auto_generated": is_auto,
            })
        return results

    def clear(self):
        self._rules.clear()
        self._auto_rules.clear()


_registry = _PreventionRegistry()


def register_prevention_rule(rule_id, description, prefixes=None, regexes=None):
    return _registry.register(rule_id, description, prefixes, regexes)


def auto_register_prevention_rule(reason_pattern: str, count: int,
                                   gate: str = "", tool: str = "",
                                   severity: str = "medium") -> str | None:
    """Auto-create a prevention rule from a recurring pattern.

    Called by auto_learner.analyze_consequences().
    """
    return _registry.auto_register(reason_pattern, count, gate, tool, severity)


def is_auto_registered(reason: str) -> bool:
    return _registry.is_auto_registered(reason)


def is_error_resolved(error_msg: str) -> bool:
    return _registry.is_resolved(error_msg)


def list_prevention_rules() -> list[dict]:
    return _registry.list_rules()


def auto_rule_count() -> int:
    return _registry.auto_rule_count()

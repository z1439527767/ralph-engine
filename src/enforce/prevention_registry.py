"""
prevention_registry.py — Central registry: prevention rules → error patterns.

Prevention rules in gates.py register the error patterns they prevent here.
ComplianceTracker.audit() queries this registry before nagging about writing
prevention rules. Closes the detection↔prevention synchronization loop.

Architecture:
  gates.py ──register──▶ PreventionRegistry
  compliance.py ──query──▶ PreventionRegistry.is_resolved()

Both modules import this singleton. No circular dependency.
"""
import re
from typing import Optional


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
    """Singleton registry of all deployed prevention rules."""

    def __init__(self):
        self._rules: dict[str, PreventionRule] = {}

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

    def is_resolved(self, error_msg: str) -> bool:
        msg_stripped = error_msg.strip()
        for rule in self._rules.values():
            if rule.covers(msg_stripped):
                return True
        return False

    def list_rules(self) -> list[dict]:
        return [
            {
                "rule_id": r.rule_id,
                "description": r.description,
                "prefixes": r.patterns,
                "regex_count": len(r.regex_patterns),
            }
            for r in self._rules.values()
        ]

    def clear(self):
        self._rules.clear()


_registry = _PreventionRegistry()


def register_prevention_rule(rule_id, description, prefixes=None, regexes=None):
    return _registry.register(rule_id, description, prefixes, regexes)


def is_error_resolved(error_msg: str) -> bool:
    return _registry.is_resolved(error_msg)


def list_prevention_rules() -> list[dict]:
    return _registry.list_rules()

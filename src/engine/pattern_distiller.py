"""
pattern_distiller.py — Error pattern clustering into prevention rules.

Scans oracle_errors SQL table for clusters of similar errors.
When 3+ errors share the same tool + keyword signature:
  → auto-generates a prevention rule
  → injects into system prompt context
  → saves to _prevention_rules.json

This is how Ralph learns from mistakes and gets smarter over time.
"""
import json
import re
from collections import Counter, defaultdict
from datetime import datetime

from src.engine.config import STATE_DIR, safe_read_text
from src.engine.db import get_db, log_event
from src.engine.terminal_style import _C as _ANSI

DISTILL_DIR = STATE_DIR / "distiller"
DISTILL_DIR.mkdir(exist_ok=True)


class PatternDistiller:
    """Analyze oracle errors and extract reusable prevention rules."""

    def __init__(self):
        self.rules: list[dict] = []
        self._load()

    def _load(self):
        f = DISTILL_DIR / "prevention_rules.json"
        if f.exists():
            try:
                self.rules = json.loads(safe_read_text(f))
            except Exception:
                pass

    def _save(self):
        (DISTILL_DIR / "prevention_rules.json").write_text(
            json.dumps(self.rules, indent=2, default=str))

    # ═══ Analysis ═══

    def analyze(self) -> list[dict]:
        """Analyze oracle errors and produce new prevention rules."""
        db = get_db()
        rows = db.execute(
            "SELECT tool, signature, error_msg, fix, count FROM oracle_errors "
            "WHERE count >= 2 ORDER BY count DESC"
        ).fetchall()

        # Group by tool + keyword signature
        groups = defaultdict(list)
        for tool, sig, err, fix, count in rows:
            # Extract keywords from error message
            keywords = re.findall(r"[a-zA-Z_]{4,}", (err or ""))
            key_sig = f"{tool}|{'|'.join(keywords[:5])}"
            groups[key_sig].append({"tool": tool, "sig": sig, "error": err,
                                     "fix": fix, "count": count})

        new_rules = []
        for key_sig, items in groups.items():
            if len(items) >= 3:
                tool = items[0]["tool"]
                total_count = sum(i["count"] for i in items)
                # Find most common fix
                fixes = [i["fix"] for i in items if i["fix"]]
                best_fix = max(set(fixes), key=fixes.count) if fixes else ""
                # Extract common error pattern
                errors = [i["error"][:80] for i in items if i["error"]]
                common_error = self._common_prefix(errors) if errors else "unknown"

                rule = {
                    "id": f"PR-{hash(key_sig) % 10000:04d}",
                    "tool": tool,
                    "instances": len(items),
                    "total_count": total_count,
                    "pattern": common_error[:150],
                    "fix": best_fix[:200],
                    "discovered": datetime.now().isoformat(),
                }

                # Check if already exists
                if not any(r["id"] == rule["id"] for r in self.rules):
                    self.rules.append(rule)
                    new_rules.append(rule)
                    log_event("rule_discovered",
                              f"{rule['id']}: {rule['pattern'][:100]} → {rule['fix'][:100]}")

        if new_rules:
            self._save()
        return new_rules

    def _common_prefix(self, strings: list[str]) -> str:
        """Find longest common prefix of error messages."""
        if not strings:
            return ""
        shortest = min(strings, key=len)
        for i, c in enumerate(shortest):
            if any(s[i] != c for s in strings if len(s) > i):
                return shortest[:i]
        return shortest

    # ═══ Context injection ═══

    def context_injection(self) -> str:
        """Generate prevention rules context for LLM."""
        if not self.rules:
            # Try to analyze first
            self.analyze()
        if not self.rules:
            return ""

        recent = sorted(self.rules, key=lambda r: r.get("discovered", ""), reverse=True)[:5]
        lines = ["[learned] Prevention rules from past errors:"]
        for r in recent:
            lines.append(
                f"  {r['id']}: {r['pattern'][:80]} → {r['fix'][:80]} "
                f"({r['instances']} instances)"
            )
        return "\n".join(lines)

    @property
    def stats(self) -> dict:
        return {
            "rules_discovered": len(self.rules),
            "by_tool": dict(Counter(r["tool"] for r in self.rules)),
        }


# ── Hook ──
_distiller: PatternDistiller | None = None


def get_distiller() -> PatternDistiller:
    global _distiller
    if _distiller is None:
        _distiller = PatternDistiller()
    return _distiller


def _distiller_on_context_build(user_input: str, ctx_parts: list):
    """Inject learned prevention rules into every task context."""
    d = get_distiller()
    ctx = d.context_injection()
    if ctx:
        ctx_parts.append(ctx)


def _distiller_on_session_end():
    """Analyze oracle errors at session end and discover new rules."""
    d = get_distiller()
    new = d.analyze()
    if new:
        import sys
        D = _ANSI.DIM
        G = _ANSI.GRN
        R = _ANSI.RST
        sys.stdout.write(
            f"{D}  *{R} {G}learned{R} "
            f"{len(new)} new prevention rule(s)\n"
        )
        sys.stdout.flush()


RALPH_HOOKS = {
    "on_context_build": (56, _distiller_on_context_build),
    "on_session_end": (53, _distiller_on_session_end),
}

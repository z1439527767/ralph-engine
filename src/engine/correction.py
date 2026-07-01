"""
correction.py — User correction & feedback learning loop.

When a user says "that's wrong, do it this way" or "no, use X instead",
Ralph learns the correction and applies it to future similar cases.

Core mechanism:
1. Detect correction signals in user messages
2. Extract the pattern: what was wrong, what is the correct approach
3. Store as a learned constraint in ~/.ralph/corrections/
4. Inject relevant corrections into future prompts (via context injection)
5. After 3 successful applications, crystallize into a permanent rule

Learned corrections are domain-scoped and expire with usage confirmation.
"""

import hashlib
import json
import re
from datetime import datetime, timedelta

from src.engine.config import STATE_DIR, safe_read_text

CORRECTIONS_DIR = STATE_DIR / "corrections"
CORRECTIONS_DIR.mkdir(exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# Correction signal detection
# ═══════════════════════════════════════════════════════════════════

CORRECTION_SIGNALS = [
    # English
    (r"\bno[,\s]+(?:use|do|try|go with|just)\s+(.+)", 0.90),
    (r"(?:that'?s|that is)\s+(?:wrong|incorrect|not right|bad)", 0.85),
    (r"\bdon'?t\s+(?:do|use|write|call|import|add)\s+(.+)", 0.85),
    (r"\b(?:you should|should have|better to|prefer)\s+(.+)", 0.80),
    (r"\b(?:instead|rather)[,?\s]+\s*(?:use|do|try|write)\s+(.+)", 0.85),
    (r"\bnot\s+(?:like|that|this|what I (?:meant|wanted|asked))", 0.80),
    (r"\b(?:actually|really)\s+(?:I\s+)?(?:want|need|meant|wanted)\s+(.+)", 0.80),
    (r"\bstop\b.*\b(?:don'?t|stop|enough|wrong)", 0.85),
    # Chinese
    (r"(?:不对|错了|不行|不要|别)[,，\s]*(?:应该|要用|改用|试试|直接)\s*(.+)", 0.90),
    (r"(?:不是|不应该|不该)[,，\s]*(?:这样|那样|这个|那个)", 0.85),
    (r"(?:改成|改为|换成|换成用|用回)\s*(.+)", 0.85),
    (r"(?:我要|我想要|我希望|我的意思是)\s*(.+)", 0.75),
    (r"(?:停止|停|别搞了|不要做了)", 0.90),
]

CORRECTION_NEGATIVE_SIGNALS = [
    # Things that are NOT corrections even though they match some patterns
    r"\bno\s+problem\b",
    r"\bno\s+worries\b",
    r"\bno\s+hurry\b",
    r"\bno\s+rush\b",
    r"\bno\s+need\b",
    r"\bdon'?t\s+worry\b",
    r"\bdon'?t\s+hesitate\b",
    r"不是问题",
    r"没问题",
    r"不用急",
    r"不急",
]


def detect_correction(user_message: str) -> dict | None:
    """Detect if a user message contains a correction signal.

    Returns {signal, confidence, suggestion, original_text} or None.
    """
    text = user_message.strip()

    # Skip non-correction patterns
    for neg in CORRECTION_NEGATIVE_SIGNALS:
        if re.search(neg, text, re.IGNORECASE):
            return None

    best_match = None
    best_confidence = 0.0

    for pattern, confidence in CORRECTION_SIGNALS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m and confidence > best_confidence:
            suggestion = m.group(1).strip() if m.lastindex and m.lastindex >= 1 else ""
            best_match = {
                "signal": pattern[:40],
                "confidence": confidence,
                "suggestion": suggestion[:300],
                "original_text": text[:500],
            }
            best_confidence = confidence

    return best_match


# ═══════════════════════════════════════════════════════════════════
# Correction storage
# ═══════════════════════════════════════════════════════════════════


class CorrectionLearner:
    """Learns from user corrections and applies them in future contexts."""

    def __init__(self):
        self.corrections_file = CORRECTIONS_DIR / "learned.json"
        self.corrections: list[dict] = []
        self._load()

    def _load(self):
        if self.corrections_file.exists():
            try:
                self.corrections = json.loads(safe_read_text(self.corrections_file))
            except Exception:
                self.corrections = []

    def _save(self):
        self.corrections_file.write_text(
            json.dumps(self.corrections, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def learn(
        self,
        user_message: str,
        context: dict | None = None,
    ) -> dict | None:
        """Learn a correction from a user message.

        context: {task, tool_used, file_modified, error_if_any}

        Returns the learned correction dict, or None if no signal detected.
        """
        signal = detect_correction(user_message)
        if not signal or signal["confidence"] < 0.75:
            return None

        # Build learned entry
        entry = {
            "id": hashlib.md5(user_message[:200].encode()).hexdigest()[:12],
            "ts": datetime.now().isoformat(),
            "confidence": signal["confidence"],
            "suggestion": signal["suggestion"],
            "trigger_pattern": user_message[:200],
            "context": context or {},
            "domain": self._infer_domain(user_message, context),
            "applications": 0,
            "confirmed": False,
            "expires": (datetime.now() + timedelta(days=30)).isoformat(),
        }

        # Check if this is a duplicate of an existing correction
        for existing in self.corrections:
            if existing.get("suggestion") == signal["suggestion"]:
                existing["applications"] = existing.get("applications", 0) + 1
                existing["ts"] = datetime.now().isoformat()
                existing["expires"] = (datetime.now() + timedelta(days=30)).isoformat()
                self._save()
                return existing

        self.corrections.append(entry)
        # Keep last 200 corrections
        if len(self.corrections) > 200:
            self.corrections = self.corrections[-200:]
        self._save()
        return entry

    def learn_explicit(
        self,
        wrong_approach: str,
        correct_approach: str,
        domain: str = "general",
    ) -> dict:
        """Directly teach a correction rule."""
        entry = {
            "id": hashlib.md5((wrong_approach + correct_approach).encode()).hexdigest()[:12],
            "ts": datetime.now().isoformat(),
            "confidence": 1.0,
            "suggestion": correct_approach,
            "trigger_pattern": wrong_approach[:200],
            "context": {"explicit": True},
            "domain": domain,
            "applications": 0,
            "confirmed": True,
            "expires": (datetime.now() + timedelta(days=90)).isoformat(),
        }
        self.corrections.append(entry)
        self._save()
        return entry

    def query(self, task: str, max_results: int = 5) -> list[dict]:
        """Find corrections relevant to the current task.

        Matches by domain, keyword overlap, and recency.
        """
        now = datetime.now()
        scored = []

        task_lower = task.lower()
        task_words = set(re.findall(r"\w{4,}", task_lower))

        for c in self.corrections:
            # Skip expired
            try:
                expires = datetime.fromisoformat(c.get("expires", "2000-01-01"))
                if expires < now:
                    continue
            except Exception:
                pass

            score = 0.0

            # Recency bonus
            try:
                age = (now - datetime.fromisoformat(c["ts"])).total_seconds()
                score += max(0, 1.0 - age / (7 * 86400)) * 30  # 30 points for <1 week
            except Exception:
                pass

            # Domain match
            if c.get("domain") and c["domain"] in task_lower:
                score += 25

            # Keyword overlap
            suggestion_words = set(re.findall(r"\w{4,}", c.get("suggestion", "").lower()))
            overlap = len(task_words & suggestion_words)
            score += overlap * 8

            # Confidence weight
            score += c.get("confidence", 0.5) * 15

            # Application count (proven useful)
            score += min(c.get("applications", 0), 10) * 2

            scored.append((score, c))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for _, c in scored[:max_results] if _ > 15]  # Threshold filter

    def context_injection(self, task: str) -> str:
        """Generate context injection string with relevant corrections."""
        relevant = self.query(task, max_results=3)
        if not relevant:
            return ""

        parts = ["[corrections] Previously learned (do NOT repeat these mistakes):"]
        for c in relevant:
            suggestion = c.get("suggestion", "")[:150]
            if suggestion:
                parts.append("  - " + suggestion)

        return "\n".join(parts)

    def confirm(self, correction_id: str, useful: bool = True):
        """Mark a correction as confirmed/correct or dismiss it."""
        for c in self.corrections:
            if c.get("id") == correction_id:
                if useful:
                    c["confirmed"] = True
                    c["applications"] = c.get("applications", 0) + 1
                else:
                    c["expires"] = datetime.now().isoformat()  # Expire now
                self._save()
                return

    def summarize(self) -> str:
        """Human-readable summary of learned corrections."""
        if not self.corrections:
            return "[corrections] No corrections learned yet."

        active = [c for c in self.corrections if not self._is_expired(c)]
        confirmed = [c for c in active if c.get("confirmed")]

        lines = [
            "[corrections] " + str(len(active)) + " active, " + str(len(confirmed)) + " confirmed",
        ]
        for c in confirmed[-5:]:
            lines.append("  - [" + c.get("domain", "?") + "] " + c.get("suggestion", "")[:100])

        return "\n".join(lines)

    def _is_expired(self, entry: dict) -> bool:
        try:
            return datetime.fromisoformat(entry.get("expires", "")) < datetime.now()
        except Exception:
            return False

    def _infer_domain(self, message: str, context: dict | None = None) -> str:
        """Infer the domain of a correction from message content."""
        text = message.lower()

        domains = {
            "git": ["git", "commit", "branch", "push", "pull", "merge", "rebase", "stash"],
            "testing": ["test", "pytest", "unittest", "mock", "fixture", "assert"],
            "architecture": ["architecture", "design", "pattern", "module", "class", "interface"],
            "performance": ["performance", "speed", "slow", "optimize", "cache", "memory"],
            "security": ["security", "auth", "vuln", "inject", "xss", "csrf", "encrypt"],
            "style": ["style", "format", "naming", "lint", "ruff", "black", "pep8"],
            "imports": ["import", "from", "dependency", "require", "install"],
            "error_handling": ["error", "exception", "try", "except", "catch", "raise"],
            "config": ["config", "settings", "env", "environment", "variable"],
        }

        scores = {}
        for domain, keywords in domains.items():
            scores[domain] = sum(1 for kw in keywords if kw in text)

        if scores:
            best = max(scores, key=lambda k: scores[k])
            if scores[best] > 0:
                return best

        if context and context.get("tool_used"):
            return context["tool_used"]
        return "general"

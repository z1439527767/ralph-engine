"""
auto_learner.py — Autonomous Web Learning Engine.

Detects when Ralph is stuck and autonomously searches the web to learn
solutions, then stores distilled knowledge in the PersonalKB.

Stuck signals:
  S1: 3+ consecutive errors from the same tool
  S2: ErrorOracle blocking (repeated error, no known fix)
  S3: User frustration signals (emotion = ANGER / FRUSTRATED)
  S4: Unknown error — no match in PersonalKB or KnowledgeGraph

Learning flow:
  detect signal → build search query → web_search() → web_fetch() top 3 URLs
  → DistillationPipeline.distill() → PersonalKB.add_entry()

Throttle: max 1 learning trigger per tool per 5 minutes.

Integration: RALPH_HOOKS → on_post_tool (85), on_context_build (43)
"""
import json
import re
import time
from datetime import datetime
from pathlib import Path

from src.engine.config import STATE_DIR, safe_read_text

LEARNER_DIR = STATE_DIR / "auto_learner"
LEARNER_DIR.mkdir(exist_ok=True)

# ── Throttle window: 5 minutes per tool ──
_THROTTLE_SECONDS = 300

# ── Consecutive error threshold ──
_CONSECUTIVE_THRESHOLD = 3

# ── Noise words to strip from error messages for search query building ──
_ERROR_NOISE = {
    "error", "exception", "traceback", "file", "line", "module",
    "most recent call last", "during handling", "the above exception",
    "was the direct cause", "occurred", "raised", "in", "at",
    "错误", "异常", "文件", "行", "跟踪",
}


class AutoLearner:
    """Autonomous web learning engine.

    Detects stuck signals, searches the web, distills findings,
    and stores them in the PersonalKB for future reference.
    """

    def __init__(self, personal_kb=None, distillation=None):
        """
        Args:
            personal_kb: PersonalKB instance for storing learnings
            distillation: DistillationPipeline instance for processing raw text
        """
        self.personal_kb = personal_kb
        self.distillation = distillation

        # Per-tool consecutive error tracking
        self._error_counts: dict[str, int] = {}
        # Per-tool last trigger time (for throttling)
        self._last_trigger: dict[str, float] = {}
        # Recent learnings
        self._learnings: list[dict] = []
        # Emotion signal tracking
        self._emotion_signals: list[dict] = []

        self._load()

    # ═══ File I/O ═══

    def _signals_file(self) -> Path:
        return LEARNER_DIR / "signals.json"

    def _learnings_file(self) -> Path:
        return LEARNER_DIR / "learnings.json"

    def _load(self):
        sf = self._signals_file()
        if sf.exists():
            try:
                data = json.loads(safe_read_text(sf))
                self._error_counts = data.get("error_counts", {})
                self._last_trigger = data.get("last_trigger", {})
            except Exception:
                pass

        lf = self._learnings_file()
        if lf.exists():
            try:
                self._learnings = json.loads(safe_read_text(lf))
            except Exception:
                pass

    def _save(self):
        sf = self._signals_file()
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(
            json.dumps({
                "error_counts": self._error_counts,
                "last_trigger": self._last_trigger,
                "emotion_signals": self._emotion_signals[-20:],
            }, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        lf = self._learnings_file()
        lf.parent.mkdir(parents=True, exist_ok=True)
        lf.write_text(
            json.dumps(self._learnings[-50:], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # ═══ Main API ═══

    def on_tool_result(self, tool_name: str, result: str, user_input: str = "") -> str | None:
        """Called on every tool execution result.

        Detects stuck signals and triggers learning when thresholds are met.

        Returns a summary string if learning was triggered, None otherwise.
        """
        if not result:
            return None

        if result.startswith("ERROR:"):
            self._error_counts[tool_name] = self._error_counts.get(tool_name, 0) + 1
            count = self._error_counts[tool_name]

            if count >= _CONSECUTIVE_THRESHOLD:
                # Check throttle
                now = time.time()
                last = self._last_trigger.get(tool_name, 0)
                if now - last < _THROTTLE_SECONDS:
                    return None  # Throttled

                # Trigger learning
                self._last_trigger[tool_name] = now
                learning = self._trigger_learning(result, tool_name)
                self._save()

                if learning and not learning.get("error"):
                    self._error_counts[tool_name] = 0  # Reset after successful learn

                    return (
                        f"Auto-learned: {learning.get('topic', 'unknown')[:100]} "
                        f"({learning.get('sources_used', 0)} sources)"
                    )
        else:
            # Success → reset error count
            if tool_name in self._error_counts:
                self._error_counts[tool_name] = max(0, self._error_counts[tool_name] - 1)
            self._save()

        return None

    def on_emotion_signal(self, emotion: str, user_input: str = ""):
        """Record user emotion signals. Triggers learning on frustration."""
        self._emotion_signals.append({
            "ts": datetime.now().isoformat(),
            "emotion": emotion,
        })

        # Trim to last 20 signals
        self._emotion_signals = self._emotion_signals[-20:]

        if emotion in ("ANGER", "FRUSTRATED", "FRUSTRATION"):
            # Check: 2+ frustration signals in last 10 minutes?
            now = datetime.now()
            recent_frustration = 0
            for sig in self._emotion_signals[-10:]:
                try:
                    sig_ts = datetime.fromisoformat(sig["ts"])
                    if (now - sig_ts).total_seconds() < 600:
                        recent_frustration += 1
                except Exception:
                    pass

            if recent_frustration >= 2:
                # Build a generic query from recent context
                self._trigger_learning(
                    f"User is frustrated. Recent context: {user_input[:200]}",
                    "emotion_signal",
                )
                self._save()

    def _trigger_learning(self, error_context: str, tool_name: str = "") -> dict:
        """Execute the web learning cycle.

        1. Build search query from error context
        2. Search web
        3. Fetch top results
        4. Distill findings
        5. Store in PersonalKB
        """
        try:
            query = self._build_search_query(error_context, tool_name)

            # Import web tools lazily to avoid circular imports
            from src.tools.web import web_fetch, web_search

            # Step 1: Search
            search_result = web_search(query, max_results=5)
            if not search_result or search_result.startswith("ERROR:"):
                return {"error": f"Search failed: {search_result[:100]}"}

            # Step 2: Extract URLs from search results
            urls = re.findall(r"https?://[^\s\n]+", search_result)
            if not urls:
                return {"error": "No URLs in search results"}

            # Step 3: Fetch top 3 URLs
            raw_texts = []
            for url in urls[:3]:
                try:
                    text = web_fetch(url)
                    if text and not text.startswith("ERROR:"):
                        raw_texts.append((url, text))
                except Exception:
                    continue

            if not raw_texts:
                return {"error": "All fetches failed"}

            # Step 4: Distill
            combined_text = "\n\n".join(t[:3000] for _, t in raw_texts)
            sources = [url for url, _ in raw_texts]

            distilled: dict = {"empty": True}
            if self.distillation:
                try:
                    distilled = self.distillation.distill(
                        combined_text,
                        source_url=sources[0] if sources else "",
                        personal_kb=self.personal_kb,
                    )
                except Exception:
                    pass

            if distilled.get("empty"):
                return {"error": "Distillation produced no results"}

            # Step 5: Cross-verify with multiple sources
            if len(raw_texts) >= 2 and self.distillation:
                try:
                    distilled["key_facts"] = self.distillation.cross_verify(
                        distilled.get("key_facts", []),
                        [t for _, t in raw_texts],
                    )
                    distilled["verification"] = "cross_referenced"
                except Exception:
                    pass

            # Step 6: Store in PersonalKB
            if self.personal_kb:
                try:
                    self.personal_kb.add_entry(
                        topic=distilled.get("topic", query),
                        content=distilled.get("detailed", distilled.get("paragraph", combined_text[:1000])),
                        source="auto_learner",
                        verification_status=distilled.get("verification", "unverified"),
                        keywords=distilled.get("keywords", []),
                    )
                except Exception:
                    pass

            # Record learning
            learning = {
                "ts": datetime.now().isoformat(),
                "query": query,
                "topic": distilled.get("topic", query)[:200],
                "sources_used": len(raw_texts),
                "source_urls": sources[:3],
                "verification": distilled.get("verification", "unverified"),
                "trigger": tool_name,
                "summary": distilled.get("one_line", "")[:200],
            }
            self._learnings.append(learning)
            self._save()

            return learning

        except Exception as e:
            return {"error": str(e)[:200]}

    def context_injection(self, user_input: str = "") -> str:
        """Generate context injection with recent learning summaries."""
        recent = self._learnings[-3:]
        if not recent:
            return ""

        lines = ["[auto_learner] Recently auto-learned:"]
        for r in recent:
            topic = r.get("topic", "unknown")[:80]
            ts = r.get("ts", "")[:16]
            lines.append(f"  - {topic} ({ts}, {r.get('sources_used', 0)} sources)")
        return "\n".join(lines)

    # ═══ Loop 5: Consequences → Prevention Rules ══════════════

    @staticmethod
    def analyze_consequences() -> list[dict]:
        """Analyze consequences.jsonl for recurring enforcement patterns.

        When the same reason appears ≥ AUTO_RULE_MIN_OCCURRENCES times,
        auto-creates a prevention rule via prevention_registry.auto_register().

        This closes Loop 5: enforcement blocks → pattern detection →
        automatic prevention rule creation.

        Filters out:
          - Test records (reason starts with 'Test:', or file is test files)
          - Already-registered patterns (via prevention_registry.is_auto_registered)
          - Patterns covered by existing manual rules

        Returns:
            List of newly created rule dicts (empty if nothing new)
        """
        from datetime import datetime as dt, timedelta
        from src.enforce.prevention_registry import (
            auto_register_prevention_rule,
            is_auto_registered,
            is_error_resolved,
            AUTO_RULE_MIN_OCCURRENCES,
            AUTO_RULE_WINDOW_HOURS,
        )

        enforcer_log = STATE_DIR / "enforce_consequences" / "consequences.jsonl"
        if not enforcer_log.exists():
            return []

        now = dt.now()
        cutoff = now - timedelta(hours=AUTO_RULE_WINDOW_HOURS)

        try:
            raw = enforcer_log.read_text(encoding="utf-8")
            entries = [json.loads(line) for line in raw.splitlines() if line.strip()]
        except Exception:
            return []

        # ── Filter: only blocked entries in window ──
        blocks = [
            e for e in entries
            if e.get("consequence") == "blocked"
            and e.get("ts", "") > cutoff.isoformat()
        ]
        if not blocks:
            return []

        # ── Filter out test contamination ──
        # Test records have reason starting with "Test:" or file is a test file
        real_blocks = [
            b for b in blocks
            if not b.get("reason", "").startswith("Test:")
            and "test_4loops.py" not in b.get("file", "")
            and "test_" not in b.get("file", "").split("/")[-1].split("\\")[-1][:5]
            and b.get("gate") != "test"
        ]
        if not real_blocks:
            return []

        # ── Normalize and count ──
        # Group by normalized reason (strip file paths, collapse whitespace)
        normalized_reasons: dict[str, list[dict]] = {}
        for b in real_blocks:
            raw = b.get("reason", "").strip()
            # Normalize: strip specific file paths, keep structure
            norm = re.sub(r'[A-Za-z]:[/\\][\w/\\\.\-]+', '<file>', raw)
            norm = re.sub(r'/\w+(?:/\w+)*\.\w+', '<file>', norm)
            norm = re.sub(r"'\w+\.\w+'", "'<file>'", norm)
            norm = re.sub(r'"[^"]{10,80}"', '"<path>"', norm)
            norm = re.sub(r'\s+', ' ', norm).strip()
            # Truncate for grouping
            key = norm[:120]
            if key not in normalized_reasons:
                normalized_reasons[key] = []
            normalized_reasons[key].append(b)

        # ── Create rules for patterns exceeding threshold ──
        created = []
        for norm_reason, occurrences in normalized_reasons.items():
            count = len(occurrences)
            if count < AUTO_RULE_MIN_OCCURRENCES:
                continue

            # Skip if already auto-registered or covered
            if is_auto_registered(norm_reason):
                continue
            if is_error_resolved(norm_reason):
                continue

            # Get representative metadata
            sample = occurrences[0]
            gate = sample.get("gate", "")
            tool = sample.get("tool", "")

            # Determine severity from count
            if count >= AUTO_RULE_MIN_OCCURRENCES * 3:
                severity = "high"
            elif count >= AUTO_RULE_MIN_OCCURRENCES * 2:
                severity = "medium"
            else:
                severity = "low"

            rule_id = auto_register_prevention_rule(
                norm_reason, count,
                gate=gate, tool=tool,
                severity=severity,
            )

            if rule_id:
                created.append({
                    "rule_id": rule_id,
                    "pattern": norm_reason[:80],
                    "count": count,
                    "gate": gate,
                    "tool": tool,
                    "severity": severity,
                })
                # Also absorb into black_hole for context injection
                try:
                    from src.engine.black_hole import absorb as bh_absorb
                    bh_absorb(
                        summary=(
                            f"[auto_rule] Created prevention rule for: "
                            f"{norm_reason[:100]}"
                        ),
                        fix=(
                            f"Auto-registered rule {rule_id} after {count}x blocks. "
                            f"PreGate will now catch this before consequences."
                        ),
                        category="auto_prevention",
                        severity="high",
                        source="auto_learner",
                        fingerprints=f"auto_rule {rule_id}"
                    )
                except Exception:
                    pass

        return created

    # ═══ Query building ═══════════════════════════════════════
    def _build_search_query(error_context: str, tool_name: str = "") -> str:
        """Build a search query from an error context.

        Strips noise words and extracts meaningful terms for a
        focused web search query.
        """
        # Strip ERROR: prefix
        text = re.sub(r"^ERROR:\s*", "", error_context)

        # Remove file paths
        text = re.sub(r"[A-Za-z]:[/\\][\w/\\]+\.\w+", "", text)
        text = re.sub(r"/\w+/\w+\.\w+", "", text)

        # Extract error type
        error_type = ""
        for pattern in [
            r"(\w+Error)",           # Python errors: SyntaxError, KeyError, etc.
            r"(\w+Exception)",
            r"(\w+Warning)",
            r"cannot\s+\w+",
            r"failed\s+to\s+\w+",
            r"unable\s+to\s+\w+",
            r"([\w]+不存在)",          # Chinese: X不存在
            r"(找不到[\w]+)",          # Chinese: 找不到X
        ]:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                error_type = m.group(1)
                break

        # Extract meaningful words
        words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{3,}", text.lower())
        cn_words = re.findall(r"[一-鿿]{2,}", text)
        all_words = [w for w in words + cn_words if w.lower() not in _ERROR_NOISE]

        # Build query
        parts = []
        if error_type:
            parts.append(error_type)
        parts.extend(all_words[:5])

        query = " ".join(parts)
        if len(query) < 20:
            query = f"{query} Python fix solution"

        return query[:200]

    def stats(self) -> dict:
        """Return summary statistics."""
        return {
            "total_learnings": len(self._learnings),
            "tools_tracked": list(self._error_counts.keys()),
            "active_signals": sum(1 for c in self._error_counts.values() if c >= 2),
            "last_learning": self._learnings[-1].get("ts", "")[:16] if self._learnings else "never",
        }


# ═══════════════════════════════════════════════════════════════════
# Hook integration
# ═══════════════════════════════════════════════════════════════════

_ralph = None


def _on_init(ralph):
    global _ralph
    _ralph = ralph


def _on_post_tool(tool_name: str, tool_input: dict, result: str):
    r = _ralph
    if r is None:
        return
    try:
        learning_note = r.auto_learner.on_tool_result(tool_name, result)
        if learning_note:
            # Inject learning note into messages for LLM awareness
            if hasattr(r, "messages") and r.messages:
                r.messages.append({
                    "role": "tool",
                    "tool_call_id": "auto_learner",
                    "content": f"[Self-Learning] {learning_note}",
                })
    except Exception:
        pass


def _on_context_build(user_input: str, ctx_parts: list):
    r = _ralph
    if r is None:
        return
    try:
        ctx = r.auto_learner.context_injection(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass


RALPH_HOOKS = {
    "on_init": (41, _on_init),
    "on_post_tool": (85, _on_post_tool),
    "on_context_build": (43, _on_context_build),
}

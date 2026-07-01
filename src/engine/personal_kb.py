"""
personal_kb.py — Personal Knowledge Base.

Persistent, queryable knowledge base for general programming concepts,
best practices, learned solutions, and distilled facts. Complements the
existing KnowledgeGraph (code/error causal chains) with a topic-centric
store for reusable programming knowledge.

Features:
- add_entry with verification status and keyword indexing
- query by keyword overlap with recency + access scoring
- Ebbinghaus decay scoring (30-day half-life)
- cross-referencing between related entries
- context injection for LLM system/user messages
- Chinese + English keyword extraction

Storage: STATE_DIR / "personal_kb" / "entries.json"
Integration: RALPH_HOOKS → on_context_build (42), on_session_end (50)
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from src.engine.config import STATE_DIR, safe_read_text

KB_DIR = STATE_DIR / "personal_kb"
KB_DIR.mkdir(exist_ok=True)

# ── Stopwords (Chinese + English) ──
_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "will", "would",
    "can", "could", "should", "may", "might", "must", "shall",
    "to", "of", "in", "for", "on", "with", "at", "by", "from",
    "this", "that", "these", "those", "it", "its", "and", "or",
    "not", "no", "yes", "if", "else", "then", "so", "but",
    "please", "just", "also", "very", "really", "only", "now",
    "的", "了", "是", "在", "和", "就", "都", "而", "及", "与",
    "着", "或", "一个", "没有", "我们", "你们", "他们", "她们",
    "这个", "那个", "这些", "那些", "自己", "什么", "哪", "怎么",
    "如何", "为什么", "因为", "所以", "但是", "虽然", "如果",
    "可以", "需要", "应该", "能够", "已经", "正在", "将要",
}


class PersonalKB:
    """Persistent personal knowledge base for programming concepts."""

    def __init__(self):
        self.entries: dict[str, dict] = {}
        self._dirty = False
        self._load()

    # ═══ File I/O ═══

    def _file(self) -> Path:
        return KB_DIR / "entries.json"

    def _load(self):
        f = self._file()
        if not f.exists():
            return
        try:
            self.entries = json.loads(safe_read_text(f))
        except Exception:
            self.entries = {}

    def _save(self):
        if not self._dirty:
            return
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(
            json.dumps(self.entries, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        self._dirty = False

    # ═══ Public API ═══

    def add_entry(
        self,
        topic: str,
        content: str,
        source: str = "manual",
        verification_status: str = "unverified",
        keywords: list[str] | None = None,
    ) -> dict:
        """Add a knowledge entry. Auto-deduplicates by topic similarity.

        Args:
            topic: Short topic label (max 200 chars)
            content: Full content (max 5000 chars)
            source: "manual", "web_search", "auto_learner", "distillation"
            verification_status: "verified", "unverified", "cross_referenced"
            keywords: Optional explicit keywords; auto-extracted if omitted

        Returns the entry dict with its generated id.
        """
        topic = topic[:200].strip()
        content = content[:5000].strip()
        if not topic or not content:
            return {"error": "topic and content required"}

        # Deduplicate by topic similarity
        existing_id = self._find_similar(topic)
        if existing_id:
            # Update existing entry
            entry = self.entries[existing_id]
            entry["content"] = content
            entry["source"] = source
            entry["verification_status"] = verification_status
            entry["updated"] = datetime.now().isoformat()
            entry["access_count"] = entry.get("access_count", 0) + 1
            if keywords:
                entry["keywords"] = list(set(entry.get("keywords", []) + keywords))[:30]
            entry["summary_one_line"] = self._summarize(content, 150)
            entry["summary_paragraph"] = self._summarize(content, 500)
            self._dirty = True
            self._save()
            return entry

        # Create new entry
        entry_id = hashlib.md5(f"{topic}{content[:100]}".encode()).hexdigest()[:12]
        now = datetime.now().isoformat()
        kw = keywords or self._extract_keywords(f"{topic} {content}")

        entry = {
            "id": entry_id,
            "topic": topic,
            "content": content,
            "source": source,
            "verification_status": verification_status,
            "created": now,
            "updated": now,
            "accessed": now,
            "access_count": 1,
            "keywords": kw[:30],
            "cross_refs": [],
            "decay_score": 1.0,
            "summary_one_line": self._summarize(content, 150),
            "summary_paragraph": self._summarize(content, 500),
        }
        self.entries[entry_id] = entry
        self._dirty = True
        self._save()
        return entry

    def query(self, query_text: str, max_results: int = 5) -> list[dict]:
        """Search entries by keyword overlap with recency + access scoring.

        Score = keyword_overlap * 50% + recency * 25% + access_count * 25%
        """
        if not query_text or not self.entries:
            return []

        query_words = set(self._extract_keywords(query_text))
        if not query_words:
            return []

        now = datetime.now()
        scored = []

        for eid, entry in self.entries.items():
            entry_words = set(entry.get("keywords", []))
            overlap = len(query_words & entry_words)
            if overlap == 0:
                continue

            # Keyword overlap score (0-50)
            overlap_score = min(50, overlap * 15)

            # Recency score (0-25)
            try:
                accessed = datetime.fromisoformat(entry.get("accessed", entry["created"]))
                days_since = (now - accessed).total_seconds() / 86400
                recency_score = max(0, 25 - days_since * 3.5)  # ~7 days to zero
            except Exception:
                recency_score = 0

            # Access count score (0-25)
            access_count = entry.get("access_count", 0)
            access_score = min(25, access_count * 5)

            total_score = overlap_score + recency_score + access_score
            if total_score > 5:  # Minimum threshold
                scored.append((total_score, eid, entry))

        scored.sort(key=lambda x: -x[0])
        results = []
        for score, eid, entry in scored[:max_results]:
            # Mark as accessed
            entry["accessed"] = now.isoformat()
            entry["access_count"] = entry.get("access_count", 0) + 1
            results.append({**entry, "match_score": round(score, 1)})

        if results:
            self._dirty = True
            self._save()

        return results

    def context_injection(self, user_input: str, max_results: int = 3) -> str:
        """Generate context injection string for LLM."""
        results = self.query(user_input, max_results)
        if not results:
            return ""

        lines = ["[personal_kb] Relevant knowledge:"]
        for r in results:
            summary = r.get("summary_one_line", r["topic"])[:120]
            status_icon = "✓" if r["verification_status"] == "verified" else "?"
            lines.append(f"  {status_icon} {r['topic'][:80]}: {summary}")
        return "\n".join(lines)

    def cross_reference(self, entry_id: str) -> list[dict]:
        """Find related entries by shared keywords."""
        if entry_id not in self.entries:
            return []

        entry = self.entries[entry_id]
        entry_words = set(entry.get("keywords", []))
        if not entry_words:
            return []

        related = []
        for eid, other in self.entries.items():
            if eid == entry_id:
                continue
            other_words = set(other.get("keywords", []))
            shared = len(entry_words & other_words)
            if shared >= 2:
                related.append({**other, "shared_keywords": shared})

        related.sort(key=lambda x: -x["shared_keywords"])

        # Update cross_refs
        entry["cross_refs"] = [r["id"] for r in related[:10]]
        self._dirty = True
        self._save()

        return related[:10]

    def decay_scores(self):
        """Apply Ebbinghaus decay: 30-day half-life. Remove dead entries."""
        now = datetime.now()
        removed = 0

        for eid in list(self.entries.keys()):
            entry = self.entries[eid]
            try:
                accessed = datetime.fromisoformat(entry.get("accessed", entry["created"]))
                days_since = (now - accessed).total_seconds() / 86400
                entry["decay_score"] = round(2.0 ** (-days_since / 30.0), 3)

                # Prune: decay_score < 0.01 AND > 90 days old
                if entry["decay_score"] < 0.01:
                    try:
                        created = datetime.fromisoformat(entry["created"])
                        age = (now - created).total_seconds() / 86400
                        if age > 90:
                            del self.entries[eid]
                            removed += 1
                    except Exception:
                        pass
            except Exception:
                pass

        if removed:
            self._dirty = True
        self._save()
        return removed

    def stats(self) -> dict:
        """Return summary statistics."""
        total = len(self.entries)
        verified = sum(1 for e in self.entries.values() if e.get("verification_status") == "verified")
        unverified = sum(1 for e in self.entries.values() if e.get("verification_status") == "unverified")
        avg_decay = (
            sum(e.get("decay_score", 0) for e in self.entries.values()) / max(total, 1)
        )
        sources: dict[str, int] = {}
        for e in self.entries.values():
            src = e.get("source", "unknown")
            sources[src] = sources.get(src, 0) + 1

        return {
            "total_entries": total,
            "verified_count": verified,
            "unverified_count": unverified,
            "avg_decay": round(avg_decay, 3),
            "sources": sources,
        }

    # ═══ Internal helpers ═══

    def _find_similar(self, topic: str) -> str | None:
        """Find an existing entry with a similar topic. Returns entry_id or None."""
        topic_lower = topic.lower()
        topic_words = set(self._extract_keywords(topic))
        for eid, entry in self.entries.items():
            existing_words = set(entry.get("keywords", []))
            overlap = len(topic_words & existing_words)
            if overlap >= 3:  # Strong overlap → likely same topic
                return eid
            # Also check direct topic substring match
            if topic_lower in entry.get("topic", "").lower() or entry.get("topic", "").lower() in topic_lower:
                return eid
        return None

    @staticmethod
    def _extract_keywords(text: str) -> list[str]:
        """Extract meaningful keywords from text (Chinese + English)."""
        # English words (3+ chars)
        words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", text.lower())
        # Chinese words (2+ chars — simplified matching)
        cn_words = re.findall(r"[一-鿿]{2,}", text)
        all_words = words + cn_words
        # Filter stopwords and deduplicate
        seen = set()
        result = []
        for w in all_words:
            if w not in _STOPWORDS and w not in seen:
                seen.add(w)
                result.append(w)
        return result[:20]

    @staticmethod
    def _summarize(content: str, max_length: int = 150) -> str:
        """Generate a one-line summary by truncating to sentence boundary."""
        content = content.strip()
        if len(content) <= max_length:
            return content
        # Try to break at sentence boundary
        truncated = content[:max_length]
        for sep in (". ", "。", "\n", "! ", "? "):
            last = truncated.rfind(sep)
            if last > max_length // 2:
                return truncated[:last + len(sep)].strip()
        return truncated.rsplit(" ", 1)[0] + "..."


# ═══════════════════════════════════════════════════════════════════
# Hook integration
# ═══════════════════════════════════════════════════════════════════

_ralph = None


def _on_init(ralph):
    global _ralph
    _ralph = ralph


def _on_context_build(user_input: str, ctx_parts: list):
    r = _ralph
    if r is None:
        return
    try:
        ctx = r.personal_kb.context_injection(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass


def _on_session_end():
    r = _ralph
    if r is None:
        return
    try:
        removed = r.personal_kb.decay_scores()
        if removed:
            pass  # Silent cleanup
    except Exception:
        pass


RALPH_HOOKS = {
    "on_init": (41, _on_init),
    "on_context_build": (42, _on_context_build),
    "on_session_end": (50, _on_session_end),
}

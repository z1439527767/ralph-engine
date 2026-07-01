"""
distillation.py — Knowledge Distillation Pipeline.

Takes raw web content (search results, fetched pages) and distills it
into structured, verified knowledge entries for the PersonalKB.

Pipeline stages:
  1. Extract key facts — pattern-based extraction from raw text
  2. Cross-verify — compare facts across 2+ sources for consistency
  3. Deduplicate — hash comparison against existing PersonalKB entries
  4. Multi-level summaries — one-line, paragraph, detailed

Pure tool class — no hooks. Called by AutoLearner and other modules.

Storage: STATE_DIR / "distillation" / "cache.json"
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from src.engine.config import STATE_DIR, safe_read_text

DISTILL_DIR = STATE_DIR / "distillation"
DISTILL_DIR.mkdir(exist_ok=True)

# ── Informative sentence patterns ──
_FACT_PATTERNS = [
    # English
    r"(?i)\b([A-Z][a-z]+(?:\s+\w+){0,8})\s+(is|are|was|were)\s+(a|an|the)\s+.+?\.",
    r"(?i)\b(you\s+should|always|never|must|need\s+to)\s+\w[\w\s,]{10,80}\.",
    r"(?i)\b(to\s+\w+)\s*,\s*(use|call|import|install|run|set|add|create|define)\s+.+?\.",
    r"(?i)\b(when|if)\s+\w[\w\s,]{5,50},\s+\w[\w\s]{5,50}\.",
    r"(?i)\b(use|using|call|calling)\s+`[^`]+`\s+(to|for|when)\s+.+?\.",
    r"(?i)\b(the\s+\w+\s+(?:function|method|class|module|library|tool))\s+.+?\.",
    # Code-related
    r"`[^`]+`\s+(?:is|returns|takes|accepts|expects|requires)\s+.+?\.",
    r"(?i)\b(best\s+practice|recommended|prefer|avoid)\b[\w\s,]{10,80}\.",
    # Chinese
    r"[一-鿿]{5,30}(?:是|就是|指的是|用于|用来|可以|需要|应该|必须)[一-鿿，,]{5,50}[。.]",
    r"(?:推荐|建议|最好|不要|避免|注意|小心)[一-鿿，,]{5,50}[。.]",
]

# ── Sentence boundary pattern ──
_SENTENCE_RE = re.compile(r"[^。.!！？?\n]+[。.!！？?\n]?")


class DistillationPipeline:
    """Raw web results → distilled knowledge entries.

    Pipeline:
      1. extract_key_facts — pattern-based extraction
      2. cross_verify — compare across sources
      3. deduplicate — against existing PersonalKB
      4. generate_summaries — multi-level
    """

    def __init__(self):
        self._cache: dict[str, dict] = {}
        self._load()

    # ═══ File I/O ═══

    def _file(self) -> Path:
        return DISTILL_DIR / "cache.json"

    def _load(self):
        f = self._file()
        if not f.exists():
            return
        try:
            self._cache = json.loads(safe_read_text(f))
        except Exception:
            self._cache = {}

    def _save(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        # Keep cache bounded at 200 entries
        if len(self._cache) > 200:
            keys = sorted(self._cache.keys(), key=lambda k: self._cache[k].get("ts", ""), reverse=True)
            self._cache = {k: self._cache[k] for k in keys[:200]}
        self._file().write_text(
            json.dumps(self._cache, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # ═══ Main API ═══

    def distill(
        self,
        raw_text: str,
        source_url: str = "",
        personal_kb=None,
    ) -> dict:
        """Run full distillation pipeline on raw text.

        Args:
            raw_text: Raw text from web_fetch() or concatenated search results
            source_url: Source URL for attribution and caching
            personal_kb: Optional PersonalKB instance for dedup + auto-store

        Returns:
            {"topic", "one_line", "paragraph", "detailed", "key_facts",
             "verification", "keywords", "source_url"} or {"empty": True}
        """
        if not raw_text or len(raw_text.strip()) < 50:
            return {"empty": True, "reason": "text too short"}

        # Check cache
        cache_key = hashlib.md5((source_url or raw_text[:200]).encode()).hexdigest()[:12]
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            if cached.get("ts"):
                try:
                    age = (datetime.now() - datetime.fromisoformat(cached["ts"])).total_seconds()
                    if age < 3600:  # Cache valid for 1 hour
                        return cached.get("result", {"empty": True})
                except (ValueError, TypeError):
                    pass  # Corrupt timestamp — skip cache

        # Stage 1: Extract facts
        facts = self.extract_key_facts(raw_text)

        # Stage 2: Deduplicate against existing PersonalKB entries
        verification = "unverified"
        if personal_kb:
            try:
                existing = personal_kb.entries
                facts = self.deduplicate(facts, existing)
            except Exception:
                pass

        # Stage 3: Generate summaries
        summaries = self.generate_summaries(raw_text)

        # Stage 4: Infer topic
        topic = self._infer_topic(raw_text, facts)

        result = {
            "topic": topic,
            "one_line": summaries["one_line"],
            "paragraph": summaries["paragraph"],
            "detailed": summaries["detailed"],
            "key_facts": facts[:10],
            "verification": verification,
            "keywords": self._extract_keywords_from_facts(facts),
            "source_url": source_url,
        }

        # Cache
        self._cache[cache_key] = {
            "ts": datetime.now().isoformat(),
            "url": source_url[:200],
            "result": result,
        }
        self._save()

        return result

    def extract_key_facts(self, text: str) -> list[dict]:
        """Extract key facts from text using pattern matching.

        Returns list of {"fact": str, "confidence": float}.
        """
        if not text:
            return []

        # Normalize whitespace
        text = re.sub(r"\s+", " ", text)

        facts: list[dict[str, Any]] = []
        seen: set[str] = set()

        for pattern in _FACT_PATTERNS:
            for match in re.finditer(pattern, text):
                fact_text = match.group(0).strip()
                if len(fact_text) < 15:
                    continue
                fact_hash = hashlib.md5(fact_text[:100].encode()).hexdigest()[:8]
                if fact_hash in seen:
                    continue
                seen.add(fact_hash)

                # Confidence based on pattern type and specificity
                confidence = self._estimate_confidence(fact_text)
                facts.append({"fact": fact_text[:300], "confidence": confidence})

        # Sort by confidence, then by information density
        facts.sort(key=lambda f: (-f["confidence"], -self._info_density(f["fact"])))
        return facts[:10]

    def cross_verify(
        self, facts: list[dict], sources: list[str]
    ) -> list[dict]:
        """Cross-verify facts across multiple sources.

        A fact is 'cross_referenced' if key phrases appear in 2+ sources.
        """
        if len(sources) < 2:
            return facts

        for fact in facts:
            fact_text = fact["fact"]
            # Extract key phrases (3+ word sequences)
            words = re.findall(r"\w{4,}", fact_text.lower())
            if len(words) < 3:
                continue

            # Check how many sources contain these key phrases
            matches = 0
            for src in sources:
                src_lower = src.lower()
                matched_words = sum(1 for w in words if w in src_lower)
                if matched_words >= 2:
                    matches += 1

            if matches >= 2:
                fact["verification"] = "cross_referenced"
                fact["confidence"] = min(1.0, fact.get("confidence", 0.5) + 0.15)

        return facts

    def deduplicate(
        self, facts: list[dict], existing_entries: dict[str, dict]
    ) -> list[dict]:
        """Remove facts already present in existing PersonalKB entries."""
        fresh = []
        for fact in facts:
            fact_words = set(re.findall(r"\w{4,}", fact["fact"].lower()))
            is_duplicate = False
            for eid, entry in existing_entries.items():
                entry_text = f"{entry.get('topic', '')} {entry.get('content', '')}"
                entry_words = set(re.findall(r"\w{4,}", entry_text.lower()))
                overlap = len(fact_words & entry_words)
                total = max(len(fact_words), 1)
                if overlap / total > 0.6:  # 60%+ word overlap → duplicate
                    is_duplicate = True
                    break
            if not is_duplicate:
                fresh.append(fact)
        return fresh

    def generate_summaries(self, text: str) -> dict:
        """Generate multi-level summaries from text.

        Returns {"one_line": str, "paragraph": str, "detailed": str}.
        """
        # Split into sentences
        sentences = [s.strip() for s in _SENTENCE_RE.findall(text) if len(s.strip()) > 20]
        if not sentences:
            return {
                "one_line": text[:150].strip(),
                "paragraph": text[:500].strip(),
                "detailed": text[:1000].strip(),
            }

        # Score sentences by informativeness
        scored = []
        for s in sentences:
            score = self._info_density(s)
            # Boost sentences with definitions
            if re.search(r"(?i)\b(is|are|means|refers\s+to|defined\s+as|指的是|就是|是指)\b", s):
                score += 3
            # Boost sentences with code
            if "`" in s or "```" in s:
                score += 2
            scored.append((score, s))

        scored.sort(key=lambda x: -x[0])

        # One-line: highest-scoring sentence
        one_line = scored[0][1][:150] if scored else text[:150]

        # Paragraph: top 2-4 sentences
        paragraph_sentences = [s for _, s in scored[:4]]
        paragraph = " ".join(paragraph_sentences)[:500]

        # Detailed: top N sentences up to 1000 chars
        detailed_parts = []
        total = 0
        for _, s in scored:
            if total + len(s) > 1000:
                break
            detailed_parts.append(s)
            total += len(s) + 1
        detailed = " ".join(detailed_parts)[:1000]

        return {
            "one_line": one_line.strip(),
            "paragraph": paragraph.strip(),
            "detailed": detailed.strip(),
        }

    # ═══ Internal helpers ═══

    @staticmethod
    def _infer_topic(text: str, facts: list[dict]) -> str:
        """Infer a topic from text and facts."""
        # Try to find the most prominent concept
        # Look for capitalized noun phrases or API names
        candidates = re.findall(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b", text[:500])
        if candidates:
            return candidates[0][:80]

        # Use first high-confidence fact
        for fact in facts:
            if fact.get("confidence", 0) > 0.5:
                words = fact["fact"].split()
                return " ".join(words[:8])[:80]

        # Fallback: first sentence
        first = text.split(".")[0].strip()
        return first[:80] if first else "Unknown Topic"

    @staticmethod
    def _estimate_confidence(fact_text: str) -> float:
        """Estimate confidence score for a fact."""
        confidence = 0.5  # Base

        # Longer facts = more specific = higher confidence
        if len(fact_text) > 80:
            confidence += 0.1
        if len(fact_text) > 150:
            confidence += 0.05

        # Code examples = higher confidence
        if "`" in fact_text:
            confidence += 0.1

        # Authoritative language
        if re.search(r"(?i)\b(always|never|must|should|need\s+to|recommended)\b", fact_text):
            confidence += 0.1

        # Specific numbers/versions
        if re.search(r"\d+\.\d+", fact_text):
            confidence += 0.05

        return min(1.0, confidence)

    @staticmethod
    def _info_density(text: str) -> float:
        """Score text by information density."""
        # Count domain-specific terms (capitalized, technical, code)
        tech_terms = len(re.findall(r"\b[A-Z][a-z]+\b", text))
        code_terms = len(re.findall(r"`[^`]+`", text))
        numbers = len(re.findall(r"\d+", text))
        length = max(len(text.split()), 1)
        return (tech_terms * 2 + code_terms * 3 + numbers) / length

    @staticmethod
    def _extract_keywords_from_facts(facts: list[dict]) -> list[str]:
        """Extract keywords from a list of facts."""
        all_text = " ".join(f.get("fact", "") for f in facts)
        words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", all_text.lower())
        cn_words = re.findall(r"[一-鿿]{2,}", all_text)
        seen = set()
        result = []
        for w in words + cn_words:
            if w not in seen:
                seen.add(w)
                result.append(w)
        return result[:20]

    @property
    def cache_size(self) -> int:
        return len(self._cache)

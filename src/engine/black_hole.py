"""
black_hole.py — Knowledge absorption & recall.

Every mistake, every fix, every learned pattern gets sucked in
and injected into LLM context on relevant future tasks.

ARCHITECTURE:
  absorb(summary, fix, ...) → fingerprints → lessons.jsonl
  inject(user_input) → fingerprint match → LLM context snippet
  _build_context() calls inject() every turn

Fingerprint: keywords from summary + fix, matched by Jaccard overlap.
"""

import hashlib
import json
import re
from collections import Counter
from datetime import datetime

from src.engine.config import STATE_DIR, safe_read_text

BH_DIR = STATE_DIR / "black_hole"
BH_DIR.mkdir(parents=True, exist_ok=True)

_LESSONS_FILE = BH_DIR / "lessons.jsonl"

_lessons: list[dict] | None = None
_fingerprints: dict[str, list[int]] | None = None


def _keyword_tokenize(text: str) -> set[str]:
    """Extract lowercase words >= 3 chars, drop noise."""
    noise = {
        "the", "and", "for", "was", "not", "that", "this", "with",
        "from", "have", "been", "when", "will", "are", "has", "had",
        "can", "its", "but", "all", "any", "got", "get", "put", "set",
    }
    words = re.findall(r"[a-z]{3,}", text.lower())
    return {w for w in words if w not in noise}


def _load():
    global _lessons, _fingerprints
    if _lessons is not None:
        return
    _lessons = []
    _fingerprints = {}
    if _LESSONS_FILE.exists():
        try:
            content = safe_read_text(str(_LESSONS_FILE))
            if content is None:
                return
            for line in content.splitlines():
                line = line.strip()
                if line:
                    _lessons.append(json.loads(line))
        except Exception:
            pass
    for i, lesson in enumerate(_lessons):
        for fp in lesson.get("fingerprints", []):
            for word in _keyword_tokenize(fp):
                _fingerprints.setdefault(word, []).append(i)


def _persist():
    """Rewrite the full lessons file (for dedup/prune)."""
    global _lessons
    _load()
    with open(_LESSONS_FILE, "w", encoding="utf-8") as f:
        for lesson in (_lessons or []):
            f.write(json.dumps(lesson, ensure_ascii=False) + "\n")


def absorb(
    summary: str,
    fix: str,
    *,
    category: str = "general",
    severity: str = "info",
    source: str = "task",
    fingerprints: str | list[str] | None = None,
):
    """Record a lesson.

    Args:
        summary: One-line description of what went wrong / what was learned
        fix: How to fix or prevent it
        category: error|web|code|convention|api|path|encoding|subprocess|yaml
        severity: critical|high|medium|low|info
        source: task|web_search|code_review|user_feedback
        fingerprints: Trigger keywords (auto-generated from summary+fix if None)
    """
    global _lessons, _fingerprints
    _load()
    assert _lessons is not None
    assert _fingerprints is not None

    fp_list: list[str]
    if fingerprints is None:
        fps = _keyword_tokenize(summary + " " + fix)
        fp_list = [" ".join(sorted(fps)[:8])]
    elif isinstance(fingerprints, str):
        fps = _keyword_tokenize(fingerprints)
        fp_list = [" ".join(sorted(fps)[:8])]
    else:
        fp_list = fingerprints

    lesson = {
        "id": hashlib.md5((summary + fix).encode()).hexdigest()[:10],
        "summary": summary[:300],
        "fix": fix[:500],
        "category": category,
        "fingerprints": fp_list,
        "severity": severity,
        "source": source,
        "timestamp": datetime.now().isoformat(),
    }

    # Dedup: skip if identical summary+fix already exists
    for existing in _lessons:
        if existing.get("summary") == summary and existing.get("fix") == fix:
            return existing["id"]

    idx = len(_lessons)
    _lessons.append(lesson)
    for fp in fp_list:
        for word in _keyword_tokenize(fp):
            _fingerprints.setdefault(word, []).append(idx)

    # Append to file
    with open(_LESSONS_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(lesson, ensure_ascii=False) + "\n")

    return lesson["id"]


def inject(user_input: str = "", max_lessons: int = 5) -> str:
    """Find relevant past lessons. Called by _build_context() every turn."""
    if not user_input:
        return ""

    _load()
    if not _lessons:
        return ""

    input_words = _keyword_tokenize(user_input)
    if not input_words:
        return ""

    scored: list[tuple[int, float]] = []
    for i, lesson in enumerate(_lessons):
        lesson_words: set[str] = set()
        for fp in lesson.get("fingerprints", []):
            lesson_words |= _keyword_tokenize(fp)
        if not lesson_words:
            continue
        overlap = len(input_words & lesson_words)
        union = len(input_words | lesson_words)
        score = overlap / max(union, 1)
        if score > 0.05:
            scored.append((i, score))

    if not scored:
        return ""

    scored.sort(key=lambda x: -x[1])
    top = scored[:max_lessons]

    parts = ["[black_hole] Past lessons that may apply:"]
    for i, score in top:
        lesson = _lessons[i]
        sev = lesson.get("severity", "info")
        parts.append(
            f"  [{sev}] {lesson['summary']}"
            f"  → {lesson['fix']}"
        )
    return "\n".join(parts)


def clear():
    """Nuke all lessons (for testing/reset)."""
    global _lessons, _fingerprints
    _lessons = []
    _fingerprints = {}
    if _LESSONS_FILE.exists():
        _LESSONS_FILE.write_text("", encoding="utf-8")


def recall(
    category: str | None = None,
    severity: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """Direct recall: list lessons, optionally filtered."""
    _load()
    results = list(_lessons or [])
    if category:
        results = [r for r in results if r.get("category") == category]
    if severity:
        results = [r for r in results if r.get("severity") == severity]
    return results[-limit:]


def stats() -> dict:
    _load()
    cats = Counter(r.get("category", "general") for r in (_lessons or []))
    sevs = Counter(r.get("severity", "info") for r in (_lessons or []))
    return {
        "total_lessons": len(_lessons or []),
        "by_category": dict(cats),
        "by_severity": dict(sevs),
    }

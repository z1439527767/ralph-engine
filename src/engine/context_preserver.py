"""
context_preserver.py -- Task Context Preservation & Warm-Swap.

Problem: When Ralph switches to a new task, it cold-starts — re-reading
files, re-loading exploration state, re-scanning imports. This causes
latency (disk reads) and token waste (re-sending known context).

Solution: Preserve task contexts as compact "context fingerprints"
that capture:
  1. Which files were read during this task
  2. Which imports/causal chains were relevant
  3. Which modules were modified
  4. The "task signature" for similarity matching

On task switch:
  1. Freeze current context → ContextFingerprint
  2. Compare with previous fingerprints → find SIMILAR past tasks
  3. Pre-warm cache with files from similar tasks
  4. Inject "warm-start" context: what we already know from similar tasks
  5. Only send NOVEL information to LLM (avoid token waste)

Result: Near-zero cold-start on repeated/similar task patterns.
Building the same kind of refactoring 3x → 3rd time is nearly instant.

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.engine.config import STATE_DIR, safe_read_text

PRESERVER_DIR = STATE_DIR / "context_preserver"
PRESERVER_DIR.mkdir(exist_ok=True)

# How long a fingerprint is considered "fresh" for similarity
FINGERPRINT_FRESH_DAYS = 30
# Similarity threshold for "similar task" matching
TASK_SIMILARITY_THRESHOLD = 0.25
# Max number of fingerprints to keep
MAX_FINGERPRINTS = 50


@dataclass
class ContextFingerprint:
    """Compact signature of a task's context."""

    task_hash: str = ""  # hash of the user's prompt
    task_prompt: str = ""  # first 200 chars
    task_mode: str = ""  # fix, refactor, create, explore, etc.
    created_at: str = ""

    # Files accessed
    files_read: list[str] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    file_read_count: int = 0

    # Key modules touched
    modules_touched: list[str] = field(default_factory=list)
    domain: str = ""  # primary competence domain

    # Knowledge graph activity
    edges_accessed: list[str] = field(default_factory=list)
    causal_chains_active: list[str] = field(default_factory=list)

    # Exploration state
    exploration_coverage_before: float = 0.0
    exploration_coverage_after: float = 0.0

    # Similarity to previous tasks (computed later)
    similar_task_hashes: list[str] = field(default_factory=list)
    similarity_scores: list[float] = field(default_factory=list)

    # Compact word signature for fast similarity matching
    word_signature: list[str] = field(default_factory=list)

    # Cache warmup stats
    prewarmed_files: int = 0
    context_reused_bytes: int = 0


# ═══════════════════════════════════════════════════════════════════
# Context Preserver
# ═══════════════════════════════════════════════════════════════════


class ContextPreserver:
    """
    Saves and reuses task contexts to eliminate cold starts.

    Usage:
        preserver = ContextPreserver()

        # At task START:
        warmup = preserver.warm_swap(new_prompt, cache, exploration_map)
        if warmup.similar_tasks:
            # Pre-warm cache with files from similar tasks
            # Inject prior learnings into LLM context (avoid re-teaching)

        # At task END:
        fp = preserver.freeze(prompt, files_read, files_modified, ...)
    """

    def __init__(self):
        self._state_file = PRESERVER_DIR / "fingerprints.json"
        self._index_file = PRESERVER_DIR / "word_index.json"

        # {task_hash: ContextFingerprint}
        self._fingerprints: dict[str, ContextFingerprint] = {}

        # Word index: word → set of task_hashes (fast similarity lookup)
        self._word_index: dict[str, set[str]] = defaultdict(set)

        # Stats
        self._total_tasks: int = 0
        self._total_warmups: int = 0
        self._total_context_reused: int = 0  # bytes saved

        # ── Task Sequence Learner ──
        self.sequence_learner = TaskSequenceLearner()

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file) or "{}")
                for th, fdata in d.get("fingerprints", {}).items():
                    fp = ContextFingerprint(
                        task_hash=th,
                        task_prompt=fdata.get("task_prompt", ""),
                        task_mode=fdata.get("task_mode", ""),
                        created_at=fdata.get("created_at", ""),
                        files_read=fdata.get("files_read", []),
                        files_modified=fdata.get("files_modified", []),
                        file_read_count=fdata.get("file_read_count", 0),
                        modules_touched=fdata.get("modules_touched", []),
                        domain=fdata.get("domain", ""),
                        edges_accessed=fdata.get("edges_accessed", []),
                        causal_chains_active=fdata.get("causal_chains_active", []),
                        exploration_coverage_before=fdata.get("exploration_coverage_before", 0.0),
                        exploration_coverage_after=fdata.get("exploration_coverage_after", 0.0),
                        word_signature=fdata.get("word_signature", []),
                    )
                    self._fingerprints[th] = fp
                    self._index(fp)
                self._total_tasks = d.get("total_tasks", 0)
                self._total_warmups = d.get("total_warmups", 0)
                self._total_context_reused = d.get("total_context_reused", 0)
                # ── Load sequence learner state ──
                seq_data = d.get("sequence_learner", {})
                if seq_data:
                    self.sequence_learner.load_state(seq_data)
            except Exception:
                pass

    def save(self):
        raw: dict[str, Any] = {"fingerprints": {}}
        for th, fp in self._fingerprints.items():
            raw["fingerprints"][th] = {
                "task_hash": th,
                "task_prompt": fp.task_prompt,
                "task_mode": fp.task_mode,
                "created_at": fp.created_at,
                "files_read": fp.files_read,
                "files_modified": fp.files_modified,
                "file_read_count": fp.file_read_count,
                "modules_touched": fp.modules_touched,
                "domain": fp.domain,
                "edges_accessed": fp.edges_accessed,
                "causal_chains_active": fp.causal_chains_active,
                "exploration_coverage_before": fp.exploration_coverage_before,
                "exploration_coverage_after": fp.exploration_coverage_after,
                "word_signature": fp.word_signature,
            }
        raw["total_tasks"] = self._total_tasks
        raw["total_warmups"] = self._total_warmups
        raw["total_context_reused"] = self._total_context_reused
        raw["sequence_learner"] = self.sequence_learner.save_state()
        raw["updated"] = datetime.now().isoformat()
        self._state_file.write_text(json.dumps(raw, indent=2))

    def _index(self, fp: ContextFingerprint):
        """Index a fingerprint's words for fast lookup."""
        for w in fp.word_signature:
            self._word_index[w].add(fp.task_hash)

    # ═══ Word Signature Extraction ═══

    @staticmethod
    def _extract_signature(prompt: str) -> list[str]:
        """Extract a compact word signature from a task prompt.

        Strips common words, keeps technical terms and nouns.
        """
        # Lower + strip punctuation
        cleaned = re.sub(r"[^\w\s]", " ", prompt.lower())
        cleaned = re.sub(r"\s+", " ", cleaned).strip()

        # Common stop words
        stop_words = {
            "the",
            "a",
            "an",
            "is",
            "are",
            "was",
            "were",
            "be",
            "been",
            "have",
            "has",
            "had",
            "do",
            "does",
            "did",
            "will",
            "would",
            "can",
            "could",
            "should",
            "may",
            "might",
            "must",
            "shall",
            "i",
            "you",
            "he",
            "she",
            "it",
            "we",
            "they",
            "me",
            "him",
            "her",
            "us",
            "them",
            "my",
            "your",
            "his",
            "its",
            "our",
            "their",
            "this",
            "that",
            "these",
            "those",
            "to",
            "of",
            "in",
            "for",
            "on",
            "with",
            "at",
            "by",
            "from",
            "as",
            "into",
            "through",
            "during",
            "before",
            "after",
            "and",
            "but",
            "or",
            "nor",
            "not",
            "so",
            "than",
            "too",
            "very",
            "just",
            "about",
            "also",
            "only",
            "all",
            "some",
            "any",
            "no",
            "each",
            "every",
            "both",
            "few",
            "more",
            "most",
            "other",
            "such",
            "请",
            "再",
            "帮",
            "要",
            "的",
            "了",
            "是",
            "我",
            "不",
            "在",
            "有",
            "人",
            "这",
            "都",
            "也",
            "就",
            "个",
            "们",
            "中",
            "上",
            "大",
            "为",
            "和",
            "个",
        }

        words = []
        for w in cleaned.split():
            if len(w) >= 3 and w not in stop_words:
                words.append(w)

        # Deduplicate but preserve order
        seen = set()
        result = []
        for w in words:
            if w not in seen:
                seen.add(w)
                result.append(w)

        return result[:30]

    @staticmethod
    def _classify_mode(prompt: str) -> str:
        """Classify task mode from prompt keywords."""
        p = prompt.lower()
        if any(
            kw in p
            for kw in [
                "fix",
                "repair",
                "bug",
                "error",
                "crash",
                "broken",
                "修复",
                "修",
                "错误",
                "崩溃",
            ]
        ):
            return "fix"
        if any(
            kw in p
            for kw in [
                "refactor",
                "restructure",
                "reorganize",
                "clean",
                "重構",
                "重构",
                "重构",
                "清理",
            ]
        ):
            return "refactor"
        if any(
            kw in p
            for kw in ["create", "build", "new", "add", "implement", "创建", "新建", "加入", "添加"]
        ):
            return "create"
        if any(
            kw in p
            for kw in [
                "explore",
                "understand",
                "analyze",
                "how",
                "why",
                "探索",
                "了解",
                "分析",
                "如何",
            ]
        ):
            return "explore"
        if any(kw in p for kw in ["test", "coverage", "验证", "測試", "测试"]):
            return "test"
        if any(kw in p for kw in ["optimize", "perf", "speed", "faster", "优化", "加速"]):
            return "optimize"
        return "general"

    @staticmethod
    def _extract_domain(files: list[str]) -> str:
        """Heuristic domain extraction from touched files."""
        all_files = " ".join(files).lower()
        if any(kw in all_files for kw in ["enforce", "gate", "verify"]):
            return "enforcement"
        if any(kw in all_files for kw in ["brain", "motivation", "emotion"]):
            return "brain"
        if any(kw in all_files for kw in ["knowledge", "kg_"]):
            return "knowledge_graph"
        if any(kw in all_files for kw in ["evolve", "evolution", "mutat"]):
            return "evolution"
        if any(kw in all_files for kw in ["friction", "immune"]):
            return "defense"
        if any(kw in all_files for kw in ["efficiency", "cache", "compact"]):
            return "efficiency"
        return "general"

    # ═══ Freeze (Task End) ═══

    def freeze(
        self,
        prompt: str,
        files_read: list[str] | None = None,
        files_modified: list[str] | None = None,
        domain: str = "",
        exploration_coverage_before: float = 0.0,
        exploration_coverage_after: float = 0.0,
    ) -> ContextFingerprint:
        """
        Freeze the current task context into a fingerprint.

        Called at task END — saves what was learned for future reuse.
        """
        now = datetime.now()
        task_hash = hashlib.md5(f"{prompt[:100]}{now.isoformat()}".encode()).hexdigest()[:10]

        files_read = files_read or []
        files_modified = files_modified or []

        fp = ContextFingerprint(
            task_hash=task_hash,
            task_prompt=prompt[:200],
            task_mode=self._classify_mode(prompt),
            created_at=now.isoformat(),
            files_read=list(set(files_read))[:30],
            files_modified=list(set(files_modified))[:10],
            file_read_count=len(files_read),
            modules_touched=list(set(str(Path(f).parent) for f in files_read + files_modified))[
                :10
            ],
            domain=domain or self._extract_domain(files_read),
            exploration_coverage_before=exploration_coverage_before,
            exploration_coverage_after=exploration_coverage_after,
            word_signature=self._extract_signature(prompt),
        )

        self._fingerprints[task_hash] = fp
        self._index(fp)
        self._total_tasks += 1

        # ── Record into task sequence learner ──
        self.sequence_learner.record_task(
            task_hash,
            fp.task_mode,
            files=files_read or [],
            prompt=prompt,
        )

        # Prune old fingerprints
        if len(self._fingerprints) > MAX_FINGERPRINTS:
            sorted_fps = sorted(
                self._fingerprints.items(),
                key=lambda x: x[1].created_at,
            )
            for old_hash, _ in sorted_fps[: len(self._fingerprints) - MAX_FINGERPRINTS]:
                self._remove_fingerprint(old_hash)

        self.save()
        return fp

    def _remove_fingerprint(self, task_hash: str):
        """Clean removal of a fingerprint + its index entries."""
        fp = self._fingerprints.pop(task_hash, None)
        if fp:
            for w in fp.word_signature:
                self._word_index[w].discard(task_hash)

    # ═══ Warm-Swap (Task Start) ═══

    def warm_swap(
        self,
        new_prompt: str,
        cache=None,
        exploration_map=None,
    ) -> dict:
        """
        Called at task START. Finds similar past tasks and pre-warms
        caches to avoid cold starts.

        Returns a dict with:
        - similar_tasks: list of matching fingerprints
        - prewarmed_files: list of files pre-loaded to cache
        - context_injection: text to inject into LLM (what we already know)
        - tokens_saved: estimated tokens saved by reusing context
        """
        sig = self._extract_signature(new_prompt)
        similar = self._find_similar_tasks(sig, new_prompt)
        result: dict[str, Any] = {
            "similar_tasks": similar,
            "prewarmed_files": [],
            "context_injection": "",
            "tokens_saved": 0,
            "sequence_prediction": None,
        }

        # ── Task sequence prediction ──
        seq_pred = self.sequence_learner.predict_next_mode()
        if seq_pred:
            result["sequence_prediction"] = seq_pred
            # Pre-warm files typical for the predicted next mode
            seq_files = self.sequence_learner.predict_prewarm_files()
            if seq_files and cache:
                for fp in seq_files:
                    try:
                        path = Path(fp)
                        if path.exists():
                            cached = cache.get("Read", {"file_path": fp})
                            if cached is None:
                                content = safe_read_text(path)
                                cache.set("Read", {"file_path": fp}, content)
                                result["prewarmed_files"].append(fp)
                    except Exception:
                        pass
                result["tokens_saved"] += len(result["prewarmed_files"]) * 500

        if not similar and not seq_pred:
            return result

        # Collect files from similar tasks
        files_to_prewarm = set()
        injected_parts = []
        modes: Counter[str] = Counter()

        for fp_hash, fp, score in similar[:3]:
            modes[fp.task_mode] += 1
            files_to_prewarm.update(fp.files_read[:10])
            files_to_prewarm.update(fp.files_modified[:5])
            injected_parts.append(
                f"[context:similar_task({score:.0%})] Previously: "
                f"{fp.task_mode} on {', '.join(Path(f).name for f in fp.files_read[:3])}"
            )

        # Pre-warm cache
        if cache and files_to_prewarm:
            prewarmed = 0
            for fp in files_to_prewarm:
                try:
                    path = Path(fp)
                    if path.exists():
                        cached = cache.get("Read", {"file_path": fp})
                        if cached is None:
                            content = safe_read_text(path)
                            cache.set("Read", {"file_path": fp}, content)
                            prewarmed += 1
                except Exception:
                    pass
            result["prewarmed_files"] = list(files_to_prewarm)[:5]
            result["tokens_saved"] += prewarmed * 500  # ~500 tokens/file

        # Build context injection
        dominant_mode = modes.most_common(1)[0][0] if modes else "general"
        injected_parts.insert(
            0,
            f"[context:warm_start] {len(similar)} similar past task(s) found "
            f"(mode={dominant_mode}). Cache pre-warmed with "
            f"{len(result['prewarmed_files'])} files.",
        )

        # Add: what we already explored last time
        if similar and exploration_map:
            fp = similar[0][1]
            if fp.exploration_coverage_after > 0:
                injected_parts.append(
                    f"[context:coverage] After previous similar task, "
                    f"exploration was at {fp.exploration_coverage_after:.0%}"
                )

        # ── Add sequence prediction to context ──
        seq_pred = result.get("sequence_prediction")
        if seq_pred:
            injected_parts.append(self.sequence_learner.render_prediction(seq_pred))
            seq_ctx = self.sequence_learner.render_context()
            if seq_ctx:
                injected_parts.append(seq_ctx)

        result["context_injection"] = "\n".join(injected_parts)
        self._total_warmups += 1
        self._total_context_reused += result["tokens_saved"]
        self.save()
        return result

    def _find_similar_tasks(
        self,
        signature: list[str],
        prompt: str,
    ) -> list[tuple[str, ContextFingerprint, float]]:
        """
        Find past tasks similar to the current one.

        Uses word signature Jaccard similarity for fast matching.
        Returns [(task_hash, fingerprint, similarity_score), ...]
        ranked by similarity.
        """
        candidates: dict[str, float] = defaultdict(float)
        query_words = set(signature)

        for w in query_words:
            for th in self._word_index.get(w, set()):
                candidates[th] += 1.0

        # Compute Jaccard similarity
        scored = []
        mode = self._classify_mode(prompt)
        for th, overlap in candidates.items():
            fp = self._fingerprints.get(th)
            if not fp:
                continue

            fp_words = set(fp.word_signature)
            union = len(query_words | fp_words)
            jaccard = overlap / max(1, union)

            # Mode bonus: same task mode = more relevant
            if fp.task_mode == mode:
                jaccard += 0.10

            if jaccard >= TASK_SIMILARITY_THRESHOLD:
                scored.append((th, fp, jaccard))

        scored.sort(key=lambda x: -x[2])
        return scored[:5]

    # ═══ Queries ═══

    def frequent_patterns(self, min_count: int = 3) -> list[dict]:
        """Discover recurring task patterns."""
        by_mode: defaultdict[str, int] = defaultdict(int)
        by_domain: defaultdict[str, int] = defaultdict(int)
        by_files: Counter[str] = Counter()

        now = datetime.now()
        cutoff = now - timedelta(days=FINGERPRINT_FRESH_DAYS)

        for fp in self._fingerprints.values():
            try:
                created = datetime.fromisoformat(fp.created_at[:19])
                if created < cutoff:
                    continue
            except Exception:
                continue

            by_mode[fp.task_mode] += 1
            by_domain[fp.domain] += 1
            for f in fp.files_read[:5]:
                by_files[f] += 1

        return [
            {
                "type": "mode",
                "data": dict(by_mode),
            },
            {
                "type": "domain",
                "data": dict(by_domain),
            },
            {
                "type": "top_files",
                "data": [{"file": f, "count": c} for f, c in by_files.most_common(10)],
            },
        ]

    def most_similar_to(self, prompt: str) -> list[dict]:
        """Show the user: 'here are similar tasks you did before'."""
        sig = self._extract_signature(prompt)
        similar = self._find_similar_tasks(sig, prompt)
        return [
            {
                "prompt": fp.task_prompt[:100],
                "mode": fp.task_mode,
                "domain": fp.domain,
                "files_read": len(fp.files_read),
                "similarity": round(score, 2),
                "when": fp.created_at[:10],
            }
            for _, fp, score in similar
        ]

    # ═══ Rendering ═══

    def render(self) -> str:
        """Render context preserver statistics."""
        lines = [
            "  TASK CONTEXT PRESERVER",
            "  " + "-" * 40,
            f"  Tasks preserved: {len(self._fingerprints)}",
            f"  Warm-swaps performed: {self._total_warmups}",
            f"  Tokens saved (est): {self._total_context_reused:,}",
            f"  Word index entries: {sum(len(v) for v in self._word_index.values())}",
        ]

        # Recent task modes
        modes = Counter(fp.task_mode for fp in self._fingerprints.values())
        if modes:
            lines.append("  Task modes:")
            for mode, count in modes.most_common(5):
                lines.append(f"    {mode:<12} {count}")

        return "\n".join(lines)

    def render_compact(self) -> str:
        return (
            f"[Context:{len(self._fingerprints)} tasks] "
            f"warmups={self._total_warmups} "
            f"saved={self._total_context_reused:,}t"
        )

    def render_warmup(self, warmup_result: dict) -> str:
        """Render a warm-swap result for the terminal."""
        similar = warmup_result.get("similar_tasks", [])
        prewarmed = warmup_result.get("prewarmed_files", [])
        tokens = warmup_result.get("tokens_saved", 0)

        if not similar:
            return ""

        lines = [
            f"  Warm-start: {len(similar)} similar past task(s) found",
            f"  Pre-warmed cache: {len(prewarmed)} files",
            f"  Tokens saved: ~{tokens:,}",
        ]
        return "\n".join(lines)

    def render_context(self) -> str:
        """Context for LLM injection."""
        if self._total_warmups == 0:
            return ""
        return (
            f"[context:preserver] {len(self._fingerprints)} past tasks, "
            f"{self._total_warmups} warm-swaps, "
            f"~{self._total_context_reused:,} tokens saved"
        )

    def reset(self):
        self._fingerprints.clear()
        self._word_index.clear()
        self._total_tasks = 0
        self._total_warmups = 0
        self._total_context_reused = 0
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Task Sequence Learner — "A → B → C" pattern detection
# ═══════════════════════════════════════════════════════════════════

# Markov chain: {task_mode_from: {task_mode_to: count}}
# e.g. {"refactor": {"test": 12, "fix": 8}}
# Sequence patterns: [("refactor", "test", "fix"), ...]
MIN_SEQUENCE_COUNT = 3  # sequences must appear 3+ times
MAX_SEQUENCE_LENGTH = 5  # max chain length to track
PREDICTION_CONFIDENCE_BOOST = 1.3  # boost for sequence-matched predictions


class TaskSequenceLearner:
    """
    Learns user task sequences: "refactor → test → fix" patterns.

    When the user habitually does A then B then C, this module:
    1. Detects the pattern (Markov chain on task modes)
    2. Pre-warms for the NEXT predicted task
    3. Tells the LLM: "You probably need to test after this refactor"
    4. Pre-fetches test-related files before the user asks

    Example learned patterns:
      "refactor" → "test" (85% probability, 17 observations)
      "refactor" → "fix"  (10% probability)
      "refactor" → "explore" (5% probability)
      "test" → "fix" (70% probability)
      "test" → "refactor" (20% probability)

    So when user starts a "refactor":
      → Predict "test" is coming next (85% confidence)
      → Pre-warm test-related files
      → Inject: "[sequence:prediction] After refactoring, you usually test"

    Persisted alongside ContextPreserver data.
    """

    def __init__(self):
        # Markov transition matrix: {mode_from: {mode_to: count}}
        self._transitions: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

        # N-gram sequences: [(mode1, mode2, mode3, ...), ...]
        self._sequences: list[tuple[str, ...]] = []

        # Current session task chain (resets on long idle)
        self._session_chain: list[str] = []  # task modes in order
        self._session_prompts: list[str] = []  # brief prompt summaries
        self._session_files: list[list[str]] = []  # files per task

        # Stats
        self._total_sequence_predictions: int = 0
        self._sequence_prediction_hits: int = 0  # prediction was correct

    # ═══ Recording ═══

    def record_task(
        self,
        task_hash: str,
        task_mode: str,
        files: list[str] | None = None,
        prompt: str = "",
    ):
        """
        Record a completed task to build the sequence model.

        Called after freeze() — adds this task to the session chain
        and updates transition probabilities.
        """
        self._session_chain.append(task_mode)
        self._session_prompts.append(prompt[:80] if prompt else "")
        self._session_files.append(files or [])

        # Update Markov transitions
        if len(self._session_chain) >= 2:
            prev = self._session_chain[-2]
            curr = self._session_chain[-1]
            self._transitions[prev][curr] += 1

        # Extract n-gram sequences (length 2-4)
        chain = self._session_chain
        for n in range(2, min(MAX_SEQUENCE_LENGTH + 1, len(chain) + 1)):
            seq = tuple(chain[-n:])
            self._sequences.append(seq)

        # Prune chains that are too long
        if len(self._session_chain) > 20:
            self._session_chain = self._session_chain[-10:]
            self._session_prompts = self._session_prompts[-10:]
            self._session_files = self._session_files[-10:]

    def reset_session(self):
        """Called when user is idle for a long time — break the chain."""
        self._session_chain.clear()
        self._session_prompts.clear()
        self._session_files.clear()

    # ═══ Prediction ═══

    def predict_next_mode(self) -> dict | None:
        """
        Predict the next task mode based on the current chain.

        Uses: longest matching suffix of current chain in historical sequences.
        Returns {predicted_mode, confidence, evidence, prewarm_files}
        or None if no strong prediction.
        """
        if len(self._session_chain) < 1:
            return None

        current_mode = self._session_chain[-1]

        # Strategy 1: Markov transition (simple, most data)
        transitions = self._transitions.get(current_mode, {})
        if transitions:
            total = sum(transitions.values())
            best_mode = max(transitions, key=lambda k: transitions[k])
            best_count = transitions[best_mode]
            confidence = best_count / max(1, total)

            if confidence >= 0.4 and best_count >= MIN_SEQUENCE_COUNT:
                return {
                    "predicted_mode": best_mode,
                    "confidence": round(confidence, 2),
                    "evidence": f"{best_count}/{total} times after {current_mode}",
                    "method": "markov",
                }

        # Strategy 2: N-gram sequence matching (more specific)
        for n in range(min(4, len(self._session_chain)), 1, -1):
            suffix = tuple(self._session_chain[-n:])
            # Find sequences that start with this suffix and have a next element
            continuations: defaultdict[str, int] = defaultdict(int)
            for seq in self._sequences:
                if len(seq) == n + 1 and seq[:n] == suffix:
                    continuations[seq[-1]] += 1

            if continuations:
                best_mode = max(continuations, key=lambda k: continuations[k])
                best_count = continuations[best_mode]
                total = sum(continuations.values())
                confidence = best_count / total

                if confidence >= 0.5 and best_count >= 2:
                    return {
                        "predicted_mode": best_mode,
                        "confidence": round(confidence, 2),
                        "evidence": (f"{best_count}/{total} times after {' → '.join(suffix)}"),
                        "method": "ngram",
                    }

        return None

    def predict_prewarm_files(self) -> list[str]:
        """
        Predict which files to pre-warm based on the predicted next mode.

        Tracks which files are most commonly accessed per mode.
        Returns list of file paths to pre-load.
        """
        # Collect files by mode from past tasks in the session + history
        mode_files: dict[str, Counter] = defaultdict(Counter)

        for mode, files in zip(self._session_chain, self._session_files):
            for f in files:
                mode_files[mode][f] += 1

        # Get predicted mode
        prediction = self.predict_next_mode()
        if not prediction:
            return []

        predicted_mode = prediction["predicted_mode"]
        file_counts: Counter[str] = mode_files.get(predicted_mode, Counter())
        return [f for f, _ in file_counts.most_common(8)]

    # ═══ Statistics ═══

    def top_transitions(self, top_n: int = 10) -> list[dict]:
        """Most frequent mode transitions."""
        all_transitions = []
        for from_mode, targets in self._transitions.items():
            for to_mode, count in targets.items():
                if count >= MIN_SEQUENCE_COUNT:
                    all_transitions.append(
                        {
                            "from": from_mode,
                            "to": to_mode,
                            "count": count,
                        }
                    )

        all_transitions.sort(key=lambda t: t["count"], reverse=True)
        return all_transitions[:top_n]

    def common_sequences(self, min_count: int = 3) -> list[dict]:
        """Recurring task sequences (3+ occurrences)."""
        seq_counts = Counter(self._sequences)
        return [
            {
                "sequence": " → ".join(seq),
                "count": count,
                "length": len(seq),
            }
            for seq, count in seq_counts.most_common(15)
            if count >= min_count
        ]

    @property
    def prediction_accuracy(self) -> float:
        """How often were our sequence predictions correct?"""
        if self._total_sequence_predictions == 0:
            return 0.0
        return self._sequence_prediction_hits / self._total_sequence_predictions

    def record_prediction_outcome(self, was_correct: bool):
        """Record whether a prediction was right."""
        self._total_sequence_predictions += 1
        if was_correct:
            self._sequence_prediction_hits += 1

    # ═══ Rendering ═══

    def render(self) -> str:
        """Render sequence learning statistics."""
        lines = [
            "  TASK SEQUENCE LEARNER",
            "  " + "-" * 40,
            f"  Session chain: {' → '.join(self._session_chain[-5:]) if self._session_chain else '(empty)'}",
            f"  Total transitions: {sum(sum(t.values()) for t in self._transitions.values())}",
            f"  Prediction accuracy: {self.prediction_accuracy:.0%}",
        ]

        transitions = self.top_transitions(5)
        if transitions:
            lines.append("  Top transitions:")
            for t in transitions:
                bar = "#" * min(15, t["count"]) + "." * (15 - min(15, t["count"]))
                lines.append(f"    {t['from']:<12} -> {t['to']:<12} [{bar}] {t['count']}x")

        sequences = self.common_sequences(3)
        if sequences:
            lines.append("  Common sequences:")
            for s in sequences[:5]:
                lines.append(f"    {s['sequence']} ({s['count']}x)")

        return "\n".join(lines)

    def render_prediction(self, prediction: dict | None) -> str:
        """Render a next-mode prediction for the terminal/LLM."""
        if not prediction:
            return ""
        return (
            f"[sequence:prediction] After this, you usually "
            f"{prediction['predicted_mode']} "
            f"({prediction['confidence']:.0%} confidence, "
            f"{prediction['evidence']})"
        )

    def render_context(self) -> str:
        """Context for LLM injection."""
        prediction = self.predict_next_mode()
        if not prediction:
            return ""

        parts = [
            self.render_prediction(prediction),
        ]

        # Add prewarm suggestion
        prewarm = self.predict_prewarm_files()
        if prewarm:
            names = [Path(f).name for f in prewarm[:4]]
            parts.append(f"[sequence:prewarm] Files likely needed: {', '.join(names)}")

        # Add accuracy if we have history
        if self._total_sequence_predictions >= 3:
            parts.append(f"[sequence:accuracy] Prediction accuracy: {self.prediction_accuracy:.0%}")

        return "\n".join(parts)

    def load_state(self, data: dict):
        """Load from serialized state (called by ContextPreserver)."""
        trans = data.get("transitions", {})
        for fm, targets in trans.items():
            for tm, count in targets.items():
                self._transitions[fm][tm] = count
        self._sequences = [tuple(s) for s in data.get("sequences", [])]
        self._total_sequence_predictions = data.get("total_predictions", 0)
        self._sequence_prediction_hits = data.get("prediction_hits", 0)

    def save_state(self) -> dict:
        """Serialize for persistence."""
        return {
            "transitions": {fm: dict(targets) for fm, targets in self._transitions.items()},
            "sequences": [list(s) for s in self._sequences[-200:]],
            "total_predictions": self._total_sequence_predictions,
            "prediction_hits": self._sequence_prediction_hits,
        }


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════

_preserver_instance: ContextPreserver | None = None


def get_preserver() -> ContextPreserver:
    global _preserver_instance
    if _preserver_instance is None:
        _preserver_instance = ContextPreserver()
    return _preserver_instance

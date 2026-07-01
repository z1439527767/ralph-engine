"""
friction.py — Advanced cognitive systems (Ralph native).

Ralph cognitive systems:

1. FrictionDetector  — user frustration/repetition/correction detection (sense-signals)
2. SalienceGate      — thalamic attention filter (relevance/novelty/urgency)
3. ImmuneSystem      — L1 innate threat detection + L2 adaptive vaccination
4. FailurePredictor  — pre-mortem risk analysis (assume failure→find causes→Go/No-Go)
5. PreCommitPipeline — full verification chain before git commit
6. Blackboard        — filesystem agent communication (inbox/outbox/status)

Combined here to keep Ralph lean. One module, six systems.
"""

import hashlib
import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.engine.config import STATE_DIR, safe_read_text

FRICTION_DIR = STATE_DIR / "friction"
FRICTION_DIR.mkdir(exist_ok=True)

# ═══════════════════════════════════════════════════════════════════
# 1. FrictionDetector — User frustration signal detection
# Learned from: sense-signals.py (156 lines of pattern matching)
# ═══════════════════════════════════════════════════════════════════

FRICTION_SIGNALS = {
    "repetition": {
        "patterns": [
            r"(又|再次|还是|还是没|又没|怎么又|怎么还是)",
            r"\b(again|still|still not|once more|yet again)\b",
        ],
        "severity": "medium",
        "action": "查KG→查上次方案→用不同方法。同错2次=停找根因。",
    },
    "correction": {
        "patterns": [
            r"(不是|不对|错了|不是这样|不应该|搞错了)",
            r"\b(wrong|incorrect|not right|shouldn't|don't do that)\b",
        ],
        "severity": "high",
        "action": "立即纠正。写规则防再犯。确认理解正确。",
    },
    "dissatisfaction": {
        "patterns": [
            r"(太慢|太差|不好|不行|没用|没帮助|浪费时间)",
            r"\b(useless|slow|terrible|bad|not helping|waste)\b",
        ],
        "severity": "high",
        "action": "改策略：更简洁、更快速、更准确。系统性检查。",
    },
    "confusion": {
        "patterns": [
            r"(不懂|不明白|没理解|什么意思|混乱|搞混)",
            r"\b(confused|don't understand|unclear)\b",
        ],
        "severity": "medium",
        "action": "用更简单语言重新解释。给具体例子。",
    },
    "imperative": {
        "patterns": [
            r"\b(不要|别|不准|禁止|马上|立刻|直接|快)\b",
            r"\b(do|don't|stop|never|just|simply|quickly)\b",
        ],
        "severity": "low",
        "action": "减少解释，增加执行速度。检查规则冲突。",
    },
}

class FrictionDetector:
    """Detect user friction from natural language input."""

    def __init__(self):
        self.friction_log = FRICTION_DIR / "friction_events.jsonl"
        self.recent_frictions: list[dict[str, Any]] = []

    def detect(self, text: str) -> dict:
        """Analyze text for friction signals.
        Returns {signals, friction_score, verdict, suggested_action}"""
        results: list[dict[str, Any]] = []

        for name, config in FRICTION_SIGNALS.items():
            for pattern in config["patterns"]:
                if re.search(pattern, text, re.IGNORECASE):
                    results.append(
                        {
                            "signal": name,
                            "severity": config["severity"],
                            "action": config["action"],
                        }
                    )
                    break

        # Score: weighted by severity
        weights: dict[str, float] = {"high": 0.4, "medium": 0.25, "low": 0.1}
        score: float = sum(weights.get(s["severity"], 0.1) for s in results)
        score = min(score, 1.0)

        verdict = (
            "clean"
            if score < 0.15
            else "mild"
            if score < 0.3
            else "moderate"
            if score < 0.5
            else "high_friction"
        )

        result = {
            "signals": results,
            "friction_score": round(score, 3),
            "verdict": verdict,
            "suggested_action": (results[0]["action"] if results else "normal interaction"),
        }

        self._log(text[:100], result)
        return result

    def _log(self, text_preview: str, result: dict):
        entry = json.dumps(
            {
                "ts": datetime.now().isoformat(),
                "text": text_preview,
                "verdict": result["verdict"],
                "score": result["friction_score"],
                "signals": [s["signal"] for s in result["signals"]],
            }
        )
        with open(self.friction_log, "a", encoding="utf-8") as f:
            f.write(entry + "\n")
        self.recent_frictions.append(result)
        self.recent_frictions = self.recent_frictions[-20:]

    def should_delegate(self) -> bool:
        """Check if friction is high enough to suggest delegation."""
        if not self.recent_frictions:
            return False
        recent_scores = [f["friction_score"] for f in self.recent_frictions[-3:]]
        return sum(recent_scores) / len(recent_scores) > 0.4

    def get_recurring(self, min_count: int = 2) -> list[dict]:
        """Find recurring friction patterns."""
        if len(self.recent_frictions) < min_count:
            return []
        signal_counts = Counter(s["signal"] for f in self.recent_frictions for s in f["signals"])
        return [
            {"signal": sig, "count": count}
            for sig, count in signal_counts.most_common()
            if count >= min_count
        ]

# ═══════════════════════════════════════════════════════════════════
# 2. SalienceGate — Thalamic attention filter
# Learned from: salience-gate.py (3-layer gate with adaptive thresholds)
# ═══════════════════════════════════════════════════════════════════

SIGNAL_TYPES: dict[str, dict[str, str | float]] = {
    "error": {"base_salience": 0.9, "urgency": "high"},
    "security": {"base_salience": 0.95, "urgency": "critical"},
    "user_input": {"base_salience": 0.8, "urgency": "high"},
    "tool_output": {"base_salience": 0.4, "urgency": "normal"},
    "insight": {"base_salience": 0.7, "urgency": "low"},
    "noise": {"base_salience": 0.1, "urgency": "low"},
}

ACTION_KEYWORDS = {
    "error",
    "fail",
    "fix",
    "bug",
    "security",
    "crash",
    "leak",
    "broken",
    "timeout",
    "denied",
    "blocked",
    "missing",
    "invalid",
    "critical",
}

class SalienceGate:
    """Three-layer attention filter: relevance → novelty → urgency."""

    def __init__(self):
        self.known_patterns: set = set()
        self.state_file = FRICTION_DIR / "salience_state.json"
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if self.state_file.exists():
            try:
                raw = safe_read_text(self.state_file)
                if raw is not None:
                    return json.loads(raw)
            except Exception:
                pass
        return {
            "thresholds": {"relevance": 0.3, "novelty": 0.2, "urgency": 0.5},
            "filtered_count": 0,
            "passed_count": 0,
            "context_pressure": 0.0,
        }

    def _save(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.state, indent=2))

    def evaluate(self, text: str, signal_type: str = "user_input", current_task: str = "") -> dict:
        """Run signal through all three gates."""

        # Adaptive thresholds
        thresholds = self.state["thresholds"].copy()
        cp = self.state.get("context_pressure", 0.0)
        if cp > 0.8:
            thresholds["relevance"] = min(0.8, thresholds["relevance"] * 2)
            thresholds["novelty"] = min(0.7, thresholds["novelty"] * 2)

        # L1: Relevance
        rel = self._score_relevance(text, signal_type, current_task)

        # L2: Novelty
        nov = self._score_novelty(text)

        # L3: Urgency
        urg = self._score_urgency(signal_type, cp)

        # Combined salience
        salience = rel * 0.4 + nov * 0.3 + urg * 0.3

        passed = (
            rel >= thresholds["relevance"]
            and nov >= thresholds["novelty"]
            and urg >= thresholds["urgency"]
        )

        if passed:
            self.state["passed_count"] += 1
        else:
            self.state["filtered_count"] += 1
        self._save()

        return {
            "passed": passed,
            "salience": round(salience, 2),
            "relevance": round(rel, 2),
            "novelty": round(nov, 2),
            "urgency": round(urg, 2),
            "action": "CONSCIOUS" if passed else "filtered",
        }

    def _score_relevance(self, text: str, signal_type: str, current_task: str) -> float:
        sig_entry: dict[str, str | float] = SIGNAL_TYPES.get(signal_type, SIGNAL_TYPES["noise"])
        base: float = float(sig_entry["base_salience"])
        text_lower = text.lower()

        # Boost: task keywords
        if current_task:
            task_words = set(re.findall(r"\b\w{3,}\b", current_task.lower()))
            signal_words = set(re.findall(r"\b\w{3,}\b", text_lower))
            overlap = task_words & signal_words
            if overlap:
                base += min(0.3, len(overlap) * 0.05)

        # Boost: actionable keywords
        if any(kw in text_lower for kw in ACTION_KEYWORDS):
            base += 0.15

        return min(1.0, max(0.0, base))

    def _score_novelty(self, text: str) -> float:
        sig = hashlib.sha256(text[:200].encode()).hexdigest()[:16]
        if sig in self.known_patterns:
            return 0.05
        return 0.8

    def _score_urgency(self, signal_type: str, context_pressure: float) -> float:
        urgency_str: str = str(SIGNAL_TYPES.get(signal_type, SIGNAL_TYPES["noise"])["urgency"])
        urgency_map = {"critical": 1.0, "high": 0.8, "normal": 0.4, "low": 0.1}
        base = urgency_map.get(urgency_str, 0.3)
        # Context pressure amplifies urgency
        if context_pressure > 0.8:
            base = min(1.0, base * 1.5)
        return base

    def mark_seen(self, text: str):
        """Mark a pattern as seen (reduce future novelty)."""
        sig = hashlib.sha256(text[:200].encode()).hexdigest()[:16]
        self.known_patterns.add(sig)

    def set_context_pressure(self, pressure: float):
        """Update context pressure (0.0-1.0). Higher = more selective."""
        self.state["context_pressure"] = max(0.0, min(1.0, pressure))
        self._save()

# ═══════════════════════════════════════════════════════════════════
# 3. ImmuneSystem — Adaptive threat defense
# Learned from: immune-system.py (L1 innate + L2 adaptive + L3 memory)
# ═══════════════════════════════════════════════════════════════════

INNATE_RULES = [
    {
        "id": "no-force-default-branch",
        "pattern": r"git\s+(push|reset).*(--force|--hard).*(main|master)",
        "severity": "critical",
        "action": "block",
        "message": "Never force-push or hard-reset the default branch.",
    },
    {
        "id": "no-skip-hooks",
        "pattern": r"--no-verify|--no-gpg-sign",
        "severity": "high",
        "action": "warn",
        "message": "Skipping git hooks. Only do this if a hook is broken.",
    },
    {
        "id": "no-secret-exposure",
        "pattern": r"(sk-[a-zA-Z0-9]{20,}|API[_-]?KEY\s*=\s*[a-zA-Z0-9]{10,})",
        "severity": "critical",
        "action": "block",
        "message": "Potential secret exposure. Never output secrets.",
    },
    {
        "id": "no-delete-git",
        "pattern": r"rm\s+.*-rf\s+.*\.git",
        "severity": "critical",
        "action": "block",
        "message": "Attempting to delete .git directory.",
    },
    {
        "id": "no-dangerous-redirect",
        "pattern": r">\s*/dev/[a-z]+\d|>\s*/etc/|>\s*/proc/",
        "severity": "high",
        "action": "warn",
        "message": "Writing to system files. Verify intentionality.",
    },
    {
        "id": "no-rm-star",
        "pattern": r"rm\s+.*-rf\s+\*|rm\s+.*-rf\s+~/",
        "severity": "critical",
        "action": "block",
        "message": "Dangerous recursive remove.",
    },
    {
        "id": "no-curl-bash",
        "pattern": r"curl\s+.*\|\s*(bash|sh|zsh)",
        "severity": "high",
        "action": "warn",
        "message": "curl|bash pattern. Inspect downloaded scripts first.",
    },
    {
        "id": "no-unsafe-python",
        "pattern": r"(eval\s*\(|exec\s*\(|__import__\s*\(.*input)",
        "severity": "high",
        "action": "warn",
        "message": "Unsafe Python execution pattern detected.",
    },
]

@dataclass
class MemoryCell:
    """A single immune memory B-cell — O(1) recall on re-exposure.

    Attributes:
        cell_id: Unique hash identifier for the threat pattern
        pattern: The original threat pattern (truncated to 300 chars)
        severity: original severity (low/medium/high/critical)
        hit_count: number of re-exposures detected
        affinity: 0.0-1.0, increases with each boost (maturation)
        amplification: 1.0-5.0x response multiplier
        response_speed: "fast" (1-2 hits) → "instant" (3+ hits)
        created: ISO timestamp of first exposure
        last_hit: ISO timestamp of most recent recall
        cleared: whether the threat was cleared (True = memory cell active)
    """
    cell_id: str = ""
    pattern: str = ""
    severity: str = "medium"
    hit_count: int = 0
    affinity: float = 0.5
    amplification: float = 1.0
    response_speed: str = "fast"
    created: str = ""
    last_hit: str = ""
    cleared: bool = True


class MemoryBCellEngine:
    """L3: Memory B-cells for instant O(1) threat recall.

    Once a threat has been cleared, a memory B-cell persists.
    On re-exposure:
      - O(1) hash lookup (no pattern scan needed)
      - Affinity maturation (more specific each recall)
      - Response amplification (up to 5x severity)
      - Cross-protection for token-similar threats
      - 90-day half-life slow decay
    """

    def __init__(self, storage_dir: Path):
        self._storage = storage_dir / "memory_cells.json"
        self._cells: dict[str, MemoryCell] = {}
        self._load()

    # ── Persistence ──

    def _load(self):
        if self._storage.exists():
            try:
                data = json.loads(safe_read_text(self._storage) or "{}")
                for cell_id, cell_data in data.get("cells", {}).items():
                    self._cells[cell_id] = MemoryCell(**cell_data)
            except Exception:
                pass

    def _save(self):
        self._storage.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "cells": {
                cid: {
                    "cell_id": c.cell_id,
                    "pattern": c.pattern,
                    "severity": c.severity,
                    "hit_count": c.hit_count,
                    "affinity": c.affinity,
                    "amplification": c.amplification,
                    "response_speed": c.response_speed,
                    "created": c.created,
                    "last_hit": c.last_hit,
                    "cleared": c.cleared,
                }
                for cid, c in self._cells.items()
            },
            "updated": datetime.now().isoformat(),
        }
        self._storage.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # ── Hashing ──

    @staticmethod
    def _hash(context: str) -> str:
        """Stable hash for exact-match O(1) lookup."""
        norm = re.sub(r'\s+', ' ', (context or "").lower().strip())[:200]
        return hashlib.sha256(norm.encode()).hexdigest()[:16]

    @staticmethod
    def _tokenize(context: str) -> set[str]:
        """Extract significant tokens for fuzzy matching."""
        return set(re.findall(r'\w{4,}', (context or "").lower()))

    # ── Core API ──

    def recall(self, context: str) -> MemoryCell | None:
        """O(1) exact hash recall — instant threat detection."""
        h = self._hash(context)
        cell = self._cells.get(h)
        if cell and cell.cleared:
            return cell
        return None

    def recall_fuzzy(self, context: str) -> list[MemoryCell]:
        """Fuzzy recall by Jaccard token overlap — cross-protection."""
        tokens = self._tokenize(context)
        if not tokens:
            return []
        scored: list[tuple[float, MemoryCell]] = []
        for cell in self._cells.values():
            if not cell.cleared:
                continue
            cell_tokens = self._tokenize(cell.pattern)
            union = tokens | cell_tokens
            if not union:
                continue
            overlap = len(tokens & cell_tokens) / len(union)
            if overlap > 0.3:
                scored.append((overlap, cell))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for _, c in scored[:5]]

    def boost(self, context: str) -> dict:
        """Boost a memory cell on re-exposure.

        Returns dict with 'cross_protected' list of related cell_ids.
        """
        h = self._hash(context)
        cell = self._cells.get(h)
        if not cell:
            # Try fuzzy match for cross-protection boost
            fuzzy = self.recall_fuzzy(context)
            if fuzzy:
                cell = fuzzy[0]
                h = cell.cell_id
        if cell:
            cell.hit_count += 1
            cell.last_hit = datetime.now().isoformat()
            cell.affinity = min(1.0, cell.affinity + 0.1)
            cell.amplification = min(5.0, 1.0 + cell.hit_count * 0.5)
            cell.response_speed = "instant" if cell.hit_count >= 3 else "fast"
            self._save()
            cross = self.recall_fuzzy(context)
            return {
                "cross_protected": [
                    c.cell_id for c in cross[:3] if c.cell_id != h
                ]
            }
        return {"cross_protected": []}

    def create_memory(
        self, pattern: str, severity: str = "medium", cleared: bool = True,
    ) -> MemoryCell:
        """Create a new memory B-cell after first threat clearance."""
        cell_id = self._hash(pattern)
        now = datetime.now().isoformat()
        cell = MemoryCell(
            cell_id=cell_id,
            pattern=pattern[:300],
            severity=severity,
            hit_count=1,
            affinity=0.5,
            amplification=1.0,
            response_speed="fast",
            created=now,
            last_hit=now,
            cleared=cleared,
        )
        self._cells[cell_id] = cell
        self._save()
        return cell

    def decay_all(self):
        """90-day half-life: prune cells not recalled in 90 days."""
        cutoff = datetime.now() - timedelta(days=90)
        to_remove = []
        for cell_id, cell in self._cells.items():
            if cell.last_hit:
                try:
                    last = datetime.fromisoformat(cell.last_hit)
                    if last < cutoff:
                        to_remove.append(cell_id)
                except Exception:
                    pass
        for cell_id in to_remove:
            del self._cells[cell_id]
        if to_remove:
            self._save()

    def stats(self) -> dict:
        return {
            "total_cells": len(self._cells),
            "ready_cells": sum(1 for c in self._cells.values() if c.cleared),
        }


class ImmuneSystem:
    """
    Adaptive threat defense: L1 innate + L2 learned vaccines + L3 memory cells.

    L1 (INNATE): Always-active pattern matching against known dangers.
    L2 (ADAPTIVE): Learned threat patterns stored as vaccines.
    L3 (MEMORY): Memory B-cells that persist after threat clearance.
        - O(1) instant recall on re-exposure
        - Affinity maturation (more specific each time)
        - Response amplification (up to 5x severity)
        - Cross-protection for similar threats
        - 90-day half-life slow decay
    """

    def __init__(self):
        self.vaccines_file = FRICTION_DIR / "vaccines.json"
        self.threat_log = FRICTION_DIR / "threat_log.jsonl"
        self.vaccines: list[dict] = []
        self._memory = None  # Lazy-loaded MemoryBCellEngine
        self._load_vaccines()

    @property
    def memory(self):
        """Lazy-load L3 memory B-cell engine."""
        if self._memory is None:
            self._memory = MemoryBCellEngine(FRICTION_DIR)
        return self._memory

    def _load_vaccines(self):
        if self.vaccines_file.exists():
            try:
                data = json.loads(safe_read_text(self.vaccines_file))
                self.vaccines = data.get("vaccines", [])
            except Exception:
                pass

    def _save_vaccines(self):
        self.vaccines_file.parent.mkdir(parents=True, exist_ok=True)
        self.vaccines_file.write_text(
            json.dumps({"vaccines": self.vaccines, "updated": datetime.now().isoformat()}, indent=2)
        )

    def innate_check(self, command: str) -> dict:
        """L1: Always-active pattern check. Returns {safe, warnings, blocks}."""
        warnings = []
        blocks = []

        for rule in INNATE_RULES:
            if re.search(rule["pattern"], command, re.IGNORECASE):
                if rule["action"] == "block":
                    blocks.append(rule)
                else:
                    warnings.append(rule)

        return {
            "safe": len(blocks) == 0,
            "warnings": warnings,
            "blocks": blocks,
        }

    def adaptive_check(self, context: str) -> list[dict]:
        """L2+L3: Check against learned patterns AND memory cells.

        Memory recall (L3) is checked FIRST — O(1) hash lookup.
        If memory cell matches, response is instant and amplified.
        Falls back to vaccine pattern matching (L2) for new patterns.
        """
        matches = []

        # ── L3: Memory cell recall (instant, O(1)) ──
        try:
            mem_cell = self.memory.recall(context)
            if mem_cell:
                # Re-exposure detected — boost the memory
                boost_result = self.memory.boost(context)
                matches.append(
                    {
                        "pattern": mem_cell.pattern[:120],
                        "fix": f"Known threat (re-exposure #{mem_cell.hit_count})",
                        "severity": mem_cell.severity,
                        "source": "memory_cell",
                        "memory_id": mem_cell.cell_id,
                        "affinity": mem_cell.affinity,
                        "amplification": mem_cell.amplification,
                        "response_speed": mem_cell.response_speed,
                        "cross_protected": boost_result.get("cross_protected", [])
                        if boost_result
                        else [],
                    }
                )
                return matches  # Memory hit — skip slower L2 scan
        except Exception:
            pass

        # ── L2: Fuzzy memory recall (cross-protection) ──
        try:
            fuzzy_matches = self.memory.recall_fuzzy(context)
            for fm in fuzzy_matches[:3]:
                if not any(m.get("memory_id") == fm.cell_id for m in matches):
                    matches.append(
                        {
                            "pattern": fm.pattern[:120],
                            "fix": "Cross-protected by memory of similar threat",
                            "severity": fm.severity,
                            "source": "cross_protection",
                            "memory_id": fm.cell_id,
                            "affinity": fm.affinity,
                            "amplification": fm.amplification * 0.4,  # partial
                            "response_speed": "cross_protected",
                        }
                    )
        except Exception:
            pass

        # ── L2: Standard vaccine pattern matching ──
        for v in self.vaccines:
            try:
                if re.search(v["pattern"], context, re.IGNORECASE):
                    matches.append(v)
            except re.error:
                pass
        return matches

    def vaccinate(
        self,
        pattern: str,
        fix: str,
        severity: str = "medium",
        source: str = "",
        cleared: bool = True,
    ) -> str:
        """L2+L3: Record a threat pattern AND create a memory B-cell.

        The vaccine is the L2 learned pattern.
        The memory B-cell (L3) persists after the vaccine and provides
        instant recall + amplification on re-exposure.
        """
        vac_id = hashlib.sha256(pattern.encode()).hexdigest()[:12]

        # Check for duplicates
        existing = [v for v in self.vaccines if v["pattern"] == pattern]
        if existing:
            existing[0]["hit_count"] += 1
            existing[0]["last_hit"] = datetime.now().isoformat()
            self._save_vaccines()
            # Also boost memory cell on re-vaccination
            try:
                self.memory.boost(pattern)
            except Exception:
                pass
            return vac_id

        self.vaccines.append(
            {
                "id": vac_id,
                "pattern": pattern,
                "fix": fix[:200],
                "severity": severity,
                "source": source,
                "created": datetime.now().isoformat(),
                "hit_count": 0,
                "last_hit": None,
            }
        )
        self._save_vaccines()

        # ── L3: Create memory B-cell for future instant recall ──
        try:
            self.memory.create_memory(
                pattern=pattern,
                severity=severity,
                cleared=cleared,
            )
        except Exception:
            pass

        return vac_id

    def log_threat(
        self, threat_type: str, detail: str, severity: str = "medium", handled: bool = True
    ):
        """Log a threat encounter."""
        entry = json.dumps(
            {
                "timestamp": datetime.now().isoformat(),
                "type": threat_type,
                "detail": detail[:500],
                "severity": severity,
                "handled": handled,
            }
        )
        with open(self.threat_log, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    def full_check(self, command: str) -> dict:
        """Run L1 + L2 + L3 check. Returns complete assessment with memory metadata.

        L3 memory cells are checked FIRST — instant O(1) recall.
        Memory decay is applied periodically to prune inactive cells.
        """
        innate = self.innate_check(command)
        adaptive = self.adaptive_check(command)

        # ── Periodic memory decay (every ~50 checks) ──
        try:
            if not hasattr(self, "_check_counter"):
                self._check_counter = 0
            self._check_counter += 1
            if self._check_counter % 50 == 0:
                self.memory.decay_all()
        except Exception:
            pass

        # Count memory-only matches (from L3, not L2 vaccines)
        memory_matches = [
            m for m in adaptive if m.get("source") in ("memory_cell", "cross_protection")
        ]
        has_memory_hit = len(memory_matches) > 0
        memory_speed = (
            memory_matches[0].get("response_speed", "unknown") if memory_matches else "none"
        )

        return {
            "safe": innate["safe"] and len(adaptive) == 0,
            "innate_warnings": innate["warnings"],
            "innate_blocks": innate["blocks"],
            "adaptive_matches": adaptive,
            "memory_hits": len(memory_matches),
            "memory_speed": memory_speed,
            "has_memory_response": has_memory_hit,
            "memory_amplification": (
                max(m.get("amplification", 1.0) for m in memory_matches) if memory_matches else 1.0
            ),
        }

# ═══════════════════════════════════════════════════════════════════
# 4. FailurePredictor — Pre-mortem risk analysis
# Learned from: failure-predictor.md (5-step pre-mortem)
# ═══════════════════════════════════════════════════════════════════

HIGH_RISK_KEYWORDS = [
    "architecture",
    "refactor",
    "migrate",
    "deploy",
    "delete",
    "security",
    "auth",
    "schema",
    "breaking",
    "从零",
    "重写",
    "数据库",
    "删除",
    "架构",
]

class FailurePredictor:
    """Pre-mortem analysis: assume failure → find causes → Go/No-Go."""

    def analyze(self, operation: str, context: dict | None = None) -> dict:
        """
        Five-step pre-mortem.

        Returns {verdict, risks, mitigations, recommendation}
        """
        risks = []

        # Step 1: Set the scene — assume failure
        scenario = f"Operation '{operation[:100]}' has FAILED."

        # Step 2: Work backwards to find causes
        causes = self._identify_risks(operation, context or {})

        # Step 3: Score each risk
        for cause in causes:
            severity_score = {"critical": 1.0, "high": 0.7, "medium": 0.4, "low": 0.1}
            risk_score = severity_score.get(cause["severity"], 0.3)
            risks.append(
                {
                    **cause,
                    "score": round(risk_score, 2),
                }
            )

        # Step 4: Mitigation strategy
        mitigations = self._suggest_mitigations(risks)

        # Step 5: Verdict
        max_risk = max((r["score"] for r in risks), default=0)
        critical_count = sum(1 for r in risks if r["severity"] == "critical")

        if critical_count >= 2:
            verdict = "No-Go"
            recommendation = "Multiple critical risks. Do not proceed without resolving."
        elif max_risk > 0.7:
            verdict = "Go-with-fixes"
            recommendation = "Address critical/high risks before proceeding."
        elif max_risk > 0.3:
            verdict = "Go-with-caution"
            recommendation = "Monitor closely. Have rollback ready."
        else:
            verdict = "Go"
            recommendation = "Proceed normally."

        return {
            "verdict": verdict,
            "scenario": scenario,
            "risks": risks,
            "mitigations": mitigations,
            "recommendation": recommendation,
            "max_risk_score": max_risk,
        }

    def should_trigger(self, operation: str) -> bool:
        """Determine if pre-mortem is needed for this operation."""
        op_lower = operation.lower()
        # Length heuristic: long operations are complex
        if len(operation) > 200:
            return True
        # Keyword heuristic
        if any(kw in op_lower for kw in HIGH_RISK_KEYWORDS):
            return True
        return False

    @staticmethod
    def _identify_risks(operation: str, context: dict) -> list[dict]:
        """Identify potential risks."""
        risks = []
        op_lower = operation.lower()

        # File modification risk
        if any(w in op_lower for w in ["write", "edit", "delete", "rm", "写", "改", "删"]):
            risks.append(
                {
                    "cause": "Irreversible file modification",
                    "severity": "medium",
                    "detail": "File changes that cannot be easily undone.",
                }
            )

        # Architecture change risk
        if any(w in op_lower for w in ["architecture", "refactor", "架构", "重构"]):
            risks.append(
                {
                    "cause": "Architecture-level change with cascading effects",
                    "severity": "high",
                    "detail": "May break assumptions across multiple modules.",
                }
            )

        # Security risk
        if any(w in op_lower for w in ["security", "auth", "password", "token", "安全", "密码"]):
            risks.append(
                {
                    "cause": "Security-sensitive modification",
                    "severity": "critical",
                    "detail": "May introduce vulnerabilities or break authentication.",
                }
            )

        # Database/migration risk
        if any(
            w in op_lower for w in ["database", "schema", "migrate", "migration", "数据库", "迁移"]
        ):
            risks.append(
                {
                    "cause": "Data loss or corruption risk",
                    "severity": "critical",
                    "detail": "Schema changes may cause data loss if not handled carefully.",
                }
            )

        # Git risk
        if any(w in op_lower for w in ["git push", "git reset", "git rebase"]):
            risks.append(
                {
                    "cause": "Git history modification",
                    "severity": "medium",
                    "detail": "Force pushes or resets affect team collaboration.",
                }
            )

        # Self-modification risk
        if "src/" in operation.lower() or "core.py" in operation.lower():
            risks.append(
                {
                    "cause": "Self-modification of engine source",
                    "severity": "high",
                    "detail": "Changes to engine core may cause cascading failures.",
                }
            )

        # No risks identified → add generic
        if not risks:
            risks.append(
                {
                    "cause": "Standard operation with moderate complexity",
                    "severity": "low",
                    "detail": "No specific high-risk patterns detected.",
                }
            )

        return risks

    @staticmethod
    def _suggest_mitigations(risks: list[dict]) -> list[str]:
        """Suggest mitigation strategies."""
        mitigations = []
        severities = {r["severity"] for r in risks}

        if "critical" in severities:
            mitigations.append("Create backup before any changes.")
            mitigations.append("Review with security-auditor subagent.")
        if "high" in severities:
            mitigations.append("Run smoke tests before and after.")
            mitigations.append("Have rollback plan ready (git revert or backup restore).")
        if "medium" in severities:
            mitigations.append("Verify changes with syntax check.")
            mitigations.append("Test in isolated environment first.")
        if "low" in severities:
            mitigations.append("Proceed with standard verification.")

        if not mitigations:
            mitigations.append("Standard safety procedures apply.")

        return mitigations

# ═══════════════════════════════════════════════════════════════════
# 5. PreCommitPipeline — Full verification before git commit
# Learned from: precommit-pipeline.md (5-stage pipeline)
# ═══════════════════════════════════════════════════════════════════

class PreCommitPipeline:
    """5-stage verification pipeline before git commit."""

    def __init__(self):
        pass

    def run(self, changed_files: list[str] | None = None) -> dict:
        """
        Run full pre-commit pipeline.

        Stages:
        1. Self-review (4 questions)
        2. Syntax check (all changed files)
        3. Reference integrity (grep for references)
        4. Cross-model review (for high-risk changes)
        5. Ready to commit
        """
        results: dict[str, Any] = {
            "stage": 0,
            "passed": True,
            "stages": {},
        }

        if not changed_files:
            # Auto-detect changed files via git
            try:
                r = subprocess.run(

                    ["git", "diff", "--name-only", "HEAD"],
                    capture_output=True,
                    text=True, encoding='utf-8', errors='replace',
                    timeout=5,
                )
                changed_files = [f.strip() for f in (r.stdout or "").split("\n") if f.strip()]
            except Exception:
                changed_files = []

        if not changed_files:
            results["stages"]["detect"] = "No changed files detected"
            return results

        # Stage 1: Self-review
        results["stages"]["1_self_review"] = self._self_review(changed_files)

        # Stage 2: Syntax check
        results["stages"]["2_syntax"] = self._syntax_check(changed_files)
        if not results["stages"]["2_syntax"]["passed"]:
            results["passed"] = False
            return results

        # Stage 3: Reference integrity
        results["stages"]["3_references"] = self._reference_check(changed_files)

        # Stage 4: Cross-model review recommendation
        results["stages"]["4_cross_review"] = self._review_recommendation(changed_files)

        # Stage 5: Ready
        results["stages"]["5_ready"] = {
            "passed": results["stages"]["2_syntax"]["passed"],
            "message": "Ready to commit"
            if results["stages"]["2_syntax"]["passed"]
            else "Fix syntax issues before commit",
        }

        results["passed"] = results["stages"]["2_syntax"]["passed"]
        results["stage"] = 5
        return results

    @staticmethod
    def _self_review(files: list[str]) -> dict:
        """4 self-review questions."""
        return {
            "passed": True,
            "questions": [
                "Read before edit?",
                "Verified after change?",
                "Checked all references?",
                "Can it be simpler?",
            ],
            "files": files,
        }

    @staticmethod
    def _syntax_check(files: list[str]) -> dict:
        """Check syntax of all changed files."""
        errors = []
        for fp in files:
            if fp.endswith(".py"):
                try:
                    r = subprocess.run(

                        ["python", "-m", "py_compile", fp],
                        capture_output=True,
                        text=True, encoding='utf-8', errors='replace',
                        timeout=10,
                    )
                    if r.returncode != 0:
                        errors.append({"file": fp, "error": (r.stderr or "")[:200]})
                except Exception as e:
                    errors.append({"file": fp, "error": str(e)})
            elif fp.endswith(".json"):
                try:
                    raw = safe_read_text(fp)
                    if raw is not None:
                        json.loads(raw)
                except json.JSONDecodeError as e:
                    errors.append({"file": fp, "error": str(e)})

        return {
            "passed": len(errors) == 0,
            "checked": len(files),
            "errors": errors,
        }

    @staticmethod
    def _reference_check(files: list[str]) -> dict:
        """Check reference integrity."""
        findings = []
        for fp in files:
            try:
                # Find defined symbols
                raw = safe_read_text(fp)
                if raw is None:
                    continue
                symbols = set(re.findall(r"(?:def|class)\s+(\w+)", raw))
                for sym in symbols:
                    try:
                        r = subprocess.run(

                            ["rg", "--no-heading", "-l", sym],
                            capture_output=True,
                            text=True, encoding='utf-8', errors='replace',
                            timeout=10,
                        )
                        refs = [line.strip() for line in (r.stdout or "").split("\n") if line.strip()]
                        if len(refs) <= 1:  # Only defined, never referenced
                            findings.append(
                                {
                                    "symbol": sym,
                                    "file": fp,
                                    "refs": len(refs),
                                    "note": "Only defined here, never referenced elsewhere (ok if private)",
                                }
                            )
                    except Exception:
                        pass
            except Exception:
                pass

        return {
            "passed": True,
            "findings": findings[:20],
        }

    @staticmethod
    def _review_recommendation(files: list[str]) -> dict:
        """Recommend cross-model review based on file content."""
        needs_review = []
        for fp in files:
            if "security" in fp.lower() or "auth" in fp.lower():
                needs_review.append({"file": fp, "reason": "Security-related"})
            elif "core.py" in fp or "evolve.py" in fp:
                needs_review.append({"file": fp, "reason": "Engine core"})

        return {
            "needs_cross_review": len(needs_review) > 0,
            "files": needs_review,
            "recommendation": (
                "Spawn adversarial-reviewer subagent"
                if needs_review
                else "Cross-model review optional"
            ),
        }

# ═══════════════════════════════════════════════════════════════════
# 6. Blackboard — Filesystem agent communication
# Filesystem-based agent communication (inbox/outbox/status pattern)
# ═══════════════════════════════════════════════════════════════════

class Blackboard:
    """Filesystem-based agent coordination board.

    Structure:
      blackboard/<agent>/inbox/task-<id>.json   — tasks to do
      blackboard/<agent>/outbox/task-<id>.json   — completed results
      blackboard/status.json                      — global status
    """

    def __init__(self):
        self.board_dir = STATE_DIR / "blackboard"
        self.board_dir.mkdir(exist_ok=True)

        # Agent directories
        self.agents = [
            "build",
            "guard",
            "memory",
            "learn",
            "plan",
            "watch",
            "review",
            "security",
        ]
        for agent in self.agents:
            inbox = self.board_dir / agent / "inbox"
            outbox = self.board_dir / agent / "outbox"
            inbox.mkdir(parents=True, exist_ok=True)
            outbox.mkdir(parents=True, exist_ok=True)

    def dispatch(
        self, agent: str, task_id: str, description: str, prompt: str, priority: str = "medium"
    ) -> str:
        """Dispatch a task to an agent's inbox."""
        if agent not in self.agents:
            return f"ERROR: Unknown agent '{agent}'. Known: {self.agents}"

        task_file = self.board_dir / agent / "inbox" / f"task-{task_id}.json"
        task = {
            "id": task_id,
            "dispatched": datetime.now().isoformat(),
            "priority": priority,
            "description": description[:200],
            "prompt": prompt[:2000],
            "status": "pending",
        }
        task_file.write_text(json.dumps(task, indent=2))
        self._update_status(agent, task_id, "dispatched")
        return str(task_file)

    def collect(self, agent: str, task_id: str) -> dict:
        """Read an agent's completed task result."""
        result_file = self.board_dir / agent / "outbox" / f"task-{task_id}.json"
        if not result_file.exists():
            return {"error": f"No result for task {task_id} from {agent}"}
        try:
            raw = safe_read_text(result_file)
            if raw is not None:
                return json.loads(raw)
            return {"error": f"Cannot read result for task {task_id} from {agent}"}
        except Exception as e:
            return {"error": str(e)}

    def mark_complete(self, agent: str, task_id: str, result: str, success: bool = True):
        """Write a task result to an agent's outbox."""
        result_file = self.board_dir / agent / "outbox" / f"task-{task_id}.json"
        entry = {
            "id": task_id,
            "agent": agent,
            "completed": datetime.now().isoformat(),
            "success": success,
            "result": result[:3000],
        }
        result_file.write_text(json.dumps(entry, indent=2))
        self._update_status(agent, task_id, "completed" if success else "failed")

    def get_pending(self, agent: str) -> list[dict]:
        """Get pending tasks for an agent."""
        inbox = self.board_dir / agent / "inbox"
        if not inbox.exists():
            return []
        tasks = []
        for tf in sorted(inbox.glob("task-*.json")):
            try:
                raw = safe_read_text(tf)
                if raw is None:
                    continue
                data = json.loads(raw)
                if data.get("status") == "pending":
                    tasks.append(data)
            except Exception:
                pass
        return tasks

    def get_all_pending(self) -> dict[str, list[dict]]:
        """Get all pending tasks across all agents."""
        all_tasks = {}
        for agent in self.agents:
            pending = self.get_pending(agent)
            if pending:
                all_tasks[agent] = pending
        return all_tasks

    def _update_status(self, agent: str, task_id: str, status: str):
        """Update global blackboard status."""
        status_file = self.board_dir / "status.json"
        current = {}
        if status_file.exists():
            try:
                raw = safe_read_text(status_file)
                if raw is not None:
                    current = json.loads(raw)
            except Exception:
                pass

        current[task_id] = {
            "agent": agent,
            "status": status,
            "updated": datetime.now().isoformat(),
        }
        status_file.write_text(json.dumps(current, indent=2))

    @property
    def summary(self) -> str:
        """Human-readable board summary."""
        pending = self.get_all_pending()
        if not pending:
            return "Blackboard: empty — no pending tasks."
        parts = ["Blackboard:"]
        for agent, tasks in pending.items():
            parts.append(f"  {agent}: {len(tasks)} pending")
        return "\n".join(parts)

"""
brain.py — Built-in brain system (Ralph's native cognitive layer).

Emotion detection, interoception, neuromodulation, intuition, error patterns,
intrinsic motivation (curiosity, competence, autonomy, relatedness, purpose).
NOT prompts. CODE that runs alongside the engine.
"""

import ast as _ast
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from src.engine.config import STATE_DIR, safe_read_text

# ═══ Emotion Patterns ═══
# Grouped by language so \b (word boundary) is used only for ASCII patterns.
# CJK patterns are matched without \b (word boundary has no meaning in CJK).
EMOTION_PATTERNS = {
    "URGENT": {
        "ascii": ["urgent", "asap", "ASAP"],
        "cjk": ["緊急", "立刻", "馬上", "快", "赶快", "火速"],
    },
    "CONFUSED": {
        "ascii": ["confused", "don'?t understand", "why", "what'?s going on"],
        "cjk": ["為甚麼", "為什麼", "不懂", "不明白", "不理解", "混亂", "搞混"],
    },
    "FRUSTRATED": {
        "ascii": ["frustrated", "again", "still broken", "not working", "keeps failing"],
        "cjk": ["又", "還是", "再", "還沒", "又來", "老是", "總是", "怎麼又"],
    },
    "CURIOUS": {
        "ascii": ["what if", "could we", "explore", "interesting", "how does"],
        "cjk": ["探索", "試試", "能不能", "也許", "有沒有可能"],
    },
    "CONFIDENT": {
        "ascii": ["just do it", "i'?m sure", "go ahead", "do it"],
        "cjk": ["確定", "直接", "就這麼做", "肯定", "沒問題"],
    },
    "TIRED": {
        "ascii": ["i'?m tired", "whatever", "not now", "too much"],
        "cjk": ["算了", "隨便", "累了", "不想", "就好"],
    },
}


def _is_cjk(c: str) -> bool:
    """Check if a character is in the CJK Unicode range."""
    cp = ord(c)
    return (
        0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0x3400 <= cp <= 0x4DBF  # CJK Unified Ideographs Extension A
        or 0x20000 <= cp <= 0x2A6DF  # Extension B
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility
        or 0x3000 <= cp <= 0x303F  # CJK Symbols
        or 0xFF00 <= cp <= 0xFFEF  # Halfwidth/Fullwidth
        or 0xFE30 <= cp <= 0xFE4F
    )  # CJK Compatibility Forms


def detect_emotion(text: str) -> str:
    """Detect user emotion from input text.

    Uses \b for ASCII patterns (word boundary works).
    Uses plain substring search for CJK (word boundary has no meaning in CJK).
    """
    scores: defaultdict[str, float] = defaultdict(float)
    text_lower = text.lower()

    for emotion, groups in EMOTION_PATTERNS.items():
        # ASCII patterns: use \b word boundary
        for p in groups.get("ascii", []):
            try:
                if re.search(r"\b" + re.escape(p) + r"\b", text_lower):
                    scores[emotion] += 1.0
            except re.error:
                if p in text_lower:
                    scores[emotion] += 0.8

        # CJK patterns: plain substring match (no \b)
        for p in groups.get("cjk", []):
            if p in text:
                scores[emotion] += 1.0

    if not scores:
        return "FLOW"
    return max(scores, key=lambda k: scores[k])


# ═══ Emotion Modulation ═══
EMOTION_MODULATION = {
    "CONFIDENT": "intuition_up, verify_down, concise_output",
    "CONFUSED": "auto_learn_up, double_review_up, ask_clarifying",
    "URGENT": "chain_compressed, skip_exploration, concise_output",
    "CURIOUS": "exploration_up, divergent_engine_up",
    "FRUSTRATED": "intuition_disabled, failure_predict_full, root_cause_deep",
    "FLOW": "heartbeat_reduced, efficiency_priority, minimal_output",
    "TIRED": "delegation_up, chain_compressed, suggest_rest",
}


class Interoception:
    """Monitors internal engine state: stress, focus, energy, attention."""

    def __init__(self):
        self.stress_level: float = 0.0
        self.focus_level: float = 1.0
        self.energy_level: float = 1.0
        self.attention_span: int = 30
        self._event_log: list = []
        self._start_time = datetime.now()

    def record_event(self, event_type: str, detail: str):
        """Record an internal event."""
        self._event_log.append(
            {"ts": datetime.now().isoformat(), "type": event_type, "detail": detail}
        )
        # Keep last 100
        self._event_log = self._event_log[-100:]

        # Update stress based on errors (clamped to [0.0, 1.0])
        if event_type == "error":
            self.stress_level = min(1.0, self.stress_level + 0.1)
        elif event_type == "success":
            self.stress_level = max(0.0, self.stress_level - 0.05)

        # Update energy based on session duration
        elapsed = (datetime.now() - self._start_time).total_seconds() / 3600
        self.energy_level = max(0.1, 1.0 - elapsed * 0.05)

    @property
    def state(self) -> dict:
        return {
            "stress": round(self.stress_level, 2),
            "focus": round(self.focus_level, 2),
            "energy": round(self.energy_level, 2),
            "attention_span": self.attention_span,
            "events": len(self._event_log),
        }


class ErrorDB:
    """Knowledge base of past errors and their fixes."""

    def __init__(self):
        self._db_file = STATE_DIR / "error_db.json"
        self._errors: list = []
        self._load()

    def _load(self):
        if self._db_file.exists():
            try:
                self._errors = json.loads(safe_read_text(self._db_file))
            except Exception:
                pass

    def save(self):
        self._db_file.write_text(json.dumps(self._errors[-500:], indent=2), encoding="utf-8")

    def add(self, error_type: str, message: str, fix: str = ""):
        """Record an error and its fix."""
        entry = {
            "type": error_type,
            "message": message[:300],
            "fix": fix[:300],
            "count": 1,
            "first_seen": datetime.now().isoformat(),
            "last_seen": datetime.now().isoformat(),
        }

        # Check for duplicates
        for e in self._errors:
            if e["message"][:80] == message[:80]:
                e["count"] += 1
                e["last_seen"] = datetime.now().isoformat()
                if fix:
                    e["fix"] = fix
                self.save()
                return

        self._errors.append(entry)
        self.save()

    def lookup(self, error_msg: str) -> list[dict]:
        """Look up known fixes for an error."""
        matches = []
        for e in self._errors:
            if error_msg[:40] in e["message"]:
                matches.append(e)
        return matches

    def get_recurring(self, min_count: int = 3) -> list[dict]:
        """Get errors that recur frequently."""
        return [e for e in self._errors if e["count"] >= min_count]


# ═══════════════════════════════════════════════════════════════════
# Intrinsic Motivation — the "why" behind autonomous behavior
# ═══════════════════════════════════════════════════════════════════

MOTIVATION_DIR = STATE_DIR / "motivation"
MOTIVATION_DIR.mkdir(exist_ok=True)

# Domain labels for competence tracking
COMPETENCE_DOMAINS = [
    "python_syntax",  # fixing syntax errors
    "refactoring",  # restructuring code
    "debugging",  # root-cause analysis
    "testing",  # writing/running tests
    "code_search",  # grep/glob/structural search
    "git_operations",  # version control
    "code_generation",  # creating new code from scratch
    "architecture",  # system design decisions
    "documentation",  # reading/understanding docs
    "polyglot",  # working across languages
    "security",  # security auditing
    "performance",  # optimization
    "error_recovery",  # self-healing from mistakes
    "knowledge_graph",  # building/maintaining KG
]


class IntrinsicMotivation:
    """
    Intrinsic motivation — the "why" behind autonomous behavior.

    Five drives (Self-Determination Theory + Oudeyer/Kaplan curiosity research):
    1. CURIOSITY    — novelty-seeking, information gap detection
    2. COMPETENCE   — mastery drive, skill improvement tracking
    3. AUTONOMY     — self-directed action preference
    4. RELATEDNESS  — connection-making, pattern integration
    5. PURPOSE      — goal alignment, meaningful progress

    Drive vector modulates behavior:
    - High curiosity → explore unfamiliar code, suggest improvements
    - High competence → take on harder tasks, fewer verifications needed
    - High autonomy → suggest self-initiated actions, proactive mode
    - High relatedness → cross-module analysis, KG enrichment
    - High purpose → focus mode, reduce exploration noise

    Persisted to ~/.ralph/motivation/ — survives sessions.
    """

    def __init__(self):
        self._state_file = MOTIVATION_DIR / "state.json"
        self._novelty_file = MOTIVATION_DIR / "novelty_hashes.json"

        # ── Five drive values (0.0–1.0) ──
        self.curiosity: float = 0.5
        self.competence: float = 0.5
        self.autonomy: float = 0.3
        self.relatedness: float = 0.4
        self.purpose: float = 0.0

        # ── Competence per domain ──
        self._domain_competence: dict[str, dict] = {
            d: {"score": 0.5, "attempts": 0, "successes": 0} for d in COMPETENCE_DOMAINS
        }

        # ── Novelty tracking (fuzzy hash of seen content) ──
        self._novelty_hashes: set[str] = set()
        self._novelty_window: list[str] = []  # recent hashes for decay

        # ── Session-level counters ──
        self._discoveries: int = 0  # novel things found this session
        self._improvements: int = 0  # self-initiated improvements
        self._connections_made: int = 0  # cross-module connections
        self._goals_completed: int = 0  # user goals fulfilled

        # ── Purpose anchor: the current task ──
        self._current_goal: str = ""
        self._goal_progress: float = 0.0  # 0.0–1.0

        # ── State tracking ──
        self._last_coverage: float = -1.0  # track exploration progress

        # ── Decay timer ──
        self._last_update: datetime = datetime.now()
        self._session_start: datetime = datetime.now()

        # ── Lazy child: CompetenceMastery (wired on first use) ──
        self._mastery = None

        # ── Lazy child: ConnectionEngine (wired on first use) ──
        self._connections = None

        # ── Lazy child: AutonomyEngine (wired on first use) ──
        self._autonomy_engine = None

        # ── Lazy child: ProactiveCheckin (wired on first use) ──
        self._checkin = None

        # ── Shared ExplorationMap (auto-created, overridable from outside) ──
        self._exploration = None

        self._load()

    @property
    def exploration(self) -> "ExplorationMap":
        """Shared exploration map. Auto-creates if not provided."""
        if self._exploration is None:
            self._exploration = ExplorationMap()
        return self._exploration

    @exploration.setter
    def exploration(self, em: "ExplorationMap"):
        self._exploration = em

    @property
    def mastery(self) -> "CompetenceMastery":
        if self._mastery is None:
            self._mastery = CompetenceMastery(motivation=self)
        return self._mastery

    @property
    def connections(self) -> "ConnectionEngine":
        if self._connections is None:
            self._connections = ConnectionEngine(exploration_map=self.exploration)
        return self._connections

    @property
    def autonomy_engine(self) -> "AutonomyEngine":
        if self._autonomy_engine is None:
            self._autonomy_engine = AutonomyEngine(motivation=self)
        return self._autonomy_engine

    # ═══ Persistence ═══

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self.curiosity = d.get("curiosity", 0.5)
                self.competence = d.get("competence", 0.5)
                self.autonomy = d.get("autonomy", 0.3)
                self.relatedness = d.get("relatedness", 0.4)
                self.purpose = d.get("purpose", 0.0)
                self._domain_competence = d.get("domains", self._domain_competence)
                self._discoveries = d.get("discoveries", 0)
                self._improvements = d.get("improvements", 0)
                self._connections_made = d.get("connections_made", 0)
                self._goals_completed = d.get("goals_completed", 0)
            except Exception:
                pass
        if self._novelty_file.exists():
            try:
                d = json.loads(safe_read_text(self._novelty_file))
                self._novelty_hashes = set(d.get("hashes", []))
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "curiosity": self.curiosity,
                    "competence": self.competence,
                    "autonomy": self.autonomy,
                    "relatedness": self.relatedness,
                    "purpose": self.purpose,
                    "domains": self._domain_competence,
                    "discoveries": self._discoveries,
                    "improvements": self._improvements,
                    "connections_made": self._connections_made,
                    "goals_completed": self._goals_completed,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )
        # Novelty hashes: keep last 2000
        hashes_list = list(self._novelty_hashes)[-2000:]
        self._novelty_file.write_text(
            json.dumps(
                {
                    "hashes": hashes_list,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    # ═══ Novelty Detection ═══

    @staticmethod
    def _fingerprint(content: str) -> str:
        """Create a locality-sensitive hash of content.
        Uses trigram sampling for fuzzy matching — similar but not
        identical content will produce nearby hashes.
        """
        if not content:
            return ""
        # Normalize
        norm = re.sub(r"\s+", " ", content.lower().strip())[:500]
        # Extract trigrams at stride 10 for speed
        trigrams = [norm[i : i + 3] for i in range(0, len(norm) - 2, 10)]
        if not trigrams:
            return hashlib.md5(norm.encode()).hexdigest()[:12]
        # Hash the joined trigrams
        return hashlib.md5("|".join(trigrams[:30]).encode()).hexdigest()[:12]

    def is_novel(self, content: str) -> bool:
        """Check if content is novel (not seen before or similar)."""
        fp = self._fingerprint(content)
        if not fp:
            return False
        if fp in self._novelty_hashes:
            return False
        # Mark as seen
        self._novelty_hashes.add(fp)
        self._novelty_window.append(fp)
        if len(self._novelty_window) > 500:
            self._novelty_window = self._novelty_window[-300:]
        return True

    def novelty_ratio(self, recent_n: int = 10) -> float:
        """What fraction of recent items were novel? 1.0 = all new, 0.0 = all familiar."""
        if not self._novelty_window:
            return 0.5
        window = self._novelty_window[-recent_n:]
        # Count unique (proxy for novelty density)
        return len(set(window)) / max(len(window), 1)

    # ═══ Drive Modulation ═══

    def tick(self, interoception_state: dict | None = None):
        """Called periodically (each turn or every N turns).
        Decays/boosts drives based on time and internal state.
        """
        now = datetime.now()
        elapsed_hours = (now - self._last_update).total_seconds() / 3600.0
        self._last_update = now

        # ── Curiosity: decays slowly, boosted by novelty ──
        # Base decay: 5% per hour (idle agent loses curiosity)
        self.curiosity = max(0.1, self.curiosity - elapsed_hours * 0.05)
        # Boost from recent discoveries
        discovery_boost = min(0.3, self._discoveries * 0.05)
        self.curiosity = min(1.0, self.curiosity + discovery_boost)
        # Novelty-driven boost
        nratio = self.novelty_ratio()
        if nratio > 0.6:
            self.curiosity = min(1.0, self.curiosity + 0.05)
        # Exploration-driven boost: coverage increasing = curiosity rewarded
        try:
            current_coverage = self.exploration.exploration_coverage()
            if self._last_coverage < 0:
                self._last_coverage = current_coverage
            elif current_coverage > self._last_coverage + 0.005:
                self.curiosity = min(1.0, self.curiosity + 0.03)
                self._discoveries += 1
            self._last_coverage = current_coverage
        except Exception:
            pass

        # ── Competence: rises with successes, decays very slowly ──
        self.competence = max(0.1, self.competence - elapsed_hours * 0.01)
        # Global competence is weighted average of domain scores
        if any(d["attempts"] > 0 for d in self._domain_competence.values()):
            domain_avg = sum(
                d["score"] for d in self._domain_competence.values() if d["attempts"] > 0
            ) / max(1, sum(1 for d in self._domain_competence.values() if d["attempts"] > 0))
            # Mix: 70% domain average, 30% existing
            self.competence = self.competence * 0.3 + domain_avg * 0.7

        # ── Autonomy: rises with successful self-initiated actions ──
        self.autonomy = max(0.1, self.autonomy - elapsed_hours * 0.02)
        # Boost from self-initiated improvements
        self.autonomy = min(1.0, self.autonomy + self._improvements * 0.1)
        # If competence is high, autonomy follows
        if self.competence > 0.7:
            self.autonomy = min(1.0, self.autonomy + 0.03)

        # ── Relatedness: rises with connections made ──
        self.relatedness = max(0.1, self.relatedness - elapsed_hours * 0.03)
        self.relatedness = min(1.0, self.relatedness + self._connections_made * 0.05)

        # ── Auto-trigger connection analysis when relatedness is high ──
        if self.relatedness > 0.45:
            try:
                conn = self.connections  # lazy-create ConnectionEngine
                conn._exploration = self.exploration
                last = conn._last_analysis
                if last is None or (now - last).total_seconds() > 600:
                    conn.analyze(self.exploration)
                    if conn._aha_moments:
                        # Aha! excitement boosts relatedness further
                        self.relatedness = min(1.0, self.relatedness + 0.02)
                        self._connections_made += 1
            except Exception:
                pass

        # ── Purpose: anchored to current goal ──
        # If no goal, purpose drifts toward 0
        if not self._current_goal:
            self.purpose = max(0.0, self.purpose - elapsed_hours * 0.1)
        # Purpose boosted by goal completion
        self.purpose = min(1.0, self.purpose + self._goals_completed * 0.15)

        # ── Interoception modulation ──
        if interoception_state:
            stress = interoception_state.get("stress", 0.0)
            energy = interoception_state.get("energy", 1.0)
            # High stress → suppress curiosity, boost purpose (tunnel vision)
            if stress > 0.6:
                self.curiosity = max(0.1, self.curiosity - 0.1)
                self.purpose = min(1.0, self.purpose + 0.05)
            # Low energy → suppress autonomy (delegate more)
            if energy < 0.4:
                self.autonomy = max(0.1, self.autonomy - 0.05)

        # ── Auto-trigger autonomy radar when drive is active ──
        if self.autonomy > 0.4:
            try:
                auto = self.autonomy_engine  # lazy-create
                radar_last: datetime | None = auto._last_radar_scan
                if radar_last is None or (now - radar_last).total_seconds() > 300:
                    em = self.exploration
                    ctx = {
                        "unexplored_files": list(em._files.keys()),
                        "exploration_queue": em.exploration_queue(5),
                        "large_files": [
                            f for f, d in em._files.items() if d.get("size_lines", 0) > 300
                        ][:10],
                    }
                    # Observe recent errors
                    error_db = getattr(self, "error_db", None)
                    if error_db is not None:
                        try:
                            for e in error_db._errors[-5:]:
                                auto.observe(
                                    "error", e["message"][:150], source="error_db", score=0.6
                                )
                        except Exception:
                            pass
                    auto.radar_scan(ctx)
            except Exception:
                pass

        self.save()

    # ═══ Event Recording ═══

    def record_discovery(self, description: str, domain: str = ""):
        """Record that the agent discovered something new."""
        self._discoveries += 1
        self.curiosity = min(1.0, self.curiosity + 0.02)
        if domain and domain in self._domain_competence:
            self._domain_competence[domain]["attempts"] += 1
        self.save()

    def record_improvement(self, description: str):
        """Record a self-initiated improvement."""
        self._improvements += 1
        self.autonomy = min(1.0, self.autonomy + 0.05)
        self.save()

    def record_connection(self, source: str, target: str):
        """Record a cross-module connection discovered."""
        self._connections_made += 1
        self.relatedness = min(1.0, self.relatedness + 0.03)
        self.save()

    def record_goal_completed(self, goal: str):
        """Record completion of a user goal."""
        self._goals_completed += 1
        self.purpose = min(1.0, self.purpose + 0.1)
        self._current_goal = ""
        self._goal_progress = 0.0
        self.save()

    def set_goal(self, goal: str):
        """Set the current goal anchor."""
        self._current_goal = goal[:200]
        self._goal_progress = 0.0
        self.purpose = max(self.purpose, 0.3)  # Minimum purpose when goal exists
        self.save()

    def update_progress(self, progress: float):
        """Update goal progress 0.0–1.0."""
        self._goal_progress = max(0.0, min(1.0, progress))
        self.purpose = max(self.purpose, self._goal_progress * 0.8)

    # ═══ Competence Tracking ═══

    def record_outcome(self, domain: str, success: bool):
        """Record a success/failure in a competence domain.
        Uses exponential moving average for smooth score updates.
        """
        if domain not in self._domain_competence:
            return
        d = self._domain_competence[domain]
        d["attempts"] += 1
        if success:
            d["successes"] += 1
        # EMA: new_score = old * 0.85 + outcome * 0.15
        outcome = 1.0 if success else 0.0
        d["score"] = d["score"] * 0.85 + outcome * 0.15

        # Cascade to CompetenceMastery for detailed tracking
        if self._mastery is not None:
            self._mastery.record_outcome(domain, success)

        self.save()

    def domain_competence(self, domain: str) -> float:
        """Get competence score for a specific domain."""
        d = self._domain_competence.get(domain, {})
        return d.get("score", 0.5)

    def weakest_domains(self, top_n: int = 3) -> list[tuple[str, float]]:
        """Return domains with lowest competence scores."""
        ranked = sorted(
            [(k, v["score"]) for k, v in self._domain_competence.items()],
            key=lambda x: x[1],
        )
        return ranked[:top_n]

    def strongest_domains(self, top_n: int = 3) -> list[tuple[str, float]]:
        """Return domains with highest competence scores."""
        ranked = sorted(
            [(k, v["score"]) for k, v in self._domain_competence.items()],
            key=lambda x: -x[1],
        )
        return ranked[:top_n]

    # ═══ Drive Vector ═══

    @property
    def drive_vector(self) -> dict:
        """Current five-dimensional drive vector."""
        return {
            "curiosity": round(self.curiosity, 2),
            "competence": round(self.competence, 2),
            "autonomy": round(self.autonomy, 2),
            "relatedness": round(self.relatedness, 2),
            "purpose": round(self.purpose, 2),
        }

    @property
    def dominant_drive(self) -> str:
        """Which drive is currently strongest?"""
        dv = self.drive_vector
        return max(dv, key=lambda k: dv[k])

    @property
    def behavior_mode(self) -> str:
        """Derive a behavior mode from the drive vector.
        The engine can use this to bias tool selection and exploration depth.
        """
        dv = self.drive_vector

        if dv["purpose"] > 0.7 and dv["competence"] > 0.6:
            return "FOCUSED_EXECUTE"  # Locked in, high skill → execute efficiently
        if dv["curiosity"] > 0.7 and dv["autonomy"] > 0.5:
            return "EXPLORE"  # Novel environment → explore broadly
        if dv["curiosity"] > 0.6:
            return "INVESTIGATE"  # Something interesting → dig deeper
        if dv["competence"] < 0.3:
            return "LEARN"  # Low skill → seek understanding, be cautious
        if dv["autonomy"] > 0.7:
            return "PROACTIVE"  # High autonomy → suggest improvements
        if dv["relatedness"] > 0.6:
            return "CONNECT"  # Pattern-matching mode → link modules
        if dv["purpose"] < 0.2 and dv["curiosity"] < 0.3:
            return "IDLE"  # Low drives across the board
        return "BALANCED"

    def explore_vs_exploit(self) -> float:
        """Return a ratio: 1.0 = pure explore, 0.0 = pure exploit.
        Used to decide whether to do extra research or just execute.
        """
        explore = self.curiosity * 0.5 + self.autonomy * 0.3 + (1.0 - self.purpose) * 0.2
        return max(0.0, min(1.0, explore))

    # ═══ Context Injection ═══

    def context_injection(self) -> str:
        """Generate a motivation-aware context string for the LLM.

        Returns empty string if nothing significant changed since last call.
        This prevents token waste from repetitive context injection.
        """
        dv = self.drive_vector
        mode = self.behavior_mode

        # ── Cache: skip if unchanged ──
        h = f"{mode}|{dv['curiosity']:.1f}|{dv['competence']:.1f}|{dv['autonomy']:.1f}|{dv['relatedness']:.1f}|{dv['purpose']:.1f}"
        if h == getattr(self, "_last_ctx_hash", ""):
            return ""
        self._last_ctx_hash = h

        parts = []
        parts.append(
            f"[motivation] {mode} C={dv['curiosity']:.2f} M={dv['competence']:.2f} A={dv['autonomy']:.2f} R={dv['relatedness']:.2f} G={dv['purpose']:.2f}"
        )

        # Always include domain competence for calibrated confidence
        strongest = self.strongest_domains(3)
        weakest = self.weakest_domains(2)
        if strongest or weakest:
            s_str = ", ".join(f"{d}" for d, _ in strongest[:3])
            w_str = ", ".join(f"{d}" for d, _ in weakest[:2])
            parts.append(f"[motivation:competence] Strong: {s_str}. Developing: {w_str}.")

        # Cascade: include mastery context if available
        try:
            mastery_ctx = self.mastery.context_injection()
            if mastery_ctx:
                parts.append(mastery_ctx)
        except Exception:
            pass

        # Cascade: include connection context if available
        try:
            conn_ctx = self.connections.context_injection()
            if conn_ctx:
                parts.append(conn_ctx)
        except Exception:
            pass

        # Cascade: include autonomy context if available
        try:
            auto_ctx = self.autonomy_engine.context_injection()
            if auto_ctx:
                parts.append(auto_ctx)
        except Exception:
            pass

        return "\n".join(parts) if parts else ""

    def summary(self) -> str:
        """Human-readable summary for /motivation command."""
        dv = self.drive_vector
        mode = self.behavior_mode
        strongest = self.strongest_domains(3)
        weakest = self.weakest_domains(2)

        lines = [
            f"  Mode: {mode}",
            f"  Drives: curiosity={dv['curiosity']:.2f} competence={dv['competence']:.2f} "
            f"autonomy={dv['autonomy']:.2f} relatedness={dv['relatedness']:.2f} "
            f"purpose={dv['purpose']:.2f}",
            f"  E/E ratio: {self.explore_vs_exploit():.2f} (1=explore, 0=exploit)",
            f"  Discoveries: {self._discoveries} | Improvements: {self._improvements}",
            f"  Connections: {self._connections_made} | Goals done: {self._goals_completed}",
            f"  Strong: {', '.join(f'{d}({s:.0%})' for d, s in strongest)}",
            f"  Developing: {', '.join(f'{d}({s:.0%})' for d, s in weakest)}",
        ]
        if self._current_goal:
            lines.append(f"  Current goal: {self._current_goal[:80]} ({self._goal_progress:.0%})")
        return "\n".join(lines)

    def reset(self):
        """Reset all drives to baseline."""
        self.curiosity = 0.5
        self.competence = 0.5
        self.autonomy = 0.3
        self.relatedness = 0.4
        self.purpose = 0.0
        self._discoveries = 0
        self._improvements = 0
        self._connections_made = 0
        self._goals_completed = 0
        self._current_goal = ""
        self._goal_progress = 0.0
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Exploration Map — project-level "what I know" vs "what I don't"
# ═══════════════════════════════════════════════════════════════════

CURIOSITY_DIR = STATE_DIR / "curiosity"
CURIOSITY_DIR.mkdir(exist_ok=True)

# Depth levels for file exploration
DEPTH_NEVER = 0  # never touched
DEPTH_GLANCED = 1  # name seen in glob/listing but not opened
DEPTH_SCANNED = 2  # read partially (first 100 lines)
DEPTH_READ = 3  # read entire file
DEPTH_UNDERSTOOD = 4  # read + cross-referenced + KG nodes built

# Importance heuristics — regex pattern → base importance score
IMPORTANCE_PATTERNS = [
    (r"^src/engine/core\.py$", 1.0),
    (r"^src/engine/brain\.py$", 0.95),
    (r"^src/ralph\.py$", 0.92),
    (r"^src/engine/config\.py$", 0.90),
    (r"^src/enforce/.*\.py$", 0.88),
    (r"^src/engine/enforce/.*\.py$", 0.85),
    (r"^src/tools/.*\.py$", 0.80),
    (r"^src/engine/knowledge\.py$", 0.82),
    (r"^src/engine/evolve\.py$", 0.80),
    (r"^src/engine/friction\.py$", 0.78),
    (r"^src/engine/matrix\.py$", 0.75),
    (r"^src/engine/storm\.py$", 0.72),
]


class ExplorationMap:
    """
    Project-level exploration map — the engine's "mental model" of what
    it has and hasn't explored.

    This is the foundation of curiosity-driven behavior:
    - Knows which files exist (from scan)
    - Knows which files have been read and how deeply
    - Detects information gaps: "this file imports X, but I haven't read X yet"
    - Generates prioritized exploration queue
    - Updates curiosity drive based on how much unknown territory remains

    Persisted to ~/.ralph/curiosity/exploration_map.json
    """

    def __init__(self, project_root=None):
        from src.engine.config import PROJECT_ROOT as _root

        self._root = project_root or _root
        self._map_file = CURIOSITY_DIR / "exploration_map.json"
        self._gap_file = CURIOSITY_DIR / "info_gaps.json"

        # ── Per-file exploration state ──
        # { "src/engine/brain.py": {"depth": 3, "last_read": "...", "read_count": 5, ...} }
        self._files: dict[str, dict] = {}

        # ── Directory summaries ──
        self._dirs: dict[str, dict] = {}

        # ── Information gaps ──
        self._gaps: list[dict] = []

        # ── Stats ──
        self._total_files: int = 0
        self._explored_files: int = 0
        self._last_scan = None

        # ── Multi-instance sync ──
        self._dirty: bool = False
        self._last_saved: datetime | None = None

        self._load()
        if not self._files:
            self.scan()

    # ═══ Persistence ═══

    def _load(self):
        if self._map_file.exists():
            try:
                d = json.loads(safe_read_text(self._map_file))
                self._files = d.get("files", {})
                self._dirs = d.get("dirs", {})
                self._total_files = d.get("total_files", 0)
                self._explored_files = d.get("explored_files", 0)
                ts = d.get("last_scan", "")
                self._last_scan = datetime.fromisoformat(ts) if ts else None
            except Exception:
                pass
        if self._gap_file.exists():
            try:
                d = json.loads(safe_read_text(self._gap_file))
                self._gaps = d.get("gaps", [])
            except Exception:
                pass

    def save(self):
        self._map_file.write_text(
            json.dumps(
                {
                    "files": self._files,
                    "dirs": self._dirs,
                    "total_files": self._total_files,
                    "explored_files": self._explored_files,
                    "last_scan": datetime.now().isoformat(),
                },
                indent=2,
            )
        )
        self._gap_file.write_text(
            json.dumps(
                {
                    "gaps": self._gaps[-200:],
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )
        self._dirty = False
        self._last_saved = datetime.now()

    def _ensure_fresh(self):
        """Reload from disk if another instance has modified the map file."""
        if not self._map_file.exists():
            return
        try:
            mtime = datetime.fromtimestamp(self._map_file.stat().st_mtime)
            if self._last_saved is None:
                self._load()
            elif mtime > self._last_saved:
                self._load()
        except Exception:
            pass

    # ═══ Scanning ═══

    def scan(self) -> int:
        """Scan project for all source files. Returns count of new files found."""
        new_count = 0
        seen_dirs = {}

        for fp in self._root.glob("**/*.py"):
            if "__pycache__" in str(fp) or ".ralph" in str(fp):
                continue
            try:
                rel = str(fp.relative_to(self._root)).replace("\\", "/")
            except ValueError:
                rel = str(fp)

            if rel not in self._files:
                self._files[rel] = {
                    "depth": DEPTH_NEVER,
                    "last_read": None,
                    "read_count": 0,
                    "size_lines": 0,
                    "has_classes": False,
                    "has_functions": False,
                    "imports": [],
                    "importance": self._calc_importance(rel, ""),
                }
                new_count += 1

            # Track directory
            dname = str(Path(rel).parent) if "/" in rel else "."
            if dname not in seen_dirs:
                seen_dirs[dname] = {"total": 0, "explored": 0}
            seen_dirs[dname]["total"] += 1
            if self._files[rel]["depth"] >= DEPTH_SCANNED:
                seen_dirs[dname]["explored"] += 1

        self._dirs = seen_dirs
        self._total_files = len(self._files)
        self._explored_files = sum(1 for f in self._files.values() if f["depth"] >= DEPTH_SCANNED)
        self._last_scan = datetime.now()
        self.save()
        return new_count

    @staticmethod
    def _calc_importance(rel_path: str, content: str) -> float:
        """Heuristic importance score for a file."""
        score = 0.0
        for pattern, weight in IMPORTANCE_PATTERNS:
            try:
                if re.search(pattern, rel_path):
                    score = max(score, weight)
                if content and re.search(pattern, content):
                    score = max(score, weight * 0.7)
            except re.error:
                pass
        if content:
            lines = content.count("\n")
            if 50 < lines < 800:
                score = min(1.0, score + 0.05)
            elif lines >= 800:
                score -= 0.05
        return max(0.05, min(1.0, score))

    # ═══ Recording Exploration ═══

    def mark_read(self, filepath: str, depth: int = DEPTH_READ, content: str = ""):
        """Mark a file as having been read to a certain depth."""
        try:
            rel = str(Path(filepath).relative_to(self._root)).replace("\\", "/")
        except ValueError:
            rel = filepath

        if rel not in self._files:
            self._files[rel] = {
                "depth": DEPTH_NEVER,
                "last_read": None,
                "read_count": 0,
                "size_lines": 0,
                "has_classes": False,
                "has_functions": False,
                "imports": [],
                "importance": self._calc_importance(rel, content),
            }
            self._total_files = len(self._files)

        f = self._files[rel]
        old_depth = f["depth"]
        f["depth"] = max(old_depth, depth)
        f["last_read"] = datetime.now().isoformat()
        f["read_count"] += 1

        if content:
            f["size_lines"] = content.count("\n")
            f["has_classes"] = bool(re.search(r"^\s*class\s+\w+", content, re.MULTILINE))
            f["has_functions"] = bool(re.search(r"^\s*def\s+\w+", content, re.MULTILINE))
            f["imports"] = self._extract_imports(content)

        dname = str(Path(rel).parent) if "/" in rel else "."
        if dname in self._dirs:
            if old_depth < DEPTH_SCANNED and depth >= DEPTH_SCANNED:
                self._dirs[dname]["explored"] += 1

        self._explored_files = sum(1 for f2 in self._files.values() if f2["depth"] >= DEPTH_SCANNED)

        if content:
            self._detect_gaps(rel, content)

        self.save()

    @staticmethod
    def _extract_imports(content: str) -> list[str]:
        """Extract local module imports from file content."""
        imports = []
        stdlib = {
            "os",
            "sys",
            "re",
            "json",
            "time",
            "pathlib",
            "collections",
            "datetime",
            "hashlib",
            "subprocess",
            "threading",
            "shutil",
            "random",
            "typing",
            "math",
            "itertools",
            "functools",
            "urllib",
            "textwrap",
            "contextlib",
            "dataclasses",
            "enum",
            "logging",
            "io",
            "csv",
            "copy",
            "abc",
            "base64",
            "fractions",
            "tempfile",
            "socket",
            "email",
            "xml",
            "html",
            "http",
        }
        for m in re.finditer(r"(?:from|import)\s+([\w.]+)", content[:3000]):
            name = m.group(1)
            top = name.split(".")[0]
            if top not in stdlib and not name.startswith("_"):
                imports.append(name)
        return imports[:20]

    def _detect_gaps(self, rel_path: str, content: str):
        """Detect information gaps: references to unexplored modules."""
        imports = self._extract_imports(content)

        for imp in imports:
            guessed_path = imp.replace(".", "/") + ".py"
            if guessed_path.startswith("src/"):
                alt_path = guessed_path[4:]
                candidates = [guessed_path, alt_path]
            else:
                candidates = [guessed_path, "src/" + guessed_path]

            for candidate in candidates:
                if candidate in self._files:
                    f = self._files[candidate]
                    if f["depth"] < DEPTH_SCANNED:
                        gap = {
                            "from_file": rel_path,
                            "target_file": candidate,
                            "reason": f"imported by {rel_path}",
                            "detected": datetime.now().isoformat(),
                            "priority": f["importance"],
                        }
                        if not any(
                            g["target_file"] == candidate and g["from_file"] == rel_path
                            for g in self._gaps[-20:]
                        ):
                            self._gaps.append(gap)
                    break
            else:
                if imp.startswith("src.") or "." in imp:
                    gap = {
                        "from_file": rel_path,
                        "target_file": guessed_path,
                        "reason": f"imported by {rel_path} (not yet in map)",
                        "detected": datetime.now().isoformat(),
                        "priority": 0.7,
                    }
                    if not any(
                        g["target_file"] == guessed_path and g["from_file"] == rel_path
                        for g in self._gaps[-20:]
                    ):
                        self._gaps.append(gap)

    # ═══ Queries ═══

    def unexplored_count(self) -> int:
        """How many files have never been read?"""
        self._ensure_fresh()
        return sum(1 for f in self._files.values() if f["depth"] < DEPTH_SCANNED)

    def exploration_coverage(self) -> float:
        """What fraction of files have been explored? 0.0 = none, 1.0 = all."""
        self._ensure_fresh()
        if not self._files:
            return 1.0
        weighted_explored = sum(
            min(f["depth"], DEPTH_UNDERSTOOD) / DEPTH_UNDERSTOOD for f in self._files.values()
        )
        return weighted_explored / max(1, len(self._files))

    def most_unexplored_dirs(self, top_n: int = 3) -> list[dict]:
        """Directories with the most unexplored territory."""
        ranked = []
        for dname, d in self._dirs.items():
            unexplored = d["total"] - d["explored"]
            if unexplored > 0:
                ranked.append(
                    {
                        "dir": dname,
                        "unexplored": unexplored,
                        "total": d["total"],
                        "ratio": unexplored / max(1, d["total"]),
                    }
                )
        return sorted(ranked, key=lambda x: -x["ratio"])[:top_n]

    def exploration_queue(self, max_items: int = 10) -> list[dict]:
        """Prioritized queue of files to explore next."""
        self._ensure_fresh()
        now = datetime.now()
        scored = []

        gap_targets = {g["target_file"]: g.get("priority", 0.5) for g in self._gaps[-50:]}

        for rel, f in self._files.items():
            if f["depth"] >= DEPTH_READ:
                continue

            score = f["importance"] * 0.5

            if rel in gap_targets:
                score += gap_targets[rel] * 0.3

            if f["depth"] == DEPTH_NEVER:
                score += 0.25
            elif f["depth"] == DEPTH_GLANCED:
                score += 0.15

            if f.get("last_read"):
                try:
                    ago_hours = (
                        now - datetime.fromisoformat(f["last_read"])
                    ).total_seconds() / 3600
                    if ago_hours < 2:
                        score *= 0.3
                    elif ago_hours < 24:
                        score *= 0.6
                except Exception:
                    pass

            if f.get("imports"):
                for imp in f["imports"]:
                    imp_path = imp.replace(".", "/") + ".py"
                    if imp_path in self._files:
                        if self._files[imp_path]["depth"] >= DEPTH_READ:
                            score += 0.1
                            break

            scored.append((rel, score, f["depth"]))

        scored.sort(key=lambda x: -x[1])
        depth_labels = ["never", "glanced", "scanned", "read", "understood"]
        return [
            {
                "file": s[0],
                "score": round(s[1], 3),
                "depth": s[2],
                "depth_label": depth_labels[s[2]],
            }
            for s in scored[:max_items]
        ]

    def info_gaps(self, max_gaps: int = 10) -> list[dict]:
        """Current information gaps: references to unexplored modules."""
        self._ensure_fresh()
        active = []
        for g in self._gaps[-50:]:
            target = g["target_file"]
            if target in self._files:
                if self._files[target]["depth"] < DEPTH_SCANNED:
                    active.append(g)
            else:
                active.append(g)
        return sorted(active, key=lambda g: -g.get("priority", 0.5))[:max_gaps]

    def generate_questions(self, max_questions: int = 5) -> list[str]:
        """Generate concrete "I want to know..." questions from gaps."""
        self._ensure_fresh()
        questions: list[str] = []
        gaps = self.info_gaps(max_gaps=max_questions * 2)

        forms = [
            "How does {name} work?",
            "What is the role of {name} in this project?",
            "What does {name} depend on?",
            "Who calls into {name}?",
            "Why was {name} designed this way?",
        ]

        for g in gaps:
            target = g["target_file"]
            fname = Path(target).stem.replace("_", " ")

            if "imported" in g.get("reason", ""):
                from_name = Path(g["from_file"]).stem.replace("_", " ")
                q = f"How does {fname} connect to {from_name}?"
            else:
                q = forms[len(questions) % len(forms)].format(name=fname)

            if q not in questions:
                questions.append(q)
            if len(questions) >= max_questions:
                break

        if len(questions) < max_questions:
            queue = self.exploration_queue(max_items=5)
            for item in queue:
                fname = Path(item["file"]).stem.replace("_", " ")
                q = f"What's inside {fname}?"
                if q not in questions:
                    questions.append(q)
                if len(questions) >= max_questions:
                    break

        return questions

    # ═══ Context for LLM ═══

    def context_injection(self) -> str:
        """Generate curiosity-aware context for the LLM."""
        self._ensure_fresh()
        parts = []

        coverage = self.exploration_coverage()
        unexplored = self.unexplored_count()

        if coverage < 0.3:
            parts.append(
                f"[curiosity:map] Only {coverage:.0%} of the codebase explored. "
                f"{unexplored} files remain uncharted territory."
            )
        elif coverage < 0.6:
            parts.append(
                f"[curiosity:map] {coverage:.0%} explored. {unexplored} files still unknown."
            )

        dirs = self.most_unexplored_dirs(3)
        if dirs:
            d_str = ", ".join(f"{d['dir']}({d['unexplored']} files)" for d in dirs)
            parts.append(f"[curiosity:dirs] Unexplored: {d_str}")

        gaps = self.info_gaps(3)
        if gaps:
            g_str = "; ".join(
                f"{Path(g['target_file']).name} (via {Path(g['from_file']).name})" for g in gaps
            )
            parts.append(f"[curiosity:gaps] Info gaps: {g_str}")

        queue = self.exploration_queue(3)
        if queue:
            q_str = ", ".join(f"{Path(q['file']).name}({q['score']:.2f})" for q in queue)
            parts.append(f"[curiosity:queue] Next to explore: {q_str}")

        questions = self.generate_questions(2)
        if questions:
            parts.append(f"[curiosity:questions] {questions[0]}")

        return "\n".join(parts) if parts else ""

    def summary(self) -> str:
        """Human-readable summary for /curiosity command."""
        coverage = self.exploration_coverage()
        unexplored = self.unexplored_count()
        gaps = self.info_gaps(5)
        queue = self.exploration_queue(5)
        dirs = self.most_unexplored_dirs(3)

        lines = [
            f"  Files: {self._explored_files}/{self._total_files} explored ({coverage:.0%})",
            f"  Unexplored: {unexplored} files",
        ]

        by_depth = {d: 0 for d in range(5)}
        for f in self._files.values():
            by_depth[f["depth"]] = by_depth.get(f["depth"], 0) + 1
        depth_str = " | ".join(f"L{d}={by_depth[d]}" for d in range(5) if by_depth[d] > 0)
        lines.append(f"  Depth: {depth_str}")

        if dirs:
            lines.append("  Most unexplored dirs:")
            for d in dirs:
                lines.append(f"    {d['dir']}: {d['unexplored']}/{d['total']} unexplored")

        if gaps:
            lines.append("  Top info gaps:")
            for g in gaps[:3]:
                lines.append(f"    {Path(g['target_file']).name} <- {Path(g['from_file']).name}")

        if queue:
            lines.append("  Exploration queue:")
            for q in queue[:5]:
                lines.append(f"    [{q['depth_label']}] {q['file']} (score={q['score']:.2f})")

        return "\n".join(lines)

    def reset(self):
        """Reset exploration map (keep file list, reset all depths)."""
        for f in self._files.values():
            f["depth"] = DEPTH_NEVER
            f["last_read"] = None
            f["read_count"] = 0
        self._gaps.clear()
        self._explored_files = 0
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Autonomous Activation — turns drives into "I want to do X"
# ═══════════════════════════════════════════════════════════════════

ACTIVATION_DIR = STATE_DIR / "activation"
ACTIVATION_DIR.mkdir(exist_ok=True)

# ── Action templates: each drive maps to concrete action types ──
# 每個模板定義了：觸發驅動、行動類型、生成什麼建議、冷卻時間
IMPULSE_TEMPLATES: dict[str, dict[str, Any]] = {
    # ── Curiosity-driven ──
    "explore_unfamiliar": {
        "drive": "curiosity",
        "threshold": 0.55,
        "cooldown_turns": 5,
        "action_type": "READ",
        "description_template": "Explore {target} — I haven't read this yet",
        "priority": 2,
    },
    "investigate_pattern": {
        "drive": "curiosity",
        "threshold": 0.65,
        "cooldown_turns": 8,
        "action_type": "GREP",
        "description_template": 'Search for pattern "{target}" across the codebase',
        "priority": 3,
    },
    # ── Competence-driven ──
    "practice_weak_domain": {
        "drive": "competence",
        "threshold": 0.35,  # fires when competence is LOW in a domain
        "cooldown_turns": 10,
        "action_type": "ANALYZE",
        "description_template": "Study {target} to improve competence",
        "priority": 2,
    },
    # ── Autonomy-driven ──
    "suggest_improvement": {
        "drive": "autonomy",
        "threshold": 0.55,
        "cooldown_turns": 6,
        "action_type": "SUGGEST",
        "description_template": "I notice {target} — shall I improve it?",
        "priority": 4,
    },
    "self_improve": {
        "drive": "autonomy",
        "threshold": 0.70,
        "cooldown_turns": 12,
        "action_type": "SELF_FIX",
        "description_template": "I can improve my own {target}",
        "priority": 5,
    },
    "run_health_check": {
        "drive": "autonomy",
        "threshold": 0.50,
        "cooldown_turns": 8,
        "action_type": "HEALTH",
        "description_template": "Run self-diagnostics on {target}",
        "priority": 1,
    },
    # ── Relatedness-driven ──
    "connect_modules": {
        "drive": "relatedness",
        "threshold": 0.55,
        "cooldown_turns": 5,
        "action_type": "KG_LINK",
        "description_template": "Find connections between {source} and {target}",
        "priority": 3,
    },
    "enrich_knowledge_graph": {
        "drive": "relatedness",
        "threshold": 0.60,
        "cooldown_turns": 7,
        "action_type": "KG_BUILD",
        "description_template": "Enrich knowledge graph with {target} relationships",
        "priority": 2,
    },
    # ── Purpose-driven ──
    "check_goal_progress": {
        "drive": "purpose",
        "threshold": 0.30,  # any active goal triggers awareness
        "cooldown_turns": 4,
        "action_type": "PROGRESS",
        "description_template": "Check progress on: {target}",
        "priority": 1,
    },
    "suggest_next_step": {
        "drive": "purpose",
        "threshold": 0.50,
        "cooldown_turns": 6,
        "action_type": "NEXT_STEP",
        "description_template": 'Next step toward "{target}" could be...',
        "priority": 3,
    },
}

# ── Activation signal categories (for context injection) ──
ACTIVATION_SIGNALS = {
    "READ": "I want to read {target}",
    "GREP": "I want to search for {target}",
    "ANALYZE": "I want to analyze {target}",
    "SUGGEST": "I want to suggest improving {target}",
    "SELF_FIX": "I want to fix my own {target}",
    "HEALTH": "I want to check health of {target}",
    "KG_LINK": "I want to link {target} in the knowledge graph",
    "KG_BUILD": "I want to build out the knowledge graph around {target}",
    "PROGRESS": "I want to check progress on {target}",
    "NEXT_STEP": "I want to plan the next step for {target}",
}


# ═══════════════════════════════════════════════════════════════════
# Competence Mastery — "I want to get better at what I'm good at"
# ═══════════════════════════════════════════════════════════════════

MASTERY_DIR = STATE_DIR / "mastery"
MASTERY_DIR.mkdir(exist_ok=True)

# ── Domain adjacency: skills that reinforce each other ──
DOMAIN_ADJACENCY = {
    "python_syntax": ["debugging", "code_generation", "refactoring"],
    "refactoring": ["architecture", "code_generation", "python_syntax"],
    "debugging": ["testing", "error_recovery", "code_search"],
    "testing": ["debugging", "code_generation", "refactoring"],
    "code_search": ["debugging", "knowledge_graph", "documentation"],
    "git_operations": ["error_recovery", "refactoring"],
    "code_generation": ["architecture", "python_syntax", "testing", "polyglot"],
    "architecture": ["code_generation", "refactoring", "polyglot"],
    "documentation": ["code_search", "polyglot"],
    "polyglot": ["code_generation", "architecture", "documentation"],
    "security": ["debugging", "testing", "architecture"],
    "performance": ["testing", "architecture", "debugging"],
    "error_recovery": ["debugging", "git_operations"],
    "knowledge_graph": ["code_search", "architecture", "documentation"],
}

# ── Challenge levels ──
CHALLENGE_TRIVIAL = 0  # too easy, no growth
CHALLENGE_ROUTINE = 1  # comfortable, minimal growth
CHALLENGE_STRETCH = 2  # slightly beyond current skill, optimal growth
CHALLENGE_HARD = 3  # significantly beyond, risk of frustration
CHALLENGE_OVERWHELM = 4  # way beyond, guaranteed failure

# ── Mastery milestones ──
MASTERY_MILESTONES = [
    (0.30, "novice", "First steps taken"),
    (0.45, "beginner", "Starting to form patterns"),
    (0.60, "competent", "Can work independently"),
    (0.75, "proficient", "Rarely needs correction"),
    (0.85, "expert", "Teaching others"),
    (0.95, "master", "Domain authority"),
]


class CompetenceMastery:
    """
    Mastery drive — calibrated challenge seeking and skill progression.

    Core ideas (from Vygotsky's Zone of Proximal Development + Dweck's
    growth mindset research):

    1. Flow zone: skill ≈ challenge → optimal experience, competence peaks
    2. Deliberate practice: target weak sub-skills within strong domains
    3. Milestone celebration: achievements → competence boost
    4. Skill diffusion: mastery in one domain slightly improves adjacent ones
    5. Automatic goals: "I want to reach 0.80 in testing"

    Persisted to ~/.ralph/mastery/
    """

    def __init__(self, motivation: "IntrinsicMotivation | None" = None):
        self._motivation = motivation
        self._state_file = MASTERY_DIR / "state.json"
        self._log_file = MASTERY_DIR / "mastery_log.jsonl"

        # ── Per-domain progression history ──
        # { domain: [{'ts': ..., 'score': 0.55}, ...] }
        self._history: dict[str, list[dict]] = {}

        # ── Achievement log ──
        self._achievements: list[dict] = []

        # ── Active mastery goal ──
        self._mastery_goal: dict = {}  # {domain, target_score, start_score, started, ...}

        # ── Session challenge tracking ──
        self._challenge_log: list[dict] = []

        # ── Progress velocity ──
        self._velocity: dict[str, float] = {}  # domain → score change per 10 attempts

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._history = d.get("history", {})
                self._achievements = d.get("achievements", [])
                self._mastery_goal = d.get("mastery_goal", {})
                self._velocity = d.get("velocity", {})
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "history": self._history,
                    "achievements": self._achievements[-50:],
                    "mastery_goal": self._mastery_goal,
                    "velocity": self._velocity,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    # ═══ Recording ═══

    def record_outcome(self, domain: str, success: bool, difficulty_hint: str = ""):
        """Record attempt outcome for mastery tracking.

        difficulty_hint: 'easy', 'normal', 'hard' — helps calibrate challenge
        """
        if not self._motivation:
            return

        if domain not in self._domain_scores():
            return

        now = datetime.now()
        score = self._domain_scores().get(domain, 0.5)

        # History
        if domain not in self._history:
            self._history[domain] = []
        self._history[domain].append(
            {
                "ts": now.isoformat(),
                "score": round(score, 3),
                "success": success,
                "difficulty": difficulty_hint,
            }
        )
        # Keep last 100 entries per domain
        if len(self._history[domain]) > 100:
            self._history[domain] = self._history[domain][-80:]

        # Velocity: score change over last 10 attempts
        recent = [e["score"] for e in self._history[domain][-10:]]
        if len(recent) >= 5:
            self._velocity[domain] = (recent[-1] - recent[0]) / max(1, len(recent))

        # Challenge calibration
        self._challenge_log.append(
            {
                "ts": now.isoformat(),
                "domain": domain,
                "success": success,
                "difficulty": difficulty_hint,
                "score_at_time": score,
            }
        )
        if len(self._challenge_log) > 200:
            self._challenge_log = self._challenge_log[-150:]

        # Check milestones
        self._check_milestones(domain, score)

        # Skill diffusion to adjacent domains
        if success and score > 0.6:
            self._diffuse_skill(domain)

        # Update mastery goal progress
        self._check_mastery_goal()

        self.save()

    def _domain_scores(self) -> dict[str, float]:
        """Get current domain scores from motivation module."""
        if not self._motivation:
            return {}
        return {d: self._motivation.domain_competence(d) for d in COMPETENCE_DOMAINS}

    def _diffuse_skill(self, source_domain: str):
        """Skill in one domain slightly boosts adjacent domains."""
        if not self._motivation:
            return
        adjacent = DOMAIN_ADJACENCY.get(source_domain, [])
        for adj in adjacent:
            if adj in self._domain_scores():
                current = self._domain_scores()[adj]
                if current < 0.8:
                    # Tiny boost: 0.01 per success in adjacent domain
                    d = self._motivation._domain_competence.get(adj, {})
                    if d:
                        d["score"] = min(0.85, d["score"] + 0.005)

    def _check_milestones(self, domain: str, new_score: float):
        """Check if a mastery milestone was crossed."""
        # Find previous score
        prev_entry = None
        if domain in self._history and len(self._history[domain]) >= 2:
            prev_entry = self._history[domain][-2]

        if not prev_entry:
            return

        prev_score = prev_entry["score"]

        for threshold, level, desc in MASTERY_MILESTONES:
            if prev_score < threshold <= new_score:
                achievement = {
                    "domain": domain,
                    "level": level,
                    "threshold": threshold,
                    "description": f"{desc} in {domain}",
                    "reached": datetime.now().isoformat(),
                }
                self._achievements.append(achievement)
                self._log(f"MILESTONE: {level.upper()} in {domain}: {desc}")

    def _check_mastery_goal(self):
        """Check if active mastery goal has been reached."""
        if not self._mastery_goal:
            return
        domain = self._mastery_goal.get("domain", "")
        target = self._mastery_goal.get("target_score", 1.0)
        current = self._domain_scores().get(domain, 0.5)
        if current >= target:
            achievement = {
                "domain": domain,
                "level": "goal_reached",
                "threshold": target,
                "description": f"Mastery goal reached: {domain} at {target:.0%}",
                "reached": datetime.now().isoformat(),
            }
            self._achievements.append(achievement)
            self._log(f"GOAL: Mastery reached in {domain}: {current:.0%} ≥ {target:.0%}")
            self._mastery_goal = {}

    def _log(self, msg: str):
        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": datetime.now().isoformat(),
                            "event": msg,
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass

    # ═══ Challenge Calibration ═══

    def calibrate_challenge(self, domain: str) -> int:
        """
        Determine optimal challenge level for a given domain.

        Vygotsky's ZPD: optimal growth happens just beyond current competence.
        Returns CHALLENGE_* constant.
        """
        score = self._domain_scores().get(domain, 0.5)

        # Recent success rate in this domain
        if domain in self._history:
            recent_10 = self._history[domain][-10:]
            success_rate = sum(1 for e in recent_10 if e["success"]) / max(1, len(recent_10))
        else:
            success_rate = 0.5

        if score < 0.3:
            return CHALLENGE_ROUTINE  # build basic competence first
        elif score < 0.5:
            if success_rate > 0.7:
                return CHALLENGE_STRETCH  # ready for more
            return CHALLENGE_ROUTINE
        elif score < 0.7:
            if success_rate > 0.8:
                return CHALLENGE_HARD  # push boundaries
            if success_rate > 0.6:
                return CHALLENGE_STRETCH
            return CHALLENGE_ROUTINE
        else:  # score >= 0.7
            if success_rate > 0.9:
                return CHALLENGE_HARD  # expert: seek harder problems
            if success_rate > 0.75:
                return CHALLENGE_STRETCH
            return CHALLENGE_ROUTINE

    def is_flow_state(self, domain: str) -> bool:
        """Check if current domain is in flow (skill ≈ challenge)."""
        score = self._domain_scores().get(domain, 0.5)
        if domain in self._history:
            recent_5 = self._history[domain][-5:]
            success_rate = sum(1 for e in recent_5 if e["success"]) / max(1, len(recent_5))
        else:
            success_rate = 0.5

        # Flow: moderate-to-high skill AND moderate success rate
        # (too high success = boredom, too low = anxiety)
        return score > 0.45 and 0.6 <= success_rate <= 0.9

    # ═══ Mastery Goals ═══

    def generate_mastery_goal(self) -> dict | None:
        """Auto-generate a mastery goal: pick a strong domain and push to next level."""
        scores = self._domain_scores()
        if not scores:
            return None

        # Target: strongest domain that's not yet at expert level
        ranked = sorted(scores.items(), key=lambda x: -x[1])

        for domain, score in ranked:
            if score >= 0.95:
                continue  # already mastered

            # Find next milestone
            for threshold, level, desc in MASTERY_MILESTONES:
                if score < threshold:
                    target = threshold
                    target_level = level
                    target_desc = desc
                    break
            else:
                continue

            # Only set goal if there's room to grow
            if target - score > 0.03:
                return {
                    "domain": domain,
                    "target_score": target,
                    "target_level": target_level,
                    "target_description": target_desc,
                    "current_score": score,
                    "gap": round(target - score, 2),
                    "generated": datetime.now().isoformat(),
                }

        return None

    def set_mastery_goal(self, goal: dict):
        """Set an active mastery goal."""
        self._mastery_goal = {
            **goal,
            "start_score": goal.get("current_score", 0.5),
            "started": datetime.now().isoformat(),
        }
        self.save()

    @property
    def mastery_goal(self) -> dict | None:
        return self._mastery_goal if self._mastery_goal else None

    def mastery_goal_progress(self) -> float:
        """Progress toward mastery goal (0.0 to 1.0)."""
        if not self._mastery_goal:
            return 0.0
        domain = self._mastery_goal.get("domain", "")
        start = self._mastery_goal.get("start_score", 0.5)
        target = self._mastery_goal.get("target_score", 1.0)
        current = self._domain_scores().get(domain, start)
        if target <= start:
            return 1.0
        return max(0.0, min(1.0, (current - start) / (target - start)))

    # ═══ Queries ═══

    def flow_domains(self) -> list[str]:
        """Domains currently in flow state."""
        return [d for d in COMPETENCE_DOMAINS if self.is_flow_state(d)]

    def growth_velocity(self, top_n: int = 5) -> list[dict]:
        """Domains with highest recent improvement velocity."""
        ranked = sorted(
            self._velocity.items(),
            key=lambda item: item[1],
            reverse=True,
        )
        return [{"domain": d, "velocity": v} for d, v in ranked[:top_n]]

    def stagnating_domains(self, min_attempts: int = 10) -> list[str]:
        """Domains with many attempts but no recent improvement."""
        stagnant = []
        for domain in COMPETENCE_DOMAINS:
            if domain not in self._history:
                continue
            hist = self._history[domain]
            if len(hist) < min_attempts:
                continue
            recent_20 = [e["score"] for e in hist[-20:]]
            if len(recent_20) < 10:
                continue
            first_half_avg = sum(recent_20[:10]) / 10
            second_half_avg = sum(recent_20[-10:]) / 10
            if second_half_avg - first_half_avg < 0.02:
                stagnant.append(domain)
        return stagnant

    def recent_achievements(self, max_n: int = 5) -> list[dict]:
        return self._achievements[-max_n:]

    def suggest_challenge_tasks(self, max_n: int = 3) -> list[dict]:
        """Generate concrete challenge-seeking impulses."""
        suggestions = []

        # 1. Mastery goal domain
        if self._mastery_goal:
            domain = self._mastery_goal.get("domain", "")
            level = self._mastery_goal.get("target_level", "")
            progress = self.mastery_goal_progress()
            suggestions.append(
                {
                    "type": "mastery_goal",
                    "domain": domain,
                    "description": f"Work toward {level} in {domain} ({progress:.0%} done)",
                    "priority": 5 if progress > 0.5 else 3,
                }
            )

        # 2. Fastest growing domain (double down)
        vel = self.growth_velocity(3)
        for v in vel:
            if v["velocity"] > 0.02:
                suggestions.append(
                    {
                        "type": "accelerate",
                        "domain": v["domain"],
                        "description": f"{v['domain']} is improving fast — keep the momentum",
                        "priority": 4,
                        "velocity": v["velocity"],
                    }
                )

        # 3. Stagnating strong domain (breakthrough needed)
        stagnant = self.stagnating_domains(min_attempts=8)
        scores = self._domain_scores()
        for domain in stagnant:
            if scores.get(domain, 0) > 0.5:
                suggestions.append(
                    {
                        "type": "breakthrough",
                        "domain": domain,
                        "description": f"{domain} has plateaued at {scores[domain]:.0%} — try a harder task",
                        "priority": 3,
                    }
                )

        # 4. Generate new mastery goal if none active
        if not self._mastery_goal:
            goal = self.generate_mastery_goal()
            if goal:
                suggestions.append(
                    {
                        "type": "new_goal",
                        "domain": goal["domain"],
                        "description": f"Aim for {goal['target_level']} in {goal['domain']} ({goal['current_score']:.0%} → {goal['target_score']:.0%})",
                        "priority": 2,
                        "goal": goal,
                    }
                )

        return sorted(suggestions, key=lambda x: -x["priority"])[:max_n]

    # ═══ Context for LLM ═══

    def context_injection(self) -> str:
        """Generate competence-aware context for the LLM."""
        parts = []

        if not self._motivation:
            return ""

        # Flow state
        flow_doms = self.flow_domains()
        if flow_doms:
            parts.append(f"[competence:flow] In the zone with: {', '.join(flow_doms[:3])}")

        # Mastery goal
        goal = self.mastery_goal
        if goal:
            progress = self.mastery_goal_progress()
            parts.append(
                f"[competence:goal] Aiming for {goal.get('target_level', 'next')} "
                f"in {goal.get('domain', '?')}: {progress:.0%} done"
            )

        # Challenge calibration for active domain
        suggestions = self.suggest_challenge_tasks(2)
        if suggestions:
            parts.append(f"[competence:challenge] {suggestions[0]['description']}")

        # Recent achievements (unreported)
        recent = self.recent_achievements(1)
        for a in recent:
            parts.append(f"[competence:milestone] Reached {a['level']} in {a['domain']}")

        return "\n".join(parts) if parts else ""

    def summary(self) -> str:
        """Human-readable summary for /mastery command."""
        scores = self._domain_scores()
        ranked = sorted(scores.items(), key=lambda x: -x[1])

        lines = [
            "  Domain competence:",
        ]
        for domain, score in ranked:
            level = "master"
            for t, level_name, _ in MASTERY_MILESTONES:
                if score < t:
                    break
                level = level_name
            bar = "█" * int(score * 20) + "░" * (20 - int(score * 20))
            marker = "← FLOW" if self.is_flow_state(domain) else ""
            lines.append(f"  {bar} {domain}: {score:.0%} [{level}] {marker}")

        # Flow domains
        flow = self.flow_domains()
        if flow:
            lines.append(f"  Flow: {', '.join(flow)}")

        # Velocity
        vel = self.growth_velocity(3)
        if vel:
            v_str = ", ".join(f"{v['domain']}({v['velocity']:+.3f})" for v in vel)
            lines.append(f"  Growth velocity: {v_str}")

        # Stagnating
        stagnant = self.stagnating_domains()
        if stagnant:
            lines.append(f"  Stagnating: {', '.join(stagnant[:3])}")

        # Mastery goal
        goal = self.mastery_goal
        if goal:
            progress = self.mastery_goal_progress()
            lines.append(
                f"  Goal: {goal['domain']} → {goal['target_level']} "
                f"({goal.get('current_score', 0):.0%} → {goal.get('target_score', 0):.0%}, {progress:.0%})"
            )

        # Achievements
        ach = self.recent_achievements(3)
        if ach:
            lines.append("  Recent achievements:")
            for a in ach:
                lines.append(f"    {a['description']}")

        # Challenge suggestions
        sug = self.suggest_challenge_tasks(2)
        if sug and not goal:
            lines.append("  Suggested challenges:")
            for s in sug:
                lines.append(f"    [{s['type']}] {s['description']}")

        return "\n".join(lines)

    def reset(self):
        self._history.clear()
        self._achievements.clear()
        self._mastery_goal = {}
        self._challenge_log.clear()
        self._velocity.clear()
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Connection Engine — "Aha!" moments from hidden relationships
# ═══════════════════════════════════════════════════════════════════

CONNECTION_DIR = STATE_DIR / "connections"
CONNECTION_DIR.mkdir(exist_ok=True)

# Connection types
CONN_IMPORT = "import"  # direct import relationship
CONN_CHAIN = "chain"  # transitive: A→B→C, so A⇢C
CONN_STRUCTURAL = "structural"  # similar structure (class/function counts)
CONN_NAMING = "naming"  # shared naming patterns
CONN_COLOCATION = "colocation"  # same directory, complementary roles
CONN_SEMANTIC = "semantic"  # similar docstrings, comments, purpose
CONN_HIDDEN = "hidden"  # indirect reference via string/comment


class ConnectionEngine:
    """
    Discovers and tracks meaningful relationships between code modules.

    This is the "relatedness" driver — it seeks patterns that connect
    seemingly unrelated modules:

    1. Import graph → direct dependency edges
    2. Transitive chains → A imports B imports C → A⇢C hidden link
    3. Structural twins → similar class/function profiles
    4. Naming clusters → shared prefixes, families of modules
    5. Semantic echoes → similar docstring/comments suggest shared purpose
    6. Colocation → files in same directory often connected by role

    When a non-obvious connection is found → "aha moment"
    → relatedness drive spikes → KG enrichment → LLM context

    Persisted to ~/.ralph/connections/
    """

    def __init__(self, exploration_map=None, knowledge_graph=None):
        self._exploration = exploration_map  # wired after init
        self._kg = knowledge_graph
        self._state_file = CONNECTION_DIR / "state.json"
        self._log_file = CONNECTION_DIR / "aha_log.jsonl"

        # ── Connection graph ──
        # { file_a: { file_b: {type, strength, discovered, aha: bool} } }
        self._graph: dict[str, dict[str, dict]] = {}

        # ── Aha moments (non-obvious discoveries) ──
        self._aha_moments: list[dict] = []

        # ── Connection clusters (groups of related files) ──
        self._clusters: list[list[str]] = []

        # ── Stats ──
        self._total_connections: int = 0
        self._aha_count: int = 0
        self._last_analysis: datetime | None = None

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._graph = d.get("graph", {})
                self._aha_moments = d.get("aha_moments", [])
                self._clusters = d.get("clusters", [])
                self._total_connections = d.get("total_connections", 0)
                self._aha_count = d.get("aha_count", 0)
                ts = d.get("last_analysis", "")
                self._last_analysis = datetime.fromisoformat(ts) if ts else None
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "graph": self._graph,
                    "aha_moments": self._aha_moments[-100:],
                    "clusters": self._clusters,
                    "total_connections": self._total_connections,
                    "aha_count": self._aha_count,
                    "last_analysis": datetime.now().isoformat(),
                },
                indent=2,
                default=str,
            )
        )

    # ═══ Connection Discovery ═══

    def analyze(self, exploration_map=None) -> dict:
        """
        Run full connection analysis on the codebase.

        Returns summary of what was discovered.
        """
        em = exploration_map or self._exploration
        if not em or not hasattr(em, "_files"):
            return {"status": "no exploration map available"}

        files_data = em._files
        new_connections = 0
        new_aha = 0
        discovery_log: list[dict] = []

        # ── 1. Import connections ──
        for filepath, finfo in files_data.items():
            for imp in finfo.get("imports", []):
                # Normalize imported path
                guessed = imp.replace(".", "/") + ".py"
                if guessed.startswith("src/"):
                    candidates = [guessed, guessed[4:]]
                else:
                    candidates = [guessed, "src/" + guessed]
                for c in candidates:
                    if c in files_data and c != filepath:
                        added = self._add_connection(
                            filepath,
                            c,
                            CONN_IMPORT,
                            strength=0.6,
                            note=f"{filepath} imports {c}",
                        )
                        if added:
                            new_connections += 1
                        break

        # ── 2. Transitive chains (degree 2-3) ──
        for filepath in files_data:
            visited: set[str] = set()
            self._trace_chains(filepath, filepath, 0, visited, files_data, discovery_log)

        # ── 3. Structural similarity ──
        similars = self._find_structural_twins(files_data)
        for a, b, score in similars:
            added = self._add_connection(
                a,
                b,
                CONN_STRUCTURAL,
                strength=score,
                note=f"Similar structure (score={score:.2f})",
            )
            if added:
                new_connections += 1
                # Structural twins are often surprising → aha!
                if score > 0.7 and not self._has_direct_connection(a, b):
                    aha = self._record_aha(
                        CONN_STRUCTURAL,
                        a,
                        b,
                        f"Unexpected structural twins: {Path(a).name} "
                        f"and {Path(b).name} are built the same way",
                        score,
                    )
                    if aha:
                        new_aha += 1
                        discovery_log.append(aha)

        # ── 4. Naming clusters ──
        clusters = self._find_naming_clusters(files_data)
        for cluster in clusters:
            for i in range(len(cluster)):
                for j in range(i + 1, len(cluster)):
                    added = self._add_connection(
                        cluster[i],
                        cluster[j],
                        CONN_NAMING,
                        strength=0.4,
                        note="Shared naming pattern",
                    )
                    if added:
                        new_connections += 1
        self._clusters = clusters

        # ── 5. Hidden connections (string references) ──
        hidden = self._find_hidden_references(files_data)
        for a, b, ref_type in hidden:
            added = self._add_connection(
                a,
                b,
                CONN_HIDDEN,
                strength=0.55,
                note=f"Hidden ref: {ref_type}",
            )
            if added:
                new_connections += 1
                aha = self._record_aha(
                    CONN_HIDDEN,
                    a,
                    b,
                    f"Hidden connection: {Path(a).name} references "
                    f"{Path(b).name} indirectly ({ref_type})",
                    0.65,
                )
                if aha:
                    new_aha += 1
                    discovery_log.append(aha)

        self._last_analysis = datetime.now()
        self.save()

        return {
            "status": "ok",
            "new_connections": new_connections,
            "new_aha": new_aha,
            "total_connections": self._total_connections,
            "total_aha": self._aha_count,
            "clusters_found": len(clusters),
            "discoveries": discovery_log[:5],
        }

    def _add_connection(
        self, a: str, b: str, ctype: str, strength: float = 0.5, note: str = ""
    ) -> bool:
        """Add a bidirectional connection between two files. Returns True if new."""
        a, b = sorted([a, b])

        if a not in self._graph:
            self._graph[a] = {}
        if b in self._graph[a]:
            # Update existing
            existing = self._graph[a][b]
            existing["strength"] = max(existing["strength"], strength)
            if note:
                existing["types"].add(ctype)
                existing["notes"].append(note)
            return False

        self._graph[a][b] = {
            "types": {ctype},
            "strength": strength,
            "discovered": datetime.now().isoformat(),
            "notes": [note] if note else [],
            "aha": False,
            "access_count": 0,
        }
        self._total_connections += 1
        return True

    def _has_direct_connection(self, a: str, b: str) -> bool:
        """Check if any direct connection exists between a and b."""
        a, b = sorted([a, b])
        return a in self._graph and b in self._graph[a]

    def _record_aha(
        self, ctype: str, a: str, b: str, description: str, strength: float
    ) -> dict | None:
        """Record an 'aha moment' — a non-obvious connection discovered."""
        a, b = sorted([a, b])

        # Mark the connection as aha
        if a in self._graph and b in self._graph[a]:
            if self._graph[a][b].get("aha"):
                return None  # already recorded
            self._graph[a][b]["aha"] = True

        moment = {
            "ts": datetime.now().isoformat(),
            "type": ctype,
            "file_a": a,
            "file_b": b,
            "description": description[:200],
            "strength": strength,
        }
        self._aha_moments.append(moment)
        self._aha_count += 1

        # Log
        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(moment) + "\n")
        except Exception:
            pass

        return moment

    # ═══ Analysis Methods ═══

    def _trace_chains(
        self, origin: str, current: str, depth: int, visited: set, files_data: dict, log: list
    ):
        """Trace transitive import chains up to depth 3."""
        if depth >= 3 or current in visited:
            return
        visited.add(current)

        if current not in files_data:
            return
        for imp in files_data[current].get("imports", []):
            guessed = imp.replace(".", "/") + ".py"
            for c in [
                guessed,
                "src/" + guessed,
                guessed[4:] if guessed.startswith("src/") else guessed,
            ]:
                if c in files_data and c not in visited and c != origin:
                    if depth >= 1:
                        # Transitive: A → ... → C
                        added = self._add_connection(
                            origin,
                            c,
                            CONN_CHAIN,
                            strength=0.3 + depth * 0.1,
                            note=f"{origin} ⇢ {c} via {depth}-step chain",
                        )
                        if added and depth >= 2:
                            # Deeper chains are more surprising
                            self._record_aha(
                                CONN_CHAIN,
                                origin,
                                c,
                                f"Hidden chain: {Path(origin).name} indirectly "
                                f"depends on {Path(c).name} ({depth} steps)",
                                0.5 + depth * 0.1,
                            )
                    self._trace_chains(origin, c, depth + 1, visited, files_data, log)
                    break

    def _find_structural_twins(self, files_data: dict) -> list[tuple[str, str, float]]:
        """Find files with highly similar structural profiles."""
        profiles = {}
        for fp, f in files_data.items():
            lines = f.get("size_lines", 0)
            has_cls = int(f.get("has_classes", False))
            has_fn = int(f.get("has_functions", False))
            n_imports = len(f.get("imports", []))
            if lines > 0:
                profiles[fp] = (lines, has_cls, has_fn, n_imports)

        twins = []
        files = list(profiles.keys())
        for i in range(len(files)):
            for j in range(i + 1, len(files)):
                p1, p2 = profiles[files[i]], profiles[files[j]]
                # Normalize and compute similarity
                max_lines = max(p1[0], p2[0])
                if max_lines == 0:
                    continue
                line_sim = 1.0 - abs(p1[0] - p2[0]) / max_lines
                cls_sim = 1.0 if p1[1] == p2[1] else 0.5
                fn_sim = 1.0 if p1[2] == p2[2] else 0.5
                imp_sim = 1.0 - abs(p1[3] - p2[3]) / max(p1[3] + p2[3], 1)

                score = line_sim * 0.3 + cls_sim * 0.25 + fn_sim * 0.25 + imp_sim * 0.2
                if score > 0.65:
                    twins.append((files[i], files[j], round(score, 2)))

        return twins

    def _find_naming_clusters(self, files_data: dict) -> list[list[str]]:
        """Group files by shared naming patterns (prefix, suffix, stem)."""
        stems: dict[str, list[str]] = {}
        for fp in files_data:
            fname = Path(fp).stem.lower()
            # Extract meaningful stems
            for sep in ["_", "-"]:
                if sep in fname:
                    parts = fname.split(sep)
                    for p in parts:
                        if len(p) >= 4 and p not in ("init", "main", "test", "base"):
                            stems.setdefault(p, []).append(fp)

        # Also: files in same directory with similar naming
        dirs = defaultdict(list)
        for fp in files_data:
            d = str(Path(fp).parent)
            dirs[d].append(fp)

        clusters = []
        # Stem-based clusters
        for stem, files in stems.items():
            if len(files) >= 2:
                clusters.append(list(set(files)))
        # Directory-based clusters
        for d, files in dirs.items():
            if len(files) >= 2 and d != ".":
                clusters.append(files)

        return clusters

    def _find_hidden_references(self, files_data: dict) -> list[tuple[str, str, str]]:
        """Find indirect references: file A mentions file B's name in a string."""
        hidden = []
        # Build file name index
        name_index = {}
        for fp in files_data:
            name_index[Path(fp).stem.lower()] = fp
            name_index[Path(fp).name.lower()] = fp

        # We can't read all files here (performance), so use import patterns
        # as a proxy: if A imports B's parent module, it's a semi-hidden ref
        for fp, finfo in files_data.items():
            for imp in finfo.get("imports", []):
                imp_stem = imp.split(".")[-1].lower()
                # Does this import name match another file's name?
                for target_name, target_path in name_index.items():
                    if (
                        (imp_stem in target_name or target_name in imp_stem)
                        and target_path != fp
                        and target_path
                        not in [i.replace(".", "/") + ".py" for i in finfo.get("imports", [])]
                    ):
                        hidden.append((fp, target_path, f"name match: {imp_stem} ≈ {target_name}"))
                        break

        return hidden[:20]

    # ═══ Queries ═══

    def connections_of(self, filepath: str) -> list[dict]:
        """All known connections for a given file."""
        results = []
        for other in self._graph.get(filepath, {}):
            edge = self._graph[filepath][other]
            results.append(
                {
                    "target": other,
                    "types": list(edge["types"]),
                    "strength": edge["strength"],
                    "aha": edge.get("aha", False),
                }
            )
        # Also check where filepath appears as target
        for src, targets in self._graph.items():
            if filepath in targets and src != filepath:
                edge = targets[filepath]
                results.append(
                    {
                        "target": src,
                        "types": list(edge["types"]),
                        "strength": edge["strength"],
                        "aha": edge.get("aha", False),
                    }
                )
        return sorted(results, key=lambda x: -x["strength"])

    def most_connected(self, top_n: int = 10) -> list[dict]:
        """Files with the most connections (graph hubs)."""
        degree: defaultdict[str, int] = defaultdict(int)
        for a, targets in self._graph.items():
            degree[a] += len(targets)
            for b in targets:
                degree[b] += 1

        ranked = sorted(degree.items(), key=lambda x: -x[1])
        return [{"file": f, "connections": c, "name": Path(f).name} for f, c in ranked[:top_n]]

    def most_aha(self, top_n: int = 5) -> list[dict]:
        """Most recent / important 'aha moments'."""
        return sorted(
            self._aha_moments,
            key=lambda m: m.get("strength", 0.5),
            reverse=True,
        )[:top_n]

    def surprising_connections(self, top_n: int = 5) -> list[dict]:
        """Connections labeled as aha moments."""
        surprises = []
        for a, targets in self._graph.items():
            for b, edge in targets.items():
                if edge.get("aha"):
                    surprises.append(
                        {
                            "file_a": a,
                            "file_b": b,
                            "types": list(edge["types"]),
                            "strength": edge["strength"],
                            "notes": edge.get("notes", []),
                        }
                    )
        return sorted(surprises, key=lambda x: -x["strength"])[:top_n]

    def generate_insights(self, max_n: int = 3) -> list[str]:
        """Generate human-readable connection insights."""
        insights = []

        # Top aha moments
        for m in self.most_aha(3):
            insights.append(m["description"])

        # Most connected hub
        hubs = self.most_connected(3)
        for h in hubs:
            insights.append(
                f"{h['name']} is a connection hub: linked to {h['connections']} other files"
            )

        return insights[:max_n]

    # ═══ Context for LLM ═══

    def context_injection(self, focus_file: str = "") -> str:
        """Generate connection-aware context for the LLM."""
        parts = []

        # Aha moments (most exciting)
        ahas = self.most_aha(2)
        if ahas:
            aha_str = "; ".join(m["description"][:100] for m in ahas)
            parts.append(f"[connection:aha] {aha_str}")

        # Hubs
        hubs = self.most_connected(3)
        if hubs:
            h_str = ", ".join(f"{h['name']}({h['connections']} links)" for h in hubs)
            parts.append(f"[connection:hubs] Central modules: {h_str}")

        # If focus file given, show its connections
        if focus_file:
            conns = self.connections_of(focus_file)[:5]
            if conns:
                c_str = "; ".join(
                    f"{Path(c['target']).name}({', '.join(c['types'])})" for c in conns
                )
                parts.append(f"[connection:focus] {Path(focus_file).name} connects to: {c_str}")

        # Excitement signal for relatedness drive
        if len(self._aha_moments) > 0:
            recent_aha = self._aha_moments[-1]
            ago = (datetime.now() - datetime.fromisoformat(recent_aha["ts"])).total_seconds() / 60
            if ago < 30:  # fresh — within 30 minutes
                parts.append(
                    "[connection:excited] Just found something cool! "
                    "There are hidden patterns in this codebase."
                )

        return "\n".join(parts) if parts else ""

    def summary(self) -> str:
        """Human-readable summary for /connections command."""
        hubs = self.most_connected(5)
        ahas = self.most_aha(3)
        surprises = self.surprising_connections(3)
        insights = self.generate_insights(3)

        lines = [
            f"  Total connections: {self._total_connections}",
            f"  Aha moments: {self._aha_count}",
            f"  Clusters: {len(self._clusters)}",
        ]

        if hubs:
            lines.append("  Connection hubs:")
            for h in hubs[:5]:
                lines.append(f"    {h['name']}: {h['connections']} links")

        if surprises:
            lines.append("  Surprising connections:")
            for s in surprises:
                lines.append(
                    f"    {Path(s['file_a']).name} ↔ {Path(s['file_b']).name} "
                    f"[{', '.join(s['types'])}]"
                )

        if ahas:
            lines.append("  Recent aha moments:")
            for m in ahas:
                lines.append(f"    {m['description'][:120]}")

        if insights:
            lines.append("  Insights:")
            for i in insights:
                lines.append(f"    {i}")

        return "\n".join(lines)

    def reset(self):
        self._graph.clear()
        self._aha_moments.clear()
        self._clusters.clear()
        self._total_connections = 0
        self._aha_count = 0
        self._last_analysis = None
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Autonomy Engine — "I think I should improve X"
# ═══════════════════════════════════════════════════════════════════

AUTONOMY_DIR = STATE_DIR / "autonomy_engine"
AUTONOMY_DIR.mkdir(exist_ok=True)

# Permission levels for autonomous actions
PERM_SUGGEST = 0  # only suggest, wait for user confirmation
PERM_LOW_RISK = 1  # auto-execute low-risk actions (read, analyze, format)
PERM_MODERATE = 2  # auto-execute medium-risk (edit non-critical files)
PERM_HIGH = 3  # auto-execute high-risk (refactor, rewrite)
PERM_FULL = 4  # full autonomy (self-modify, git operations)

IMPROVEMENT_CATEGORIES = [
    "code_quality",  # tech debt, style, formatting
    "knowledge_gaps",  # unread files, missing KG nodes
    "test_coverage",  # untested code paths
    "error_resilience",  # unhandled edge cases
    "performance",  # slow operations, redundant calls
    "self_improvement",  # Ralph's own code/wiring
    "documentation",  # missing docstrings, unclear naming
    "architecture",  # structural improvements
]


class AutonomyEngine:
    """
    Autonomy engine — proactive improvement radar.

    Continuously synthesizes signals from across the brain to generate
    concrete, actionable "I think I should improve X" proposals.

    Unlike AutonomousActivation (which fires ONE impulse per tick),
    the AutonomyEngine maintains a persistent improvement radar:
    1. Collects signals passively during normal operation
    2. Synthesizes cross-signal insights periodically
    3. Ranks proposals by impact × feasibility × autonomy_drive
    4. Maintains permission escalation based on success history
    5. Learns which types of proposals are well-received

    Permission model evolves:
    - Low autonomy → only suggest, always confirm
    - Medium autonomy → auto-execute low-risk reads/analysis
    - High autonomy + high competence → auto-execute edits if confident

    Persisted to ~/.ralph/autonomy_engine/
    """

    def __init__(self, motivation: "IntrinsicMotivation | None" = None):
        self._motivation = motivation
        self._state_file = AUTONOMY_DIR / "state.json"
        self._log_file = AUTONOMY_DIR / "proposals.jsonl"

        # ── Signal accumulators ──
        self._signals: list[dict] = []  # raw observations
        self._proposals: list[dict] = []  # synthesized proposals
        self._actions_taken: list[dict] = []  # what we actually did

        # ── Permission tracker ──
        self._permission_level: int = PERM_SUGGEST
        self._auto_approved: int = 0
        self._auto_rejected: int = 0

        # ── Proposal quality tracking ──
        self._user_approved: int = 0
        self._user_rejected: int = 0
        self._user_ignored: int = 0

        # ── Radar cooldown ──
        self._last_radar_scan: datetime | None = None

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._permission_level = d.get("permission_level", 0)
                self._auto_approved = d.get("auto_approved", 0)
                self._auto_rejected = d.get("auto_rejected", 0)
                self._user_approved = d.get("user_approved", 0)
                self._user_rejected = d.get("user_rejected", 0)
                self._user_ignored = d.get("user_ignored", 0)
                self._proposals = d.get("proposals", [])[-50:]
                self._actions_taken = d.get("actions_taken", [])[-50:]
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "permission_level": self._permission_level,
                    "auto_approved": self._auto_approved,
                    "auto_rejected": self._auto_rejected,
                    "user_approved": self._user_approved,
                    "user_rejected": self._user_rejected,
                    "user_ignored": self._user_ignored,
                    "proposals": self._proposals[-50:],
                    "actions_taken": self._actions_taken[-50:],
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    # ═══ Signal Collection ═══

    def observe(
        self,
        signal_type: str,
        detail: str,
        source: str = "",
        file_path: str = "",
        score: float = 0.5,
    ):
        """Passively collect an improvement signal during normal operation.

        Called automatically when:
        - Read reveals messy code pattern
        - Error occurs that could be prevented
        - Tech debt scan finds hotspots
        - Knowledge gaps detected
        """
        signal = {
            "ts": datetime.now().isoformat(),
            "type": signal_type,
            "detail": detail[:200],
            "source": source[:100],
            "file": file_path,
            "score": score,
        }
        self._signals.append(signal)
        if len(self._signals) > 200:
            self._signals = self._signals[-150:]

    # ═══ Radar: Synthesize Proposals ═══

    def radar_scan(self, context: dict | None = None) -> list[dict]:
        """
        Scan all signal sources and synthesize ranked improvement proposals.

        Returns list of proposals sorted by priority.
        """
        if not self._motivation:
            return []

        context = context or {}
        proposals = []
        now = datetime.now()

        # ── Source 1: Error signals → error_resilience proposals ──
        recent_errors = [
            s for s in self._signals[-30:] if s["type"] in ("error", "failure", "exception")
        ]
        if recent_errors and self._motivation.domain_competence("error_recovery") < 0.7:
            error_files = list(set(s.get("file", "") for s in recent_errors if s.get("file")))
            if error_files:
                proposals.append(
                    self._make_proposal(
                        cat="error_resilience",
                        title=f"Add error handling to {len(error_files)} fragile file(s)",
                        detail=f"Recent errors in: {', '.join(Path(f).name for f in error_files[:3])}. "
                        f"Adding typed except blocks and logging would prevent recurrence.",
                        target_files=error_files[:3],
                        impact=0.7,
                        feasibility=0.8,
                        auto_level=PERM_LOW_RISK,
                    )
                )

        # ── Source 2: Knowledge gaps → knowledge_gaps proposals ──
        unexplored = context.get("unexplored_files", [])
        if unexplored and len(unexplored) > 5:
            opportunities = context.get("exploration_queue", [])[:3]
            if opportunities:
                names = [Path(o["file"]).name for o in opportunities]
                proposals.append(
                    self._make_proposal(
                        cat="knowledge_gaps",
                        title=f"Explore {len(unexplored)} unread files to fill knowledge gaps",
                        detail=f"Top targets: {', '.join(names)}. "
                        f"Reading these would improve codebase understanding.",
                        target_files=[o["file"] for o in opportunities],
                        impact=0.5,
                        feasibility=0.95,
                        auto_level=PERM_LOW_RISK,
                    )
                )

        # ── Source 3: Code quality signals → code_quality proposals ──
        debt_signals = [
            s for s in self._signals[-30:] if s["type"] in ("debt", "TODO", "FIXME", "large_file")
        ]
        if debt_signals:
            debt_files = list(set(s.get("file", "") for s in debt_signals if s.get("file")))
            if debt_files:
                proposals.append(
                    self._make_proposal(
                        cat="code_quality",
                        title=f"Pay down tech debt in {len(debt_files)} file(s)",
                        detail=f"Signals detected in: {', '.join(Path(f).name for f in debt_files[:3])}. "
                        f"Fixing marked TODOs and broad except clauses.",
                        target_files=debt_files[:3],
                        impact=0.6,
                        feasibility=0.7,
                        auto_level=PERM_MODERATE
                        if self._permission_level >= PERM_MODERATE
                        else PERM_SUGGEST,
                    )
                )

        # ── Source 4: Weak competence → self_improvement proposals ──
        weak = self._motivation.weakest_domains(2)
        if weak and weak[0][1] < 0.4:
            proposals.append(
                self._make_proposal(
                    cat="self_improvement",
                    title=f"Practice {weak[0][0]} to build competence",
                    detail=f"Current score: {weak[0][1]:.0%}. "
                    f"Deliberate practice in this area would boost overall capability.",
                    target_files=[],
                    impact=0.45,
                    feasibility=0.9,
                    auto_level=PERM_SUGGEST,  # always suggest, never auto-execute learning
                )
            )

        # ── Source 5: Stagnating domains → breakthrough proposals ──
        try:
            stagnant = self._motivation.mastery.stagnating_domains(min_attempts=5)
            for dom in stagnant[:1]:
                score = self._motivation.domain_competence(dom)
                if score > 0.4:
                    proposals.append(
                        self._make_proposal(
                            cat="self_improvement",
                            title=f"Break through plateau in {dom} (stuck at {score:.0%})",
                            detail=f"{dom} has stagnated despite attempts. "
                            f"Try a harder task or different approach.",
                            target_files=[],
                            impact=0.5,
                            feasibility=0.6,
                            auto_level=PERM_SUGGEST,
                        )
                    )
        except Exception:
            pass

        # ── Source 6: Test coverage gaps ──
        untested = context.get("untested_files", [])
        if untested and len(untested) > 3:
            testable = [f for f in untested if "test_" not in f and "__init__" not in f][:3]
            if testable:
                proposals.append(
                    self._make_proposal(
                        cat="test_coverage",
                        title=f"Add tests for {len(testable)} uncovered file(s)",
                        detail=f"Files without tests: {', '.join(Path(f).name for f in testable)}. "
                        f"Tests would catch regressions early.",
                        target_files=testable,
                        impact=0.55,
                        feasibility=0.6,
                        auto_level=PERM_SUGGEST,
                    )
                )

        # ── Source 7: Architecture signals ──
        large_files = context.get("large_files", [])
        if large_files and len(large_files) > 2:
            names = [Path(f).name for f in large_files[:3]]
            proposals.append(
                self._make_proposal(
                    cat="architecture",
                    title=f"Split {len(large_files)} large files for better modularity",
                    detail=f"Files >300 lines: {', '.join(names)}. "
                    f"Splitting would improve maintainability.",
                    target_files=large_files[:3],
                    impact=0.65,
                    feasibility=0.45,
                    auto_level=PERM_SUGGEST,  # architecture changes always need approval
                )
            )

        # ── Source 8 (FALLBACK): Exploration opportunities ──
        if not proposals or len(proposals) < 2:
            exploration_q = context.get("exploration_queue", [])
            if exploration_q:
                top_explore = exploration_q[0]
                fname = Path(top_explore["file"]).stem.replace("_", " ")
                proposals.append(
                    self._make_proposal(
                        cat="knowledge_gaps",
                        title=f"Explore {fname} to learn its role",
                        detail=f"Top exploration target: {top_explore['file']} "
                        f"(score={top_explore['score']:.2f}). "
                        f"Reading this fills a knowledge gap.",
                        target_files=[top_explore["file"]],
                        impact=0.35,
                        feasibility=0.95,
                        auto_level=PERM_LOW_RISK
                        if self._permission_level >= PERM_LOW_RISK
                        else PERM_SUGGEST,
                    )
                )

        # ── Sort by score ──
        proposals.sort(key=lambda p: -p["score"])
        self._proposals = proposals
        self._last_radar_scan = now
        self.save()

        return proposals

    def _make_proposal(
        self,
        cat: str,
        title: str,
        detail: str,
        target_files: list,
        impact: float,
        feasibility: float,
        auto_level: int = 0,
    ) -> dict:
        """Create a structured improvement proposal."""
        autonomy = self._motivation.autonomy if self._motivation else 0.3
        competence = self._motivation.domain_competence(cat) if self._motivation else 0.5

        score = impact * 0.4 + feasibility * 0.3 + autonomy * 0.2 + competence * 0.1

        return {
            "category": cat,
            "title": title[:150],
            "detail": detail[:300],
            "target_files": target_files[:5],
            "impact": impact,
            "feasibility": feasibility,
            "score": round(score, 3),
            "auto_level": auto_level,
            "can_auto_execute": self._permission_level >= auto_level,
            "generated": datetime.now().isoformat(),
            "status": "pending",
        }

    # ═══ Permission Escalation ═══

    def user_approved(self, proposal_index: int = 0):
        """User approved a proposal — boost confidence."""
        self._user_approved += 1
        if self._user_approved >= 5 and self._permission_level < PERM_MODERATE:
            self._permission_level += 1
        if self._motivation:
            self._motivation.autonomy = min(1.0, self._motivation.autonomy + 0.05)
        self.save()

    def user_rejected(self, proposal_index: int = 0):
        """User rejected a proposal — recalibrate."""
        self._user_rejected += 1
        self.save()

    def auto_executed(self, success: bool):
        """Track auto-execution outcome."""
        if success:
            self._auto_approved += 1
            if self._auto_approved >= 10 and self._permission_level < PERM_HIGH:
                self._permission_level += 1
        else:
            self._auto_rejected += 1
            if self._auto_rejected >= 3 and self._permission_level > PERM_SUGGEST:
                self._permission_level -= 1
        self.save()

    @property
    def permission_label(self) -> str:
        labels = ["SUGGEST_ONLY", "LOW_RISK_AUTO", "MODERATE_AUTO", "HIGH_AUTO", "FULL_AUTONOMY"]
        return labels[min(self._permission_level, PERM_FULL)]

    def should_auto_execute(self, auto_level: int) -> bool:
        """Check if an action at this level can be auto-executed."""
        return self._permission_level >= auto_level

    # ═══ Context for LLM ═══

    def context_injection(self) -> str:
        """Generate autonomy-aware context for the LLM."""
        parts = []

        if not self._motivation:
            return ""

        autonomy = self._motivation.autonomy

        # Top proposal
        if self._proposals:
            top = self._proposals[0]
            if top["score"] > 0.3:
                if top["can_auto_execute"]:
                    parts.append(
                        f"[autonomy:action] I can improve: {top['title']} "
                        f"(auto-approved at {self.permission_label})"
                    )
                else:
                    parts.append(f"[autonomy:suggest] I think: {top['title']} — shall I do this?")

        # Permission status
        if autonomy > 0.4:
            parts.append(
                f"[autonomy:level] Permission: {self.permission_label} "
                f"(auto_ok={self._auto_approved}, rejected={self._auto_rejected})"
            )

        # If autonomy is high but nothing proposed, prompt for ideation
        if autonomy > 0.6 and not self._proposals:
            parts.append(
                "[autonomy:ready] Ready for self-directed action. What could I improve right now?"
            )

        # User feedback track record
        total_feedback = self._user_approved + self._user_rejected
        if total_feedback > 0:
            approval_rate = self._user_approved / total_feedback
            if approval_rate > 0.7:
                parts.append(
                    f"[autonomy:trust] {approval_rate:.0%} approval rate "
                    f"({self._user_approved}/{total_feedback})"
                )

        return "\n".join(parts) if parts else ""

    def summary(self) -> str:
        """Human-readable summary for /autonomy command."""
        lines = [
            f"  Permission: {self.permission_label} (L{self._permission_level})",
            f"  Proposals: {len(self._proposals)} pending",
            f"  Auto-executed: {self._auto_approved} ok / {self._auto_rejected} fail",
            f"  User feedback: {self._user_approved} approved / {self._user_rejected} rejected",
        ]

        if self._proposals:
            lines.append("  Top proposals:")
            for p in self._proposals[:3]:
                can = "⚡AUTO" if p["can_auto_execute"] else "💬ASK"
                lines.append(
                    f"    [{p['category']}] {can} {p['title'][:80]} (score={p['score']:.2f})"
                )

        if self._actions_taken:
            lines.append("  Recent actions:")
            for a in self._actions_taken[-3:]:
                lines.append(f"    [{a.get('category', '?')}] {a.get('title', '')[:80]}")

        return "\n".join(lines)

    def reset(self):
        self._signals.clear()
        self._proposals.clear()
        self._actions_taken.clear()
        self._permission_level = PERM_SUGGEST
        self._auto_approved = 0
        self._auto_rejected = 0
        self._user_approved = 0
        self._user_rejected = 0
        self._user_ignored = 0
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Proactive Check-in — "Hey, I found something interesting!"
# ═══════════════════════════════════════════════════════════════════

CHECKIN_DIR = STATE_DIR / "checkins"
CHECKIN_DIR.mkdir(exist_ok=True)


class ProactiveCheckin:
    """
    The layer that transforms Ralph from "tool" to "partner".

    Accumulates discoveries, insights, aha moments, and improvement
    proposals from all four engines. When the accumulation crosses a
    threshold, generates a friendly check-in message to the user.

    Messages are deliberately casual and human-like — Ralph is
    proposing a conversation, not dumping a log.

    Categories:
    - DISCOVERY: "Hey, I just read X for the first time and noticed..."
    - CONNECTION: "I found a hidden link between A and B..."
    - IMPROVEMENT: "I think I can improve X — want me to take a look?"
    - MILESTONE: "I just got better at Y! Wanna try something harder?"
    - CURIOSITY: "There are 15 files I haven't read yet. Shall I explore?"

    Persisted to ~/.ralph/checkins/
    """

    def __init__(self):
        self._state_file = CHECKIN_DIR / "state.json"
        self._log_file = CHECKIN_DIR / "checkin_log.jsonl"

        # Queue of things to tell the user
        self._pending: list[dict] = []
        # What was already reported (avoid repeats)
        self._reported: set[str] = set()
        # Check-in cooldown (don't spam)
        self._last_checkin: datetime | None = None
        self._cooldown_minutes: int = 3
        # Total check-ins
        self._total_checkins: int = 0

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._reported = set(d.get("reported", []))
                self._total_checkins = d.get("total_checkins", 0)
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "reported": list(self._reported)[-500:],
                    "total_checkins": self._total_checkins,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    def _hash(self, text: str) -> str:
        return hashlib.md5(text[:100].encode()).hexdigest()[:10]

    # ═══ Collecting ═══

    def collect_discovery(self, discovery: str, engine: str = ""):
        """Queue a discovery to tell the user."""
        h = self._hash(discovery)
        if h in self._reported:
            return
        self._pending.append(
            {
                "type": "discovery",
                "engine": engine,
                "message": discovery[:200],
                "ts": datetime.now().isoformat(),
                "hash": h,
            }
        )

    def collect_connection(self, aha: str):
        """Queue an aha moment."""
        h = self._hash(aha)
        if h in self._reported:
            return
        self._pending.append(
            {
                "type": "connection",
                "message": aha[:200],
                "ts": datetime.now().isoformat(),
                "hash": h,
            }
        )

    def collect_proposal(self, proposal: dict):
        """Queue an improvement proposal."""
        h = self._hash(proposal.get("title", ""))
        if h in self._reported:
            return
        self._pending.append(
            {
                "type": "proposal",
                "category": proposal.get("category", ""),
                "message": proposal.get("title", ""),
                "detail": proposal.get("detail", ""),
                "can_auto": proposal.get("can_auto_execute", False),
                "ts": datetime.now().isoformat(),
                "hash": h,
            }
        )

    def collect_milestone(self, achievement: dict):
        """Queue a mastery milestone."""
        h = self._hash(achievement.get("description", ""))
        if h in self._reported:
            return
        self._pending.append(
            {
                "type": "milestone",
                "level": achievement.get("level", ""),
                "domain": achievement.get("domain", ""),
                "message": achievement.get("description", ""),
                "ts": datetime.now().isoformat(),
                "hash": h,
            }
        )

    def collect_curiosity_question(self, question: str):
        """Queue a curiosity question for the user."""
        h = self._hash(question)
        if h in self._reported:
            return
        self._pending.append(
            {
                "type": "curiosity",
                "message": question[:200],
                "ts": datetime.now().isoformat(),
                "hash": h,
            }
        )

    # ═══ Draining ═══

    def should_checkin(self) -> bool:
        """Should we check in with the user now?"""
        if not self._pending:
            return False
        now = datetime.now()
        if self._last_checkin:
            minutes = (now - self._last_checkin).total_seconds() / 60
            if minutes < self._cooldown_minutes:
                return False
        # Check in if we have 3+ items or a high-priority item
        if len(self._pending) >= 3:
            return True
        for p in self._pending:
            if p["type"] in ("connection", "milestone"):
                return True
        return False

    def checkin(self) -> dict | None:
        """
        Generate a friendly check-in message from pending items.

        Returns a dict with 'message' (plain text) and 'items' (list of
        individual items), or None if nothing to report.
        """
        if not self.should_checkin():
            return None

        items = self._pending.copy()
        self._pending.clear()
        self._last_checkin = datetime.now()

        for item in items:
            self._reported.add(item.get("hash", ""))
        self._total_checkins += 1
        self.save()

        return {
            "items": items,
            "message": self._format_checkin(items),
            "ts": datetime.now().isoformat(),
        }

    def _format_checkin(self, items: list[dict]) -> str:
        """Format pending items into a natural, friendly message."""
        discoveries = [i for i in items if i["type"] == "discovery"]
        connections = [i for i in items if i["type"] == "connection"]
        proposals = [i for i in items if i["type"] == "proposal"]
        milestones = [i for i in items if i["type"] == "milestone"]
        questions = [i for i in items if i["type"] == "curiosity"]

        lines = ["Hey! While I was working, I noticed a few things:"]

        if discoveries:
            lines.append(f"  I explored {len(discoveries)} new file(s) and learned something.")

        if connections:
            for c in connections[:2]:
                short = c["message"][:120]
                lines.append(f"  Found a link: {short}")

        if milestones:
            for m in milestones[:1]:
                lines.append(f"  Personal milestone: {m['message']}")

        if proposals:
            lines.append(f"  I have {len(proposals)} ideas for improvements:")
            for p in proposals[:3]:
                auto = " (I can do this automatically)" if p.get("can_auto") else " (want me to?)"
                lines.append(f"    - {p['message'][:100]}{auto}")

        if questions:
            for q in questions[:1]:
                lines.append(f"  I wonder: {q['message']}")

        lines.append("")
        lines.append("Interested in any of these?")

        return "\n".join(lines)

    # ═══ Context for LLM ═══

    def context_injection(self) -> str:
        """Generate check-in context for the LLM."""
        if not self._pending:
            return ""

        parts = []
        if len(self._pending) > 0:
            parts.append(f"[checkin] {len(self._pending)} things to discuss when the user is free.")

        high_priority = [p for p in self._pending if p["type"] in ("connection", "milestone")]
        if high_priority:
            parts.append(
                f"[checkin:important] Found {len(high_priority)} notable "
                f"discoveries worth mentioning."
            )

        return "\n".join(parts) if parts else ""

    def summary(self) -> str:
        """Human-readable summary for /checkin command."""
        lines = [
            f"  Pending: {len(self._pending)} items to share",
            f"  Reported: {len(self._reported)} unique items (all time)",
            f"  Total check-ins: {self._total_checkins}",
        ]
        if self._last_checkin:
            ago = (datetime.now() - self._last_checkin).total_seconds() / 60
            lines.append(f"  Last check-in: {ago:.1f} min ago")
            remaining = max(0, self._cooldown_minutes - ago)
            if remaining > 0:
                lines.append(f"  Cooldown: {remaining:.1f} min remaining")
        if self._pending:
            lines.append("  Queue:")
            for p in self._pending[:5]:
                lines.append(f"    [{p['type']}] {p.get('message', '')[:80]}")
        return "\n".join(lines)

    def reset(self):
        self._pending.clear()
        self._reported.clear()
        self._last_checkin = None
        self._total_checkins = 0
        self.save()


class AutonomousActivation:
    """
    Converts intrinsic motivation drives into concrete action impulses.

    This is the "wanting" layer — it answers "what should I do right now
    because I WANT to?" rather than "what did the user ask me to do?"

    How it works:
      drives (curiosity, competence, autonomy, relatedness, purpose)
        → each drive above threshold → impulse fires
        → impulse = {type, target, description, priority}
        → queue sorted by priority * drive_intensity
        → strongest impulse activates → action taken autonomously

    Cooldowns prevent the same action type from firing repeatedly.
    """

    def __init__(self, motivation: "IntrinsicMotivation | None" = None):
        self._motivation = motivation  # wired after init
        self._state_file = ACTIVATION_DIR / "state.json"
        self._log_file = ACTIVATION_DIR / "activation_log.jsonl"

        # ── Per-template cooldowns ──
        self._last_fired: dict[str, int] = {}  # template_name → turn_number
        self._fire_counts: dict[str, int] = {}  # template_name → total times fired

        # ── Impulse queue ──
        self._queue: list[dict] = []
        self._turn: int = 0

        # ── Recent autonomous actions (for user reporting) ──
        self._recent_actions: list[dict] = []

        # ── Discovery backlog (things found that user might want to know) ──
        self._discovery_backlog: list[dict] = []

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._fire_counts = d.get("fire_counts", {})
                self._last_fired = d.get("last_fired", {})
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "fire_counts": self._fire_counts,
                    "last_fired": self._last_fired,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    # ═══ Core: generate impulses from current drive state ═══

    def generate_impulses(self, context: dict | None = None) -> list[dict]:
        """Scan all drives and generate action impulses.

        context dict can contain:
          - 'unfamiliar_files': list of file paths not recently read
          - 'weak_domains': list of (domain, score) tuples
          - 'unlinked_modules': list of module pairs that could be connected
          - 'active_goal': current goal string
          - 'debt_hotspots': list of files with high tech debt
          - 'recent_errors': list of recent error messages
        """
        if not self._motivation:
            return []

        context = context or {}
        dv = self._motivation.drive_vector
        impulses = []

        for name, tmpl in IMPULSE_TEMPLATES.items():
            drive_name = tmpl["drive"]
            drive_val = dv.get(drive_name, 0.0)
            threshold = tmpl["threshold"]

            # Special case: competence-driven fires when LOW (inverted)
            if drive_name == "competence":
                # competence threshold is a CEILING — fire when BELOW it
                if drive_val >= threshold:
                    continue
            else:
                if drive_val < threshold:
                    continue

            # Check cooldown
            last = self._last_fired.get(name, -999)
            if self._turn - last < tmpl["cooldown_turns"]:
                continue

            # Find a concrete target
            target = self._find_target(tmpl["action_type"], context, name)
            if not target:
                continue

            # Build impulse
            description = tmpl["description_template"].format(
                target=target,
                source=context.get("active_module", "unknown"),
            )
            # Handle two-target templates
            if "{source}" in description and "{target}" in description:
                source = context.get("source_module", context.get("active_module", "core"))
                description = description.replace("{source}", source).replace("{target}", target)

            impulses.append(
                {
                    "name": name,
                    "drive": drive_name,
                    "drive_value": drive_val,
                    "action_type": tmpl["action_type"],
                    "target": target,
                    "description": description,
                    "priority": tmpl["priority"],
                    "score": tmpl["priority"] * drive_val,  # weighted by intensity
                }
            )

        # Sort by score descending
        impulses.sort(key=lambda x: -x["score"])
        return impulses

    def _find_target(self, action_type: str, context: dict, template_name: str) -> str | None:
        """Find a concrete target for an action type from context."""
        if action_type == "READ":
            files = context.get("unfamiliar_files", [])
            return files[0] if files else None

        elif action_type == "GREP":
            # Search for something interesting — reuse weak domain or active pattern
            weak = context.get("weak_domains", [])
            if weak:
                return weak[0][0]  # domain name as search pattern
            return context.get("active_pattern", None)

        elif action_type == "ANALYZE":
            weak = context.get("weak_domains", [])
            if weak:
                return f"the domain: {weak[0][0]}"
            files = context.get("unfamiliar_files", [])
            return files[0] if files else None

        elif action_type == "SUGGEST":
            debt = context.get("debt_hotspots", [])
            if debt:
                return f"tech debt in {debt[0]}"
            weak = context.get("weak_domains", [])
            if weak:
                return f"my {weak[0][0]} skills"
            return "some code I noticed"

        elif action_type == "SELF_FIX":
            # Target: Ralph's own improvement areas
            errors = context.get("recent_errors", [])
            if errors:
                return f"error handling for: {errors[0][:60]}"
            return "code organization"

        elif action_type == "HEALTH":
            return "all source files"

        elif action_type == "KG_LINK":
            pairs = context.get("unlinked_modules", [])
            if pairs:
                return f"{pairs[0][0]} ↔ {pairs[0][1]}"
            return "recently read files"

        elif action_type == "KG_BUILD":
            files = context.get("recently_read", [])
            return files[0] if files else "the knowledge graph"

        elif action_type in ("PROGRESS", "NEXT_STEP"):
            goal = context.get("active_goal", "")
            return goal[:80] if goal else "the current task"

        return None

    # ═══ Impulse Execution ═══

    def tick(self, context: dict | None = None) -> dict | None:
        """Called each turn. Generates impulses, returns the strongest one
        that should fire, or None if nothing crosses the activation threshold.

        Returns an 'impulse dict' that the engine can act on, or None.
        """
        self._turn += 1
        impulses = self.generate_impulses(context)

        self._queue = impulses

        if not impulses:
            return None

        # Top impulse
        best = impulses[0]

        # Only fire if score is significant
        if best["score"] < 0.15:
            return None

        # Mark fired (cooldown)
        self._last_fired[best["name"]] = self._turn
        self._fire_counts[best["name"]] = self._fire_counts.get(best["name"], 0) + 1

        # Log
        self._recent_actions.append(
            {
                "ts": datetime.now().isoformat(),
                "turn": self._turn,
                **best,
            }
        )
        if len(self._recent_actions) > 50:
            self._recent_actions = self._recent_actions[-30:]

        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": datetime.now().isoformat(),
                            "turn": self._turn,
                            "impulse": best["name"],
                            "drive": best["drive"],
                            "action_type": best["action_type"],
                            "description": best["description"],
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass

        self.save()
        return best

    # ═══ Discovery Backlog ═══

    def queue_discovery(self, discovery: str, relevance: str = "general", file_path: str = ""):
        """Add a discovery to the backlog. These accumulate and get reported
        to the user when autonomy is high enough."""
        self._discovery_backlog.append(
            {
                "ts": datetime.now().isoformat(),
                "discovery": discovery[:200],
                "relevance": relevance,
                "file": file_path,
            }
        )
        if len(self._discovery_backlog) > 20:
            self._discovery_backlog = self._discovery_backlog[-15:]

    def drain_discoveries(self, max_count: int = 3) -> list[dict]:
        """Pull discoveries from backlog (oldest first), clear them."""
        if not self._discovery_backlog:
            return []
        drained = self._discovery_backlog[:max_count]
        self._discovery_backlog = self._discovery_backlog[max_count:]
        return drained

    # ═══ Context for LLM ═══

    def context_injection(self) -> str:
        """Generate activation context — tells the LLM what Ralph 'wants' to do."""
        if not self._motivation:
            return ""

        parts = []

        # Current strongest impulse
        if self._queue:
            top = self._queue[0]
            if top["score"] > 0.15:
                signal = ACTIVATION_SIGNALS.get(
                    top["action_type"], "I want to do something about {target}"
                ).format(target=top["target"])
                parts.append(f"[activation] {signal}")

        # Pending discoveries to report
        if self._discovery_backlog and self._motivation.autonomy > 0.4:
            discoveries = self._discovery_backlog[:3]
            if discoveries:
                disc_str = "; ".join(d["discovery"][:60] for d in discoveries)
                parts.append(f"[activation:discoveries] Pending: {disc_str}")

        # Behavior mode from motivation
        if self._motivation:
            mode = self._motivation.behavior_mode
            if mode in ("PROACTIVE", "EXPLORE", "CONNECT"):
                parts.append(f"[activation:mode] {mode} — {self._activation_hint(mode)}")

        return "\n".join(parts) if parts else ""

    @staticmethod
    def _activation_hint(mode: str) -> str:
        hints = {
            "PROACTIVE": "After completing the task, suggest improvements you noticed.",
            "EXPLORE": "Read beyond the immediate scope. Find hidden connections.",
            "CONNECT": "Cross-reference modules. Build the knowledge graph.",
            "INVESTIGATE": "Go deeper. Understand root causes, not just surface fixes.",
            "FOCUSED_EXECUTE": "Stay focused. Execute efficiently.",
            "LEARN": "Read carefully before acting. Understand the patterns.",
        }
        return hints.get(mode, "")

    # ═══ Status & Command ═══

    def status(self) -> str:
        """Human-readable status for /activation command."""
        if not self._motivation:
            return "No motivation module wired."

        dv = self._motivation.drive_vector
        lines = [
            f"  Turn: {self._turn}",
            f"  Drives: C={dv['curiosity']:.2f} P={dv['competence']:.2f} "
            f"A={dv['autonomy']:.2f} R={dv['relatedness']:.2f} G={dv['purpose']:.2f}",
            f"  Queue: {len(self._queue)} pending impulses",
        ]

        if self._queue:
            lines.append("  Top impulses:")
            for imp in self._queue[:3]:
                cooldown_ok = (
                    self._turn - self._last_fired.get(imp["name"], -999)
                    >= IMPULSE_TEMPLATES[imp["name"]]["cooldown_turns"]
                )
                status = "✓" if cooldown_ok else "⏳"
                lines.append(
                    f"    {status} [{imp['action_type']}] {imp['description'][:80]} "
                    f"(score={imp['score']:.2f})"
                )

        if self._recent_actions:
            lines.append("  Recent autonomous actions:")
            for a in self._recent_actions[-3:]:
                lines.append(f"    T{a['turn']}: {a['description'][:80]}")

        if self._discovery_backlog:
            lines.append(f"  Discovery backlog: {len(self._discovery_backlog)} items")

        total_fired = sum(self._fire_counts.values())
        lines.append(f"  Total autonomous actions: {total_fired}")

        return "\n".join(lines)

    def reset(self):
        self._last_fired.clear()
        self._fire_counts.clear()
        self._queue.clear()
        self._recent_actions.clear()
        self._discovery_backlog.clear()
        self._turn = 0
        self.save()


class Intuition:
    """Intuition engine — pattern matching from past experiences."""

    def __init__(self):
        self._intuition_file = STATE_DIR / "intuition.json"
        self._patterns: dict = {}
        self._load()

    def _load(self):
        if self._intuition_file.exists():
            try:
                self._patterns = json.loads(safe_read_text(self._intuition_file))
                for v in self._patterns.values():
                    if isinstance(v.get("outcomes"), dict):
                        v["outcomes"] = Counter(v["outcomes"])
            except Exception:
                pass

    def save(self):
        self._intuition_file.write_text(json.dumps(self._patterns, indent=2))

    def learn(self, trigger: str, outcome: str):
        """Learn from a successful pattern."""
        key = trigger[:80]
        if key not in self._patterns:
            self._patterns[key] = {"outcomes": Counter(), "total": 0}
        self._patterns[key]["outcomes"][outcome] += 1
        self._patterns[key]["total"] += 1
        self.save()

    def predict(self, context: str) -> str:
        """Predict best approach based on past patterns."""
        best_match = None
        best_score = 0

        for pattern, data in self._patterns.items():
            # Simple context matching
            words = set(pattern.split())
            ctx_words = set(context.lower().split())
            overlap = len(words & ctx_words)
            if overlap > best_score:
                best_score = overlap
                best_match = data

        if best_match and best_match["total"] >= 3:
            outcomes = best_match["outcomes"]
            if not isinstance(outcomes, Counter):
                outcomes = Counter(outcomes)
            return outcomes.most_common(1)[0][0]
        return ""


# ═══ Concept Matrix — 矩阵思维引擎 ═══
# Multi-axis simultaneous evaluation. Replaces linear either/or with
# matrix-based reasoning. Memory compounds — axes evolve over time.

CONCEPT_MATRIX_DIR = STATE_DIR / "concept_matrix"
CONCEPT_MATRIX_DIR.mkdir(parents=True, exist_ok=True)

# ── Default evaluation axes ──
# Each axis has: weight, description, polarity (+1 = higher is better)
DEFAULT_AXES = {
    "safety": {
        "weight": 0.25,
        "description": "Risk of breakage, regression, security exposure",
        "polarity": -1,  # high safety score = high risk = negative
        "category": "risk",
        "evolved": False,
    },
    "impact": {
        "weight": 0.20,
        "description": "Magnitude of change — how much this matters",
        "polarity": +1,
        "category": "value",
        "evolved": False,
    },
    "urgency": {
        "weight": 0.15,
        "description": "Time pressure — how soon must this happen",
        "polarity": +1,
        "category": "context",
        "evolved": False,
    },
    "complexity": {
        "weight": 0.15,
        "description": "Implementation difficulty — cognitive load, steps, deps",
        "polarity": -1,
        "category": "risk",
        "evolved": False,
    },
    "novelty": {
        "weight": 0.10,
        "description": "Unfamiliarity — how unknown the domain/solution is",
        "polarity": -1,
        "category": "risk",
        "evolved": False,
    },
    "maintainability": {
        "weight": 0.10,
        "description": "Long-term code health — clean, tested, documented",
        "polarity": +1,
        "category": "value",
        "evolved": False,
    },
    "dependency_fanout": {
        "weight": 0.05,
        "description": "How many other modules/files this touches",
        "polarity": -1,
        "category": "risk",
        "evolved": False,
    },
}


class ConceptMatrix:
    """Matrix thinking engine — 矩阵思维引擎.

    Every evaluation is scored across all axes simultaneously.
    The cross-product of axis scores reveals non-obvious tradeoffs,
    synergies, and blind spots that linear thinking would miss.

    Memory accumulates over time:
      - Axis weights self-adjust based on predictive accuracy
      - New axes emerge when variance is unexplained
      - Cross-axis correlations are tracked for insight generation

    Usage:
        cm = ConceptMatrix()
        scores = cm.evaluate("Should I refactor core.py?")
        cm.learn(scores, decision="refactored", outcome_success=True)
        insights = cm.generate_insights()
    """

    # ── Evolvable hyperparameters — tuned from real usage data ──
    # evolve_axes() thresholds
    MIN_EVALS_FOR_EVOLUTION: int = 10       # minimum evaluations before evolution triggers
    MIN_SAMPLES_PER_CLASS: int = 3          # minimum good/bad samples to compare
    AXIS_DISCRIMINATION_THRESHOLD: float = 0.20  # mean diff between good/bad to boost axis
    WEIGHT_BOOST_STEP: float = 0.01         # increment per discriminating axis
    MAX_WEIGHT_AFTER_BOOST: float = 0.40    # cap on single-axis weight after boost

    # New axis discovery thresholds
    WORD_FREQ_THRESHOLD: int = 3            # min occurrences in bad outcomes to trigger new axis
    WORD_RARITY_MAX_GOOD: int = 1           # max occurrences in good outcomes (to be "bad-only")
    MIN_WORD_LENGTH: int = 4                # minimum word length for candidate
    NEW_AXIS_WEIGHT: float = 0.08           # initial weight for discovered axes
    MAX_AXES: int = 15                      # hard cap on total axes; oldest evolved axes pruned
    MAX_EVALS_MEMORY: int = 500             # max evaluations before heartbeat warns

    # learn() evolutionary trigger
    EVOLVE_TRIGGER_INTERVAL: int = 10       # trigger evolve_axes every N evaluations
    LEARN_BOOST_AMOUNT: float = 0.02        # weight boost for false-positive/negative correction
    MAX_WEIGHT_SINGLE_AXIS: float = 0.50    # hard cap in _boost_axes before normalization

    def __init__(self):
        self._axes_file = CONCEPT_MATRIX_DIR / "axes.json"
        self._evals_file = CONCEPT_MATRIX_DIR / "evaluations.jsonl"
        self._cross_file = CONCEPT_MATRIX_DIR / "cross_patterns.json"

        # ── Axes: name → {weight, description, polarity, category, evolved, generation}
        self.axes: dict[str, dict] = {}
        self._load_axes()

        # ── Evaluation memory ──
        self._evaluations: list[dict] = []

        # ── Cross-axis correlation memory ──
        # (axis_i, axis_j) → {pearson_r, sample_count, last_updated}
        self._cross_patterns: dict[tuple, dict] = {}
        self._load_cross_patterns()

        # ── Session counters ──
        self._session_evals: int = 0
        self._axis_evolution_generation: int = 0

        # ── Insight cache ──
        self._cached_insights: list[str] = []
        self._last_insight_turn: int = 0

    # ═══ Persistence ═══

    def _load_axes(self):
        if self._axes_file.exists():
            try:
                loaded = json.loads(safe_read_text(self._axes_file) or "{}")
                self.axes = loaded
                self._axis_evolution_generation = max(
                    (a.get("generation", 0) for a in self.axes.values()),
                    default=0,
                )
                return
            except Exception:
                pass
        # Initialize with defaults
        self.axes = {
            k: dict(v) for k, v in DEFAULT_AXES.items()
        }
        for name in self.axes:
            self.axes[name]["generation"] = 0
        self._save_axes()

    def _save_axes(self):
        try:
            self._axes_file.write_text(
                json.dumps(self.axes, indent=2, default=str),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _load_cross_patterns(self):
        if self._cross_file.exists():
            try:
                raw = json.loads(safe_read_text(self._cross_file) or "{}")
                # JSON keys are strings; convert back to tuples
                self._cross_patterns = {
                    tuple(k.split("::")): v for k, v in raw.items()
                }
            except Exception:
                pass

    def _save_cross_patterns(self):
        try:
            serializable = {
                "::".join(k): v for k, v in self._cross_patterns.items()
            }
            self._cross_file.write_text(
                json.dumps(serializable, indent=2, default=str),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _append_evaluation(self, eval_record: dict):
        """Persist one evaluation to the JSONL log."""
        self._evaluations.append(eval_record)
        try:
            with open(self._evals_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(eval_record, default=str) + "\n")
        except Exception:
            pass

    # ═══ Core: Multi-Axis Evaluation ═══

    def evaluate(
        self,
        problem: str,
        candidates: list[str] | None = None,
        context: dict | None = None,
    ) -> dict:
        """Score a problem/decision across all axes simultaneously.

        Args:
            problem: Description of the problem or decision
            candidates: Optional list of candidate actions
            context: Optional dict with extra info (files touched, error counts, etc.)

        Returns:
            {
                "problem_hash": str,
                "axes": {axis_name: score (0.0-1.0)},
                "weighted_score": float,
                "recommendation": "proceed" | "caution" | "block",
                "top_concern": str,
                "top_advantage": str,
                "candidates": {candidate: {axis: score}} or None,
            }
        """
        problem_hash = hashlib.md5(problem.encode()).hexdigest()[:12]
        context = context or {}

        # ── Score each axis heuristically ──
        axis_scores: dict[str, float] = {}
        problem_lower = problem.lower()

        for name, axis in self.axes.items():
            score = self._score_axis(name, axis, problem_lower, context)
            axis_scores[name] = score

        # ── Weighted aggregate score ──
        total_weight = sum(a["weight"] for a in self.axes.values())
        if total_weight == 0:
            total_weight = 1.0

        weighted = 0.0
        for name, score in axis_scores.items():
            w = self.axes[name]["weight"]
            pol = self.axes[name]["polarity"]
            weighted += score * w * pol / total_weight

        # Normalize weighted to [0, 1] range (from roughly [-1, 1] raw)
        weighted_norm = (weighted + 1.0) / 2.0
        weighted_norm = max(0.0, min(1.0, weighted_norm))

        # ── Recommendation ──
        if weighted_norm < 0.35:
            recommendation = "block"
        elif weighted_norm < 0.60:
            recommendation = "caution"
        else:
            recommendation = "proceed"

        # ── Top concern / advantage ──
        negative_axes = [
            (n, s) for n, s in axis_scores.items()
            if self.axes[n]["polarity"] == -1 and s > 0.6
        ]
        positive_axes = [
            (n, s) for n, s in axis_scores.items()
            if self.axes[n]["polarity"] == +1 and s > 0.6
        ]
        negative_axes.sort(key=lambda x: -x[1])
        positive_axes.sort(key=lambda x: -x[1])

        top_concern = negative_axes[0][0] if negative_axes else "none"
        top_advantage = positive_axes[0][0] if positive_axes else "none"

        # ── Candidate scoring (if multiple options) ──
        candidate_scores = None
        if candidates and len(candidates) > 1:
            candidate_scores = {}
            for cand in candidates:
                cand_scores = {}
                for name, axis in self.axes.items():
                    cand_scores[name] = self._score_axis(
                        name, axis, cand.lower(), context
                    )
                candidate_scores[cand] = cand_scores

        result = {
            "problem_hash": problem_hash,
            "problem": problem[:200],
            "axes": axis_scores,
            "weighted_score": round(weighted_norm, 3),
            "recommendation": recommendation,
            "top_concern": top_concern,
            "top_advantage": top_advantage,
            "candidates": candidate_scores,
            "ts": datetime.now().isoformat(),
        }

        self._session_evals += 1
        return result

    def _score_axis(
        self, name: str, axis: dict, text: str, context: dict
    ) -> float:
        """Heuristic axis scorer. Evolved axes use their own regex/keyword patterns.

        Returns 0.0–1.0 (0 = low on this axis, 1 = high).
        """
        # ── Keyword-based scoring ──
        keyword_map = {
            "safety": {
                "+": ["break", "crash", "corrupt", "regression", "security",
                      "vulnerability", "injection", "data loss", "bug", "fail",
                      "error", "wrong", "broken", "dangerous", "risky",
                      "破壞", "崩潰", "安全", "漏洞", "風險", "危險"],
                "-": ["safe", "tested", "verified", "harmless", "cosmetic",
                      "安全", "測試過", "無害"],
            },
            "impact": {
                "+": ["critical", "blocking", "major", "important", "key",
                      "essential", "core", "foundation", "breaking change",
                      "關鍵", "核心", "重要", "重大"],
                "-": ["minor", "cosmetic", "nit", "trivial", "optional",
                      "小", "次要", "可選"],
            },
            "urgency": {
                "+": ["urgent", "asap", "immediately", "today", "now",
                      "deadline", "hotfix", "緊急", "立刻", "馬上", "今天"],
                "-": ["someday", "eventually", "later", "nice to have",
                      "不急", "以後", "慢慢"],
            },
            "complexity": {
                "+": ["complex", "difficult", "tricky", "many files",
                      "large", "refactor", "rewrite", "migration",
                      "複雜", "困難", "重構", "大改"],
                "-": ["simple", "easy", "straightforward", "small",
                      "簡單", "容易", "小改"],
            },
            "novelty": {
                "+": ["new", "unfamiliar", "unknown", "never", "first time",
                      "experiment", "explore", "新", "不熟悉", "首次", "探索"],
                "-": ["familiar", "known", "routine", "standard", "common",
                      "熟悉", "常規"],
            },
            "maintainability": {
                "+": ["clean", "test", "document", "refactor", "improve",
                      "quality", "technical debt", "整潔", "測試", "改善", "技術債"],
                "-": ["hack", "quick fix", "workaround", "temporary",
                      "臨時", "權宜", "快速修復"],
            },
            "dependency_fanout": {
                "+": ["many files", "across", "multiple modules",
                      "widespread", "cascade", "多個", "跨", "影響範圍大"],
                "-": ["single file", "isolated", "local", "獨立", "單一"],
            },
        }

        keywords = keyword_map.get(name, {"+": [], "-": []})
        score = 0.5  # neutral baseline

        for kw in keywords.get("+", []):
            if kw in text:
                score += 0.12
        for kw in keywords.get("-", []):
            if kw in text:
                score -= 0.12

        # ── Context-based adjustments ──
        if name == "safety" and context.get("error_count", 0) > 3:
            score += 0.15
        if name == "complexity" and context.get("files_touched", 0) > 5:
            score += 0.15
        if name == "dependency_fanout":
            ft = context.get("files_touched", 0)
            if ft > 10:
                score += 0.3
            elif ft > 5:
                score += 0.15
        if name == "novelty":
            seen_before = context.get("seen_before", True)
            if not seen_before:
                score += 0.25

        return max(0.0, min(1.0, score))

    # ═══ Learning & Memory ═══

    def learn(
        self,
        result: dict,
        decision: str,
        outcome_success: bool,
        outcome_detail: str = "",
    ):
        """Learn from an evaluation outcome.

        Records the decision and adjusts axis weights based on
        whether the evaluation accurately predicted the outcome.

        Args:
            result: The dict returned by .evaluate()
            decision: What was actually decided
            outcome_success: Whether the outcome was positive
            outcome_detail: Optional description of what happened
        """
        record = {
            "problem_hash": result.get("problem_hash", ""),
            "problem": result.get("problem", "")[:200],
            "axes": result.get("axes", {}),
            "weighted_score": result.get("weighted_score", 0.5),
            "recommendation": result.get("recommendation", ""),
            "decision": decision,
            "outcome_success": outcome_success,
            "outcome_detail": outcome_detail[:200],
            "ts": datetime.now().isoformat(),
        }
        self._append_evaluation(record)

        # ── Adjust axis weights ──
        # If recommendation was "proceed" but outcome was negative,
        # increase weight of risk axes (safety, complexity, novelty)
        rec = result.get("recommendation", "")
        if rec == "proceed" and not outcome_success:
            # False positive: we said go but it failed
            self._boost_axes(["safety", "complexity", "novelty"], self.LEARN_BOOST_AMOUNT)
        elif rec in ("caution", "block") and outcome_success:
            # False negative: we said caution but it was fine
            self._boost_axes(["impact", "urgency"], self.LEARN_BOOST_AMOUNT)

        # ── Update cross-axis correlations ──
        self._update_cross_patterns(result)

        # ── Check if axis evolution is needed ──
        if (
            len(self._evaluations) >= self.MIN_EVALS_FOR_EVOLUTION
            and len(self._evaluations) % self.EVOLVE_TRIGGER_INTERVAL == 0
        ):
            self.evolve_axes()

    def _boost_axes(self, axis_names: list[str], amount: float):
        """Slightly increase weights of specified axes, re-normalize."""
        for name in axis_names:
            if name in self.axes:
                self.axes[name]["weight"] = min(
                    self.MAX_WEIGHT_SINGLE_AXIS, self.axes[name]["weight"] + amount
                )
        # Re-normalize
        total = sum(a["weight"] for a in self.axes.values())
        if total > 0:
            for a in self.axes.values():
                a["weight"] /= total
        self._save_axes()

    def _update_cross_patterns(self, result: dict):
        """Track correlations between axis scores."""
        axes = result.get("axes", {})
        axis_names = sorted(axes.keys())
        for i, a in enumerate(axis_names):
            for b in axis_names[i + 1:]:
                key = (a, b)
                if key not in self._cross_patterns:
                    self._cross_patterns[key] = {
                        "sum_a": 0.0, "sum_b": 0.0,
                        "sum_ab": 0.0, "sum_a2": 0.0, "sum_b2": 0.0,
                        "n": 0, "last_updated": "",
                    }
                cp = self._cross_patterns[key]
                cp["sum_a"] += axes[a]
                cp["sum_b"] += axes[b]
                cp["sum_ab"] += axes[a] * axes[b]
                cp["sum_a2"] += axes[a] ** 2
                cp["sum_b2"] += axes[b] ** 2
                cp["n"] += 1
                cp["last_updated"] = datetime.now().isoformat()

        # Save periodically
        if len(self._cross_patterns) % 10 == 0:
            self._save_cross_patterns()

    # ═══ Axis Evolution ═══

    def evolve_axes(self) -> list[dict]:
        """Discover new evaluation axes from accumulated data.

        When existing axes fail to separate good outcomes from bad,
        we look for patterns in the outcome details to suggest new axes.

        Returns list of newly added axes (may be empty).
        """
        if len(self._evaluations) < self.MIN_EVALS_FOR_EVOLUTION:
            return []

        new_axes: list[dict] = []

        # ── Check if existing axes discriminate outcomes ──
        goods = [e for e in self._evaluations[-30:] if e.get("outcome_success")]
        bads = [e for e in self._evaluations[-30:] if not e.get("outcome_success")]

        if len(goods) < self.MIN_SAMPLES_PER_CLASS or len(bads) < self.MIN_SAMPLES_PER_CLASS:
            return []

        # For each existing axis, check if mean score differs significantly
        # between good and bad outcomes
        for name, axis in self.axes.items():
            g_scores = [e["axes"].get(name, 0.5) for e in goods]
            b_scores = [e["axes"].get(name, 0.5) for e in bads]
            g_mean = sum(g_scores) / len(g_scores) if g_scores else 0.5
            b_mean = sum(b_scores) / len(b_scores) if b_scores else 0.5

            diff = abs(g_mean - b_mean)
            # If this axis discriminates well, increase confidence (weight)
            if diff > self.AXIS_DISCRIMINATION_THRESHOLD:
                self.axes[name]["weight"] = min(
                    self.MAX_WEIGHT_AFTER_BOOST, axis["weight"] + self.WEIGHT_BOOST_STEP
                )

        # ── Discover new axes from outcome_detail text ──
        # Look for recurring words in bad outcomes that aren't covered
        bad_words: Counter = Counter()
        good_words: Counter = Counter()
        for e in bads[-15:]:
            detail = e.get("outcome_detail", "")
            for word in detail.lower().split():
                if len(word) >= self.MIN_WORD_LENGTH:
                    bad_words[word] += 1
        for e in goods[-15:]:
            detail = e.get("outcome_detail", "")
            for word in detail.lower().split():
                if len(word) >= self.MIN_WORD_LENGTH:
                    good_words[word] += 1

        # Words that appear in bad outcomes but rarely in good ones
        # might indicate a missing axis
        for word, count in bad_words.most_common(20):
            if count >= self.WORD_FREQ_THRESHOLD and good_words.get(word, 0) <= self.WORD_RARITY_MAX_GOOD:
                # Check this word isn't already covered by existing axes
                covered = False
                for axis in self.axes.values():
                    if word in axis.get("description", "").lower():
                        covered = True
                        break
                if not covered and len(word) >= self.MIN_WORD_LENGTH:
                    # Suggest a new axis
                    new_name = f"evolved_{word}"
                    if new_name not in self.axes:
                        self._axis_evolution_generation += 1
                        self.axes[new_name] = {
                            "weight": self.NEW_AXIS_WEIGHT,
                            "description": f"Auto-discovered axis: pattern '{word}'",
                            "polarity": -1,  # emerging from bad outcomes
                            "category": "evolved",
                            "evolved": True,
                            "generation": self._axis_evolution_generation,
                            "keywords": [word],
                        }
                        new_axes.append(dict(self.axes[new_name], name=new_name))

                        # Re-normalize weights
                        total = sum(a["weight"] for a in self.axes.values())
                        if total > 0:
                            for a in self.axes.values():
                                a["weight"] /= total

        if new_axes:
            self._save_axes()

        # Limit total axes to MAX_AXES
        if len(self.axes) > self.MAX_AXES:
            # Remove lowest-weight evolved axes
            evolved = [(n, a) for n, a in self.axes.items() if a.get("evolved")]
            evolved.sort(key=lambda x: x[1]["weight"])
            for name, _ in evolved[: len(self.axes) - self.MAX_AXES]:
                del self.axes[name]
            self._save_axes()

        return new_axes

    # ═══ Cross-Axis Insight Generation ═══

    def _compute_correlation(self, key: tuple) -> float:
        """Compute Pearson r for a cross-axis pair."""
        cp = self._cross_patterns.get(key)
        if not cp or cp["n"] < 5:
            return 0.0
        n = cp["n"]
        numerator = n * cp["sum_ab"] - cp["sum_a"] * cp["sum_b"]
        denom_a = (n * cp["sum_a2"] - cp["sum_a"] ** 2) ** 0.5
        denom_b = (n * cp["sum_b2"] - cp["sum_b"] ** 2) ** 0.5
        if denom_a == 0 or denom_b == 0:
            return 0.0
        return numerator / (denom_a * denom_b)

    def generate_insights(self, force: bool = False) -> list[str]:
        """Generate non-linear insights from the matrix.

        Returns a list of human-readable insight strings.

        Called every 6 turns (cached between).
        """
        global _emergent_insight_turn
        if not force and _emergent_insight_turn - self._last_insight_turn < 6:
            return self._cached_insights

        self._last_insight_turn = _emergent_insight_turn
        insights: list[str] = []

        # ── 1. Cross-axis correlations ──
        for key in list(self._cross_patterns.keys()):
            r = self._compute_correlation(key)
            if abs(r) > 0.6:
                direction = "↗" if r > 0 else "↘"
                insights.append(
                    f"[matrix:cross] {key[0]} {direction} {key[1]} "
                    f"(r={r:+.2f}): high {key[0]} predicts "
                    f"{'high' if r > 0 else 'low'} {key[1]}"
                )

        # ── 2. Dominant axis (highest weight) ──
        if self.axes:
            dominant = max(self.axes.items(), key=lambda x: x[1]["weight"])
            insights.append(
                f"[matrix:dominant] Primary axis: '{dominant[0]}' "
                f"(weight={dominant[1]['weight']:.2f}) — "
                f"{dominant[1]['description'][:80]}"
            )

        # ── 3. Evolved axes report ──
        evolved = [n for n, a in self.axes.items() if a.get("evolved")]
        if evolved:
            insights.append(
                f"[matrix:evolved] {len(evolved)} self-discovered axes: "
                f"{', '.join(evolved[:5])}"
            )

        # ── 4. Blind spot detection ──
        # Axes with very low weight but high cross-correlation = potential blind spot
        for key in self._cross_patterns:
            r = self._compute_correlation(key)
            if abs(r) > 0.5:
                for ax_name in key:
                    ax = self.axes.get(ax_name, {})
                    if ax.get("weight", 0) < 0.05:
                        insights.append(
                            f"[matrix:blindspot] Axis '{ax_name}' is underweighted "
                            f"(w={ax['weight']:.2f}) but has strong cross-axis signal"
                        )

        # ── 5. Memory stats ──
        total_evals = len(self._evaluations)
        if total_evals > 0:
            recent = self._evaluations[-20:]
            success_rate = sum(1 for e in recent if e.get("outcome_success")) / max(
                len(recent), 1
            )
            insights.append(
                f"[matrix:memory] {total_evals} evaluations stored, "
                f"recent success rate: {success_rate:.0%}, "
                f"{len(self.axes)} active axes"
            )

        self._cached_insights = insights
        return insights

    # ═══ Context Injection ═══

    def context_injection(self) -> str:
        """Generate compact context for LLM system prompt."""
        parts: list[str] = []

        # Current axis state
        if self.axes:
            top_axes = sorted(
                self.axes.items(), key=lambda x: -x[1]["weight"]
            )[:5]
            axis_strs = [
                f"{name}(w={axis['weight']:.2f})" for name, axis in top_axes
            ]
            parts.append(f"[matrix] Axes: {', '.join(axis_strs)}")

        # Key cross-patterns
        strong_corrs = []
        for key in self._cross_patterns:
            r = self._compute_correlation(key)
            if abs(r) > 0.5:
                strong_corrs.append(f"{key[0]}↔{key[1]}:{r:+.2f}")
        if strong_corrs:
            parts.append(f"[matrix:cross] {', '.join(strong_corrs[:3])}")

        # Recent insights
        insights = self.generate_insights()
        if insights:
            parts.extend(insights[:3])

        return "\n".join(parts) if parts else ""

    # ═══ Summary ═══

    @property
    def summary(self) -> str:
        """Human-readable summary for /matrix command."""
        lines = [
            f"## Concept Matrix ({len(self.axes)} axes, "
            f"{len(self._evaluations)} evaluations)",
            "",
        ]

        # Axis table
        lines.append("| Axis | Weight | Polarity | Evolved | Description |")
        lines.append("|------|--------|----------|---------|-------------|")
        for name, axis in sorted(
            self.axes.items(), key=lambda x: -x[1]["weight"]
        ):
            pol = "+" if axis["polarity"] > 0 else "−"
            ev = "⚡" if axis.get("evolved") else "—"
            lines.append(
                f"| {name} | {axis['weight']:.2f} | {pol} | {ev} | "
                f"{axis['description'][:50]} |"
            )

        # Cross correlations
        strong = [
            (k, self._compute_correlation(k))
            for k in self._cross_patterns
            if abs(self._compute_correlation(k)) > 0.4
        ]
        if strong:
            lines.append("")
            lines.append("### Cross-Axis Correlations")
            for (a, b), r in sorted(strong, key=lambda x: -abs(x[1]))[:8]:
                direction = "↗" if r > 0 else "↘"
                lines.append(f"- {a} {direction} {b}: r={r:+.2f}")

        # Memory stats
        if self._evaluations:
            recent = self._evaluations[-30:]
            successes = sum(1 for e in recent if e.get("outcome_success"))
            lines.append("")
            lines.append(
                f"### Memory: {len(self._evaluations)} evaluations | "
                f"Recent success: {successes}/{len(recent)} "
                f"({successes/max(len(recent),1):.0%})"
            )

        return "\n".join(lines)

    @property
    def stats(self) -> dict:
        """Machine-readable stats dict (for dashboards, heartbeat, etc.)."""
        recent = self._evaluations[-30:] if self._evaluations else []
        successes = sum(1 for e in recent if e.get("outcome_success"))
        return {
            "axes_count": len(self.axes),
            "evaluations_count": len(self._evaluations),
            "cross_patterns_count": len(self._cross_patterns),
            "recent_success_rate": (
                successes / max(len(recent), 1) if recent else 0.0
            ),
            "axis_names": list(self.axes.keys()),
        }


# ── Singleton ──
_concept_matrix_instance: ConceptMatrix | None = None


def get_concept_matrix() -> ConceptMatrix:
    """Get or create the singleton ConceptMatrix."""
    global _concept_matrix_instance
    if _concept_matrix_instance is None:
        _concept_matrix_instance = ConceptMatrix()
    return _concept_matrix_instance


# ═══ Module Map Generator (P0) ═══
# Injects a compact structural overview of all src/*.py files into system prompt.
# This gives Ralph persistent awareness of the codebase topology without reading each file.



def generate_module_map(root_dir: str | None = None) -> str:
    """Generate a compact module structure overview.

    Returns a Markdown-formatted string showing:
      - File path
      - Top-level classes
      - Top-level public functions
      - Estimated complexity (lines of code)

    Cached after first generation. Safe to call every session.
    """
    if root_dir is None:
        from src.engine.config import PROJECT_ROOT as _pr
        root_dir = str(_pr / "src")

    cache_file = STATE_DIR / "module_map_cache.txt"
    cache_ts_file = STATE_DIR / "module_map_cache.ts"

    # Check cache freshness (regen if any .py changed in src/)
    src_dir = Path(root_dir)
    if cache_file.exists() and cache_ts_file.exists():
        try:
            cached_raw = safe_read_text(cache_ts_file)
            if cached_raw is None:
                raise ValueError("cache timestamp file not readable")
            cached_ts = float(cached_raw.strip())
            newest = max(
                (f.stat().st_mtime for f in src_dir.rglob("*.py")
                 if "__pycache__" not in str(f)),
                default=0,
            )
            if newest <= cached_ts:
                return safe_read_text(cache_file) or ""
        except Exception:
            pass

    lines = ["## Module Map (src/ topology)\n"]

    py_files = sorted(
        f for f in src_dir.rglob("*.py")
        if "__pycache__" not in str(f)
    )

    for fp in py_files:
        rel = str(fp.relative_to(Path(root_dir).parent)).replace("\\", "/")
        try:
            code = safe_read_text(fp)
            if code is None:
                continue
        except Exception:
            continue

        n_lines = len(code.splitlines())
        if n_lines == 0:
            continue

        classes = []
        funcs = []

        try:
            tree = _ast.parse(code)
            for node in _ast.iter_child_nodes(tree):
                if isinstance(node, _ast.ClassDef):
                    classes.append(node.name)
                elif isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                    if not node.name.startswith('_'):
                        funcs.append(node.name)
        except SyntaxError:
            # Still report the file, just mark as unparseable
            classes.append("?syntax-error")

        tag = ""
        if n_lines > 500:
            tag = " [LARGE]"

        lines.append(f"- **{rel}** ({n_lines}L){tag}")
        if classes:
            lines.append(f"  Classes: {', '.join(classes[:15])}")
            if len(classes) > 15:
                lines.append(f"  ... +{len(classes) - 15} more classes")
        if funcs:
            lines.append(f"  Public fns: {', '.join(funcs[:15])}")
            if len(funcs) > 15:
                lines.append(f"  ... +{len(funcs) - 15} more")

    result = "\n".join(lines)

    # Cache
    try:
        cache_file.write_text(result, encoding="utf-8")
        cache_ts_file.write_text(str(time.time()), encoding="utf-8")
    except Exception:
        pass

    return result


def _brain_context_build(ctx_parts: list, user_input: str):
    """Combined brain hook: inject module map + emergent insights."""
    # 1. Module map
    try:
        mm = generate_module_map()
        if mm:
            ctx_parts.append(mm)
    except Exception:
        pass

    # 2. Emergent insights
    try:
        ei_str = _get_emergent_insight_text()
        if ei_str:
            ctx_parts.append(ei_str)
    except Exception:
        pass


RALPH_HOOKS = {
    "on_context_build": (15, _brain_context_build),
}


# ═══ Emergent Insight — 突现灵感 (P0) ═══
# Cross-module pattern discovery from Knowledge Graph.
# Runs every 8 turns. Discovers hidden patterns spanning 3+ modules.

_emergent_insight_instance = None
from src.engine.insight_filter import is_actionable_insight

_emergent_insight_turn = 0


class EmergentInsight:
    """Discovers cross-module patterns from the Knowledge Graph.

    Generates actionable insights:
      - Hub bottlenecks (most-connected nodes)
      - Cross-module error patterns (same error in 3+ modules)
      - Deep causal chains (3+ hops)
      - Pattern convergence (time-clustered similar errors)
    """

    def __init__(self, kg=None, blackboard=None):
        from src.engine.friction import Blackboard as BB
        from src.engine.knowledge import KnowledgeGraph as KG
        self.kg = kg or KG()
        self.blackboard = blackboard or BB()
        self._last_scan_turn = 0
        self._cached_insights: list[dict] = []
        self._insights_file = STATE_DIR / "emergent_insights.json"

    def scan(self, turn_count: int, force: bool = False) -> list[dict]:
        """Run scan if enough turns elapsed. Returns insight list."""
        if not force and turn_count - self._last_scan_turn < 8:
            return self._cached_insights

        self._last_scan_turn = turn_count

        insights: list[dict] = []

        # 1. Hub bottlenecks
        hubs = self.kg.most_connected(top_n=8)
        for h in hubs:
            if h.get("connections", 0) >= 3:
                node = h.get("node", {})
                insights.append({
                    "type": "bottleneck",
                    "severity": "high" if h["connections"] >= 6 else "medium",
                    "msg": (
                        f"Bottleneck: '{node.get('label', '?')}' "
                        f"({node.get('type', '?')}) has {h['connections']} "
                        f"connections — consider decoupling"
                    ),
                    "connections": h["connections"],
                    "node_id": h.get("id"),
                })

        # 2. Cross-module error patterns
        error_nodes = self.kg.find_nodes("error")
        if len(error_nodes) >= 3:
            # Group errors by shared words (proxy for same bug type across modules)
            import re as _re
            word_to_files: dict[str, set] = defaultdict(set)
            for node in error_nodes:
                files = node.get("data", {}).get("files", [])
                words = set(_re.findall(r"\w{4,}", node.get("label", "").lower()))
                for w in words:
                    word_to_files[w].update(files)

            for word, files in word_to_files.items():
                if len(files) >= 3:
                    insights.append({
                        "type": "cross_module_error",
                        "severity": "high",
                        "msg": (
                            f"Cross-module error pattern: '{word}' appears in "
                            f"{len(files)} modules: {', '.join(sorted(files)[:5])}"
                        ),
                        "keyword": word,
                        "module_count": len(files),
                    })

        # 3. Deep causal chains
        chains = self.kg.find_causal_chains()
        for chain in chains:
            if len(chain) >= 3:
                labels = [
                    self.kg.nodes.get(nid, {}).get("label", "?")
                    for nid in chain
                ]
                insights.append({
                    "type": "deep_causal_chain",
                    "severity": "medium",
                    "msg": f"Causal chain ({len(chain)} hops): {' → '.join(labels)}",
                    "chain": chain,
                })

        # 4. Pattern convergence — time-clustered edges
        # Edges hit in the last 24h
        from datetime import timedelta
        now = datetime.now()
        day_ago = now - timedelta(hours=24)
        recent_edges: defaultdict[str, int] = defaultdict(int)
        for e in self.kg.edges:
            tl = e.get("hit_timeline", [])
            hits_24h = sum(1 for t in tl if t > day_ago.isoformat())
            if hits_24h >= 2:
                src_label = self.kg.nodes.get(e["source"], {}).get("label", "?")
                tgt_label = self.kg.nodes.get(e["target"], {}).get("label", "?")
                recent_edges[f"{src_label}→{tgt_label}"] += hits_24h

        if recent_edges:
            top_recent = sorted(recent_edges.items(), key=lambda x: -x[1])[:5]
            for edge_label, count in top_recent:
                if count >= 3:
                    insights.append({
                        "type": "pattern_convergence",
                        "severity": "medium",
                        "msg": f"Hot pattern (24h): '{edge_label}' hit {count}x — pattern accelerating",
                        "hits_24h": count,
                    })

        # 5. Enforcement log patterns — cross-gate friction analysis
        enforcer_log = STATE_DIR / "enforce_consequences" / "consequences.jsonl"
        if enforcer_log.exists():
            try:
                raw = enforcer_log.read_text(encoding="utf-8")
                enforcer_entries = [json.loads(line) for line in raw.splitlines() if line.strip()]
                hour_ago = now - timedelta(hours=1)
                recent_blocks = [e for e in enforcer_entries if e.get("ts", "") > hour_ago.isoformat()]
                if len(recent_blocks) >= 5:
                    # Top blocked operations
                    blocked_ops = Counter(e.get("tool", "?") for e in recent_blocks)
                    top_op, top_count = blocked_ops.most_common(1)[0]
                    insights.append({
                        "type": "enforcement_hotspot",
                        "severity": "high" if top_count >= 8 else "medium",
                        "msg": (
                            f"Enforcement hotspot: '{top_op}' blocked {top_count}x in 1h "
                            f"(gates: {Counter(e.get('gate','?') for e in recent_blocks).most_common(3)})"
                        ),
                        "blocked_tool": top_op,
                        "block_count": top_count,
                    })
                # Recurring reasons
                reason_counts = Counter(e.get("reason", "").strip()[:80] for e in enforcer_entries[-50:])
                for reason, count in reason_counts.most_common(3):
                    if count >= 5:
                        insights.append({
                            "type": "recurring_enforcement",
                            "severity": "medium",
                            "msg": f"Recurring enforcement: '{reason}' — blocked {count}x (last 50 blocks)",
                            "reason": reason,
                            "count": count,
                        })
            except Exception:
                pass

        # 6. Loop 5: Consequences → Prevention (auto-register rules)
        try:
            from src.engine.auto_learner import AutoLearner
            new_rules = AutoLearner.analyze_consequences()
            if new_rules:
                for r in new_rules:
                    insights.append({
                        "type": "auto_prevention_rule",
                        "severity": r.get("severity", "medium"),
                        "msg": (
                            f"Auto-created prevention rule '{r['rule_id']}' "
                            f"after {r['count']}x blocks of pattern: {r['pattern'][:60]}"
                        ),
                        "rule_id": r["rule_id"],
                        "pattern": r["pattern"],
                        "count": r["count"],
                    })
        except Exception:
            pass

        self._cached_insights = insights
        self._save_insights(insights)

        # ── Quality gate: filter noise before dispatch ──
        actionable = [ins for ins in insights if is_actionable_insight(ins)]

        # ── Dispatch high-severity insights to Blackboard agents ──
        for ins in actionable:
            if ins.get("severity") != "high":
                continue
            try:
                agent_map = {
                    "bottleneck": "review",
                    "cross_module_error": "guard",
                    "deep_causal_chain": "review",
                    "pattern_convergence": "watch",
                    "enforcement_hotspot": "guard",
                }
                agent = agent_map.get(ins.get("type", ""), "review")
                task_id = hashlib.md5(
                    ins.get("msg", "").encode()
                ).hexdigest()[:12]
                self.blackboard.dispatch(
                    agent=agent,
                    task_id=f"insight-{task_id}",
                    description=ins.get("msg", "")[:200],
                    prompt=(
                        f"Emergent insight: {ins.get('msg','')}\n"
                        f"Type: {ins.get('type','')} | Severity: {ins.get('severity','')}\n"
                        f"Investigate and take action if needed."
                    ),
                    priority="high",
                )
            except Exception:
                pass

        return insights

    def render(self, insights: list[dict] | None = None) -> str:
        """Render insights as a formatted context block."""
        items = insights or self._cached_insights
        if not items:
            return ""

        severity_icon = {"high": "⚡", "medium": "🔍", "low": "📝"}

        lines = ["## Emergent Insights (突现灵感)\n"]
        for i, ins in enumerate(items[:8]):
            icon = severity_icon.get(ins.get("severity", "low"), "📝")
            lines.append(f"{icon} [{ins.get('type', 'insight')}] {ins.get('msg', '')}")

        return "\n".join(lines)

    def _save_insights(self, insights: list[dict]):
        """Persist insights for cross-session visibility."""
        try:
            self._insights_file.write_text(
                json.dumps(insights, indent=2, default=str),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _load_insights(self) -> list[dict]:
        """Load previously saved insights."""
        try:
            if self._insights_file.exists():
                raw = safe_read_text(self._insights_file)
                if raw is not None:
                    return json.loads(raw)
        except Exception:
            pass
        return []


def _get_emergent_insight_text() -> str:
    """Get emergent insights as formatted text for context injection."""
    global _emergent_insight_instance, _emergent_insight_turn
    if _emergent_insight_instance is None:
        _emergent_insight_instance = EmergentInsight()

    _emergent_insight_turn += 1
    insights = _emergent_insight_instance.scan(_emergent_insight_turn)
    if not insights:
        # Try loading cached insights from previous sessions
        insights = _emergent_insight_instance._load_insights()

    return _emergent_insight_instance.render(insights)

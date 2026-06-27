"""
brain.py — Built-in brain system (from .claude framework).

Emotion detection, interoception, neuromodulation, intuition, error patterns.
NOT prompts. CODE that runs alongside the engine.
"""
import json
import re
from pathlib import Path
from datetime import datetime, timedelta
from collections import Counter

from src.config import STATE_DIR


# ═══ Emotion Patterns ═══
EMOTION_PATTERNS = {
    'URGENT':   ['urgent', 'asap', '緊急', '立刻', '馬上', '快'],
    'CONFUSED': ['confused', "don'?t understand", 'why', '為甚麼', '為什麼', '不懂'],
    'FRUSTRATED': ['frustrated', 'again', 'still broken', '又', '還是', '再', '還沒'],
    'CURIOUS':  ['what if', 'could we', 'explore', '探索', '試試'],
    'CONFIDENT': ["just do it", "i'?m sure", '確定', '直接'],
    'TIRED':    ["i'?m tired", 'whatever', '算了', '隨便'],
}


def detect_emotion(text: str) -> str:
    """Detect user emotion from input text."""
    scores = {}
    text_lower = text.lower()
    for emotion, patterns in EMOTION_PATTERNS.items():
        score = sum(
            1 for p in patterns
            if re.search(r'\b' + p + r'\b', text_lower)
        )
        if score > 0:
            scores[emotion] = score

    if not scores:
        return 'FLOW'
    return max(scores, key=scores.get)


# ═══ Emotion Modulation ═══
EMOTION_MODULATION = {
    'CONFIDENT':  'intuition_up, verify_down, concise_output',
    'CONFUSED':   'auto_learn_up, double_review_up, ask_clarifying',
    'URGENT':     'chain_compressed, skip_exploration, concise_output',
    'CURIOUS':    'exploration_up, divergent_engine_up',
    'FRUSTRATED': 'intuition_disabled, failure_predict_full, root_cause_deep',
    'FLOW':       'heartbeat_reduced, efficiency_priority, minimal_output',
    'TIRED':      'delegation_up, chain_compressed, suggest_rest',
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
        self._event_log.append({
            'ts': datetime.now().isoformat(),
            'type': event_type,
            'detail': detail
        })
        # Keep last 100
        self._event_log = self._event_log[-100:]

        # Update stress based on errors
        if event_type == 'error':
            self.stress_level += 0.1
        elif event_type == 'success':
            self.stress_level = max(0, self.stress_level - 0.05)

        # Update energy based on session duration
        elapsed = (datetime.now() - self._start_time).total_seconds() / 3600
        self.energy_level = max(0.1, 1.0 - elapsed * 0.05)

    @property
    def state(self) -> dict:
        return {
            'stress': round(self.stress_level, 2),
            'focus': round(self.focus_level, 2),
            'energy': round(self.energy_level, 2),
            'attention_span': self.attention_span,
            'events': len(self._event_log)
        }


class ErrorDB:
    """Knowledge base of past errors and their fixes."""

    def __init__(self):
        self._db_file = STATE_DIR / 'error_db.json'
        self._errors: list = []
        self._load()

    def _load(self):
        if self._db_file.exists():
            try:
                self._errors = json.loads(self._db_file.read_text())
            except Exception:
                pass

    def save(self):
        self._db_file.write_text(json.dumps(self._errors[-500:], indent=2))

    def add(self, error_type: str, message: str, fix: str = ''):
        """Record an error and its fix."""
        entry = {
            'type': error_type,
            'message': message[:300],
            'fix': fix[:300],
            'count': 1,
            'first_seen': datetime.now().isoformat(),
            'last_seen': datetime.now().isoformat()
        }

        # Check for duplicates
        for e in self._errors:
            if e['message'][:80] == message[:80]:
                e['count'] += 1
                e['last_seen'] = datetime.now().isoformat()
                if fix:
                    e['fix'] = fix
                self.save()
                return

        self._errors.append(entry)
        self.save()

    def lookup(self, error_msg: str) -> list[dict]:
        """Look up known fixes for an error."""
        matches = []
        for e in self._errors:
            if error_msg[:40] in e['message']:
                matches.append(e)
        return matches

    def get_recurring(self, min_count: int = 3) -> list[dict]:
        """Get errors that recur frequently."""
        return [e for e in self._errors if e['count'] >= min_count]


class Intuition:
    """Intuition engine — pattern matching from past experiences."""

    def __init__(self):
        self._intuition_file = STATE_DIR / 'intuition.json'
        self._patterns: dict = {}
        self._load()

    def _load(self):
        if self._intuition_file.exists():
            try:
                self._patterns = json.loads(self._intuition_file.read_text())
            except Exception:
                pass

    def save(self):
        self._intuition_file.write_text(json.dumps(self._patterns, indent=2))

    def learn(self, trigger: str, outcome: str):
        """Learn from a successful pattern."""
        key = trigger[:80]
        if key not in self._patterns:
            self._patterns[key] = {'outcomes': Counter(), 'total': 0}
        self._patterns[key]['outcomes'][outcome] += 1
        self._patterns[key]['total'] += 1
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

        if best_match and best_match['total'] >= 3:
            return best_match['outcomes'].most_common(1)[0][0]
        return ""

    def get_insights(self) -> list[str]:
        """Get actionable insights from learned patterns."""
        insights = []
        for pattern, data in self._patterns.items():
            if data['total'] >= 5:
                top = data['outcomes'].most_common(1)[0]
                insights.append(
                    f"Pattern '{pattern[:50]}': "
                    f"{top[1]}/{data['total']} → '{top[0]}'"
                )
        return insights

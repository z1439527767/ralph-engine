"""
introspect.py -- Introspective Logging: the Observer Layer.

Ralph watches itself work. Periodically surfaces patterns from its own
behavior that would go unnoticed in a pure executor.

Three layers:
  1. EVENT LOG    -- raw: every gate block, strategy shift, heal, error
  2. PATTERN       -- periodic aggregation
  3. INSIGHT       -- interpretation + recommendation
"""
import json
from collections import Counter, defaultdict
from datetime import datetime

from src.engine.config import STATE_DIR, safe_read_text

INTROSPECT_DIR = STATE_DIR / 'introspect'
INTROSPECT_DIR.mkdir(exist_ok=True)


class Introspector:
    """
    Watches the engine's own behavior and surfaces patterns.

    7 analysis dimensions:
      1. Gate block rate & reasons
      2. Strategy shift frequency
      3. Auto-heal effectiveness
      4. Error clustering
      5. Tool usage distribution
      6. Session velocity (calls/minute)
      7. Analogy match hit rate
    """

    # Class-level fallback: survives any bytecode corruption.
    # Class-level fallback: survives bytecode corruption or stale .pyc where
    # the instance method log() (defined below) is missing from the class.
    # hasattr() guards in _introspect_on_post_tool catch it at runtime, but
    # in edge cases (cross-process pickle, partial .pyc), this ensures
    # 'has no attribute log' is never raised. The instance method overrides
    # this at definition time — this is only a safety net.
    @staticmethod
    def log(*a, **kw):  # noqa: F811
        pass

    def __init__(self):
        self.events = []
        self.insights = []
        self.last_analysis = None
        self.analysis_interval = 20
        self.analysis_minutes = 5
        self.session_start = datetime.now()
        self._load()

    def _event_file(self): return INTROSPECT_DIR / 'events.jsonl'
    def _insight_file(self): return INTROSPECT_DIR / 'insights.json'

    def _load(self):
        if self._insight_file().exists():
            try:
                content = safe_read_text(str(self._insight_file()))
                if content is None:
                    return
                self.insights = json.loads(content)
            except Exception:
                pass

    def _save_events(self):
        with open(self._event_file(), 'a', encoding='utf-8') as f:
            for e in self.events[-10:]:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def _save_insights(self):
        self._insight_file().write_text(json.dumps(
            self.insights[-50:], indent=2
        ), encoding='utf-8')

    # -- Event Recording --

    def record_gate_block(self, tool, reason, fp=''):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'gate_block',
            'tool': tool, 'reason': reason[:120], 'file': fp,
        })
        self._maybe_analyze()

    def record_strategy_shift(self, from_s, to_s, reason):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'strategy_shift',
            'from': from_s, 'to': to_s, 'reason': reason[:150],
        })
        self._maybe_analyze()

    def record_auto_heal(self, filepath, action, success):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'auto_heal',
            'file': filepath, 'action': action[:120], 'success': success,
        })
        self._maybe_analyze()

    def record_error(self, tool, error_msg, fp=''):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'error',
            'tool': tool, 'error': error_msg[:150], 'file': fp,
        })
        self._maybe_analyze()

    def record_success(self, tool, elapsed=0):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'success',
            'tool': tool, 'elapsed': round(elapsed, 2),
        })
        self._maybe_analyze()

    def record_analogy_match(self, template, confidence):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'analogy_match',
            'template': template, 'confidence': confidence,
        })

    def record_convention_learned(self, name, value):
        self.events.append({
            'ts': datetime.now().isoformat(), 'type': 'convention_learned',
            'name': name, 'value': value[:100],
        })

    def log(self, tool, file_path='', result_snippet=''):  # noqa: F811
        """Generic tool-call log entry. Dispatches to record_error/record_success."""
        if result_snippet.startswith('ERROR:'):
            self.record_error(tool, result_snippet, file_path)
        else:
            self.record_success(tool)

    # -- Periodic Analysis --

    def _maybe_analyze(self):
        if len(self.events) >= self.analysis_interval:
            self.analyze()
        elif self.last_analysis:
            delta = datetime.now() - self.last_analysis
            if delta.total_seconds() >= self.analysis_minutes * 60:
                self.analyze()

    def analyze(self):
        if not self.events:
            return []
        recent = self.events[-50:]
        insights = []
        now = datetime.now()
        total = len(recent)

        # 1. Gate block rate
        gate_blocks = [e for e in recent if e['type'] == 'gate_block']
        block_rate = len(gate_blocks) / max(total, 1)
        if block_rate > 0.2:
            reasons = Counter(e['reason'][:60] for e in gate_blocks)
            top = reasons.most_common(1)[0]
            insights.append({
                'ts': now.isoformat(), 'category': 'gate_efficiency',
                'severity': 'warning' if block_rate > 0.5 else 'info',
                'observation': (
                    f"Gate blocks at {block_rate:.0%} ({len(gate_blocks)}/{total}). "
                    f"Top: '{top[0]}' ({top[1]}x)."
                ),
                'recommendation': f"Pre-empt '{top[0]}' before LLM retries.",
            })

        # 2. Strategy shift frequency
        shifts = [e for e in recent if e['type'] == 'strategy_shift']
        if shifts:
            sf = Counter(e['from'] for e in shifts)
            st = Counter(e['to'] for e in shifts)
            insights.append({
                'ts': now.isoformat(), 'category': 'metacognition',
                'severity': 'warning' if len(shifts) >= 3 else 'info',
                'observation': (
                    f"{len(shifts)} strategy shifts. "
                    f"Abandoned: {sf.most_common(1)[0][0]}. "
                    f"Redirected: {st.most_common(1)[0][0]}."
                ),
                'recommendation': f"Deprioritize '{sf.most_common(1)[0][0]}'.",
            })

        # 3. Auto-heal effectiveness
        heals = [e for e in recent if e['type'] == 'auto_heal']
        if heals:
            ok = [e for e in heals if e.get('success')]
            rate = len(ok) / max(len(heals), 1)
            insights.append({
                'ts': now.isoformat(), 'category': 'self_healing',
                'severity': 'info',
                'observation': f"{len(heals)} auto-heals, {rate:.0%} success.",
                'recommendation': (
                    "Self-healing OK." if rate > 0.7
                    else "Check healer logic."
                ),
            })

        # 4. Error clustering
        errors = [e for e in recent if e['type'] == 'error']
        if errors:
            et = Counter(e['tool'] for e in errors)
            em = Counter(e['error'][:80] for e in errors)
            top = em.most_common(1)[0]
            insights.append({
                'ts': now.isoformat(), 'category': 'error_pattern',
                'severity': 'critical' if len(errors) >= 5 else 'warning',
                'observation': (
                    f"{len(errors)} errors. Top: '{top[0]}' ({top[1]}x). "
                    f"Tool: {et.most_common(1)[0][0]}."
                ),
                'recommendation': f"Add '{top[0][:60]}' to auto-heal list.",
            })

        # 5. Tool usage distribution
        successes = [e for e in recent if e['type'] == 'success']
        tc = Counter(e['tool'] for e in successes)
        if tc:
            total_t = sum(tc.values())
            dom = tc.most_common(1)[0]
            conc = dom[1] / max(total_t, 1)
            if conc > 0.6:
                insights.append({
                    'ts': now.isoformat(), 'category': 'tool_usage',
                    'severity': 'info',
                    'observation': (
                        f"'{dom[0]}' at {dom[1]}/{total_t} ({conc:.0%}) of calls."
                    ),
                    'recommendation': (
                        "Consider if other tools would be more efficient."
                    ),
                })

        # 6. Analogy hit rate
        analogies = [e for e in recent if e['type'] == 'analogy_match']
        if analogies:
            hc = sum(1 for e in analogies if e.get('confidence') == 'high')
            insights.append({
                'ts': now.isoformat(), 'category': 'analogy',
                'severity': 'info',
                'observation': (
                    f"{len(analogies)} analogy matches, {hc} high confidence."
                ),
                'recommendation': 'Analogy engine actively finding patterns.',
            })

        # 7. Session velocity
        session_min = (now - self.session_start).total_seconds() / 60
        cpm = total / max(session_min, 0.1)
        if session_min > 3:
            insights.append({
                'ts': now.isoformat(), 'category': 'velocity',
                'severity': 'info',
                'observation': (
                    f"{total} calls in {session_min:.0f}min ({cpm:.1f}/min)."
                ),
                'recommendation': (
                    'Normal.' if 1 < cpm < 10
                    else 'Rushed -- slow down.' if cpm >= 10
                    else 'Slow -- may be stuck.'
                ),
            })

        if insights:
            self.insights.extend(insights)
            self.insights = self.insights[-50:]
            self._save_insights()
            self._save_events()
            self.last_analysis = now
        return insights

    # -- Reporting --

    def latest_insights(self, n=5):
        return self.insights[-n:]

    def by_category(self):
        groups = defaultdict(list)
        for i in self.insights:
            groups[i.get('category', '?')].append(i)
        return dict(groups)

    def session_report(self):
        if not self.insights:
            return '[introspect] No patterns yet.'
        lines = ['[introspect] Session Introspection Report', '=' * 40]
        by_cat = defaultdict(list)
        for i in self.insights[-8:]:
            by_cat[i.get('category', '?')].append(i)
        for cat, items in by_cat.items():
            lines.append(f"\n  {cat}:")
            for item in items[-2:]:
                lines.append(
                    f"    [{item['severity'].upper()}] "
                    f"{item['observation'][:120]}"
                )
        total = len(self.insights)
        warnings = sum(
            1 for i in self.insights
            if i.get('severity') in ('warning', 'critical')
        )
        lines.append(f"\n  Total: {total} insights ({warnings} warnings)")
        report_path = INTROSPECT_DIR / (
            f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        )
        report_path.write_text('\n'.join(lines), encoding='utf-8')
        return '\n'.join(lines)

    @property
    def summary(self):
        if not self.insights:
            return 'No patterns yet.'
        return ' | '.join(
            f"{i['category']}: {i['observation'][:50]}"
            for i in self.insights[-3:]
        )

    @property
    def stats(self):
        cats = Counter(i.get('category', '?') for i in self.insights)
        sevs = Counter(i.get('severity', '?') for i in self.insights)
        return {
            'total_events': len(self.events),
            'total_insights': len(self.insights),
            'categories': dict(cats),
            'severities': dict(sevs),
            'last_analysis': (
                self.last_analysis.isoformat()
                if self.last_analysis else 'never'
            ),
        }


# ── Hook registration ──
_introspector: "Introspector | None" = None


def _introspect_on_post_tool(tool_name: str, tool_input: dict, result: str):
    """Log every tool call for behavioral pattern analysis."""
    global _introspector
    try:
        if _introspector is None:
            _introspector = Introspector()
        # Atomic getattr: no TOCTOU window between hasattr check and call.
        # If the method is missing (stale bytecode, class mutation, etc.),
        # fall back to _fallback_log which never fails.
        log_fn = getattr(_introspector, 'log', None)
        if log_fn is None:
            # Last-resort: try the class-level staticmethod directly
            log_fn = getattr(Introspector, 'log', _fallback_log)
        log_fn(tool_name, tool_input.get("file_path", ""),
               result[:200] if result else "")
    except Exception:
        pass  # Introspection must never crash the hook chain


def _fallback_log(*_a, **_kw):
    """Absolute zero-cost no-op when all log paths are unavailable."""
    pass


RALPH_HOOKS = {
    "on_post_tool": _introspect_on_post_tool,
}


"""
decision_archive.py -- Structured decision memory.

Every time Ralph makes a non-trivial choice (pick A over B/C/D),
the full decision context is written to ~/.ralph/decisions/.

Schema: chosen, alternatives, context, rationale, prediction, outcome, domain
Powers: /why last, /why search, /suggest (cross-project pattern matching)
"""
import hashlib
import json
from collections import defaultdict
from datetime import datetime

from src.engine.config import STATE_DIR

DECISIONS_DIR = STATE_DIR / 'decisions'
DECISIONS_DIR.mkdir(exist_ok=True)


def _local_pid():
    from src.engine.config import PROJECT_ROOT
    return hashlib.md5(str(PROJECT_ROOT).encode()).hexdigest()[:10]


class DecisionArchive:
    """Records and queries every non-trivial engineering decision."""

    def __init__(self):
        self.pid = _local_pid()
        self._session_file = None

    def _file(self):
        if not self._session_file:
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
            self._session_file = DECISIONS_DIR / f'decisions_{ts}.jsonl'
        return self._session_file

    # -- Write --

    def record(self, chosen, alternatives, context='', rationale='',
               domain='general', confidence=0.5, prediction=''):
        entry = {
            'id': hashlib.md5(
                f"{chosen}:{datetime.now().isoformat()}".encode()
            ).hexdigest()[:12],
            'chosen': chosen[:200],
            'alternatives': [a[:200] for a in (alternatives or [])[:5]],
            'context': context[:500],
            'rationale': rationale[:500],
            'prediction': prediction[:300],
            'outcome': None,
            'domain': domain[:50],
            'confidence': round(confidence, 2),
            'pid': self.pid,
            'ts': datetime.now().isoformat(),
        }
        return entry


# ── Hook registration ──
_archive: "DecisionArchive | None" = None


def _archive_on_post_edit(tool_name: str, tool_input: dict, result: str):
    """Record non-trivial edit decisions for cross-project pattern matching."""
    global _archive
    if _archive is None:
        _archive = DecisionArchive()
    fp = tool_input.get("file_path", "")
    old = tool_input.get("old_string", "")
    new = tool_input.get("new_string", "") or tool_input.get("content", "")
    if old and new and len(new) > 20:
        entry = _archive.record(
            chosen=f"{tool_name} on {fp}",
            alternatives=["Write new file", "Defer change"],
            context=f"Replacing: {old[:100]}",
            rationale=f"New: {new[:100]}",
            domain="code_edit",
        )

        with open(_archive._file(), 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + '\n')
        return entry['id']

    def close(self, did, success, actual=''):
        p = {
            'patch': did,
            'outcome': 'success' if success else 'failure',
            'result': actual[:300],
            'ts': datetime.now().isoformat(),
        }
        with open(self._file(), 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(p, ensure_ascii=False) + '\n')

    # -- Query --

    def last(self, n=1):
        return self._scan(n=n)

    def search(self, q, mx=10):
        ql = q.lower()
        return self._scan(
            fn=lambda d: (
                ql in d.get('chosen', '').lower()
                or ql in d.get('context', '').lower()
                or ql in d.get('rationale', '').lower()
            ),
            mx=mx,
        )

    def by_domain(self, dom, mx=20):
        return self._scan(fn=lambda d: d.get('domain') == dom, mx=mx)

    def cross(self, q, mx=5):
        ql = q.lower()
        return self._scan(
            fn=lambda d: (
                d.get('pid') != self.pid
                and (ql in d.get('chosen', '').lower()
                     or ql in d.get('context', '').lower())
            ),
            mx=mx,
        )

    def _scan(self, fn=None, n=0, mx=50):
        results = []
        for fp in sorted(DECISIONS_DIR.glob('decisions_*.jsonl'), reverse=True):
            try:
                for line in open(fp, encoding='utf-8').read().split('\n'):
                    if not line.strip():
                        continue
                    try:
                        d = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if 'patch' in d:
                        for ri in results:
                            if ri.get('id') == d['patch']:
                                ri['outcome'] = d.get('outcome')
                                ri['result'] = d.get('result', '')
                        continue
                    if fn and not fn(d):
                        continue
                    results.append(d)
                    if n > 0 and len(results) >= n:
                        return results[:n]
                    if len(results) >= mx:
                        return results[:mx]
            except Exception:
                pass
        return results[:n] if n > 0 else results[:mx]

    # -- Analytics --

    def outcome_rate(self, dom=None):
        ds = self.by_domain(dom) if dom else self._scan(mx=200)
        t = len(ds)
        if t == 0:
            return {'total': 0, 'success': 0, 'rate': 0}
        wo = [d for d in ds if d.get('outcome')]
        s = sum(1 for d in wo if d['outcome'] == 'success')
        return {
            'total': t,
            'with_outcome': len(wo),
            'success': s,
            'failure': len(wo) - s,
            'rate': round(s / max(len(wo), 1), 2),
        }

    def recurring(self, min_count=2):
        groups = defaultdict(list)
        for d in self._scan(mx=500):
            groups[d.get('chosen', '')[:100]].append(d)
        patterns = []
        for k, es in groups.items():
            if len(es) >= min_count:
                oo = [e.get('outcome') for e in es if e.get('outcome')]
                sr = (
                    round(sum(1 for o in oo if o == 'success') / max(len(oo), 1), 2)
                    if oo else None
                )
                patterns.append({
                    'pattern': k,
                    'count': len(es),
                    'rate': sr,
                    'domains': list(set(e.get('domain', '') for e in es)),
                    'latest': max(e.get('ts', '') for e in es),
                })
        patterns.sort(key=lambda x: -x['count'])
        return patterns[:20]

    def fmt(self, d, alts=True):
        lines = [
            f"Decision {d.get('id', '?')}",
            f"  Chosen: {d.get('chosen', '?')[:120]}",
        ]
        if alts and d.get('alternatives'):
            lines.append("  Alternatives:")
            for i, a in enumerate(d['alternatives'][:5]):
                lines.append(f"    {i+1}. {a[:100]}")
        if d.get('context'):
            lines.append(f"  Context: {d['context'][:150]}")
        if d.get('rationale'):
            lines.append(f"  Rationale: {d['rationale'][:150]}")
        if d.get('domain'):
            lines.append(f"  Domain: {d['domain']}")
        if d.get('confidence'):
            lines.append(f"  Confidence: {d['confidence']}")
        o = d.get('outcome')
        if o:
            lines.append(f"  Outcome: {'PASS' if o == 'success' else 'FAIL'}")
        if d.get('result'):
            lines.append(f"    {d['result'][:120]}")
        lines.append(f"  Time: {d.get('ts', '?')[:19]}")
        return '\n'.join(lines)

    # ═══ Post-hoc Evaluation & Replay ═══

    def evaluate(self, did: str) -> dict:
        """
        Post-hoc quality assessment for a single decision.

        Returns {quality, calibration, risk_accuracy, lessons}
        based on comparing prediction vs actual outcome.
        """
        decisions = self._scan(fn=lambda d: d.get('id') == did, mx=1)
        if not decisions:
            return {'error': 'not found'}
        d = decisions[0]

        if not d.get('outcome'):
            return {'decision': d.get('chosen', '?'), 'status': 'pending',
                    'quality': 'unknown', 'reason': 'No outcome recorded yet.'}

        outcome = d['outcome']
        confidence = d.get('confidence', 0.5)
        prediction = d.get('prediction', '')
        actual = d.get('result', '')
        chosen = d.get('chosen', '?')

        # ── Quality dimensions ──
        quality = 'excellent'
        reasons = []

        # Calibration: did confidence match reality?
        if outcome == 'success':
            quality = 'good'
            calib = 'well_calibrated' if confidence > 0.5 else 'underconfident'
            if confidence > 0.8:
                quality = 'excellent'
            if confidence < 0.4:
                reasons.append('Under-confident: low confidence but succeeded.')
        else:
            quality = 'poor'
            calib = 'overconfident' if confidence > 0.6 else 'well_calibrated'
            if confidence > 0.8:
                quality = 'overconfident_failure'
                reasons.append('Over-confident: 80%+ confidence but failed.')
            if confidence < 0.4:
                reasons.append('Correctly cautious: low confidence, and indeed failed.')
                quality = 'fairly_cautious'

        # Risk accuracy: did the prediction match reality?
        if prediction and actual:
            # Simple overlap check
            pred_words = set(prediction.lower().split())
            actual_words = set(actual.lower().split())
            overlap = len(pred_words & actual_words)
            if overlap >= 3:
                reasons.append('Prediction aligned with actual outcome.')
            elif overlap == 0:
                reasons.append('Prediction did NOT match actual outcome.')
                if quality == 'excellent':
                    quality = 'good'

        # Lessons extracted
        lessons = []
        if outcome == 'failure':
            lessons.append(f"Decision '{chosen[:60]}' failed. Revisit rationale: {d.get('rationale', '')[:120]}")
            lessons.append(f"Check alternatives: {', '.join(a[:40] for a in d.get('alternatives', []))}")
        else:
            lessons.append(f"Decision '{chosen[:60]}' succeeded. Pattern worth reusing.")

        return {
            'decision_id': did,
            'chosen': chosen[:120],
            'quality': quality,
            'calibration': calib,
            'risk_accuracy': 'accurate' if quality in ('excellent', 'good') else 'inaccurate',
            'confidence': confidence,
            'outcome': outcome,
            'reasons': reasons,
            'lessons': lessons,
        }

    def replay(self, did: str) -> str:
        """
        Full reasoning chain replay for a decision.

        "Three months ago, why did I use async instead of threading here?"
        """
        decisions = self._scan(fn=lambda d: d.get('id') == did, mx=1)
        if not decisions:
            return f"Decision '{did}' not found in archive."

        d = decisions[0]

        lines = [
            "=" * 56,
            f"DECISION REPLAY: {d.get('id', '?')}",
            "=" * 56,
            f"  Problem: {d.get('context', '(unrecorded)')[:200]}",
            "",
            f"  Decision: CHOOSE {d.get('chosen', '?')}",
            "",
        ]

        alternatives = d.get('alternatives', [])
        if alternatives:
            lines.append(f"  Alternatives considered ({len(alternatives)}):")
            for i, alt in enumerate(alternatives):
                lines.append(f"    [{chr(65+i)}] {alt[:120]}")

        if d.get('rationale'):
            lines.append("")
            lines.append("  Reasoning chain:")
            lines.append(f"    {d['rationale'][:400]}")

        if d.get('prediction'):
            lines.append("")
            lines.append(f"  Prediction: {d['prediction'][:200]}")

        lines.append("")
        lines.append(f"  Confidence: {d.get('confidence', '?')}")
        lines.append(f"  Domain: {d.get('domain', '?')}")
        lines.append(f"  Timestamp: {d.get('ts', '?')[:19]}")

        if d.get('outcome'):
            lines.append("")
            lines.append("  --- OUTCOME ---")
            icon = 'PASS' if d['outcome'] == 'success' else 'FAIL'
            lines.append(f"  Result: {icon}")
            if d.get('result'):
                lines.append(f"  Actual: {d['result'][:200]}")

            # Add self-evaluation
            eval_result = self.evaluate(did)
            if 'quality' in eval_result:
                lines.append("")
                lines.append(f"  Self-assessment: {eval_result['quality'].upper()}")
                lines.append(f"  Calibration: {eval_result['calibration']}")
                if eval_result.get('lessons'):
                    lines.append("  Lessons:")
                    for lesson in eval_result['lessons']:
                        lines.append(f"    - {lesson[:150]}")

        lines.append("")
        lines.append("=" * 56)
        return '\n'.join(lines)

    def self_label(self, min_confidence: float = 0.3) -> list[dict]:
        """
        Auto-label all closed decisions with quality scores.

        Scans all decisions that have outcomes, evaluates each one,
        and returns a quality distribution report.

        This is the engine learning from its own decision history.
        """
        all_decisions = self._scan(mx=500)
        closed = [d for d in all_decisions if d.get('outcome')]

        labels = []
        quality_dist = defaultdict(int)
        calibration_dist = defaultdict(int)
        domain_quality = defaultdict(lambda: defaultdict(int))

        for d in closed:
            did = d.get('id')
            if not did:
                continue
            eval_result = self.evaluate(did)
            if 'quality' not in eval_result:
                continue

            quality = eval_result['quality']
            calibration = eval_result['calibration']
            domain = d.get('domain', '?')

            quality_dist[quality] += 1
            calibration_dist[calibration] += 1
            domain_quality[domain][quality] += 1

            labels.append({
                'id': did,
                'chosen': d.get('chosen', '?')[:80],
                'quality': quality,
                'calibration': calibration,
                'confidence': d.get('confidence', 0.5),
                'outcome': d.get('outcome'),
                'domain': domain,
                'ts': d.get('ts', ''),
            })

        # Sort: failures first, then overconfident
        labels.sort(key=lambda x: (
            0 if x['outcome'] == 'failure' else 1,
            0 if x['quality'] == 'overconfident_failure' else 1,
            0 if x['quality'] == 'poor' else 1,
        ))

        # Compute actionable insights
        insights = []
        overconfident_fails = [item for item in labels
                              if item['quality'] == 'overconfident_failure']
        if overconfident_fails:
            insights.append(
                f"{len(overconfident_fails)} overconfident failures: "
                "decisions with 80%+ confidence that still failed. "
                "Reduce confidence threshold for these domains."
            )

        # Domain-specific risk
        for dom, qualities in domain_quality.items():
            total = sum(qualities.values())
            fails = qualities.get('poor', 0) + qualities.get('overconfident_failure', 0)
            if total >= 3 and fails / total > 0.3:
                insights.append(
                    f"Domain '{dom}' has {fails}/{total} poor decisions "
                    f"({fails/total:.0%}). Consider additional gate checks "
                    "or mandatory counterfactual review."
                )

        # Patterns from recurring
        patterns = self.recurring(min_count=2)
        high_risk_patterns = [p for p in patterns
                             if p.get('rate') is not None and p['rate'] < 0.5]
        if high_risk_patterns:
            for p in high_risk_patterns[:3]:
                insights.append(
                    f"Pattern '{p['pattern'][:60]}' has {p['rate']:.0%} success rate "
                    f"across {p['count']} decisions. Deprioritize or add auto-review."
                )

        return {
            'total_evaluated': len(closed),
            'quality_distribution': dict(quality_dist),
            'calibration_distribution': dict(calibration_dist),
            'domain_quality': {k: dict(v) for k, v in domain_quality.items()},
            'labels': labels,
            'insights': insights,
        }

    def self_label_domain(self, domain: str) -> dict:
        """Run self_label filtered to one domain and return formatted."""
        all_decisions = self._scan(
            fn=lambda d: d.get('domain') == domain and d.get('outcome'),
            mx=100,
        )
        if not all_decisions:
            return {'domain': domain, 'evaluated': 0}

        results = []
        for d in all_decisions:
            eval_result = self.evaluate(d.get('id'))
            if 'quality' in eval_result:
                results.append(eval_result)

        quality_dist = defaultdict(int)
        for r in results:
            quality_dist[r.get('quality', '?')] += 1

        lessons = []
        for r in results:
            if r.get('lessons'):
                lessons.extend(r['lessons'])

        return {
            'domain': domain,
            'evaluated': len(results),
            'quality_distribution': dict(quality_dist),
            'top_lessons': lessons[:5],
            'sample_decisions': [r for r in results[:3]
                                if r.get('quality') != 'good'],
        }

    @property
    def stats(self):
        ds = self._scan(mx=1000)
        doms = defaultdict(int)
        outs = defaultdict(int)
        for d in ds:
            doms[d.get('domain', '?')] += 1
            if d.get('outcome'):
                outs[d['outcome']] += 1
        return {
            'total': len(ds),
            'domains': dict(doms),
            'outcomes': dict(outs),
            'files': len(list(DECISIONS_DIR.glob('decisions_*.jsonl'))),
        }


# ── Hook registration ──
_archive = None


def _archive_on_post_edit(tool_name: str, tool_input: dict, result: str):
    """Record non-trivial edit decisions for cross-project pattern matching."""
    global _archive
    if _archive is None:
        _archive = DecisionArchive()
    fp = tool_input.get("file_path", "")
    old = tool_input.get("old_string", "")
    new = tool_input.get("new_string", "") or tool_input.get("content", "")
    if old and new and len(new) > 20:
        _archive.record(
            chosen=f"{tool_name} on {fp}",
            alternatives=["Write new file", "Defer change"],
            context=f"Replacing: {old[:100]}",
            rationale=f"New: {new[:100]}",
            domain="code_edit",
        )


RALPH_HOOKS = {
    "on_post_edit": _archive_on_post_edit,
}

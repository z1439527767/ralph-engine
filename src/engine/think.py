"""
think.py — Hypothesis-verify revision loop.

Beyond CoT. Iterative cycles:
1. Propose hypothesis with concrete prediction
2. Run verification to confirm or refute
3. Revise based on evidence
4. Converge or exhaust
"""
import hashlib
import json
import re
from datetime import datetime
from enum import Enum

from src.engine.config import STATE_DIR, safe_read_text
from src.engine.terminal_style import _C as _ANSI

THINK_DIR = STATE_DIR / 'think'
THINK_DIR.mkdir(exist_ok=True)


class CycleState(Enum):
    HYPOTHESIZE = 'hypothesize'
    VERIFY = 'verify'
    CONFIRMED = 'confirmed'
    REVISE = 'revise'
    EXHAUSTED = 'exhausted'


class Counterfactual:
    """
    One counterfactual question and its reasoned answer.

    Counterfactual reasoning asks:
    - "What if we DON'T make this change? What happens then?"
    - "What if we do the OPPOSITE? What would need to be true?"
    - "What's the WORST CASE if we're wrong about this?"

    These are the pre-action safety questions that prevent
    the errors impact analysis would later detect.
    """

    def __init__(self, scenario: str):
        self.scenario = scenario[:300]
        self.what_if_not: str = ''      # What if we don't change anything?
        self.what_if_opposite: str = ''  # What if we do the reverse?
        self.what_if_wrong: str = ''     # Worst case if assumption is false
        self.answered: bool = False

    def reason(self, impact_data: dict | None = None, light: bool = False) -> str:
        """Generate counterfactual reasoning.

        With impact_data: uses affected/severity/patterns for concrete advice.
        With light=True or no impact_data: produces succinct 3-question checklist.
        """
        # ── Light mode: no fake data, but use the scenario to make it specific ──
        if light or not impact_data:
            self.answered = True
            # Extract key terms from scenario for specific questions
            words = re.findall(r'[a-zA-Z]{4,}', self.scenario)
            topic = "this" if not words else " ".join(words[:4])
            return (
                f"[counterfactual] {self.scenario[:100]}\n"
                f"  Q1: NOT changing {topic} — is the current behavior acceptable?\n"
                f"  Q2: Doing the OPPOSITE — is there a safer or simpler alternative?\n"
                f"  Q3: If root cause is NOT {topic} — what else would explain the symptoms?"
            )

        affected = (impact_data or {}).get('total_functions_affected', 0)
        severity = (impact_data or {}).get('severity', 'low')
        known_patterns = (impact_data or {}).get('known_patterns', [])

        # 1. What if we DON'T?
        if affected >= 50:
            self.what_if_not = (
                f"With {affected} functions affected, NOT making this change means: "
                f"existing code keeps working unchanged. The cost is continued tech debt. "
                f"The benefit is zero risk of production outage."
            )
        elif affected >= 10:
            self.what_if_not = (
                f"Not changing preserves stability for {affected} affected callers. "
                f"Document the pattern and revisit when there's test coverage on all callers."
            )
        else:
            self.what_if_not = (
                f"Low impact ({affected} affected). Change is safe. "
                f"Not changing would leave the issue unresolved but causes no regression."
            )

        # 2. What if we do the OPPOSITE?
        if severity == 'critical':
            self.what_if_opposite = (
                "Instead of directly changing this, add a wrapper/adapter layer. "
                "Old code calls wrapper, wrapper delegates to new code. "
                "Zero breaking changes. Migration can be gradual."
            )
        elif severity == 'high':
            self.what_if_opposite = (
                "Instead of modifying the existing function, create a new function "
                "and slowly migrate callers. Dual-run period catches inconsistencies."
            )
        else:
            self.what_if_opposite = (
                "The opposite approach would work but is overkill here. "
                "Direct change is appropriate at this risk level."
            )

        # 3. What if we're WRONG about the root cause?
        if known_patterns:
            self.what_if_wrong = (
                f"If the root cause is not actually '{self.scenario[:80]}', "
                f"the same symptoms could come from: {'; '.join(known_patterns[:3])}. "
                f"Verify: grep for each alternative root cause before committing."
            )
        else:
            self.what_if_wrong = (
                f"If the assumption about '{self.scenario[:80]}' is wrong, "
                f"the fix may mask the real problem. Add a test that proves "
                f"the fix actually addresses the observable symptom."
            )

        self.answered = True
        return '\n'.join([
            f"[counterfactual] {self.scenario[:120]}",
            f"  NOT: {self.what_if_not[:200]}",
            f"  OPPOSITE: {self.what_if_opposite[:200]}",
            f"  IF WRONG: {self.what_if_wrong[:200]}",
        ])


class ThinkCycle:
    """One hypothesis-verify cycle."""

    def __init__(self, problem: str):
        self.problem = problem[:500]
        self.state = CycleState.HYPOTHESIZE
        self.iteration = 0
        self.max_iterations = 5
        self.hypotheses: list[dict] = []
        self.evidence: list[dict] = []
        self.conclusion: str = ''
        self.session_id = hashlib.md5(
            f"{problem}:{datetime.now().isoformat()}".encode()
        ).hexdigest()[:10]

    def hypothesize(self, text: str, prediction: str, confidence: float = 0.5):
        self.hypotheses.append({
            'text': text[:500], 'prediction': prediction[:300],
            'confidence': confidence, 'iteration': self.iteration,
        })
        self.state = CycleState.VERIFY

    def add_evidence(self, tool: str, result: str, confirms: bool):
        self.evidence.append({
            'tool': tool, 'result': result[:500],
            'confirms': confirms, 'iteration': self.iteration,
        })
        if confirms:
            self.state = CycleState.CONFIRMED
            self.conclusion = f"Confirmed: {self.hypotheses[-1]['text'][:200]}"
        else:
            self.state = CycleState.REVISE
        self.iteration += 1
        if self.iteration >= self.max_iterations:
            self.state = CycleState.EXHAUSTED
            if not self.conclusion:
                self.conclusion = "Exhausted iterations without confirmation"

    def is_done(self) -> bool:
        return self.state in (CycleState.CONFIRMED, CycleState.EXHAUSTED)

    def context_prompt(self) -> str:
        lines = [f"[think:{self.state.value}] {self.problem[:150]}"]
        if self.hypotheses:
            h = self.hypotheses[-1]
            lines.append(f"  Hypothesis: {h['text'][:200]}")
            lines.append(f"  Prediction: {h['prediction'][:200]}")
        if self.evidence:
            ev = self.evidence[-1]
            v = "CONFIRMED" if ev['confirms'] else "REFUTED"
            lines.append(f"  Evidence [{v}]: {ev['result'][:200]}")
        if self.is_done():
            lines.append(f"  Conclusion: {self.conclusion[:200]}")
        return '\n'.join(lines)


class Metacognition:
    """
    Tracks the engine's own decision patterns and learns from outcomes.

    Records:
    - What approach was chosen
    - Whether it succeeded or failed
    - How many iterations were needed
    - What tools were used

    Feeds back: adjusts strategy scores. If grep-first approach succeeds
    80% of the time, boost it. If grep-first fails repeatedly, try Read first.

    UNIQUE CAPABILITY: StuckLoopBreaker
    When the engine repeats the same failing approach 3+ times,
    Metacognition FORCES a strategy switch — not just suggests it.
    This is an autonomic reflex, not a prompt suggestion.
    No other AI agent has this self-correcting loop breaker.
    """

    def __init__(self):
        self.decisions: list[dict] = []
        self.outcomes: list[dict] = []
        self.strategy_scores: dict[str, float] = {
            'grep_first': 0.7, 'read_first': 0.7,
            'storm_research_first': 0.8, 'hypothesize_then_grep': 0.75,
            'counterfactual_block': 0.85, 'matrix_first': 0.8,
            'direct_execution': 0.9, 'oblique_interrupt': 0.65,
            'delegate_to_subagent': 0.55, 'ask_user': 0.5,
        }
        # Stuck-loop tracking
        self.consecutive_same_approach: int = 0
        self.consecutive_failures: int = 0
        self.loop_breaks_triggered: int = 0
        self.last_stuck_approach: str = ''
        # Introspective Logging
        self.introspection_log: list[dict] = []
        self.session_start = datetime.now()
        self.last_action_time = datetime.now()
        self.action_type_counts: dict[str, int] = {}
        self.behavioral_drift_warnings: list[str] = []
        # Decision Archive
        self.decision_archive: list[dict] = []
        # Forced interventions log
        self.interventions: list[dict] = []
        self._load()

    def _file(self):
        return STATE_DIR / 'metacognition.json'

    def _load(self):
        f = self._file()
        if f.exists():
            try:
                d = json.loads(safe_read_text(f))
                self.decisions = d.get('decisions', [])
                self.outcomes = d.get('outcomes', [])
                self.strategy_scores = d.get('strategy_scores', self.strategy_scores)
                self.consecutive_failures = d.get('consecutive_failures', 0)
                self.loop_breaks_triggered = d.get('loop_breaks_triggered', 0)
                self.interventions = d.get('interventions', [])
            except (json.JSONDecodeError, OSError):
                pass

    def save(self):
        self._file().write_text(json.dumps({
            'decisions': self.decisions[-200:],
            'outcomes': self.outcomes[-200:],
            'strategy_scores': self.strategy_scores,
            'introspection_log': self.introspection_log[-100:],
            'session_start': self.session_start.isoformat(),
            'behavioral_drift_warnings': self.behavioral_drift_warnings[-20:],
            'decision_archive': self.decision_archive[-50:],
            'interventions': self.interventions[-50:],
            'consecutive_failures': self.consecutive_failures,
            'loop_breaks_triggered': self.loop_breaks_triggered,
        }, indent=2))

    def record_decision(self, approach: str, context: str = '', details: dict | None = None):
        # Track consecutive same approach
        if approach == self.last_stuck_approach:
            self.consecutive_same_approach += 1
        else:
            self.consecutive_same_approach = 1
            self.last_stuck_approach = approach

        self.decisions.append({
            'approach': approach[:100],
            'context': context[:200],
            'details': details or {},
            'ts': datetime.now().isoformat(),
        })
        self.action_type_counts[approach] = self.action_type_counts.get(approach, 0) + 1
        self.last_action_time = datetime.now()
        self.save()

    def archive_decision(self, chosen: str, alternatives: list[str],
                         context: str = '', rationale: str = ''):
        """Archive a structured decision: why A was chosen over B, C, D."""
        self.decision_archive.append({
            'chosen': chosen[:120],
            'alternatives': alternatives[:5],
            'context': context[:300],
            'rationale': rationale[:500],
            'ts': datetime.now().isoformat(),
        })
        # Persist to decisions/ directory
        archive_dir = STATE_DIR / 'decisions'
        archive_dir.mkdir(exist_ok=True)
        session_ts = self.session_start.strftime('%Y%m%d_%H%M%S')
        f = archive_dir / f'decisions_{session_ts}.jsonl'
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(self.decision_archive[-1], ensure_ascii=False) + '\n')
        self.save()

    def record_outcome(self, success: bool, details: str = ''):
        self.outcomes.append({
            'success': success,
            'details': details[:300],
            'ts': datetime.now().isoformat(),
        })
        # Track consecutive failures for stuck-loop detection
        if not success:
            self.consecutive_failures += 1
        else:
            self.consecutive_failures = 0
        # Adjust strategy scores
        recent = [o for o in self.outcomes[-10:]]
        if recent:
            success_rate = sum(1 for o in recent if o['success']) / len(recent)
            if success_rate >= 0.8:
                for k in self.strategy_scores:
                    self.strategy_scores[k] = min(1.0, self.strategy_scores[k] + 0.02)
            elif success_rate <= 0.4:
                for k in self.strategy_scores:
                    self.strategy_scores[k] = max(0.3, self.strategy_scores[k] - 0.02)
        self.save()

    def check_stuck_loop(self) -> dict:
        """
        Check if the engine is stuck in a failure loop.

        Returns:
          {stuck: bool, severity: 'mild'|'moderate'|'severe',
           forced_action: str, reason: str}
        """
        # Condition 1: Same approach 3+ times with ALL failures
        if self.consecutive_same_approach >= 3 and self.consecutive_failures >= 3:
            return {
                'stuck': True,
                'severity': 'severe',
                'forced_action': 'matrix_first',  # Force full matrix rethink
                'reason': (
                    f"CRITICAL: '{self.last_stuck_approach}' failed "
                    f"{self.consecutive_failures}x consecutively. "
                    "Abandoning this approach entirely. "
                    "Forcing matrix decomposition + counterfactual review."
                ),
            }

        # Condition 2: Same approach 3+ times regardless of success
        if self.consecutive_same_approach >= 3:
            alternative = self.suggest_alternative(self.last_stuck_approach)
            return {
                'stuck': True,
                'severity': 'moderate',
                'forced_action': alternative,
                'reason': (
                    f"'{self.last_stuck_approach}' repeated "
                    f"{self.consecutive_same_approach}x. "
                    f"Forcing switch to '{alternative}'."
                ),
            }

        # Condition 3: Consecutive failures regardless of approach
        if self.consecutive_failures >= 3:
            return {
                'stuck': True,
                'severity': 'moderate',
                'forced_action': 'ask_user',
                'reason': (
                    f"{self.consecutive_failures} consecutive failures "
                    "across different approaches. Escalating to user."
                ),
            }

        # Condition 4: Success rate below 30% over last 10
        recent = self.outcomes[-10:]
        if len(recent) >= 5:
            sr = sum(1 for o in recent if o['success']) / len(recent)
            if sr < 0.3:
                return {
                    'stuck': True,
                    'severity': 'mild',
                    'forced_action': 'counterfactual_block',
                    'reason': (
                        f"Success rate {sr:.0%} over last {len(recent)} ops. "
                        "Inserting counterfactual pause before next action."
                    ),
                }

        return {'stuck': False, 'severity': '', 'forced_action': '', 'reason': ''}

    def force_break(self, break_result: dict) -> str:
        """
        Apply a forced strategy break. Returns context to inject.
        This is NOT a suggestion — it's an autonomic reflex.
        """
        self.loop_breaks_triggered += 1
        self.consecutive_same_approach = 0
        self.consecutive_failures = 0

        intervention = {
            'ts': datetime.now().isoformat(),
            'trigger': break_result['reason'],
            'action': break_result['forced_action'],
            'severity': break_result['severity'],
            'break_number': self.loop_breaks_triggered,
        }
        self.interventions.append(intervention)
        self.save()

        return (
            f"[metacognition:INTERVENTION #{self.loop_breaks_triggered}] "
            f"Stuck-loop break triggered.\n"
            f"  Severity: {break_result['severity']}\n"
            f"  Reason: {break_result['reason']}\n"
            f"  Forced action: {break_result['forced_action']}\n"
            f"  Total breaks this session: {self.loop_breaks_triggered}\n"
            f"  ATTENTION: Do NOT use '{self.last_stuck_approach}' again. "
            f"Use '{break_result['forced_action']}' instead."
        )

    def self_diagnosis(self) -> dict:
        """
        Complete metacognitive health report.
        What would a doctor ask if the engine were a patient?
        """
        recent_outcomes = self.outcomes[-20:]
        recent_success = [o for o in recent_outcomes if o['success']]
        recent_failures = [o for o in recent_outcomes if not o['success']]

        success_rate = (
            len(recent_success) / len(recent_outcomes)
            if recent_outcomes else 1.0
        )

        stuck = self.check_stuck_loop()

        # Top strategies by score
        top_strategies = sorted(
            self.strategy_scores.items(),
            key=lambda x: -x[1]
        )[:5]

        # Most common failure patterns
        failure_details = [o.get('details', '') for o in recent_failures[-5:]]
        failure_words: dict = {}
        for fd in failure_details:
            for word in fd.lower().split():
                if len(word) > 3:
                    failure_words[word] = failure_words.get(word, 0) + 1
        top_failure_words = sorted(failure_words.items(), key=lambda x: -x[1])[:5]

        return {
            'status': ('stuck' if stuck['stuck'] else
                      'degraded' if success_rate < 0.5 else
                      'healthy'),
            'success_rate': round(success_rate, 2),
            'consecutive_failures': self.consecutive_failures,
            'consecutive_same_approach': self.consecutive_same_approach,
            'loop_breaks_triggered': self.loop_breaks_triggered,
            'total_decisions': len(self.decisions),
            'total_outcomes': len(self.outcomes),
            'session_duration_min': round(
                (datetime.now() - self.session_start).total_seconds() / 60, 1
            ),
            'stuck_loop': stuck,
            'top_strategies': top_strategies,
            'top_failure_patterns': top_failure_words,
            'recent_approaches': self.recent_approaches(5),
            'recommendation': (
                'RESTART SESSION' if stuck['severity'] == 'severe' else
                'SWITCH STRATEGY' if stuck['stuck'] else
                'CONTINUE' if success_rate > 0.7 else
                'CAUTION: success rate declining'
            ),
        }

    def recent_approaches(self, n: int = 5) -> list[str]:
        """What approaches has the engine been using recently?"""
        return [d['approach'] for d in self.decisions[-n:]]

    def is_repeating(self, approach: str, threshold: int = 3) -> bool:
        """Is the engine repeating the same approach without success?"""
        recent = self.decisions[-threshold:]
        if len(recent) < threshold:
            return False
        same = sum(1 for d in recent if d['approach'] == approach)
        return same >= threshold

    def best_approach(self) -> str:
        """Return the highest-scoring approach based on historical outcomes."""
        if not self.strategy_scores:
            return 'read_first'
        return max(self.strategy_scores, key=lambda k: self.strategy_scores.get(k, 0))

    def suggest_alternative(self, current_approach: str) -> str:
        """When stuck in a loop, suggest a different approach."""
        alternatives = [k for k in self.strategy_scores if k != current_approach]
        if not alternatives:
            return 'ask_user'
        return max(alternatives, key=lambda k: self.strategy_scores.get(k, 0.5))

    def uncertainty_check(self) -> dict:
        """
        Check if the engine should admit uncertainty rather than guess.
        """
        recent = self.outcomes[-10:]
        if not recent:
            return {'should_ask': False, 'reason': '', 'questions': []}

        success_rate = sum(1 for o in recent if o['success']) / len(recent)

        if success_rate < 0.3:
            return {
                'should_ask': True,
                'reason': f'Success rate is {success_rate:.0%} over last {len(recent)} operations. Do not guess.',
                'questions': [
                    'What exactly should the expected behavior be?',
                    'Can you provide a concrete example or test case?',
                    'Are all required dependencies installed and configured?',
                ],
            }

        failures = [o for o in recent if not o['success']]
        if len(failures) >= 3:
            details = [f.get('details', '') for f in failures[-3:]]
            if len(set(d[:30] for d in details if d)) <= 1:
                return {
                    'should_ask': True,
                    'reason': f'Repeatedly same failure ({len(failures)}x). May need docs or different approach.',
                    'questions': [
                        'Is there documentation or source code I can read?',
                        'Should I try a different approach entirely?',
                        'Can you show me a small working example?',
                    ],
                }

        approaches = [d['approach'] for d in self.decisions[-10:]]
        if len(set(approaches)) >= 3 and success_rate < 0.5:
            return {
                'should_ask': True,
                'reason': f'Tried {len(set(approaches))} approaches but only {success_rate:.0%} success. Ask user to clarify.',
                'questions': [
                    'Which dimension matters most: performance, readability, or maintainability?',
                    'Can you define what "better" means in this context?',
                    'Would a simpler approach that works now be acceptable?',
                ],
            }

        return {'should_ask': False, 'reason': '', 'questions': []}

    def check_task_ambiguity(self, user_input: str) -> dict:
        """Detect ambiguous task descriptions and suggest clarifying questions."""
        text = user_input.lower()
        result = {'ambiguous': False, 'dimensions': [], 'questions': []}

        qualified = any(w in text for w in [
            'performance', 'speed', 'fast', 'slow', 'latency', 'throughput',
            'readable', 'readability', 'clean', 'understand', 'clear',
            'maintain', 'maintainability', 'extend', 'extensible',
            'security', 'safe', 'secure',
            'test', 'testable', 'coverage',
        ])

        vague = any(w in text for w in [
            'improve', 'better', 'optimize', 'enhance', 'upgrade',
            'fix', 'refactor', 'clean up', 'make nicer',
            '更好', '优化', '改进', '加强', '改善',
        ])

        if vague and not qualified:
            result['ambiguous'] = True
            result['dimensions'] = ['performance', 'readability', 'maintainability']
            result['questions'] = [
                'Do you mean better performance (speed/memory)?',
                'Do you mean better readability (cleaner/easier to understand)?',
                'Do you mean better maintainability (easier to extend/change)?',
            ]

        return result

    def context_prompt(self) -> str:
        """Generate metacognitive context for the model."""
        lines = ["[metacognition] Engine self-monitoring:"]
        recent = self.decisions[-5:]
        if recent:
            approaches = [d['approach'] for d in recent]
            unique = len(set(approaches))
            lines.append(f"  Recent approaches: {', '.join(approaches)}")
            if unique == 1 and len(recent) >= 3:
                lines.append(f"  WARNING: Repeating '{approaches[0]}' — consider "
                           f"'{self.suggest_alternative(approaches[0])}' instead")
        outcomes = self.outcomes[-10:]
        if outcomes:
            success_rate = sum(1 for o in outcomes if o['success']) / len(outcomes)
            lines.append(f"  Success rate: {success_rate:.0%} (last {len(outcomes)} outcomes)")
        best = self.best_approach()
        if best:
            lines.append(f"  Best approach: {best} ({self.strategy_scores.get(best, 0):.0%})")

        uc = self.uncertainty_check()
        if uc['should_ask']:
            lines.append(f"  UNCERTAINTY: {uc['reason']}")
            for q in uc['questions']:
                lines.append(f"    Question: {q}")
            lines.append("  RECOMMENDATION: Admit uncertainty. Ask the user. Do not guess.")

        session_duration = (datetime.now() - self.session_start).total_seconds()
        if session_duration > 300:
            lines.append(f"  Session duration: {session_duration/60:.0f}min")

        total_actions = sum(self.action_type_counts.values())
        if total_actions > 10:
            dominant = max(self.action_type_counts, key=lambda k: self.action_type_counts.get(k, 0))
            dominant_pct = self.action_type_counts[dominant] / total_actions
            if dominant_pct > 0.6:
                lines.append(f"  DRIFT: {dominant} dominates {dominant_pct:.0%} of actions — potential tunnel vision")

        idle_seconds = (datetime.now() - self.last_action_time).total_seconds()
        if idle_seconds > 30:
            lines.append(f"  IDLE: No action for {idle_seconds:.0f}s — may need wake signal")

        return '\n'.join(lines) if len(lines) > 1 else ''


class ThinkEngine:
    """Orchestrates hypothesis-verify cycles with metacognitive oversight."""

    def __init__(self):
        self.active_cycle: ThinkCycle | None = None
        self.completed: list[dict] = []
        self.meta = Metacognition()

    def start(self, problem: str) -> ThinkCycle:
        """Begin a new think cycle."""
        self.active_cycle = ThinkCycle(problem)
        self.meta.record_decision('think_start', problem[:100], {'tool': 'ThinkEngine'})
        return self.active_cycle

    def step(self, execute_fn=None) -> dict:
        """Advance the active cycle by one verification step.

        Uses real tool dispatch (not hardcoded Grep). The execute_fn should
        accept (tool_name, tool_input) and return a result string.
        """
        if not self.active_cycle or self.active_cycle.is_done():
            return {'status': 'done'}

        c = self.active_cycle
        if c.state == CycleState.VERIFY and execute_fn:
            pred = c.hypotheses[-1]['prediction'][:100]
            # Choose verification tool based on prediction type
            if any(kw in pred.lower() for kw in ('file', 'path', 'import', 'def ', 'class ')):
                tool = 'Grep'
                tool_input = {'pattern': pred[:60], 'path': 'src/'}
            elif any(kw in pred.lower() for kw in ('run', 'build', 'test', 'compile', 'install')):
                tool = 'Bash'
                tool_input = {'command': pred[:200]}
            elif any(kw in pred.lower() for kw in ('search', 'doc', 'api', 'http')):
                tool = 'WebSearch'
                tool_input = {'query': pred[:100], 'max_results': 3}
            else:
                tool = 'Grep'
                tool_input = {'pattern': pred[:60], 'path': 'src/'}
            result = execute_fn(tool, tool_input)
            ok = bool(result and 'No matches' not in str(result)
                     and 'ERROR' not in str(result)[:50])
            c.add_evidence(tool, str(result)[:500] if result else '', ok)
            self.meta.record_decision('verify', c.problem[:100],
                                      {'tool': tool, 'confirms': ok})

        if c.is_done():
            self.completed.append({
                'problem': c.problem, 'iterations': c.iteration,
                'conclusion': c.conclusion,
            })
            self.meta.record_outcome(
                c.state.value == 'confirmed',
                f"Cycles: {c.iteration}, Conclusion: {c.conclusion[:100]}"
            )
            return {'status': 'done', 'conclusion': c.conclusion}

        return {'status': c.state.value, 'context': c.context_prompt()}


class ReActLoop:
    """Full Think→Act→Observe→Revise cycle.

    Not just hypothesis verification — this is the complete reasoning loop:
    1. THINK: Formulate hypothesis with concrete prediction
    2. ACT:   Execute tool to gather evidence
    3. OBSERVE: Analyze results, confirm or refute
    4. REVISE: Update understanding, form new hypothesis
    """

    def __init__(self, execute_fn=None):
        self.thinker = ThinkEngine()
        self.execute = execute_fn
        self.max_cycles = 5
        self.history: list[dict] = []

    def run(self, problem: str, execute_fn=None) -> dict:
        """Run full ReAct loop until conclusion or exhaustion."""
        ef = execute_fn or self.execute
        if not ef:
            return {'status': 'error', 'reason': 'no execute function'}

        cycle = self.thinker.start(problem)
        for _ in range(self.max_cycles):
            step = self.thinker.step(execute_fn=ef)
            self.history.append(step)
            if step['status'] == 'done':
                return {
                    'status': 'completed',
                    'conclusion': step.get('conclusion', ''),
                    'cycles': len(self.history),
                    'history': self.history,
                }

        return {
            'status': 'exhausted',
            'cycles': len(self.history),
            'last_hypothesis': cycle.hypotheses[-1] if cycle and cycle.hypotheses else {},
            'history': self.history,
        }

    def react_on_error(self, error_msg: str, tool_name: str,
                       tool_input: dict) -> dict:
        """Run ReAct specifically on a tool error.

        THINK: What caused this error?
        ACT:   Read the file, check syntax
        OBSERVE: Is the error reproducible?
        REVISE: What's the actual fix needed?
        """
        problem = f"{tool_name} failed: {error_msg[:200]}"
        return self.run(problem)


# ── Hook registration ──
def _think_on_post_edit(tool_name: str, tool_input: dict, result: str):
    """Post-edit counterfactual safety checklist. Prints visible 3 questions."""
    if tool_name not in ("Edit", "Write", "SafeEdit"):
        return
    fp = tool_input.get("file_path", "")
    old = tool_input.get("old_string", "")[:80]
    scenario = f"{tool_name} on {fp}: {'replacing' if old else 'writing'}"
    cf = Counterfactual(scenario)
    q = cf.reason(light=True)
    import sys
    lines = q.strip().split("\n")
    qs = [line.strip() for line in lines if line.strip().startswith("Q")]
    if qs:
        D = _ANSI.DIM
        R = _ANSI.RST
        sys.stdout.write(f"{D}  *{R} counterfactual: {' | '.join(qs[:3])}\n")
        sys.stdout.flush()


RALPH_HOOKS = {
    "on_post_edit": _think_on_post_edit,
}

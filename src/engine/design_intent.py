"""
design_intent.py -- Design Intent Inference: Code Archaeology.

Given a piece of code, infer WHY it was written that way.
Reverse of DecisionArchive: capture intent at write-time vs infer post-hoc.

Five inference layers:
  1. SIGNAL extraction -- decorators, imports, error handling, naming
  2. ARCHETYPE classification -- which design philosophy fits?
  3. DECISION lookup -- was this choice recorded in DecisionArchive?
  4. ANALOGY transfer -- similar intent in a different domain?
  5. NARRATIVE synthesis -- coherent "likely design intent" story

Powers: /why-code src/friction.py  or  /why-code FrictionDetector
"""
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text
from src.engine.terminal_style import _C as _ANSI

# -- Signal patterns: (regex, category, intent_narrative) --

DESIGN_SIGNALS = [
    (r'@retry\b', 'resilience',
     'Automatic retry on transient failure. Reliability-critical path.'),
    (r'@circuit_breaker|@fallback|@backoff', 'resilience',
     'Circuit breaker pattern. Prevents cascading failure.'),
    (r'async\s+def\s', 'concurrency',
     'Async/await: throughput/IO-bound is the primary design priority.'),
    (r'ThreadPoolExecutor|ProcessPoolExecutor', 'concurrency',
     'Thread/process pool for CPU-bound or isolated parallel work.'),
    (r'@cached_property|@lru_cache|functools\.cache', 'performance',
     'Memoization: computed-once-lazy or repeated-expensive-call pattern.'),
    (r'__slots__\s*=', 'performance',
     'Memory optimization via __slots__. Per-instance memory constraint.'),
    (r'try\s*:.+?except\s+\w+\s+as\s+\w+\s*:.+?log|logger', 'observability',
     'Errors caught, typed, and logged. Explicit observability design.'),
    (r'try\s*:.+?except\s+Exception\s*:\s*pass', 'suspicious',
     'Bare except:pass silences all errors. Intentional or bug.'),
    (r'except\s+Exception\s*:\s*raise', 'observability',
     'Catch-transform-rethrow. Error translation layer.'),
    (r'#\s*FIXME|#\s*TODO|#\s*HACK|#\s*XXX', 'debt',
     'Marked tech debt. Someone acknowledged imperfection.'),
    (r'#\s*type:\s*ignore|#\s*noqa', 'pragmatic',
     'Deliberate type/linter suppression. Edge case accepted.'),
    (r'import\s+typing|from\s+typing\s+import', 'safety',
     'Static typing used. Type safety was a design requirement.'),
    (r'@abstractmethod|ABC|metaclass=ABCMeta', 'architecture',
     'Abstract base class. Interface contract at the class level.'),
    (r'@dataclass|dataclass\(', 'data_oriented',
     'Dataclass: values over objects, immutability preferred.'),
    (r'class\s+\w+Exception|class\s+\w+Error', 'architecture',
     'Custom exception hierarchy. Domain-specific error modeling.'),
    (r'with\s+\S+\s+as\s+\w+\s*:', 'safety',
     'Context manager. Resource acquisition is scoped/guaranteed release.'),
    (r'logging\.|logger\.|log\.', 'observability',
     'Structured logging. Production debuggability was a priority.'),
    (r'@property\b', 'encapsulation',
     'Property decorator. Attribute access + computed values.'),
    (r'_[a-z]+\s*=', 'encapsulation',
     'Underscore-prefixed internal. Public/private boundary convention.'),
    (r'frozen|@frozen|NamedTuple', 'safety',
     'Immutability design. Data-in, data-out without side effects.'),
    (r'yield\s|yield from\b', 'efficiency',
     'Generator pattern. Memory-efficient streaming or lazy eval.'),
    (r'asyncio\.(Lock|Semaphore|Event|Condition)', 'concurrency',
     'Async synch primitives. Shared-state coordination under concurrency.'),
    (r'if\s+__name__\s*==\s*[\'\"]__main__[\'\"]', 'modularity',
     'Script-or-module dual-use. Importable AND runnable.'),
    (r'@staticmethod|@classmethod', 'architecture',
     'Static/class methods. Alternative constructors or stateless utils.'),
    (r'\.copy\(\)|copy\.deepcopy|dict\(.*\)\s*$', 'safety',
     'Defensive copying. Prevents accidental mutation of shared state.'),
    (r'raise\s+\w+Error|raise\s+\w+Exception', 'safety',
     'Explicit error raising. Fail-fast design philosophy.'),
    (r'defaultdict|Counter|OrderedDict', 'data_oriented',
     'Specialized collections. Data structure choice reveals access pattern.'),
    (r'__all__\s*=', 'modularity',
     'Explicit public API. Module contract is intentional and curated.'),
]

ARCHETYPES = {
    'defensive': {
        'label': 'Defensive / Fail-fast',
        'signals': ['safety', 'observability'],
        'narrative': (
            'Failure is a first-class concern. Every error path is explicit. '
            'Resources are always released. Guardrails everywhere.'
        ),
    },
    'throughput_first': {
        'label': 'Throughput-first Async',
        'signals': ['concurrency', 'efficiency'],
        'narrative': (
            'Maximum throughput under IO-bound load. Async/await dominates. '
            'Concurrency over simplicity.'
        ),
    },
    'reliability': {
        'label': 'Reliability-engineered',
        'signals': ['resilience', 'observability', 'safety'],
        'narrative': (
            'Production reliability. Retry, fallback, logging, '
            'explicit error handling all point to a reliability-first mindset.'
        ),
    },
    'pragmatic': {
        'label': 'Pragmatic / Ship-first',
        'signals': ['pragmatic', 'debt'],
        'narrative': (
            'Written to ship, not to be perfect. Type ignores, TODOs, '
            'practical shortcuts: get-it-working-first-then-refine.'
        ),
    },
    'domain_modeled': {
        'label': 'Domain-modeled',
        'signals': ['architecture', 'data_oriented', 'safety'],
        'narrative': (
            'Domain modeled explicitly. Custom exceptions, abstract interfaces, '
            'immutable data, curated public APIs: deep domain understanding.'
        ),
    },
    'memory_conscious': {
        'label': 'Memory-conscious',
        'signals': ['performance', 'efficiency'],
        'narrative': (
            'Memory constraints in mind. Slots, generators, caching: '
            'per-instance or per-request memory is a known concern.'
        ),
    },
}


class DesignIntent:
    """Infer WHY code was written the way it was."""

    def __init__(self, decision_archive=None, knowledge_graph=None,
                 ast_index=None, analogy_engine=None):
        self.decisions = decision_archive
        self.kg = knowledge_graph
        self.ast = ast_index
        self.analogy = analogy_engine
        self._rdir = STATE_DIR / 'design_intent'
        self._rdir.mkdir(exist_ok=True)

    def infer(self, filepath, line_start=0, line_end=0):
        """Infer design intent for a file or section."""
        path = Path(filepath)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        if not path.exists():
            return {'error': f'Not found: {path}'}
        try:
            content = safe_read_text(path) or ""
        except Exception as e:
            return {'error': str(e)}
        lines = content.split('\n')
        if line_start > 0:
            content = '\n'.join(lines[max(0,line_start-1):line_end or len(lines)])
        signals = self._extract_signals(content)
        archetypes = self._classify(signals)
        decisions = self._cross_ref(filepath, content)
        analogies = self._analog_transfer(content, signals)
        narrative = self._synthesize(signals, archetypes, decisions, analogies)
        return {
            'file': str(path),
            'lines': len(content.split('\n')),
            'signals': signals,
            'archetypes': archetypes,
            'decisions': decisions,
            'analogies': analogies,
            'narrative': narrative,
        }

    def infer_function(self, name):
        """Infer intent for a named function."""
        if self.ast:
            syms = self.ast.find(name)
            defs = [s for s in syms if s.use.value == 'def']
            if defs:
                return self.infer(defs[0].filepath,
                                  defs[0].line, defs[0].line + 40)
        return {'error': f'Function {name} not found.'}

    def _extract_signals(self, content):
        seen = set()
        out = []
        for pat, cat, intent in DESIGN_SIGNALS:
            for m in re.finditer(pat, content, re.DOTALL | re.IGNORECASE):
                key = (cat, m.group(0)[:40])
                if key not in seen:
                    seen.add(key)
                    out.append({
                        'category': cat,
                        'intent': intent,
                        'snippet': m.group(0)[:60].strip(),
                        'line': content[:m.start()].count('\n') + 1,
                    })
                    if len([x for x in out if x['category'] == cat]) >= 3:
                        break
        return out

    def _classify(self, signals):
        cats = {s['category'] for s in signals}
        res = []
        for aid, arch in ARCHETYPES.items():
            n = sum(1 for c in arch['signals'] if c in cats)
            if n >= 2:
                res.append({'id': aid, 'label': arch['label'],
                            'narrative': arch['narrative'],
                            'match': n, 'total': len(signals)})
        res.sort(key=lambda x: -x['match'])
        return res

    def _cross_ref(self, fp, content):
        if not self.decisions:
            return []
        fns = re.findall(r'def\s+(\w+)\s*\(', content)
        kws = [fp] + fns[:5]
        out = []
        for kw in kws[:6]:
            for m in self.decisions.search(kw, mx=2):
                out.append({'id': m.get('id', ''), 'chosen': m['chosen'][:100],
                            'outcome': m.get('outcome', '?'), 'kw': kw})
        return out[:5]

    def _analog_transfer(self, content, signals):
        if not self.analogy or not self.kg:
            return []
        q = ' '.join(s['category'] for s in signals[:5]) + ' ' + content[:200]
        try:
            return [{'template': m['template_name'], 'score': m['score'],
                     'fix': m['fix_pattern']}
                    for m in self.analogy.match(q, self.kg)[:3]]
        except Exception:
            return []

    def _synthesize(self, sigs, archs, decs, anas):
        p = ['=' * 50, 'DESIGN INTENT INFERENCE', '=' * 50]
        if archs:
            p.append(f"\nArchetype: {archs[0]['label']}")
            p.append(f"\n{archs[0]['narrative']}")
            for a in archs[1:3]:
                p.append(f"  + {a['label']}")
        if sigs:
            by_c = defaultdict(list)
            for s in sigs:
                by_c[s['category']].append(s['snippet'])
            p.append(f"\nSignals ({len(sigs)}):")
            for cat, snips in sorted(by_c.items()):
                p.append(f"  [{cat}]")
                for s in snips[:3]:
                    p.append(f"    - {s}")
        if decs:
            p.append(f"\nRecorded decisions ({len(decs)}):")
            for d in decs[:3]:
                p.append(f"  - {d['chosen'][:80]} ({d.get('outcome','?')})")
        if anas:
            p.append(f"\nAnalogues ({len(anas)}):")
            for a in anas:
                p.append(f"  - {a['template']}: {a['fix'][:80]}")
        cats = set(s['category'] for s in sigs)
        p.append(f"\nCategories: {', '.join(sorted(cats))}")
        if archs:
            p.append(f"Best fit: {archs[0]['label']}")
        return '\n'.join(p)
    # ═══ Architectural Contradiction Detection ═══

    # Signal pairs that conflict when both appear in the same file.
    # Each describes a real architectural tension pattern.
    CONFLICT_PAIRS = [
        {
            'id': 'latency_vs_batch',
            'cat_a': 'concurrency', 'cat_b': 'performance',
            'signal_a': r'async\s+def', 'signal_b': r'(ThreadPoolExecutor|ProcessPoolExecutor|batch)',
            'description': 'Low-latency async design coexists with batch/thread-pool processing',
            'narrative': (
                'This module was designed for low-latency scenarios (async/await), '
                'but was later extended to handle batch processing (thread/process pool). '
                'The async path and the batch path likely share the same module because '
                'they operate on the same data, but their execution models are fundamentally '
                'incompatible — blocking batch work in an async context causes event-loop starvation.'
            ),
            'recommendation': (
                'Split batch processing into a separate worker module. '
                'Keep the async module for request-serving path only. '
                'Use a task queue (e.g. asyncio.Queue) to bridge the two, '
                'or extract shared logic into a pure-function utility that both can import.'
            ),
        },
        {
            'id': 'fail_safe_vs_fail_fast',
            'cat_a': 'suspicious', 'cat_b': 'safety',
            'signal_a': r'except\s+Exception\s*:\s*pass',
            'signal_b': r'raise\s+\w+Error|raise\s+\w+Exception',
            'description': 'Silent error swallowing coexists with explicit error raising',
            'narrative': (
                'This file has both fail-safe patterns (except:pass — swallow and continue) '
                'and fail-fast patterns (raise Error — stop and report). This often means '
                'the file has two "generations" of code: an older layer that was written '
                'to never crash, and a newer layer that properly escalates errors. '
                'The silent paths may be masking bugs that the explicit paths would catch.'
            ),
            'recommendation': (
                'Audit all bare except:pass blocks. Replace with typed except + log. '
                'If the error is truly benign, add an explicit comment: '
                '"# Intentionally ignored: ConnectionError is expected during teardown". '
                'Consider adding a metric counter for each swallowed error.'
            ),
        },
        {
            'id': 'encapsulation_vs_god_object',
            'cat_a': 'encapsulation', 'cat_b': 'architecture',
            'signal_a': r'_[a-z]+\w*\s*[:=]',
            'signal_b': r'class\s+\w+\s*[:\(]',
            'description': 'Heavy encapsulation signals in a class-heavy file: possible god object',
            'narrative': (
                'This file has both strong encapsulation (underscore-prefixed internals, '
                '@property accessors) AND high architectural structure (multiple classes, '
                'abstract methods, custom exceptions). This may indicate a module that '
                'accumulated too many responsibilities — each class adding more private '
                'state, each @property hiding more complexity. The encapsulation signals '
                'are a symptom: the author knew the internals were complex and tried to '
                'hide them.'
            ),
            'recommendation': (
                'Consider splitting this module along responsibility boundaries. '
                'If multiple classes share the same private state via underscore-prefixed '
                'attributes, extract a shared data class. If a class has more than 5 '
                '@property accessors, consider whether some can become plain attributes.'
            ),
        },
        {
            'id': 'low_safety_in_security_context',
            'cat_a': 'safety', 'cat_b': 'architecture',
            'signal_a': r'(auth|token|password|secret|credential|api_key)',
            'signal_b': r'class|def\s',
            'description': 'Security-sensitive keywords appear but low safety signals',
            'narrative': (
                'This file mentions authentication/token/credential keywords but has '
                'LOW safety signals (no context managers, no typed exceptions, no defensive '
                'copying). This is a red flag: security-sensitive code without safety '
                'patterns is the most common source of auth vulnerabilities.'
            ),
            'recommendation': (
                'Add context managers for all resource acquisition in this file. '
                'Ensure secrets are never logged or printed. '
                'Add explicit exception types for all error paths. '
                'Consider a dedicated security review for this module.'
            ),
        },
        {
            'id': 'modularity_vs_entanglement',
            'cat_a': 'modularity', 'cat_b': 'encapsulation',
            'signal_a': r'__all__\s*=|if\s+__name__',
            'signal_b': r'_[a-z]+\w*\s*[:=]',
            'description': 'Explicit public API declared but heavy private state: coupling risk',
            'narrative': (
                'This module declares an explicit public API (__all__ or __name__ guard), '
                'suggesting modular design intent. But it also has heavy private/internal '
                'state (many underscore-prefixed names). Large private state behind a small '
                'public API often means the module does more than it claims — the public '
                'API is a thin facade over deep, entangled internals.'
            ),
            'recommendation': (
                'Audit the private-to-public ratio. If private names outnumber public '
                'by more than 3:1, consider splitting the module. Extract private '
                'implementation details into _impl submodules.'
            ),
        },
    ]

    def _detect_contradictions(self, results, root):
        """Cross-file architectural contradiction analysis."""
        contradictions = []
        seen = set()

        for r in results:
            cats = {s['category'] for s in r['signals']}
            content = ''
            try:
                content = safe_read_text(r['file']) or ''
            except Exception:
                pass
            if not content.strip():
                continue

            rel = str(Path(r['file']).relative_to(root)
                     if root in Path(r['file']).parents else r['file'])

            for pair in self.CONFLICT_PAIRS:
                pair_key = (rel, pair['id'])
                if pair_key in seen:
                    continue

                cat_a_hit = pair['cat_a'] in cats and (
                    pair['signal_a'] and re.search(pair['signal_a'], content, re.IGNORECASE)
                )
                cat_b_hit = pair['cat_b'] in cats and (
                    pair['signal_b'] and re.search(pair['signal_b'], content, re.IGNORECASE)
                )

                # Special handling per conflict type
                if pair['id'] == 'low_safety_in_security_context':
                    # Must have security keywords at >=3 occurrences AND 0 safety signals
                    safety_count = sum(1 for s in r['signals'] if s['category'] == 'safety')
                    sec_hits = len(re.findall(
                        r'(auth|token|password|secret|credential|apikey|api_key)',
                        content, re.IGNORECASE
                    ))
                    cat_a_hit = sec_hits >= 3
                    cat_b_hit = safety_count == 0 and sec_hits >= 3

                elif pair['id'] == 'encapsulation_vs_god_object':
                    # Must have >=4 private names AND >=2 class defs
                    priv_count = len(re.findall(r'_\w+\s*[:=]', content))
                    class_count = len(re.findall(r'class\s+\w+\s*[:\(]', content))
                    cat_a_hit = priv_count >= 4
                    cat_b_hit = class_count >= 2

                elif pair['id'] == 'modularity_vs_entanglement':
                    # Must have __all__ AND >=5 private names
                    has_all = bool(re.search(r'__all__\s*=', content))
                    priv_count = len(re.findall(r'_\w+\s*[:=]', content))
                    cat_a_hit = has_all
                    cat_b_hit = priv_count >= 5

                elif pair['id'] == 'latency_vs_batch':
                    # Must have async def AND ThreadPoolExecutor/ProcessPoolExecutor
                    cat_a_hit = bool(re.search(r'async\s+def\s', content))
                    cat_b_hit = bool(re.search(r'(ThreadPoolExecutor|ProcessPoolExecutor|\.submit\(|\.map\()', content))

                elif pair['id'] == 'fail_safe_vs_fail_fast':
                    # Must have except:pass AND raise Error
                    cat_a_hit = bool(re.search(r'except\s+Exception\s*:\s*pass', content))
                    cat_b_hit = bool(re.search(r'raise\s+\w+Error|raise\s+\w+Exception', content))

                if cat_a_hit and cat_b_hit:
                    seen.add(pair_key)
                    evidence_a = []
                    evidence_b = []

                    # Extract evidence from actual regex matches (not just category signals)
                    if pair['signal_a']:
                        evidence_a = [m.group(0)[:60] for m in
                                     re.finditer(pair['signal_a'], content, re.IGNORECASE)][:2]
                    if pair['signal_b']:
                        evidence_b = [m.group(0)[:60] for m in
                                     re.finditer(pair['signal_b'], content, re.IGNORECASE)][:2]
                    if not evidence_a and pair['cat_a'] in cats:
                        evidence_a = [s['snippet'] for s in r['signals']
                                     if s['category'] == pair['cat_a']]
                    if not evidence_b and pair['cat_b'] in cats:
                        evidence_b = [s['snippet'] for s in r['signals']
                                     if s['category'] == pair['cat_b']]

                    contradictions.append({
                        'file': rel,
                        'conflict_id': pair['id'],
                        'description': pair['description'],
                        'evidence': (
                            f"[{pair['cat_a']}] {', '.join(evidence_a[:2]) or 'signal detected'} | "
                            f"[{pair['cat_b']}] {', '.join(evidence_b[:2]) or 'signal detected'}"
                        ),
                        'narrative': pair['narrative'],
                        'recommendation': pair['recommendation'],
                        'resolved': False,
                    })

        # Deduplicate: keep only the most specific conflict per file
        priority = {
            'low_safety_in_security_context': 0,
            'fail_safe_vs_fail_fast': 1,
            'latency_vs_batch': 2,
            'encapsulation_vs_god_object': 3,
            'modularity_vs_entanglement': 4,
        }
        # Per-file dedup: keep only the highest-priority (lowest number) conflict
        file_best = {}
        for c in contradictions:
            fid = c['file']
            pri = priority.get(c['conflict_id'], 5)
            if fid not in file_best or pri < priority.get(file_best[fid]['conflict_id'], 5):
                file_best[fid] = c
        contradictions = sorted(file_best.values(), key=lambda x: priority.get(x['conflict_id'], 5))

        return contradictions

    def fmt(self, inf):
        return inf.get('narrative', 'No inference.') if 'error' not in inf else f"Error: {inf['error']}"

    def save(self, inf):
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        fn = inf.get('file', '?').replace('/', '_').replace('\\', '_')
        (self._rdir / f'intent_{ts}_{fn}.json').write_text(json.dumps(inf, indent=2), encoding='utf-8')

    # ═══ Pre-Edit Design Intent Consistency Check ═══

    def check_edit(self, filepath: str, old_string: str,
                   new_string: str) -> dict:
        """
        Before an Edit/Write, check if the change aligns with or
        violates the file's inferred design intent.
        """
        inf = self.infer(filepath)
        if 'error' in inf:
            return {'agrees': True, 'archetype': 'unknown',
                    'warnings': [], 'question': ''}

        archetypes: list[dict[str, Any]] = inf.get('archetypes', [])  # type: ignore[assignment]
        primary = archetypes[0] if archetypes else None
        primary_id: str = primary.get('id', 'unknown') if primary else 'unknown'

        # --- Extract signals being removed vs added ---
        old_cats = set()
        new_cats = set()
        removed_signals = []
        added_signals = []

        for pat, cat, intent in DESIGN_SIGNALS:
            old_hits = len(re.findall(pat, old_string, re.DOTALL | re.IGNORECASE))
            new_hits = len(re.findall(pat, new_string, re.DOTALL | re.IGNORECASE))
            if old_hits > 0:
                old_cats.add(cat)
            if new_hits > 0:
                new_cats.add(cat)
            if old_hits > 0 and new_hits == 0:
                removed_signals.append((cat, intent))
            if old_hits == 0 and new_hits > 0:
                added_signals.append((cat, intent))

        warnings = []
        direction_change = False

        # --- Rule 1: Removing safety from a defensive file ---
        if primary_id in ('defensive', 'reliability'):
            if any(cat == 'safety' for cat, _ in removed_signals):
                warnings.append(
                    f"Removing safety patterns from a {primary_id} file. "
                    "This weakens its reliability design."
                )
                direction_change = True

        # --- Rule 2: Adding blocking patterns to a file with async signals ---
        signals_list: list[dict[str, str]] = inf.get('signals', [])  # type: ignore[assignment]
        file_cats = {s.get('category', '') for s in signals_list}
        if 'concurrency' in file_cats or 'async' in str(inf.get('signals', [])):
            blocking_added = any(
                cat == 'concurrency' and 'ThreadPool' in intent
                for cat, intent in added_signals
            )
            if blocking_added:
                warnings.append(
                    "Adding blocking/thread-pool code to a file with async "
                    "signals. This creates a latency-vs-batch tension. "
                    "The async path may suffer event-loop starvation."
                )
                direction_change = True

        # --- Rule 3: Adding silent failure to a safety-observable file ---
        has_safety = 'safety' in file_cats or 'observability' in file_cats
        if has_safety and re.search(r'except\s+Exception\s*:\s*pass', new_string):
            if not re.search(r'except\s+Exception\s*:\s*pass', old_string):
                warnings.append(
                    "Adding 'except Exception: pass' to a safety-observable file. "
                    "This swallows errors that the file was designed to surface. "
                    "Use typed exception + log + explicit fallback."
                )
                direction_change = True

        # --- Rule 4: Signal profile shift > 2 categories changed ---
        removed_cats = set(cat for cat, _ in removed_signals)
        added_cats = set(cat for cat, _ in added_signals)
        changed_cats = (removed_cats - added_cats) | (added_cats - removed_cats)
        if len(changed_cats) >= 3:
            warnings.append(
                f"Design signal profile shift: removed {removed_cats}, "
                f"added {added_cats}. This changes the file's design character."
            )
            direction_change = True

        # --- Synthesize the question ---
        question = ''
        if direction_change:
            label: str = primary.get('label', 'unknown') if primary else 'unknown'
            question = (
                f"[design-intent] This file is classified as '{label}'. "
                f"Your edit appears to CHANGE its design direction "
                f"({' / '.join(warnings[:2])}). "
                f"Are you intentionally evolving the architecture, "
                f"or should this edit preserve the original intent?"
            )
        elif warnings:
            archetype_label: str = primary.get('label', 'unknown') if primary else 'unknown'
            question = (
                f"[design-intent] File archetype: "
                f"{archetype_label}. "
                f"Note: {'; '.join(warnings[:2])}"
            )

        return {
            'agrees': not direction_change,
            'archetype': primary.get('label', 'unknown') if primary else 'unknown',
            'warnings': warnings,
            'question': question,
        }

    # ═══ Project-wide Archaeology ═══

    def scan_project(self, root_dir: str | None = None) -> dict:
        """
        Scan an entire project and produce a design intent MAP.

        Walks all .py files, infers design intent for each,
        then aggregates into a project-level archaeology report.

        Returns {
          project_root, files_scanned, total_signals,
          dominant_archetypes, signal_distribution,
          file_clusters, outlier_files, report
        }
        """
        root = Path(root_dir) if root_dir else PROJECT_ROOT
        py_files = list(root.glob('**/*.py'))
        # Exclude __pycache__, .ralph, tests if present
        py_files = [f for f in py_files
                    if '__pycache__' not in str(f)
                    and '.ralph' not in str(f)]

        results = []
        for fp in py_files:
            try:
                inf = self.infer(str(fp))
                if 'error' not in inf:
                    results.append(inf)
            except Exception:
                pass

        if not results:
            return {'error': 'No Python files found or all failed.'}

        # -- Aggregation --
        total_signals = sum(len(r['signals']) for r in results)
        total_decisions = sum(len(r['decisions']) for r in results)

        # Archetype dominance
        archetype_counts = defaultdict(int)
        archetype_files = defaultdict(list)
        for r in results:
            for a in r.get('archetypes', [])[:1]:
                archetype_counts[a['label']] += 1
                rel = str(Path(r['file']).relative_to(root) if root in Path(r['file']).parents else r['file'])
                archetype_files[a['label']].append(rel)

        # Signal distribution across project
        signal_dist = defaultdict(int)
        for r in results:
            for s in r['signals']:
                signal_dist[s['category']] += 1

        # File clusters by dominant archetype
        clusters = {}
        for label, files in archetype_files.items():
            clusters[label] = {
                'count': len(files),
                'files': sorted(files)[:15],
            }

        # Outlier files: no matching archetype
        outliers = [r for r in results if not r.get('archetypes')]
        outlier_files = [
            str(Path(r['file']).relative_to(root) if root in Path(r['file']).parents else r['file'])
            for r in outliers
        ]

        # Suspicious signal concentration
        suspicious_files = []
        for r in results:
            sus = [s for s in r['signals'] if s['category'] == 'suspicious']
            if sus:
                rel = str(Path(r['file']).relative_to(root) if root in Path(r['file']).parents else r['file'])
                suspicious_files.append({
                    'file': rel,
                    'count': len(sus),
                    'snippets': [s['snippet'] for s in sus[:3]],
                })

        suspicious_files.sort(key=lambda x: -x['count'])

        # ═══ Architectural Contradiction Detection ═══
        contradictions = self._detect_contradictions(results, root)

        # -- Narrative report --
        report = self._project_report(
            root, results, archetype_counts, signal_dist,
            clusters, outlier_files, suspicious_files,
            contradictions, total_signals, total_decisions
        )

        project_map = {
            'project_root': str(root),
            'files_scanned': len(results),
            'total_signals': total_signals,
            'total_decisions': total_decisions,
            'dominant_archetypes': dict(archetype_counts),
            'signal_distribution': dict(signal_dist),
            'clusters': clusters,
            'outlier_files': outlier_files,
            'suspicious_files': suspicious_files,
            'contradictions': contradictions,
            'report': report,
        }

        # Save project-level report
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        proj_name = root.name or 'unknown'
        (self._rdir / f'project_{proj_name}_{ts}.json').write_text(
            json.dumps(project_map, indent=2))

        return project_map

    def _project_report(self, root, results, archetype_counts, signal_dist,
                        clusters, outlier_files, suspicious_files,
                        contradictions, total_signals, total_decisions):
        """Synthesize the project-level archaeology narrative."""
        p = []
        p.append("=" * 60)
        p.append(f"PROJECT ARCHAEOLOGY: {root.name or root}")
        p.append("=" * 60)
        p.append(f"\nScanned: {len(results)} files | "
                 f"{total_signals} design signals | "
                 f"{total_decisions} recorded decisions\n")

        # Dominant philosophy
        if archetype_counts:
            p.append("--- Dominant Design Philosophy ---")
            sorted_archs = sorted(archetype_counts.items(), key=lambda x: -x[1])
            for label, count in sorted_archs:
                pct = count / max(len(results), 1)
                bar = '#' * int(pct * 20)
                p.append(f"  {label:<30} {bar} {count} files ({pct:.0%})")
            p.append("")

        # Signal landscape
        if signal_dist:
            p.append("--- Design Signal Landscape ---")
            total = sum(signal_dist.values())
            for cat, count in sorted(signal_dist.items(), key=lambda x: -x[1]):
                pct = count / max(total, 1)
                p.append(f"  [{cat:<18}] {count:>4} occurrences ({pct:.0%})")
            p.append("")

        # Clusters
        if clusters:
            p.append("--- File Clusters by Philosophy ---")
            for label, data in sorted(clusters.items(), key=lambda x: -x[1]['count']):
                p.append(f"\n  {label} ({data['count']} files):")
                for f in data['files'][:5]:
                    p.append(f"    - {f}")
                if data['count'] > 5:
                    p.append(f"    ... and {data['count'] - 5} more")
            p.append("")

        # Suspicious
        if suspicious_files:
            p.append("--- Suspicious Patterns ---")
            for sf in suspicious_files[:8]:
                p.append(f"  {sf['file']}: {sf['count']} patterns")
                for snip in sf['snippets'][:2]:
                    p.append(f"    - {snip}")
            p.append("")

        # Outliers
        if outlier_files:
            p.append(f"--- Outlier Files ({len(outlier_files)}) ---")
            p.append("  No archetype match. These files may be:")
            p.append("  - Utility/glue code with no strong design signal")
            p.append("  - Auto-generated or third-party code")
            p.append("  - In need of a refactor to align with project philosophy")
            for f in outlier_files[:5]:
                p.append(f"    - {f}")
            p.append("")

        # Contradictions
        if contradictions:
            p.append("--- Architectural Contradictions ---")
            for c in contradictions:
                if c.get('resolved'):
                    continue
                p.append(f"\n  File: {c['file']}")
                p.append(f"  Conflict: {c['description']}")
                p.append(f"  Evidence: {c['evidence']}")
                if c.get('narrative'):
                    p.append(f"  Analysis: {c['narrative']}")
                if c.get('recommendation'):
                    p.append(f"  Recommendation: {c['recommendation']}")
            p.append("")

        # Summary
        top_arch = max(archetype_counts.items(), key=lambda x: x[1]) if archetype_counts else None
        if top_arch:
            p.append("--- Summary ---")
            p.append(f"  This project is predominantly '{top_arch[0]}' "
                     f"({top_arch[1]}/{len(results)} files, "
                     f"{top_arch[1]/max(len(results),1):.0%}).")

            # Contradictions
            if 'pragmatic' in archetype_counts and 'defensive' in archetype_counts:
                prag = archetype_counts.get('pragmatic', 0)
                defe = archetype_counts.get('defensive', 0)
                if prag > defe * 2:
                    p.append(f"  TENSION: {prag} files are pragmatic/ship-first, "
                             f"only {defe} defensive. ")
                    p.append("  High pragmatism may indicate speed over safety. "
                             "Consider reviewing suspicious patterns.")

        return '\n'.join(p)


# ── Hook registration ──
_di_instance = None


def _design_intent_on_pre_tool(tool_name: str, tool_input: dict):
    """Gate 1b: check Edit/Write against file's inferred design intent."""
    if tool_name not in ("Edit", "Write", "SafeEdit"):
        return
    fp = tool_input.get("file_path", "")
    old = tool_input.get("old_string", "")
    new = tool_input.get("new_string", "") or tool_input.get("content", "")
    if not fp or not new:
        return
    global _di_instance
    if _di_instance is None:
        _di_instance = DesignIntent()
    result = _di_instance.check_edit(fp, old, new)
    if not result.get("agrees", True):
        import sys
        C = _ANSI.CYN
        Y = _ANSI.YLW
        R = _ANSI.RST
        print(
            f"\n{C}  >{R} {Y}"
            f"DESIGN-INTENT {result.get('archetype','?')}: "
            f"{result.get('question','Design intent mismatch')[:200]}",
            file=sys.stderr,
        )


RALPH_HOOKS = {
    "on_pre_tool": _design_intent_on_pre_tool,
}


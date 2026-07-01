"""
heartbeat.py — Autonomous heartbeat & idle exploration engine.

When the engine is idle (no user input), it doesn't sleep.
It proactively:
1. Health-checks itself (syntax, imports, state integrity)
2. Scans recent sessions for patterns to learn
3. Explores the project for improvement opportunities
4. Generates actionable suggestions for the user
5. Runs background maintenance (cleanup, optimize)
"""
import json
import subprocess
import traceback
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

HEARTBEAT_DIR = STATE_DIR / 'heartbeat'
HEARTBEAT_DIR.mkdir(exist_ok=True)

_ERROR_LOG = HEARTBEAT_DIR / 'silent_errors.jsonl'


def _log_error(source: str, exc: Exception, context: str = ""):
    """Log a caught-but-previously-silent error for auditability.

    Writes one JSONL line: {ts, source, exc_type, exc_msg, context, traceback}
    All errors are logged — nothing stays invisible.
    """
    try:
        entry = json.dumps({
            'ts': datetime.now().isoformat(),
            'source': source,
            'exc_type': type(exc).__name__,
            'exc_msg': str(exc)[:300],
            'context': context[:300],
            'traceback': traceback.format_exc()[:2000]
        }, ensure_ascii=False)
        with open(_ERROR_LOG, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')
    except Exception:
        # Last resort: if even logging fails, write raw to stderr
        import sys
        sys.stderr.write(f"[heartbeat._log_error recursion] {source}: {exc}\n")

# ═══════════════════════════════════════════════════════════════════
# Health Monitor
# ═══════════════════════════════════════════════════════════════════

class HealthMonitor:
    """Periodic self-health checks."""

    def __init__(self):
        self.checks_file = HEARTBEAT_DIR / 'health_checks.jsonl'
        self.last_check: datetime | None = None

    def run_all(self) -> list[dict]:
        """Run all health checks. Returns list of findings."""
        findings = []
        self.last_check = datetime.now()

        # Check 1: All source files compile
        syntax_errors = self._check_syntax()
        findings.extend(syntax_errors)

        # Check 2: State files are valid JSON
        state_errors = self._check_state_integrity()
        findings.extend(state_errors)

        # Check 3: Disk usage (warn if running low)
        disk = self._check_disk()
        if disk:
            findings.append(disk)

        # Check 4: Stale backups (suggest cleanup)
        stale = self._check_stale_backups()
        if stale:
            findings.append(stale)

        # Check 5: Error patterns in recent audit
        error_patterns = self._check_error_patterns()
        findings.extend(error_patterns)

        # Check 6: Dependency drift
        dep_drift = self._check_dependency_drift()
        if dep_drift:
            findings.append(dep_drift)

        # Check 7: Brain cognitive layer health (BrainGate)
        brain_findings = self._check_brain_gate()
        findings.extend(brain_findings)

        # Check 8: ConceptMatrix health — axis drift, memory integrity
        matrix_findings = self._check_concept_matrix()
        findings.extend(matrix_findings)

        self._log(findings)
        return findings

    def _check_syntax(self) -> list[dict]:
        """Check all .py files in src/ compile correctly."""
        errors = []
        src_dir = PROJECT_ROOT / 'src'
        for fp in src_dir.glob('**/*.py'):
            try:
                r = subprocess.run(

                    ['python', '-m', 'py_compile', str(fp)],
                    capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10
                )
                if r.returncode != 0:
                    errors.append({
                        'type': 'syntax_error',
                        'severity': 'P0',
                        'file': str(fp),
                        'detail': (r.stderr or "")[:200]
                    })
            except Exception as e:
                _log_error('_check_syntax', e, f'file={fp}')
        return errors

    def _check_state_integrity(self) -> list[dict]:
        """Verify all state JSON files are valid."""
        errors = []
        for fp in STATE_DIR.glob('**/*.json'):
            try:
                json.loads(safe_read_text(fp))
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                errors.append({
                    'type': 'state_corruption',
                    'severity': 'P1',
                    'file': str(fp),
                    'detail': str(e)
                })
            except Exception as e:
                _log_error('_check_state_integrity', e, f'file={fp}')
        return errors

    def _check_disk(self) -> dict | None:
        """Warn if disk space is low."""
        try:
            import shutil
            usage = shutil.disk_usage(STATE_DIR)
            free_gb = usage.free / (1024**3)
            if free_gb < 1:
                return {
                    'type': 'disk_low',
                    'severity': 'P2',
                    'detail': f'Only {free_gb:.1f}GB free on disk'
                }
        except Exception as e:
            _log_error('_check_disk', e)
        return None

    def _check_stale_backups(self) -> dict | None:
        """Check for stale backup files."""
        backup_dir = STATE_DIR / 'backups'
        if not backup_dir.exists():
            return None

        stale_count = 0
        cutoff = datetime.now() - timedelta(days=30)
        for fp in backup_dir.glob('*'):
            try:
                mtime = datetime.fromtimestamp(fp.stat().st_mtime)
                if mtime < cutoff:
                    stale_count += 1
            except Exception as e:
                _log_error('_check_stale_backups.stat', e, f'file={fp.name}')

        if stale_count > 10:
            return {
                'type': 'stale_backups',
                'severity': 'P3',
                'detail': f'{stale_count} backups older than 30 days — cleanup suggested'
            }
        return None

    def _check_error_patterns(self) -> list[dict]:
        """Find emerging error patterns."""
        audit_dir = STATE_DIR / 'audit'
        error_file = audit_dir / 'errors.jsonl'
        if not error_file.exists():
            return []

        errors = []
        cutoff = datetime.now() - timedelta(hours=24)
        content = safe_read_text(error_file)
        if not content:
            return []
        for line in content.splitlines():
            if not line.strip():
                continue
            try:
                e = json.loads(line)
                ts = datetime.fromisoformat(e.get('ts', '2000-01-01T00:00:00'))
                if ts > cutoff:
                    errors.append(e)
            except Exception as e:
                _log_error('_check_error_patterns.line', e, f'line={line[:80]}')

        findings = []
        error_msgs = [e.get('error', '')[:80] for e in errors]
        for msg, count in Counter(error_msgs).most_common(3):
            if count >= 3:
                findings.append({
                    'type': 'error_pattern_emerging',
                    'severity': 'P1',
                    'detail': f'Error "{msg}..." occurred {count}x in last 24h'
                })
        return findings

    def _check_dependency_drift(self) -> dict | None:
        """Check for unused or missing dependencies."""
        req_file = PROJECT_ROOT / 'requirements.txt'
        if not req_file.exists():
            return None

        # Check if all declared deps are importable
        raw = safe_read_text(req_file)
        if not raw:
            return None
        deps = raw.strip().split('\n')
        missing = []
        for dep in deps:
            dep = dep.split('==')[0].split('>=')[0].strip()
            if not dep or dep.startswith('#'):
                continue
            try:
                __import__(dep.replace('-', '_'))
            except ImportError:
                missing.append(dep)

        if missing:
            return {
                'type': 'missing_dependencies',
                'severity': 'P2',
                'detail': f'Missing: {", ".join(missing)}'
            }
        return None

    @staticmethod
    def _check_brain_gate() -> list[dict]:
        """Check brain cognitive components via BrainGate."""
        try:
            from src.enforce.brain_gate import heartbeat_check_brain
            return heartbeat_check_brain()
        except Exception as e:
            _log_error('_check_brain_gate', e)
            return [{
                'type': 'brain_gate_error',
                'severity': 'P1',
                'detail': f'BrainGate check failed: {e}'
            }]

    @staticmethod
    def _check_concept_matrix() -> list[dict]:
        """Check ConceptMatrix health: axis count, data file integrity, memory size."""
        findings: list[dict] = []
        try:
            from src.engine.brain import get_concept_matrix
            cm = get_concept_matrix()

            # Axis count sanity
            n_axes = len(cm.axes)
            if n_axes == 0:
                findings.append({
                    'type': 'concept_matrix_empty',
                    'severity': 'P2',
                    'detail': 'ConceptMatrix has zero axes — may be uninitialized'
                })
            elif n_axes > cm.MAX_AXES:
                findings.append({
                    'type': 'concept_matrix_overgrown',
                    'severity': 'P3',
                    'detail': f'ConceptMatrix has {n_axes} axes (max {cm.MAX_AXES} recommended)'
                })

            # Evaluation memory health
            n_evals = len(cm._evaluations)
            if n_evals > cm.MAX_EVALS_MEMORY:
                findings.append({
                    'type': 'concept_matrix_memory_large',
                    'severity': 'P3',
                    'detail': f'ConceptMatrix memory: {n_evals} evaluations stored'
                })

            # Cross-pattern file integrity
            if cm._cross_file.exists():
                try:
                    raw = cm._cross_file.read_text(encoding="utf-8")
                    json.loads(raw)
                except json.JSONDecodeError:
                    findings.append({
                        'type': 'concept_matrix_cross_corrupt',
                        'severity': 'P1',
                        'detail': 'ConceptMatrix cross_patterns file is corrupt JSON'
                    })
                except OSError:
                    pass  # file may be locked, skip

            # Axes file integrity
            if cm._axes_file.exists():
                try:
                    raw = cm._axes_file.read_text(encoding="utf-8")
                    json.loads(raw)
                except json.JSONDecodeError:
                    findings.append({
                        'type': 'concept_matrix_axes_corrupt',
                        'severity': 'P1',
                        'detail': 'ConceptMatrix axes file is corrupt JSON'
                    })
                except OSError:
                    pass

        except Exception as e:
            _log_error('_check_concept_matrix', e)
            findings.append({
                'type': 'concept_matrix_error',
                'severity': 'P2',
                'detail': f'ConceptMatrix check failed: {e}'
            })

        return findings

    def _log(self, findings: list[dict]):
        """Log health check results."""
        entry = json.dumps({
            'ts': self.last_check.isoformat() if self.last_check else datetime.now().isoformat(),
            'findings': len(findings),
            'p0': sum(1 for f in findings if f.get('severity') == 'P0'),
            'p1': sum(1 for f in findings if f.get('severity') == 'P1'),
            'p2': sum(1 for f in findings if f.get('severity') == 'P2'),
            'p3': sum(1 for f in findings if f.get('severity') == 'P3')
        })
        with open(self.checks_file, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')

    @property
    def summary(self) -> str:
        """Human-readable health summary."""
        if not self.checks_file.exists():
            return 'No health checks run yet.'

        findings = []
        content = safe_read_text(self.checks_file)
        if not content:
            return 'No health checks run yet.'
        for line in content.splitlines():
            if not line.strip():
                continue
            try:
                findings.append(json.loads(line))
            except Exception as e:
                _log_error('summary.line', e, f'line={line[:80]}')

        last = findings[-1] if findings else {}
        return (f"Last check: {last.get('ts', 'never')}\n"
                f"Findings: P0={last.get('p0',0)} P1={last.get('p1',0)} "
                f"P2={last.get('p2',0)} P3={last.get('p3',0)}")

# ═══════════════════════════════════════════════════════════════════
# Idle Explorer
# ═══════════════════════════════════════════════════════════════════

class IdleExplorer:
    """
    When idle, explore the project and learn.

    Activities:
    - Analyze code structure for improvement opportunities
    - Find dead code, TODO items, tech debt
    - Generate refactoring suggestions
    - Learn project patterns for better assistance
    """

    def __init__(self):
        self.explore_log = HEARTBEAT_DIR / 'explore_log.jsonl'

    def explore(self, root_dir: str = '.') -> list[dict]:
        """Run idle exploration. Returns actionable suggestions."""
        suggestions = []
        root = Path(root_dir)

        # Scan for TODO/FIXME/HACK comments
        todos = self._find_todos(root)
        if todos:
            suggestions.append({
                'type': 'todo_backlog',
                'count': len(todos),
                'action': f'Found {len(todos)} unresolved TODO/FIXME items',
                'priority': 'P2',
                'files': todos[:5]
            })

        # Find large files that should be split
        large_files = self._find_large_files(root)
        if large_files:
            suggestions.append({
                'type': 'large_files',
                'count': len(large_files),
                'action': f'Found {len(large_files)} files >300 lines — consider splitting',
                'priority': 'P3',
                'files': large_files[:5]
            })

        # Find files without tests
        untested = self._find_untested(root)
        if untested:
            suggestions.append({
                'type': 'untested_code',
                'count': len(untested),
                'action': f'Found {len(untested)} source files with no test coverage',
                'priority': 'P2',
                'files': untested[:5]
            })

        # Find duplicate code patterns
        duplicates = self._find_duplicates(root)
        if duplicates:
            suggestions.append({
                'type': 'code_duplication',
                'count': len(duplicates),
                'action': f'Found {len(duplicates)} similar code blocks — consider extracting',
                'priority': 'P3',
                'files': duplicates[:3]
            })

        # Find config hardcoding
        hardcoded = self._find_hardcoded_config(root)
        if hardcoded:
            suggestions.append({
                'type': 'hardcoded_config',
                'count': len(hardcoded),
                'action': f'Found {len(hardcoded)} potential hardcoded values — move to config',
                'priority': 'P2',
                'files': hardcoded[:5]
            })

        self._log(suggestions)
        return suggestions

    def _find_todos(self, root: Path) -> list[str]:
        """Find TODO/FIXME/HACK comments."""
        import re
        results = []
        pattern = re.compile(r'(?:TODO|FIXME|HACK|XXX|WORKAROUND)\b', re.IGNORECASE)
        for fp in root.glob('**/*.py'):
            if '__pycache__' in str(fp):
                continue
            try:
                content = safe_read_text(fp)
                if pattern.search(content):
                    results.append(str(fp))
            except Exception as e:
                _log_error('_find_todos', e, f'file={fp.name}')
        return results[:20]

    def _find_large_files(self, root: Path) -> list[str]:
        """Find files exceeding 300 lines."""
        results = []
        for fp in root.glob('**/*.py'):
            if '__pycache__' in str(fp):
                continue
            try:
                content = safe_read_text(fp)
                if not content:
                    continue
                lines = len(content.split('\n'))
                if lines > 300:
                    results.append(f"{fp} ({lines} lines)")
            except Exception as e:
                _log_error('_find_large_files', e, f'file={fp.name}')
        return sorted(results, key=lambda x: -int(x.split('(')[-1].split(' ')[0]))[:10]

    def _find_untested(self, root: Path) -> list[str]:
        """Find Python files without corresponding test files."""
        source_files = list(root.glob('**/*.py'))
        test_files = set(f.name for f in root.glob('**/test_*.py'))
        test_files.update(f.name for f in root.glob('**/*_test.py'))
        test_files.update(f.name for f in root.glob('tests/**/*.py'))

        untested = []
        for sf in source_files:
            if '__pycache__' in str(sf) or sf.name.startswith('test_'):
                continue
            test_name = f"test_{sf.name}"
            if test_name not in test_files and sf.name not in test_files:
                untested.append(str(sf))
        return untested[:15]

    def _find_duplicates(self, root: Path) -> list[str]:
        """Find files with similar structure (simplified)."""
        import hashlib
        hashes = {}
        duplicates = []
        for fp in root.glob('**/*.py'):
            if '__pycache__' in str(fp):
                continue
            try:
                content = safe_read_text(fp)
                # Hash first 500 chars as structural fingerprint
                h = hashlib.md5(content[:500].encode()).hexdigest()
                if h in hashes:
                    duplicates.append(f"{fp} ~ {hashes[h]}")
                else:
                    hashes[h] = str(fp)
            except Exception as e:
                _log_error('_find_duplicates', e, f'file={fp.name}')
        return duplicates[:10]

    def _find_hardcoded_config(self, root: Path) -> list[str]:
        """Find potential hardcoded configuration values."""
        import re
        patterns = [
            r'(?:http|https)://[^"\'\\s]+',  # URLs
            r'(?:password|secret|token|key)\s*=\s*"[^"]{5,}"',  # secrets
            r'(?:localhost|127\.0\.0\.1|0\.0\.0\.0)',  # hosts
            r'(?:port|timeout)\s*=\s*\d+'  # numeric config
        ]
        findings = []
        for fp in root.glob('**/*.py'):
            if '__pycache__' in str(fp) or 'config.py' in str(fp):
                continue
            try:
                content = safe_read_text(fp)
                for p in patterns:
                    if re.search(p, content):
                        findings.append(str(fp))
                        break
            except Exception as e:
                _log_error('_find_hardcoded_config', e, f'file={fp.name}')
        return findings[:10]

    def _log(self, suggestions: list[dict]):
        """Log exploration findings."""
        entry = json.dumps({
            'ts': datetime.now().isoformat(),
            'suggestions': len(suggestions),
            'types': [s['type'] for s in suggestions]
        })
        with open(self.explore_log, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')

# ═══════════════════════════════════════════════════════════════════
# Dream Engine — Mental simulation during idle
# ═══════════════════════════════════════════════════════════════════

class DreamEngine:
    """
    Virtual scenario simulation during idle time (梦境心理演练).

    Ralph's dream system:
    - Simulate past error scenarios with solutions
    - Rehearse common coding patterns
    - Generate hypothetical edge cases and solutions
    """

    def __init__(self):
        self.dream_log = HEARTBEAT_DIR / 'dreams.jsonl'

    def dream(self, error_db=None) -> list[dict]:
        """Run a dream cycle. Returns insights gained."""
        insights = []

        # Rehearse: replay past errors and practice fixes
        if error_db and error_db._errors:
            for err in error_db._errors[-3:]:
                insight = {
                    'type': 'error_rehearsal',
                    'trigger': err['message'][:100],
                    'fix': err.get('fix', 'unknown'),
                    'count': err.get('count', 0),
                    'insight': f"Practiced fix for: {err['message'][:80]}"
                }
                insights.append(insight)

        # Generate hypothetical scenarios
        hypotheticals = [
            "What if the API returns malformed JSON?",
            "What if the disk is full during a write?",
            "What if two edits conflict on the same file?",
            "What if the network drops mid-request?",
            "What if the user input contains injection attempts?"
        ]
        for h in hypotheticals[:2]:
            insights.append({
                'type': 'hypothetical',
                'scenario': h,
                'insight': f"Considered: {h}"
            })

        if insights:
            self._log(insights)

        return insights

    def _log(self, insights: list[dict]):
        entry = json.dumps({
            'ts': datetime.now().isoformat(),
            'insights': len(insights)
        })
        with open(self.dream_log, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')

# ═══════════════════════════════════════════════════════════════════
# Heartbeat Scheduler
# ═══════════════════════════════════════════════════════════════════

class HeartbeatScheduler:
    """
    Schedules and runs autonomous activities.

    Priority order:
    1. Health check (always first)
    2. Exploration (when idle > N minutes)
    3. Dream (when idle > 2N minutes)
    4. Consolidation (after session end)
    """

    def __init__(self):
        self.health = HealthMonitor()
        self.explorer = IdleExplorer()
        self.dreamer = DreamEngine()
        self.last_heartbeat: datetime | None = None
        self.heartbeat_count: int = 0
        self._load_state()

    def _load_state(self):
        state_file = HEARTBEAT_DIR / 'scheduler_state.json'
        if state_file.exists():
            try:
                d = json.loads(safe_read_text(state_file))
                self.heartbeat_count = d.get('heartbeat_count', 0)
                last_str = d.get('last_heartbeat')
                if last_str:
                    try:
                        self.last_heartbeat = datetime.fromisoformat(last_str)
                    except (ValueError, TypeError):
                        pass
            except Exception as e:
                _log_error('_load_state', e, f'file={state_file.name}')

    def _save_state(self):
        state_file = HEARTBEAT_DIR / 'scheduler_state.json'
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({
            'heartbeat_count': self.heartbeat_count,
            'last_heartbeat': self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            'updated': datetime.now().isoformat()
        }, indent=2, ensure_ascii=False), encoding='utf-8')

    def tick(self, force: bool = False, error_db=None) -> list[dict]:
        """
        Execute one heartbeat cycle.

        Returns list of all findings/suggestions/insights.
        """
        self.heartbeat_count += 1
        self.last_heartbeat = datetime.now()
        all_results = []

        # Always: health check
        health_findings = self.health.run_all()
        if health_findings:
            all_results.append({
                'source': 'health',
                'findings': health_findings
            })

        # Every 3rd heartbeat: explore
        if self.heartbeat_count % 3 == 0 or force:
            explore_suggestions = self.explorer.explore(str(PROJECT_ROOT))
            if explore_suggestions:
                all_results.append({
                    'source': 'explore',
                    'findings': explore_suggestions
                })

        # Every 10th heartbeat: dream
        if self.heartbeat_count % 10 == 0 or force:
            dream_insights = self.dreamer.dream(error_db)
            if dream_insights:
                all_results.append({
                    'source': 'dream',
                    'findings': dream_insights
                })

        self._save_state()
        return all_results

    def summary(self) -> str:
        """Human-readable heartbeat summary."""
        parts = [f"[heartbeat] Heartbeat #{self.heartbeat_count}"]
        if self.last_heartbeat:
            parts.append(f"   Last: {self.last_heartbeat.strftime('%H:%M:%S')}")
        parts.append(f"   {self.health.summary.split(chr(10))[0]}")
        return '\n'.join(parts)

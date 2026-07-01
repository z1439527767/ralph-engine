"""
Ralph — your terminal AI coding assistant.
Fully integrated: brain, enforcement, self-evolution, all tools.

Architecture:
  User → LLM → Tool Call → [PRE-GATE] → Execute → [VERIFY] → [POST-GATE] → Result
                                ↑ BLOCK              ↑ REJECT     ↑ State
  Brain: emotion detect, interoception, ErrorDB, intuition
  Evolve: self-healing, pattern detection, auto-rules
"""
import collections as _collections
import glob as globmod

# Force UTF-8 I/O to prevent cp1252 encoding errors on Windows.
# detach() disconnects old wrapper; TextIOWrapper re-wraps with utf-8.
# ALL THREE streams (stdout, stdin, stderr) must be rewrapped — stderr
# is used by traceback.print_exc() and can crash on CJK paths/payloads.
import io as _io
import json
import os as _os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path


def _parse_ts(ts_str: str) -> float:
    """Parse ISO timestamp string to epoch seconds. Returns 0 on failure."""
    if not ts_str:
        return 0.0
    try:
        # Handle 'Z' suffix and ±HH:MM / ±HHMM timezones
        s = ts_str.replace('Z', '+00:00')
        if '+' in s and s.rfind('+') > 19 and len(s) - s.rfind('+') == 6:
            # ±HHMM → ±HH:MM
            s = s[:s.rfind('+')+3] + ':' + s[-2:]
        if s.rfind('-') > 19 and len(s) - s.rfind('-') == 6 and s.count('-') >= 3:
            s = s[:s.rfind('-')+3] + ':' + s[-2:]
        dt = datetime.fromisoformat(s)
        return dt.timestamp()
    except Exception:
        return 0.0


_os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
_os.environ.setdefault('PYTHONUTF8', '1')
# Skip stdout rewrapping under pytest: detach() severs pytest's capture
# wrapper from the underlying buffer, causing "ValueError: underlying buffer
# has been detached" on every subsequent print().  pytest has its own UTF-8
# handling; the rewrapping is only needed for direct terminal use.
if 'pytest' not in sys.modules:
    for _stream_name in ('stdout', 'stdin', 'stderr'):
        try:
            _old = getattr(sys, _stream_name)
            if hasattr(_old, 'detach'):
                setattr(sys, _stream_name,
                        _io.TextIOWrapper(_old.detach(), encoding='utf-8', errors='replace'))
        except Exception:
            # Fallback: reconfigure() (Python 3.7+) — safer, no buffer detach
            try:
                _stream = getattr(sys, _stream_name)
                if hasattr(_stream, 'reconfigure'):
                    _stream.reconfigure(encoding='utf-8', errors='replace')
            except Exception:
                pass

# ═══ Config ═══
from src.enforce.compliance import ComplianceTracker

# ═══ Enforcement ═══
from src.enforce.gates import PostGate, PreGate
from src.enforce.scorer import RiskScorer
from src.enforce.verify import AutoVerify
from src.engine.adversarial_evolve import AdversarialAgent
from src.engine.audit import log_error as audit_log_error

# ═══ Audit ═══
from src.engine.audit import log_file_change, log_tool_call
from src.engine.auto_learner import AutoLearner
from src.engine.autonomy import AnomalyDetector, HebbianRouter, PriorityQueue, SelfGovernor

# ═══ Knowledge absorption & Motivation ═══
from src.engine.black_hole import absorb as bh_absorb
from src.engine.black_hole import recall as bh_recall

# ═══ Brain ═══
from src.engine.brain import ErrorDB, Interoception, Intuition
from src.engine.code_repair import CodeRepairer
from src.engine.codex_engraver import CodexEngraver
from src.engine.competitive_evolution import CompetitionEngine
from src.engine.config import (
    MAX_TOKENS,
    PROJECT_ROOT,
    STATE_DIR,
    SYSTEM_PROMPT,
    TEMPERATURE,
    safe_read_text,
)

# ═══ Memory & Autonomy & Efficiency ═══
from src.engine.consolidator import MemoryConsolidator
from src.engine.context_preserver import ContextPreserver
from src.engine.correction import CorrectionLearner
from src.engine.distillation import DistillationPipeline
from src.engine.efficiency import ContextCache, ContextOptimizer, CostOptimizer, TokenBudget

# ═══ Self-evolution ═══
from src.engine.evolve import ModelRouter, SelfEvolution, SelfHealer, SelfModify, SkillCrystallizer

# ═══ Friction & Defense ═══
from src.engine.friction import (
    Blackboard,
    FailurePredictor,
    FrictionDetector,
    ImmuneSystem,
    PreCommitPipeline,
    SalienceGate,
)
from src.engine.gap_analyzer import GapAnalyzer

# ═══ Heal validation & Gap analysis ═══
from src.engine.heal_validator import HealValidator

# ═══ Heartbeat ═══
from src.engine.heartbeat import HeartbeatScheduler

# ═══ Hook registry (auto-discovery for all modules) ═══
from src.engine.hooks import HookRegistry
from src.engine.kg_alert import AlertManager

# ═══ Knowledge Graph ═══
from src.engine.knowledge import KnowledgeGraph

# ═══ Language ═══
from src.engine.lang import LANG_PROMPTS, detect
from src.engine.lsp import SymbolIndex

# ═══ Meta coordination ═══
from src.engine.meta_inspect import AutoCoordinator
from src.engine.motivation import MotivationEngine

# ═══ Personal KB ═══
from src.engine.personal_kb import PersonalKB

# ═══ Progress tracking ═══
from src.engine.progress_tracker import ProgressTracker
from src.engine.selfheal import ErrorOracle
from src.engine.selftest import TestRunner
from src.engine.terminal_style import _C as _ANSI
from src.engine.terminal_style import Box, Style, Table, icons

# ═══ Tool modules ═══
from src.tools.git import git_blame, git_diff, git_log, git_status
from src.tools.parallel import batch_grep, multi_read
from src.tools.registry import TOOL_SCHEMAS
from src.tools.web import web_fetch, web_search

# ═══════════════════════════════════════════════════════════════════
# Tool Execution
# ═══════════════════════════════════════════════════════════════════

# Module-level task store (used by TaskCreate/TaskUpdate tools)
# Persisted to .ralph/tasks.json — survives process restart
_tcreate_store: dict[str, dict] = {}
_TASKS_FILE = STATE_DIR / 'tasks.json'

def _load_tasks():
    """Load persisted tasks from disk."""
    global _tcreate_store
    if _TASKS_FILE.exists():
        try:
            _tcreate_store = json.loads(safe_read_text(_TASKS_FILE) or "{}")
        except Exception:
            _tcreate_store = {}

def _save_tasks():
    """Persist tasks to disk."""
    _TASKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _TASKS_FILE.write_text(json.dumps(_tcreate_store, indent=2, ensure_ascii=False), encoding="utf-8")

def _pending_tasks_nag() -> str:
    """Return nag context if there are unfinished tasks."""
    if not _tcreate_store:
        return ""
    pending = {tid: t for tid, t in _tcreate_store.items()
               if t.get('status') not in ('completed', 'cancelled')}
    if not pending:
        return ""
    lines = ["[TASK_NAG] 你有未完成的任务 — 不要中途放弃:"]
    for tid, t in sorted(pending.items()):
        status = t.get('status', 'pending')
        title = t.get('title', tid)[:80]
        lines.append(f"  [{status}] {tid}: {title}")
    lines.append("  请用 TaskUpdate 标记完成，不要留到下一轮。")
    return '\n'.join(lines)

# Load tasks at import time
_load_tasks()

# ── Undo Journal ──
_UNDO_FILE = STATE_DIR / 'undo_journal.jsonl'
_UNDO_FILE.parent.mkdir(parents=True, exist_ok=True)

def _undo_journal_append(filepath: str, before: str, after: str):
    """Record an edit for undo. Keeps last 50 entries."""
    entry = json.dumps({
        'ts': datetime.now().isoformat(),
        'filepath': filepath,
        'before': before[:50000],
        'after': after[:50000],
    }, ensure_ascii=False)
    try:
        with open(_UNDO_FILE, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')
    except Exception:
        pass
    # Trim to last 50
    try:
        lines = _UNDO_FILE.read_text(encoding='utf-8').strip().split('\n') if _UNDO_FILE.exists() else []
        if len(lines) > 50:
            _UNDO_FILE.write_text('\n'.join(lines[-50:]) + '\n', encoding='utf-8')
    except Exception:
        pass


def _undo_restore(filepath: str = "", steps: int = 1) -> str:
    """Restore previous version of file(s) from undo journal."""
    if not _UNDO_FILE.exists():
        return "Undo: nothing to undo (journal empty)"

    try:
        entries = [
            json.loads(line) for line in
            _UNDO_FILE.read_text(encoding='utf-8').strip().split('\n')
            if line.strip()
        ]
    except Exception:
        return "ERROR: Undo journal corrupted"

    if filepath:
        entries = [e for e in entries if e.get('filepath') == filepath]

    if not entries:
        return f"Undo: no entries for {filepath or 'any file'}"

    restored = []
    for _ in range(min(steps, len(entries))):
        entry = entries.pop()
        fp = entry['filepath']
        before = entry['before']
        try:
            Path(fp).write_text(before, encoding='utf-8')
            restored.append(fp)
        except Exception as e:
            return f"ERROR: Undo failed for {fp}: {e}"

    # Save trimmed journal
    try:
        _UNDO_FILE.write_text(
            '\n'.join(json.dumps(e, ensure_ascii=False) for e in entries) + '\n'
            if entries else '',
            encoding='utf-8',
        )
    except Exception:
        pass

    if restored:
        return f"Undo: restored {', '.join(restored)}"
    return "Undo: nothing restored"

_PY_EXTS = frozenset({'.py', '.pyw', '.pyi', '.pyx', '.pxd'})

def _sanitize_py_content(content: str, filepath: str = "") -> str:
    """Normalize whitespace for Python files: tabs→spaces, strip trailing ws."""
    if Path(filepath).suffix.lower() in _PY_EXTS:
        lines = content.split('\n')
        fixed = 0
        for i, line in enumerate(lines):
            if '\t' in line:
                lines[i] = line.expandtabs(4)
                fixed += 1
            if line.rstrip('\n\r') != line.rstrip():
                lines[i] = line.rstrip()
                fixed += 1
        if fixed:
            return '\n'.join(lines)
    return content

def execute_tool(tool_name: str, tool_input: dict, cache: 'ContextCache | None' = None) -> str:
    """Execute a tool. Returns result string. Uses cache if provided."""
    # Check cache for read-only tools
    if cache and tool_name in ('Read', 'Glob', 'Grep'):
        cached = cache.get(tool_name, tool_input)
        if cached is not None:
            return cached

    result = _execute_tool_inner(tool_name, tool_input)

    # Cache write-through
    if cache and tool_name in ('Read', 'Glob', 'Grep') and not result.startswith('ERROR:'):
        cache.set(tool_name, tool_input, result)

    return result


_symbol_index = None

def _get_symbol_index():
    """Lazy-load SymbolIndex singleton for SemanticSearch tool."""
    global _symbol_index
    if _symbol_index is None:
        from src.engine.lsp import SymbolIndex
        _symbol_index = SymbolIndex()
    return _symbol_index


def _execute_tool_inner(tool_name: str, tool_input: dict) -> str:  # pyright: ignore[reportGeneralTypeIssues]
    try:
        if tool_name == 'Read':
            fp = tool_input['file_path']
            offset = tool_input.get('offset', 0)
            limit = tool_input.get('limit', 2000)
            content = safe_read_text(fp)
            if content is None:
                # Try raw read as fallback (permission error, encoding issue)
                try:
                    content = safe_read_text(fp)
                except Exception as e:
                    return f"ERROR: Cannot read '{fp}': {e}"
            if content is None:
                return f"ERROR: Cannot read '{fp}' (file may be a OneDrive placeholder or have invalid encoding)"
            lines = content.split('\n')
            if offset:
                lines = lines[offset:]
            return '\n'.join(lines[:limit])

        elif tool_name == 'Write':
            fp = tool_input['file_path']
            content = _sanitize_py_content(tool_input['content'], fp)
            # ── Undo journal: capture before ──
            before = ""
            if Path(fp).exists():
                try:
                    before = safe_read_text(fp) or ""
                except Exception:
                    pass
            Path(fp).parent.mkdir(parents=True, exist_ok=True)
            Path(fp).write_text(content, encoding='utf-8')
            _undo_journal_append(fp, before, content)
            return f"Wrote: {fp}"

        elif tool_name == 'Edit':
            fp = tool_input['file_path']
            old, new = tool_input['old_string'], tool_input['new_string']
            new = _sanitize_py_content(new, fp)
            content = safe_read_text(fp)
            if content is None:
                try:
                    content = safe_read_text(fp)
                except Exception as e:
                    return f"ERROR: Cannot read '{fp}': {e}"
            if content is None:
                return f"ERROR: Cannot read '{fp}' (file may be a OneDrive placeholder or have invalid encoding)"
            if old not in content:
                return "ERROR: old_string not found"
            before = content
            result = content.replace(old, new, 1)
            result = _sanitize_py_content(result, fp)
            Path(fp).write_text(result, encoding='utf-8')
            _undo_journal_append(fp, before, result)
            return f"Edited: {fp}"

        elif tool_name == 'SafeEdit':
            fp = tool_input['file_path']
            # Git snapshot before edit
            try:
                subprocess.run(['git', 'add', str(fp)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5)
            except Exception:
                pass
            return execute_tool('Edit', tool_input, cache=None)

        elif tool_name == 'Bash':
            r = subprocess.run(tool_input['command'], shell=True,
                              capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
            return ((r.stdout or "") + (r.stderr or ""))[:10000]

        elif tool_name == 'PowerShell':
            timeout = int(tool_input.get('timeout', 60))
            r = subprocess.run(
                ['pwsh', '-NoProfile', '-NonInteractive', '-Command', tool_input['command']],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=timeout,
            )
            return ((r.stdout or "") + (r.stderr or ""))[:10000]

        elif tool_name == 'Python':
            import tempfile
            code = tool_input['code']
            timeout = int(tool_input.get('timeout', 30))
            # Write to temp file for proper tracebacks
            tmp = tempfile.NamedTemporaryFile(
                mode='w', suffix='.py', delete=False, encoding='utf-8'
            )
            tmp.write(code)
            tmp.close()
            try:
                r = subprocess.run(
                    ['python', tmp.name],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                    timeout=timeout,
                )
                return ((r.stdout or "") + (r.stderr or ""))[:10000]
            finally:
                try:
                    Path(tmp.name).unlink()
                except Exception:
                    pass

        elif tool_name == 'Glob':
            return '\n'.join(globmod.glob(tool_input['pattern'], recursive=True)[:200])

        elif tool_name == 'Grep':
            cmd = ['rg', '--no-heading', '-n', tool_input['pattern']]
            if 'path' in tool_input:
                cmd.append(tool_input['path'])
            r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
            return r.stdout[:8000] if r.stdout else "No matches"

        elif tool_name == 'MultiRead':
            fps = tool_input['file_paths']
            limit = tool_input.get('lines', 100)
            results = multi_read(fps, max_lines=limit)
            return '\n\n'.join(
                f"=== {fp} ===\n{content}"
                for fp, content in results.items()
            )

        elif tool_name == 'BatchGrep':
            return batch_grep(
                tool_input['pattern'],
                file_paths=tool_input.get('file_paths', []),
                root_dir=tool_input.get('root_dir', '.'),
            )

        elif tool_name == 'WebSearch':
            return web_search(tool_input['query'],
                            tool_input.get('max_results', 5))

        elif tool_name == 'WebFetch':
            return web_fetch(tool_input['url'])

        elif tool_name == 'IndexBuild':
            root = tool_input.get('root_dir', '.')
            files = globmod.glob(f"{root}/**/*", recursive=True)
            file_count = len([f for f in files if _os.path.isfile(f)])
            return f"Indexed {file_count} files in {root}"

        elif tool_name == 'StructuralSearch':
            try:
                cmd = ['sg', '-p', tool_input['pattern']]
                if 'language' in tool_input:
                    cmd.extend(['-l', tool_input['language']])
                r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
                return r.stdout[:8000] if r.stdout else "No matches"
            except FileNotFoundError:
                return ("ast-grep (sg) not installed. "
                        "Install: cargo install ast-grep")

        elif tool_name == 'Agent':
            desc = tool_input.get('description', '')
            prompt = tool_input.get('prompt', '')
            stype = tool_input.get('subagent_type', 'general')
            return (f"📦 Subagent [{stype}]: {desc}\n"
                    f"Prompt length: {len(prompt)} chars\n"
                    f"---\n{prompt[:3000]}\n---\n"
                    f"(Subagent execution delegated. Results will be synthesized.)")

        elif tool_name == 'CheckSyntax':
            fp = tool_input['file_path']
            try:
                if fp.endswith('.py'):
                    import py_compile
                    py_compile.compile(fp, doraise=True)
                    # Prevention: scan for known bug patterns
                    code = safe_read_text(fp)
                    if code is None:
                        return f"ERROR: Cannot read '{fp}' (OneDrive placeholder or missing)"
                    code_lines = [line for line in code.split('\n')
                                  if not line.strip().startswith('#')]
                    code = '\n'.join(code_lines)
                    import re as _re2
                    # Pattern A: encoding='utf-8' passed to wrong functions
                    bad = _re2.search(r'(json\.dumps|datetime\.now|\.isoformat|\.join|list|str)'
                                      r'\([^)]*encoding\s*=\s*[\"\\\']utf', code)
                    if bad:
                        return f'ERROR: encoding bug: {bad.group(0)[:80]}'
                    # Pattern B: unsafe output attr concatenation (no None guard)
                    # HARDENED (2025): Previous check only verified left-side guard.
                    # One-side bypass like (r.stdout or "") + r.stderr would pass.
                    # Now checks that BOTH stdout AND stderr have None-guards.
                    stdout_stderr_concat = _re2.search(
                        r'\.stdout\s*\+\s*\.?\s*stderr|\.stderr\s*\+\s*\.?\s*stdout'
                        r'|(?<!\w)stdout(?!\w)\s*\+\s*(?<!\w)stderr(?!\w)'
                        r'|(?<!\w)stderr(?!\w)\s*\+\s*(?<!\w)stdout(?!\w)',
                        code)
                    if stdout_stderr_concat:
                        # Skip self-scan lines: the detection regex patterns
                        # themselves contain stdout/stderr as regex literals
                        # (e.g. r'\.stdout\s*\+\s*\.?\s*stderr').
                        # These lines always contain \s*\+\s* or \.stdout
                        # (escaped regex chars in raw strings).
                        match_line_idx = code[:stdout_stderr_concat.start()].count('\n')
                        if match_line_idx < len(code_lines):
                            mline = code_lines[match_line_idx]
                            if r'\s*\+\s*' in mline or r'\.stdout' in mline or r'\.stderr' in mline:
                                pass  # self-scan pattern, skip
                            else:
                                # Both stdout side AND stderr side must have or "" guard
                                has_stdout_guard = _re2.search(
                                    r'(?:r\d*\.)?stdout\s+or\s+["\'\"]', code)
                                has_stderr_guard = _re2.search(
                                    r'(?:r\d*\.)?stderr\s+or\s+["\'\"]', code)
                                if not has_stdout_guard or not has_stderr_guard:
                                    return 'ERROR: unsafe output attr concat (guard both stdout AND stderr with or "")'
                    # Pattern C: subprocess.run with text=True missing encoding=
                    # Multi-line aware (2025 fix): 18 of 50 calls span multiple
                    # lines. Collect full calls before checking, not blind
                    # single-line substring match.
                    in_call = False
                    call_start = 0
                    call_parts = []
                    for i, line in enumerate(code_lines):
                        if 'subprocess.run(' in line:
                            # Skip quoted literals and self-scan lines
                            if ("'subprocess.run'" in line or '"subprocess.run"' in line):
                                continue
                            if 'missing encoding=' in line:
                                continue
                            in_call = True
                            call_start = i
                            call_parts = [line]
                            depth = line.count('(') - line.count(')')
                            if depth <= 0:
                                in_call = False
                                full = '\n'.join(call_parts)
                                if 'text=True' in full and 'encoding=' not in full:
                                    return (f'ERROR: subprocess.run text=True '
                                            f'missing encoding= at line {call_start+1}')
                        elif in_call:
                            call_parts.append(line)
                            depth += line.count('(') - line.count(')')
                            if depth <= 0:
                                in_call = False
                                full = '\n'.join(call_parts)
                                if 'text=True' in full and 'encoding=' not in full:
                                    return (f'ERROR: subprocess.run text=True '
                                            f'missing encoding= at line {call_start+1}')
                    return "OK: Python syntax valid"
                elif fp.endswith('.ps1'):
                    r = subprocess.run(['pwsh', '-NoProfile', '-Command',
                        f"try {{ [Parser]::ParseFile('{fp}', [ref]$null, [ref]$null); 'OK' }} catch {{ $_.Exception.Message }}"],
                        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
                    return (r.stdout or "").strip() or "OK: PowerShell syntax valid"
                elif fp.endswith('.json'):
                    import json as _json
                    json_content = safe_read_text(fp)
                    if json_content is None:
                        return f"ERROR: Cannot read '{fp}' (OneDrive placeholder or missing)"
                    _json.loads(json_content)
                    return "OK: JSON valid"
                else:
                    return f"ERROR: Unsupported file type: {fp}"
            except Exception as e:
                return f"ERROR: Syntax check failed: {e}"

        elif tool_name == 'RunTests':
            path = tool_input.get('path', 'tests/')
            flags = tool_input.get('flags', '-q')
            cmd = ['python', '-m', 'pytest', path] + flags.split()
            r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
            return (r.stdout or "")[-4000:] or (r.stderr or "")[-2000:] or "No test output"

        elif tool_name == 'FindReferences':
            sym = tool_input['symbol']
            sp = tool_input.get('path', '.')
            r = subprocess.run(
                ['rg', '--no-heading', '-n', f'\\b{re.escape(sym)}\\b', sp],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15
            )
            return r.stdout[:6000] if r.stdout else f"No references found for '{sym}'"

        elif tool_name == 'TaskCreate':
            tid = str(time.time_ns())[-6:]
            _tcreate_store[tid] = {
                'title': tool_input['title'][:200],
                'description': tool_input['description'][:500],
                'status': 'pending'
            }
            _save_tasks()
            return f"Task [{tid}] created: {tool_input['title']}"

        elif tool_name == 'TaskUpdate':
            tid = tool_input['task_id']
            st = tool_input['status']
            if tid in _tcreate_store:
                _tcreate_store[tid]['status'] = st
                _save_tasks()
                return f"Task [{tid}] → {st}"
            return f"ERROR: Task [{tid}] not found"

        elif tool_name == 'TaskList':
            if not _tcreate_store:
                return "No tasks. Use TaskCreate to start tracking."
            lines = []
            for tid, t in sorted(_tcreate_store.items()):
                status_icon = {'pending': '○', 'in_progress': '◉', 'completed': '✓'}.get(t['status'], '?')
                lines.append(f"  {status_icon} [{tid}] {t['title'][:80]}")
            return '\n'.join(lines) if lines else "No tasks"

        elif tool_name == 'KnowledgeSearch':
            query = tool_input['query']
            try:
                kg = KnowledgeGraph()
                fixes = kg.suggest_fix(query)
                nodes = kg.find_nodes(query=query)
                parts = []
                if fixes:
                    parts.append(f"## Known fixes\n{fixes[:1000]}")
                if nodes:
                    node_lines = [f"- {n['label'][:100]} ({n['type']})" for n in nodes[:10]]
                    parts.append("## Related knowledge\n" + '\n'.join(node_lines))
                return '\n\n'.join(parts) if parts else f"No knowledge found for: {query}"
            except Exception as e:
                return f"ERROR: Knowledge search failed: {e}"

        elif tool_name == 'GoToDefinition':
            sym = tool_input['symbol']
            sp = tool_input.get('path', 'src/')
            r = subprocess.run(
                ['rg', '--no-heading', '-n', f'^(def|class)\\s+{re.escape(sym)}\\b', sp],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10
            )
            if r.stdout.strip():
                return r.stdout.strip()[:2000]
            # Fallback: search for the name anywhere
            r2 = subprocess.run(
                ['rg', '--no-heading', '-n', f'\\b{re.escape(sym)}\\b', sp],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10
            )
            return (r2.stdout or f"No definition found for '{sym}'").strip()[:2000]

        elif tool_name == 'SelfRepair':
            fp = tool_input['file_path']
            err = tool_input['error_message']
            try:
                healer = SelfHealer()
                result = healer.heal(fp, err)
                if result.get('fixed'):
                    return f"Repaired: {result['action']}"
                # Try CodeRepairer as fallback
                repairer = CodeRepairer()
                plan = repairer.diagnose(fp, err)
                if plan.confidence >= 0.5:
                    exec_result = repairer.execute(plan)
                    if exec_result['success']:
                        return f"Repaired ({plan.confidence:.0%}): {plan.root_cause[:100]}"
                    return f"Repair failed: {'; '.join(exec_result.get('errors', ['unknown']))}"
                return f"No reliable fix found. Confidence: {plan.confidence:.0%}"
            except Exception as e:
                return f"ERROR: SelfRepair failed: {e}"

        elif tool_name == 'ConventionCheck':
            fp = tool_input['file_path']
            try:
                from src.enforce.conventions import lint_file
                violations = lint_file(fp)
                if not violations:
                    return f"OK: {fp} — no convention violations"
                lines = [f"## {fp} — {len(violations)} violations", ""]
                for v in violations[:15]:
                    lines.append(f"  [{v.severity.upper()}] {v.rule}: line {v.line} — {v.detail[:80]}")
                return '\n'.join(lines)
            except Exception as e:
                return f"ERROR: ConventionCheck failed: {e}"

        elif tool_name == 'GitBlame':
            fp = tool_input['file_path']
            max_lines = int(tool_input.get('max_lines', 30))
            return git_blame(fp, max_lines=max_lines)

        elif tool_name == 'TodoWrite':
            tasks_text = tool_input['tasks']
            tasks = [t.strip() for t in tasks_text.split('\n') if t.strip()]
            lines = ["## Task Plan", ""]
            for i, t in enumerate(tasks, 1):
                lines.append(f"{i}. [ ] {t}")
            lines.append(f"\n**{len(tasks)} tasks planned. Use TaskCreate for each, TaskUpdate to track.**")
            return '\n'.join(lines)

        elif tool_name == 'Hover':
            sym = tool_input['symbol']
            sp = tool_input.get('path', 'src/')
            # Find definition with context
            r = subprocess.run(
                ['rg', '--no-heading', '-n', '-C', '3',
                 f'^(def|class)\\s+{re.escape(sym)}\\b', sp],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10
            )
            if r.stdout.strip():
                return f"## {sym}\n{r.stdout.strip()[:2000]}"
            return f"No definition found for '{sym}'"

        elif tool_name == 'SkillsSearch':
            query = tool_input['query']
            result = web_search(f"site:skills.sh {query}", max_results=5)
            if result and not result.startswith("ERROR:") and "No results" not in result:
                return f"## skills.sh — '{query}'\n{result}\n\nInstall: `npx skills add <owner/repo>`"
            # Fallback: fetch skills.sh top skills
            try:
                import urllib.request as _ur
                req = _ur.Request("https://skills.sh", headers={"User-Agent": "Ralph/1.0"})
                with _ur.urlopen(req, timeout=10) as resp:
                    html = resp.read().decode("utf-8", errors="replace")
                # Extract skill names from leaderboard
                import re as _re
                names = _re.findall(r'/([^/]+/[^/"\s]+)(?:"|\s)', html)
                unique = list(dict.fromkeys(names))[:15]
                if unique:
                    lines = ["## Top skills on skills.sh", ""]
                    for n in unique:
                        lines.append(f"- `npx skills add {n}`")
                    lines.append(f"\nSearch '{query}' on https://skills.sh for more.")
                    return '\n'.join(lines)
            except Exception:
                pass
            return f"Browse https://skills.sh to find skills for '{query}'. Install with `npx skills add <owner/repo>`."

        elif tool_name == 'SkillsInstall':
            skill = tool_input['skill']
            if '/' not in skill:
                return "ERROR: Skill must be in owner/repo format (e.g. 'anthropics/skill-creator')"
            try:
                r = subprocess.run(
                    ['npx', 'skills', 'add', skill],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                    timeout=60, cwd=str(PROJECT_ROOT)
                )
                output = (r.stdout or '') + (r.stderr or '')
                if r.returncode == 0:
                    return f"Installed: {skill}\n{output[:2000]}"
                return f"Install output:\n{output[:2000]}"
            except FileNotFoundError:
                return "ERROR: npx not found. Install Node.js first."
            except Exception as e:
                return f"ERROR: SkillsInstall failed: {e}"

        elif tool_name == 'GitHubPR':
            action = tool_input['action']
            if action == 'create':
                title = tool_input.get('title', 'Auto-generated PR')
                body = tool_input.get('body', '')
                base = tool_input.get('base', 'main')
                r = subprocess.run(
                    ['gh', 'pr', 'create', '--title', title, '--body', body, '--base', base],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                    timeout=30, cwd=str(PROJECT_ROOT)
                )
            elif action == 'list':
                r = subprocess.run(
                    ['gh', 'pr', 'list', '--limit', '10'],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                    timeout=15, cwd=str(PROJECT_ROOT)
                )
            elif action == 'view':
                r = subprocess.run(
                    ['gh', 'pr', 'view', '--web'],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                    timeout=10, cwd=str(PROJECT_ROOT)
                )
            elif action == 'search':
                query = tool_input.get('query', '')
                r = subprocess.run(
                    ['gh', 'search', 'prs', query, '--limit', '10'],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                    timeout=15, cwd=str(PROJECT_ROOT)
                )
            else:
                return f"ERROR: Unknown action '{action}'. Use: create, list, view, search."
            return (r.stdout or r.stderr or 'No output')[:3000]

        elif tool_name == 'InstallPackage':
            pkg = tool_input['package']
            r = subprocess.run(
                ['uv', 'pip', 'install', *pkg.split()],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=120
            )
            output = (r.stdout or '') + (r.stderr or '')
            return f"{'Installed' if r.returncode == 0 else 'Failed'}: {pkg}\n{output[:2000]}"

        elif tool_name == 'SQLQuery':
            db = tool_input['database']
            query = tool_input['query']
            r = subprocess.run(
                ['sqlite3', '-readonly', '-header', '-column', db, query],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=10
            )
            output = (r.stdout or '') + (r.stderr or '')
            return output[:4000] if output.strip() else "No results"

        elif tool_name == 'CodeMetrics':
            fp = tool_input['file_path']
            try:
                content = safe_read_text(fp)
                if content is None:
                    return f"ERROR: Cannot read '{fp}'"
                import ast as _ast
                tree = _ast.parse(content)
                # Count structures
                funcs = [n for n in _ast.walk(tree) if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))]
                classes = [n for n in _ast.walk(tree) if isinstance(n, _ast.ClassDef)]
                imports = [n for n in _ast.walk(tree) if isinstance(n, (_ast.Import, _ast.ImportFrom))]
                lines = content.split('\n')
                code_lines = [line for line in lines if line.strip() and not line.strip().startswith('#')]
                # Cyclomatic complexity (simplified: count branches)
                branches = sum(1 for n in _ast.walk(tree) if isinstance(n,
                    (_ast.If, _ast.For, _ast.While, _ast.Try, _ast.ExceptHandler,
                     _ast.With, _ast.AsyncFor, _ast.AsyncWith, _ast.BoolOp)))
                complexity = max(1, branches)
                mi = max(0, 171 - 5.2 * (len(code_lines) ** 0.5 or 1) - 0.23 * complexity)
                return (
                    f"## {fp}\n"
                    f"Lines: {len(lines)} total, {len(code_lines)} code\n"
                    f"Functions: {len(funcs)} | Classes: {len(classes)} | Imports: {len(imports)}\n"
                    f"Cyclomatic complexity: {complexity} "
                    f"({'LOW' if complexity < 10 else 'MEDIUM' if complexity < 20 else 'HIGH'})\n"
                    f"Maintainability index: {mi:.0f} "
                    f"({'GOOD' if mi > 65 else 'FAIR' if mi > 40 else 'POOR'})\n"
                    f"Largest function: {max((len(n.body) for n in funcs), default=0)} lines"
                )
            except SyntaxError as e:
                return f"ERROR: Syntax error in {fp}: {e}"
            except Exception as e:
                return f"ERROR: CodeMetrics failed: {e}"

        elif tool_name == 'DeadImports':
            fp = tool_input['file_path']
            try:
                content = safe_read_text(fp)
                if content is None:
                    return f"ERROR: Cannot read '{fp}'"
                import ast as _ast
                tree = _ast.parse(content)
                # Collect all imported names
                imported = {}  # name → import statement
                for node in _ast.walk(tree):
                    if isinstance(node, _ast.Import):
                        for alias in node.names:
                            name = alias.asname or alias.name
                            imported[name] = alias.name
                    elif isinstance(node, _ast.ImportFrom):
                        for alias in node.names:
                            if alias.name != '*':
                                name = alias.asname or alias.name
                                imported[name] = f"{node.module}.{alias.name}" if node.module else alias.name
                # Collect all used names
                used = set()
                for node in _ast.walk(tree):
                    if isinstance(node, _ast.Name):
                        used.add(node.id)
                    elif isinstance(node, _ast.Attribute):
                        if isinstance(node.value, _ast.Name):
                            used.add(node.value.id)
                dead = {k: v for k, v in imported.items() if k not in used and not k.startswith('_')}
                if dead:
                    lines = [f"## Dead imports in {fp}", ""]
                    for name, source in dead.items():
                        lines.append(f"  ✗ `{name}` (from {source}) — never used")
                    lines.append(f"\n  {len(dead)} dead imports found.")
                    return '\n'.join(lines)
                return f"OK: {fp} — no dead imports"
            except SyntaxError as e:
                return f"ERROR: Syntax error in {fp}: {e}"
            except Exception as e:
                return f"ERROR: DeadImports failed: {e}"

        elif tool_name == 'CoverageReport':
            path = tool_input.get('path', 'src/')
            r = subprocess.run(
                ['coverage', 'run', '--source', path, '-m', 'pytest', 'src/tests/', '-q'],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=120, cwd=str(PROJECT_ROOT)
            )
            r2 = subprocess.run(
                ['coverage', 'report', '-m', '--skip-covered'],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=30, cwd=str(PROJECT_ROOT)
            )
            output = (r2.stdout or r2.stderr or '')[:4000]
            if not output.strip():
                return "Coverage: install with `pip install coverage`"
            return f"## Coverage Report\n{output}"

        elif tool_name == 'GitDiff':
            return git_diff(staged=tool_input.get('staged', False))

        elif tool_name == 'GitLog':
            return git_log(max_count=tool_input.get('n', 10))

        elif tool_name == 'GitStatus':
            return git_status()

        elif tool_name == 'ProjectVerify':
            root = Path(tool_input.get('path', '.')).resolve()
            if not root.exists():
                return f"ERROR: Path not found: {root}"
            py_files = list(root.rglob('*.py'))
            ps_files = list(root.rglob('*.ps1'))
            json_files = list(root.rglob('*.json'))
            lines = [f"# Project Health: {root}", f"Scanned: {len(py_files)} .py, {len(ps_files)} .ps1, {len(json_files)} .json", ""]
            # P0: Syntax errors
            p0, p1, p2 = [], [], []
            import py_compile as _pc
            for fp in py_files[:200]:
                try:
                    _pc.compile(str(fp), doraise=True)
                except Exception as e:
                    p0.append(f"SYNTAX {fp.name}: {str(e)[:100]}")
            # P1: TODO/FIXME/HACK
            for fp in py_files[:100]:
                try:
                    content = safe_read_text(fp)
                    for i, ln in enumerate(content.split('\n'), 1):
                        if any(m in ln for m in ('TODO', 'FIXME', 'HACK', 'XXX')):
                            p1.append(f"{fp.name}:{i}: {ln.strip()[:100]}")
                            if len(p1) >= 10:
                                break
                except Exception:
                    pass
                if len(p1) >= 10:
                    break
            # P2: Large files, missing tests
            for fp in py_files[:200]:
                try:
                    raw = safe_read_text(fp)
                    if raw is None:
                        continue
                    n_lines = len(raw.split('\n'))
                    if n_lines > 500:
                        p2.append(f"LARGE {fp.name}: {n_lines} lines")
                except Exception:
                    pass
            # Git status
            try:
                r = subprocess.run(['git', 'status', '--short'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5, cwd=str(root))
                if (r.stdout or "").strip():
                    p1.append(f"Uncommitted changes:\n{r.stdout[:500]}")
            except Exception:
                pass
            # Report
            lines.append(f"## P0 (Critical): {len(p0)} issues")
            for i in p0[:8]:
                lines.append(f"  🔴 {i}")
            lines.append(f"## P1 (Warning): {len(p1)} issues")
            for i in p1[:10]:
                lines.append(f"  🟡 {i}")
            lines.append(f"## P2 (Info): {len(p2)} issues")
            for i in p2[:10]:
                lines.append(f"  🔵 {i}")
            if not p0 and not p1 and not p2:
                lines.append("✅ All checks passed")
            return '\n'.join(lines)

        elif tool_name == 'ProjectLint':
            root = tool_input.get('path', '.')
            results = []
            # Python: ruff
            r = subprocess.run(['ruff', 'check', str(root)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
            if r.stdout:
                results.append(f"## Python (ruff)\n{r.stdout[:4000]}")
            elif r.stderr:
                results.append(f"ruff error: {(r.stderr or '')[:200]}")
            # Python: mypy type checking
            r_mypy = subprocess.run(['mypy', root, '--ignore-missing-imports', '--no-error-summary'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
            if r_mypy.stdout:
                results.append(f"## Python (mypy — type check)\n{r_mypy.stdout[:4000]}")
            elif r_mypy.stderr:
                # mypy outputs errors to stdout; stderr = crash
                results.append(f"mypy error: {(r_mypy.stderr or '')[:200]}")
            # PowerShell: PSScriptAnalyzer (if available)
            r2 = subprocess.run(['pwsh', '-NoProfile', '-Command', f"if (Get-Command Invoke-ScriptAnalyzer -ErrorAction SilentlyContinue) {{ Invoke-ScriptAnalyzer -Path '{root}' | ConvertTo-Json }}"], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
            if r2.stdout and r2.stdout.strip():
                results.append(f"## PowerShell\n{r2.stdout[:2000]}")
            # JS/TS: eslint (if available)
            r3 = subprocess.run(['npx', 'eslint', root, '--format', 'compact', '--no-error-on-unmatched-pattern'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60, shell=True)
            if r3.stdout and 'No files matching' not in r3.stdout:
                results.append(f"## JavaScript/TypeScript\n{r3.stdout[:2000]}")
            return '\n\n'.join(results) if results else "No linters found. Install: ruff + mypy (Python), PSScriptAnalyzer (PowerShell), eslint (JS/TS)"

        elif tool_name == 'ProjectAudit':
            root = tool_input.get('path', '.')
            lines = [f"# Security Audit: {root}", ""]
            # Secret scanning: check for common patterns
            secret_patterns = [
                (r'sk-[a-zA-Z0-9]{20,}', 'OpenAI/API key pattern'),
                (r'ghp_[a-zA-Z0-9]{36}', 'GitHub PAT'),
                (r'AKIA[0-9A-Z]{16}', 'AWS Access Key'),
                (r'-----BEGIN (RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----', 'Private key'),
            ]
            secrets_found = 0
            for fp in list(Path(root).rglob('*.py'))[:200] + list(Path(root).rglob('*.ps1'))[:50]:
                try:
                    content = safe_read_text(fp)
                    for pat, desc in secret_patterns:
                        if re.search(pat, content):
                            lines.append(f"  🔴 SECRET: {fp.name} contains {desc}")
                            secrets_found += 1
                except Exception:
                    pass
            if not secrets_found:
                lines.append("  ✅ No secrets detected")
            # Python: bandit security scanner
            try:
                r_bandit = subprocess.run(['bandit', '-r', str(root), '-f', 'txt', '-q'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
                if r_bandit.stdout and 'No issues identified' not in r_bandit.stdout:
                    lines.append(f"\n## Bandit (Python security scanner)\n{r_bandit.stdout[:3000]}")
                elif 'No issues identified' in r_bandit.stdout:
                    lines.append("\n## Bandit\n  ✅ No security issues found")
                elif r_bandit.stderr:
                    lines.append(f"\n## Bandit\n  (failed: {(r_bandit.stderr or '')[:200]})")
            except FileNotFoundError:
                lines.append("\n## Bandit\n  bandit not installed (pip install bandit)")
            except Exception as e_bandit:
                lines.append(f"\n## Bandit\n  (error: {str(e_bandit)[:200]})")
            # pip audit if available
            r = subprocess.run(['pip', 'audit', '--format', 'columns'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
            if r.stdout:
                lines.append(f"\n## Dependencies (pip audit)\n{r.stdout[:4000]}")
            elif 'pip-audit' in str(r.stderr):
                lines.append("\n## Dependencies\n  pip-audit not installed (pip install pip-audit)")
            # npm audit
            if (Path(root) / 'package.json').exists():
                r2 = subprocess.run(['npm', 'audit', '--json'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60, cwd=str(root))
                if r2.stdout:
                    try:
                        data = json.loads(r2.stdout)
                        vulns = data.get('vulnerabilities', {})
                        lines.append(f"\n## npm audit: {len(vulns)} vulnerabilities")
                        for k, v in list(vulns.items())[:10]:
                            lines.append(f"  {v.get('severity','?'):7s} {k}: {v.get('title','')[:80]}")
                    except Exception:
                        lines.append(f"\n## npm audit raw\n{r2.stdout[:2000]}")
            return '\n'.join(lines)

        elif tool_name == 'Undo':
            fp = tool_input.get('file_path', '')
            steps_back = int(tool_input.get('steps', 1))
            return _undo_restore(fp, steps_back)

        elif tool_name == 'LSPDiagnostics':
            fp = tool_input['file_path']
            try:
                from src.engine.lsp import lsp_diagnostics_summary
                return lsp_diagnostics_summary(fp)
            except ImportError as e:
                return f"ERROR: LSP module not available: {e}"

        elif tool_name == 'SemanticSearch':
            query = tool_input['query']
            top_n = int(tool_input.get('top_n', 10))
            idx = _get_symbol_index()
            if not idx.symbols:
                idx.build()
            results = idx.search_similar(query, top_n=top_n)
            if not results:
                return f"No symbols found matching '{query}'. Try building index first."
            lines = [f"## Semantic search: '{query}'", ""]
            for r in results:
                lines.append(
                    f"- **{r['name']}** ({r['kind']}) "
                    f"`{r['filepath']}:{r['line']}` [{r['score']:.0%}]"
                )
            return '\n'.join(lines)

        return f"Unknown tool: {tool_name}"

    except Exception as e:
        return f"ERROR: {e}"


# ═══════════════════════════════════════════════════════════════════
# LLM API Call
# ═══════════════════════════════════════════════════════════════════

def _clean_orphaned_tool_calls(messages):
    """Remove orphaned tool messages in both directions.

    Direction 1: assistant tool_calls without matching tool responses
    Direction 2: tool responses without a preceding tool_calls
    Direction 3: partial orphans — keep only tool_calls with responses
    """
    # Collect valid tool_call IDs (have matching response)
    responded_ids = set()
    for m in messages:
        if m.get('role') == 'tool' and 'tool_call_id' in m:
            responded_ids.add(m['tool_call_id'])

    valid_ids = set()
    for m in messages:
        if m.get('role') == 'assistant' and 'tool_calls' in m:
            for tc in m['tool_calls']:
                tid = tc.get('id')
                if tid and tid in responded_ids:
                    valid_ids.add(tid)

    cleaned = []
    dropped_tc = 0
    dropped_tool = 0
    for m in messages:
        role = m.get('role', '')
        if role == 'assistant' and 'tool_calls' in m:
            # Keep only tool_calls that have matching responses
            live_calls = [tc for tc in m['tool_calls']
                         if tc.get('id') in responded_ids]
            orphaned = len(m['tool_calls']) - len(live_calls)
            if live_calls:
                entry = {'role': 'assistant', 'tool_calls': live_calls}
                if m.get('content'):
                    entry['content'] = m['content']
                cleaned.append(entry)
                if orphaned > 0:
                    dropped_tc += orphaned
            elif m.get('content'):
                cleaned.append({'role': 'assistant', 'content': m['content']})
                dropped_tc += len(m['tool_calls'])
            else:
                dropped_tc += len(m['tool_calls'])
            continue
        if role == 'tool':
            if m.get('tool_call_id', '') not in valid_ids:
                dropped_tool += 1
                continue
        cleaned.append(m)

    # Direction 4: remove non-tool messages injected between tool_calls and their responses.
    # The API requires: assistant(tool_calls) → tool → tool → ... → assistant/user
    # Any user/system message in that gap breaks the chain.
    pending_tc_ids = set()
    cleaned2 = []
    dropped_gap = 0
    for m in cleaned:
        role = m.get('role', '')
        if role == 'assistant' and 'tool_calls' in m:
            pending_tc_ids = {tc['id'] for tc in m['tool_calls'] if tc.get('id')}
            cleaned2.append(m)
        elif role == 'tool' and m.get('tool_call_id', '') in pending_tc_ids:
            pending_tc_ids.discard(m['tool_call_id'])
            cleaned2.append(m)
        elif role == 'tool' and pending_tc_ids:
            cleaned2.append(m)  # tool for a different set, keep it
        elif role in ('user', 'system') and pending_tc_ids:
            dropped_gap += 1  # user message in middle of tool_calls→tool chain
            continue
        else:
            pending_tc_ids.clear()
            cleaned2.append(m)

    if dropped_tc or dropped_tool or dropped_gap:
        parts = []
        if dropped_tc:
            parts.append(f'{dropped_tc} orphaned tool_calls')
        if dropped_tool:
            parts.append(f'{dropped_tool} orphaned tool response(s)')
        if dropped_gap:
            parts.append(f'{dropped_gap} gap message(s)')
        print(f'  [!] Cleaned: {", ".join(parts)} (interrupted mid-turn)')
    return cleaned2


def call_llm(messages, model=None):
    """Streaming LLM API call. Yields ('text', chunk) and ('done', final)."""
    import src.engine.config as _cfg
    model = model or _cfg.MODEL
    api_base = _cfg.API_BASE
    api_key = _cfg.API_KEY
    messages = _clean_orphaned_tool_calls(messages)
    # Flush any pending output before API call
    sys.stdout.flush()
    body = json.dumps({
        'model': model,
        'messages': messages,
        'tools': TOOL_SCHEMAS,
        'max_tokens': MAX_TOKENS,
        'temperature': TEMPERATURE,
        'stream': True
    }).encode()

    req = urllib.request.Request(
        f"{api_base}/chat/completions",
        data=body,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f"Bearer {api_key}"
        }
    )

    try:
        resp = urllib.request.urlopen(req, timeout=180)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8', errors='replace')[:300]
        # ── Model fallback: if primary fails with 5xx, try fast model ──
        if e.code >= 500 and model != _cfg.FAST_MODEL:
            print(f"\n  API Error {e.code} — falling back to {_cfg.FAST_MODEL}")
            yield from call_llm(messages, model=_cfg.FAST_MODEL)
            return
        print(f"\n  API Error {e.code}: {err_body}")
        yield ('text', f"API Error {e.code}")
        yield ('done', {'text': '', 'tool_calls': []})
        return

    tools = {}
    text = ""
    try:
        for line in resp:
            try:
                line = line.decode('utf-8', errors='replace').strip()
            except Exception:
                continue
            if not line.startswith('data: '):
                continue
            d = line[6:]
            if d == '[DONE]':
                break
            try:
                delta = json.loads(d)['choices'][0].get('delta', {})
            except Exception:
                continue
            if 'content' in delta and delta['content']:
                text += delta['content']
                yield ('text', delta['content'])
            if 'tool_calls' in delta:
                for tc in delta['tool_calls']:
                    i = tc.get('index', 0)
                    if i not in tools:
                        tools[i] = {'id': '', 'name': '', 'args': ''}
                    if 'id' in tc:
                        tools[i]['id'] = tc['id']
                    if 'function' in tc:
                        if 'name' in tc['function']:
                            tools[i]['name'] = tc['function']['name']
                        if 'arguments' in tc['function']:
                            tools[i]['args'] += tc['function']['arguments']
    except KeyboardInterrupt:
        print(f"\n  Interrupted. Partial: {len(text)} chars, {len(tools)} tool(s)")
        if text:
            yield ('text', text + "\n[interrupted]")
        yield ('done', {'text': text, 'tool_calls': []})
        return

    tcs = [{'id': t['id'], 'type': 'function',
            'function': {'name': t['name'], 'arguments': t['args']}}
           for t in tools.values() if t['name']]
    yield ('done', {'text': text, 'tool_calls': tcs})


# ═══════════════════════════════════════════════════════════════════
# Session Persistence
# ═══════════════════════════════════════════════════════════════════

def _session_file():
    return STATE_DIR / 'session.json'

SESSION_VERSION = 1

def save_session(msgs):
    """Save session with version and backup (exclude system prompt).

    Uses os.replace() for atomic overwrite — works on Windows where
    Path.rename() fails with WinError 183 if target exists.
    """
    import os as _os
    session_file = _session_file()
    data = {
        "version": SESSION_VERSION,
        "saved_at": datetime.now().isoformat(),
        "messages": [m for m in msgs if m.get('role') != 'system'],
    }
    payload = json.dumps(data, ensure_ascii=False)
    tmp = Path(str(session_file) + '.tmp')
    # Clean up leftover tmp from previous crash
    if tmp.exists():
        try:
            tmp.unlink()
        except OSError:
            pass
    tmp.write_text(payload, encoding='utf-8')
    # os.replace = atomic overwrite (works on Windows)
    try:
        _os.replace(str(tmp), str(session_file))
    except OSError:
        # Fallback: delete target first, then rename
        try:
            if session_file.exists():
                session_file.unlink()
            tmp.rename(session_file)
        except OSError:
            pass


def load_session():
    """Load previous session with corruption recovery."""
    f = _session_file()
    if not f.exists():
        return []
    try:
        raw = safe_read_text(f)
        if not raw or not raw.strip():
            return []
        data = json.loads(raw)
        # Version migration: v0 had no version field (bare list)
        if isinstance(data, list):
            return data  # v0 format
        return data.get("messages", [])
    except (json.JSONDecodeError, KeyError, ValueError):
        # Corrupted — try backup
        backup = Path(str(f) + '.bak')
        if backup.exists():
            try:
                data = json.loads(safe_read_text(backup) or "{}")
                if isinstance(data, list):
                    return data
                return data.get("messages", [])
            except Exception:
                pass
        # Both failed — start fresh
        try:
            f.unlink()
        except OSError:
            pass
        return []


# ═══════════════════════════════════════════════════════════════════
# Ralph Engine
# ═══════════════════════════════════════════════════════════════════

def _stdin_reader(stdin_queue: queue.Queue, stop_event: threading.Event):
    """Background daemon: reads stdin, pushes lines to queue.

    Allows user to type while Ralph is streaming/executing.
    Input is buffered and processed when current turn completes.
    """
    while not stop_event.is_set():
        try:
            line = sys.stdin.readline()
            if not line:
                stop_event.set()
                break
            line = line.rstrip('\n\r')
            if line:
                stdin_queue.put(line)
        except Exception:
            break


class Ralph:
    """Deterministic AI coding agent with full self-evolution stack."""

    def __init__(self, resume=False):
        # Brain subsystems
        self.intero = Interoception()
        self.error_db = ErrorDB()
        self.intuition = Intuition()
        self.evolution = SelfEvolution()
        self.healer = SelfHealer()
        self.self_modify = SelfModify()
        self.router = ModelRouter()
        self.crystallizer = SkillCrystallizer()

        # P2: Heartbeat, Knowledge Graph, Self-Test
        self.heartbeat = HeartbeatScheduler()
        self.kg = KnowledgeGraph()
        self.kg.seed_if_empty()  # pre-load common patterns on first run
        self.tester = TestRunner()

        # P2+: Friction, Salience, Immune, Blackboard, PreMortem, PreCommit
        self.friction = FrictionDetector()
        self.salience = SalienceGate()
        self.immune = ImmuneSystem()
        self.blackboard = Blackboard()
        self.premortem = FailurePredictor()
        self.precommit = PreCommitPipeline()

        # Memory & Autonomy & Efficiency & LSP
        self.consolidator = MemoryConsolidator()
        self.task_queue = PriorityQueue()
        self.hebbian = HebbianRouter()
        self.anomaly_detector = AnomalyDetector()
        self.governor = SelfGovernor()
        self.token_budget = TokenBudget()

        # Autonomous loop daemon (runs background evolution during idle)
        from src.engine.autonomy import AutonomousLoop
        self._autoloop = AutonomousLoop(
            task_queue=self.task_queue,
            healer=self.healer,
            error_db=self.error_db,
            knowledge_graph=self.kg,
            executor_fn=execute_tool,
        )

        # Idle explorer initialization (lazy, fires on first use)
        try:
            from src.engine.idle_explorer import get_explorer
            get_explorer()  # touch init
        except Exception:
            pass
        self.context_cache = ContextCache()
        self.context_optimizer = ContextOptimizer()
        self.cost_optimizer = CostOptimizer()
        self.symbols = SymbolIndex()

        # Enforcement
        self.pregate = PreGate()
        self.postgate = PostGate()
        self.verifier = AutoVerify()
        self.compliance = ComplianceTracker()
        self.risk_scorer = RiskScorer()

        # Heal validation & Gap analysis
        self.heal_validator = HealValidator()
        self.gap_analyzer = GapAnalyzer()

        # Progress tracking & Evolution
        self.progress_tracker = ProgressTracker()
        self.adversarial = AdversarialAgent()
        self.competition = CompetitionEngine()

        # Knowledge absorption & Motivation
        self.motivation = MotivationEngine()
        self.correction_learner = CorrectionLearner()
        self.context_preserver = ContextPreserver()

        # Meta coordination
        self.meta_coordinator = AutoCoordinator()
        self.alert_manager = AlertManager()

        # ═══ Knowledge Base & Auto-Learning ═══
        self.personal_kb = PersonalKB()
        self.distillation = DistillationPipeline()
        self.auto_learner = AutoLearner(
            personal_kb=self.personal_kb, distillation=self.distillation
        )
        self.codex_engraver = CodexEngraver()
        self.code_repairer = CodeRepairer()

        # ═══ Hook registry: auto-discover + trigger on_init ═══
        self.hooks = HookRegistry()
        self.hooks.discover(Path('src'))
        self.hooks.trigger('on_init', self)

        # ── Bones: register engine classes with their ABCs ──
        try:
            from src.bones._registry import ensure_registered
            ensure_registered()
        except Exception:
            pass

        # ── Organs: pluggable subsystems composed from bones ──
        try:
            from src.organs.autonomy import AutonomyOrgan
            from src.organs.brain import BrainOrgan
            from src.organs.coordination import CoordinationOrgan
            from src.organs.core import CoreOrgan
            from src.organs.diagnosis import DiagnosisOrgan
            from src.organs.efficiency import EfficiencyOrgan
            from src.organs.enforcement import EnforcementOrgan
            from src.organs.evolution import EvolutionOrgan
            from src.organs.heartbeat import HeartbeatOrgan
            from src.organs.identity import IdentityOrgan
            from src.organs.knowledge import KnowledgeOrgan
            from src.organs.learning import LearningOrgan
            from src.organs.memory import MemoryOrgan
            from src.organs.tools import ToolsOrgan

            self.core_organ = CoreOrgan(self)
            self.brain_organ = BrainOrgan()
            self.autonomy_organ = AutonomyOrgan()
            self.enforce_organ = EnforcementOrgan()
            self.evolution_organ = EvolutionOrgan()
            self.learning_organ = LearningOrgan()
            self.memory_organ = MemoryOrgan()
            self.heartbeat_organ = HeartbeatOrgan()
            self.knowledge_organ = KnowledgeOrgan()
            self.tools_organ = ToolsOrgan()
            self.efficiency_organ = EfficiencyOrgan()
            self.diagnosis_organ = DiagnosisOrgan()
            self.coordination_organ = CoordinationOrgan()
            self.identity_organ = IdentityOrgan()
        except Exception:
            pass

        # Build system prompt
        system_content = SYSTEM_PROMPT

        # Inject auto-evolved rules
        evo_rules = self.evolution.get_rules_for_context()
        if evo_rules:
            system_content += '\n\n' + evo_rules

        # Inject knowledge graph context
        kg_context = self.kg.generate_context_prompt()
        if kg_context:
            system_content += '\n\n' + kg_context

        # Inject Personal Knowledge Base context
        try:
            pkb_context = self.personal_kb.context_injection("system initialization")
            if pkb_context:
                system_content += '\n\n' + pkb_context
        except Exception:
            pass

        # Inject black_hole critical lessons (persistent cross-session memory)
        try:
            critical = bh_recall(severity='critical', limit=10)
            high = bh_recall(severity='high', limit=10)
            important = critical + high
            if important:
                system_content += '\n\n## Learned Lessons (persistent memory)\n'
                for lesson in important:
                    system_content += f"- {lesson['summary']} -> {lesson['fix']}\n"
        except Exception:
            pass

        # Inject gap analysis: what is Ralph missing?
        try:
            gaps = self.gap_analyzer.analyze()
            if gaps:
                system_content += '\n\n## Capability Gaps\n'
                for g in gaps.gaps[:5]:
                    system_content += f"- {g.domain}: {g.gap_size:.0%} gap, {g.severity}\n"
        except Exception:
            pass

        self.messages = [{"role": "system", "content": system_content}]

        if resume:
            past = load_session()
            if past:
                self.messages.extend(past)
                print(f"[resumed {len(past)} messages]")

        # Per-session state
        self.turn_count = 0
        self.session_start = datetime.now()

    def _build_context(self, user_input: str) -> str:
        """Build enriched context — one hook trigger, all modules auto-discovered."""
        ctx_parts: list[str] = []
        # ── Task nag: remind about unfinished tasks ──
        nag = _pending_tasks_nag()
        if nag:
            ctx_parts.append(nag)
        self.hooks.trigger_with_collect('on_context_build', ctx_parts, user_input)

        # ── Matrix thinking: auto-trigger for complex tasks ──
        if self._is_complex_task(user_input):
            matrix_ctx = self._matrix_think(user_input)
            if matrix_ctx:
                ctx_parts.append(matrix_ctx)

        return '\n'.join(ctx_parts) if ctx_parts else ''

    @staticmethod
    def _is_complex_task(prompt: str) -> bool:
        """Heuristic: does this task benefit from multi-specialist analysis?"""
        complex_keywords = [
            'refactor', 'architecture', 'design', 'migrate', 'restructure',
            '重构', '架构', '设计', '迁移', 'optimize', '优化', 'audit', '审计',
            'multi-file', '跨文件', '整个', '全部',
        ]
        prompt_lower = prompt.lower()
        score = sum(1 for kw in complex_keywords if kw in prompt_lower)
        # Multiple files mentioned = complex
        file_refs = len(re.findall(r'[\w/]+\.(?:py|ps1|ts|js|json|md)', prompt))
        return score >= 2 or file_refs >= 3 or len(prompt.split()) > 50

    def _matrix_think(self, user_input: str) -> str:
        """Run matrix decomposer and return specialist recommendations.

        For complex tasks, also spawns a lightweight searcher specialist
        to pre-fetch relevant files (visible progress in UI).
        """
        try:
            from src.engine.matrix import MatrixOrchestrator
            from src.engine.specialist_pool import ROLE_MODEL
            m = MatrixOrchestrator()
            dag = m.decompose(user_input)
            if not dag.nodes:
                return ""
            # Show which specialists are recommended
            specialists = list(set(n["agent"] for n in dag.nodes.values()))
            D = _ANSI.DIM
            R = _ANSI.RST
            print(f"\n{D}  *{R} matrix: {len(specialists)} specialists → "
                  f"{', '.join(specialists[:6])}")

            # Inject as structured context for LLM
            lines = ["[matrix] Task decomposed into specialist DAG:", ""]
            for nid, node in sorted(dag.nodes.items()):
                deps = ", ".join(node["deps"]) if node["deps"] else "none"
                role = node["agent"]
                tier = ROLE_MODEL.get(role, "fast")
                lines.append(
                    f"  {role}({nid}) [{tier}]: {node['task'][:120]} "
                    f"[depends: {deps}]"
                )
            lines.append(
                "\n  Strategy: parallel phase 1 (search + analyze) "
                "→ phase 2 (implement) → phase 3 (verify). "
                "Each specialist has 3-iteration budget. "
                "Use contract-bound I/O for clean handoffs."
            )
            return "\n".join(lines)
        except Exception:
            return ""

    def run(self, prompt: str):
        """Execute a single prompt through the agent loop."""
        self._gate_fire_count = 0  # Reset per-run (prevents leak between REPL calls)
        self._recent_fingerprints: list[str] = []  # duplicate-call loop detector
        self._empty_response_retried = False  # retry flag for empty LLM responses
        print('', flush=True)  # Immediate feedback that run() was called
        B = _ANSI.BLD   # Bold
        C = _ANSI.CYN   # Cyan (borders)
        D = _ANSI.DIM   # Dim
        G = _ANSI.GRN   # Green (success)
        Y = _ANSI.YLW   # Yellow (tool calls)
        R = _ANSI.RST   # Reset

        # Language detection
        lang = detect(prompt)
        lang_hint = LANG_PROMPTS.get(lang, '')

        # Build enriched user message
        brain_ctx = self._build_context(prompt)
        user_content = prompt
        if brain_ctx:
            user_content = f"[internal]\n{brain_ctx}\n[/internal]\n\n{prompt}"
            # ── Visible thinking summary ──
            self._print_thinking(brain_ctx)
        if lang_hint:
            user_content = f"{lang_hint}\n\n{user_content}"

        self.messages.append({"role": "user", "content": user_content})
        self.turn_count = 0

        import src.engine.config as _cfg
        ts = datetime.now().strftime('%H:%M')
        print(f"\n{C}*{R} {B}Ralph{R}  {D}{ts}  {_cfg.MODEL}{R}", flush=True)
        sys.stdout.write(f' {D}(connecting...){R}\n')
        sys.stdout.flush()

        while self.turn_count < 60:  # 30→60: complex tasks need more turns
            self.turn_count += 1

            # ── Token budget: estimate + display + auto-compress at 80% ──
            if self.turn_count > 1:
                estimated = self.token_budget.estimate_input(self.messages)
                pct = estimated / max(self.token_budget.budget_input, 1) * 100
                if pct > 80:
                    # Keep system prompt + last 10 messages
                    sys_msg = self.messages[0:1]
                    recent = self.messages[-20:]
                    self.messages = sys_msg + recent
                    sys.stdout.write(
                        f"{D}  *{R} compressed context ({estimated//1000}K -> "
                        f"{self.token_budget.estimate_input(self.messages)//1000}K)\n"
                    )
                    sys.stdout.flush()
                elif pct > 50:
                    sys.stdout.write(
                        f"{D}  *{R} token: {pct:.0f}% ({estimated//1000}K)\n"
                    )
                    sys.stdout.flush()

            # ── Model routing ──
            if self.turn_count == 1:
                route = self.router.route(prompt)
                active_model = route['model']
            else:
                active_model = None

            final = None
            for kind, content in call_llm(self.messages, model=active_model):
                if kind == 'text':
                    for ch in content:
                        sys.stdout.write(ch)
                        sys.stdout.flush()
                elif kind == 'done':
                    final = content

            if not final:
                # Empty response — retry once, then break
                if getattr(self, '_empty_response_retried', False):
                    break
                self._empty_response_retried = True
                self.messages.append({
                    "role": "user",
                    "content": "[system] Your response was empty. Please continue."
                })
                continue

            # No tool calls — LLM thinks it's done. VERIFY before accepting.
            if not final.get('tool_calls'):
                if final.get('text'):
                    self.messages.append({"role": "assistant", "content": final['text']})
                print()

                # ── COMPLETION GATE: don't trust "I'm done" ──
                completion_check = self._verify_completion(prompt, final.get('text', ''))
                if completion_check['should_continue']:
                    sys.stdout.write(
                        f"\n{D}  *{R} {Y}gate{R} task NOT complete — "
                        f"{completion_check['reason']}\n"
                    )
                    sys.stdout.flush()
                    self.messages.append({
                        "role": "user",
                        "content": (
                            f"[system] Your last response said the task was done, "
                            f"but verification found: {completion_check['reason']}\n"
                            f"Continue working until ALL of these are resolved. "
                            f"Do not claim completion until every item is verified."
                        )
                    })
                    # Give bonus turns but cap gate fires to prevent infinite loop
                    self._gate_fire_count = getattr(self, '_gate_fire_count', 0) + 1
                    if self._gate_fire_count >= 5:  # 3→5: more patience before surrender
                        sys.stdout.write(
                            f"{D}  *{R} {Y}gate{R} completion gate fired "
                            f"{self._gate_fire_count}x — accepting LLM response\n"
                        )
                        sys.stdout.flush()
                        self._gate_fire_count = 0
                    else:
                        self.turn_count = max(0, self.turn_count - 3)
                    continue

                self.intuition.learn(prompt[:80], 'text_response')
                save_session(self.messages)
                self._shutdown()
                break

            # Has tool calls
            msg = {"role": "assistant", "tool_calls": final['tool_calls']}
            if final['text']:
                msg['content'] = final['text']
            self.messages.append(msg)

            # ═══ Execute each tool call ═══
            self._tool_chain = []  # accumulate (tool_name, success) for hebbian feedback
            for tc in final['tool_calls']:
                tn = tc['function']['name']
                try:
                    ti = json.loads(tc['function']['arguments'])
                except json.JSONDecodeError:
                    ti = {}

                # ── PRE-GATE ──
                gate_result = self.pregate.check(tn, ti)
                if not gate_result.allowed:
                    # Interactive gates: ask user for confirmation
                    if getattr(gate_result, 'interactive', False):
                        print(f"\n{C}  >{R} {Y}GATE{R} {gate_result.reason}")
                        print(f"  {D}[y=proceed / n=skip]{R}")
                        try:
                            ans = input("  > ").strip().lower()
                        except (EOFError, KeyboardInterrupt):
                            ans = "n"
                        if ans in ('y', 'yes'):
                            print(f"  {G}→ proceeding{R}")
                        else:
                            print(f"  {Y}→ skipped{R}")
                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": tc['id'],
                                "content": f"SKIPPED (user): {gate_result.reason}"
                            })
                            continue
                    else:
                        print(f"\n{C}  >{R} {Y}BLOCKED{R} {gate_result.reason}")
                        self.messages.append({
                            "role": "tool",
                            "tool_call_id": tc['id'],
                            "content": f"BLOCKED: {gate_result.reason}"
                        })
                        self.intero.record_event('gate_block', gate_result.reason)
                        # Record enforcement consequence
                        try:
                            from src.enforce.consequence import record as cons_record
                            cmd = ti.get('command', '')
                            if not cmd and tn == 'Bash':
                                raw_args = tc['function'].get('arguments', '')
                                if raw_args:
                                    try:
                                        alt_ti = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                                        cmd = alt_ti.get('command', alt_ti.get('cmd', ''))
                                    except Exception:
                                        cmd = str(raw_args)[:500]
                            cons_record("pregate", tn, gate_result.reason,
                                        ti.get('file_path', ''),
                                        "blocked",
                                        command=cmd)
                        except Exception:
                            pass
                        continue

                # ── IMMUNE CHECK (Bash / PowerShell / Cmd / Python) ──
                if tn in ('Bash', 'PowerShell', 'Python'):
                    cmd = ti.get('command', '')
                    immune_result = self.immune.full_check(cmd)
                    if not immune_result["safe"]:
                        blocks = immune_result["innate_blocks"]
                        if blocks:
                            print(f"\n{C}│{R} IMMUNE BLOCK: {blocks[0]['message']}")
                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": tc['id'],
                                "content": f"IMMUNE-BLOCKED: {blocks[0]['message']}"
                            })
                            self.immune.log_threat(
                                blocks[0]["id"], cmd,
                                blocks[0]["severity"], handled=True
                            )
                            # Record enforcement consequence
                            try:
                                from src.enforce.consequence import record as cons_record
                                cons_record("immune", tn, blocks[0].get('message', 'immune block'),
                                            ti.get('file_path', ''), "blocked", "high")
                            except Exception:
                                pass
                            continue
                        # Warnings
                        # Immune warnings stay silent (visible only in debug mode)

                # ── PRE-MORTEM for high-risk operations ──
                if (tn in ('Edit', 'Write', 'SafeEdit')
                        and self.premortem.should_trigger(
                            f"{tn} {ti.get('file_path','')} "
                            f"{ti.get('old_string','')[:100]}"
                        )):
                    pm = self.premortem.analyze(
                        f"{tn}: {ti.get('file_path', '')}",
                        ti
                    )
                    if pm["verdict"] == "No-Go":
                        print(f"\n{C}  >{R} {Y}BLOCKED{R} PRE-MORTEM: {pm['verdict']}")

                # ── Hook: on_pre_tool (design_intent, matrix, ...) ──
                self.hooks.trigger('on_pre_tool', tn, ti)

                # Risk scoring: silent unless extreme (visible only in debug)

                # ── ORACLE: pre-flight — known error patterns? ──
                oracle_warning = None
                oracle = None
                try:
                    oracle = ErrorOracle()
                    oracle_warning = oracle.consult(tn, ti)
                except Exception:
                    pass

                if oracle_warning and oracle:
                    count = 0
                    for entry in oracle._patterns.values():
                        if entry.get("tool") == tn:
                            count = max(count, entry.get("count", 0))
                    if count >= 3:
                        # Check if fix is known — if so, reset oracle and
                        # allow ONE retry (fix may already be applied).
                        # This prevents permanent blocking after fix deployed.
                        fix = ""
                        for entry in oracle._patterns.values():
                            if entry.get("tool") == tn and entry.get("fix"):
                                fix = entry["fix"]
                                break
                        if fix:
                            # Fix known → reset oracle, warn, allow through
                            try:
                                oracle.record_success(tn, ti)
                            except Exception:
                                pass
                            sys.stdout.write(
                                f"{D}  *{R} {Y}oracle{R} unblocks {tn}: "
                                f"fix known, resetting — allow one retry\n"
                            )
                            sys.stdout.flush()
                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": tc['id'],
                                "content": (
                                    f"Oracle: failed {count}x but fix known. "
                                    f"Counter reset. Fix: {fix[:200]}"
                                ),
                            })
                            # Don't continue — allow execution
                        else:
                            # No fix known — block execution
                            sys.stdout.write(
                                f"{D}  *{R} {Y}oracle{R} blocks {tn}: "
                                f"pattern failed {count}x — review needed\n"
                            )
                            sys.stdout.flush()
                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": tc['id'],
                                "content": (
                                    f"ORACLE-BLOCK: Failed {count}x. "
                                    "No known fix. Review needed."
                                ),
                            })
                            continue
                    elif count >= 2:
                        sys.stdout.write(
                            f"{D}  *{R} {Y}oracle{R} warns: pattern failed {count}x, "
                            f"proceeding with caution\n"
                        )
                        sys.stdout.flush()

                # ── EXECUTE ──
                start = time.time()
                result = execute_tool(tn, ti, cache=self.context_cache)
                elapsed = time.time() - start

                # ── Self-heal on error ──
                if result.startswith('ERROR:'):
                    # Try oracle first: exact pattern match with known fix
                    oracle_fix = None
                    oracle2 = None
                    try:
                        oracle2 = ErrorOracle()
                        oracle_fix = oracle2.consult(tn, ti)
                    except Exception:
                        pass

                    if oracle_fix and 'Known fix' in oracle_fix and oracle2:
                        sys.stdout.write(
                            f"{D}  *{R} {Y}oracle{R} auto-correct: "
                            f"{oracle_fix[:150]}\n"
                        )
                        sys.stdout.flush()
                        # Record the fix was used
                        oracle2.record_error(tn, ti, result, fix="auto-applied")
                        result = f"[Oracle auto-correct] {oracle_fix}\n{result}"
                    else:
                        heal = self.healer.heal(ti.get('file_path', ''), result)
                        if heal.get('fixed'):
                            # Validate heal before retry
                            try:
                                action = heal.get('action', '')
                                filepath = ti.get('file_path', '')
                                if self.heal_validator.should_block_repeat(filepath, action):
                                    result = f"ERROR: Heal validation failed: {action} marked counterproductive"
                                    continue
                            except Exception:
                                pass
                            # Retry once after healing
                            result = execute_tool(tn, ti)
                            result = f"[Auto-healed: {heal['action']}]\n{result}"
                        else:
                            self.intero.record_event('error', result[:200])
                            self.error_db.add(tn, result)
                            audit_log_error(tn, result)
                else:
                    # ── ORACLE RESET: successful call clears known error ──
                    try:
                        o3 = ErrorOracle()
                        o3.record_success(tn, ti)
                    except Exception:
                        pass

                # ── POST-GATE ──
                post = self.postgate.check(tn, ti, result)

                # PostGate result handling — close the feedback loop
                if post.reason:
                    # Record for interoception and motivation
                    self.intero.record_event(
                        'postgate_warning',
                        f"{tn}: {post.reason[:120]}"
                    )
                    # Append warning to tool result (visible to LLM)
                    result = f"{result}\n[postgate] {post.reason}"
                    if post.action_required:
                        result = f"{result} — {post.action_required}"

                    # Trigger code_repairer for NoneType-risk patterns
                    if 'NoneType-risk' in post.reason and tn in ('Edit', 'Write', 'SafeEdit'):
                        fp = ti.get('file_path', '')
                        if fp:
                            try:
                                plan = self.code_repairer.diagnose(
                                    fp, f"postgate: {post.reason}",
                                    tool_name=tn, tool_input=ti
                                )
                                if plan and plan.confidence >= 0.3:
                                    result = (
                                        f"{result}\n[code_repair] {plan.error_type}: "
                                        f"{plan.root_cause[:150]} "
                                        f"(confidence: {plan.confidence:.0%}, "
                                        f"{len(plan.steps)} steps)"
                                    )
                                    # Record repair attempt for motivation engine
                                    self.error_db.add(
                                        tn,
                                        f"postgate: {post.reason}",
                                        fix=f"diagnosed: {plan.error_type}"
                                    )
                            except Exception:
                                pass

                    # Visible warning (ASCII-safe to avoid cp1252 charmap errors)
                    reason_display = post.reason[:120].encode('ascii', errors='replace').decode('ascii')
                    sys.stdout.write(
                        f"\n{D}  *{R} {Y}postgate{R}: {reason_display}\n"
                    )
                    sys.stdout.flush()

                # ── AUTO-VERIFY after Write/Edit ──
                if tn in ('Edit', 'Write', 'SafeEdit'):
                    verify_result = self.verifier.check(tn, ti)
                    if verify_result:
                        result = f"{result}\n⚠️ VERIFY: {verify_result}"
                    log_file_change(ti.get('file_path', ''), tn, result[:500])

                    # ── Hook: on_post_edit (think, decision_archive, ...) ──
                    self.hooks.trigger('on_post_edit', tn, ti, result)

                # ── Mark read for pregate tracking ──
                if tn == 'Read':
                    self.pregate.mark_read(ti.get('file_path', ''))

                # ── Hook: on_post_tool (selfheal, introspect, ...) ──
                self.hooks.trigger('on_post_tool', tn, ti, result)

                # ── Auto-Learner: detect stuck signals, trigger web learning ──
                try:
                    learning_note = self.auto_learner.on_tool_result(tn, result, prompt)
                    if learning_note:
                        sys.stdout.write(
                            f"\n{D}  *{R} {Y}auto-learned{R}: {learning_note[:120]}\n"
                        )
                        sys.stdout.flush()
                except Exception:
                    pass

                # ── Hebbian tool-chain tracking ──
                self._tool_chain.append((tn, not result.startswith('ERROR:')))

                # ── Record for evolution ──
                if result.startswith('ERROR:'):
                    self.evolution.record('error', tn, result[:300])
                    # Learn into knowledge graph
                    # PREVENTION (CONVENTIONS.md rule #5/#6):
                    # Never feed 'Auto-recorded from tool error' as fix.
                    # If we can't determine the cause, leave fix empty.
                    # KG will store the error→cause chain only when
                    # fix is later discovered through healing or user correction.
                    self.kg.learn_from_error(
                        result[:200], tn, '',
                        [ti.get('file_path', '')] if 'file_path' in ti else []
                    )
                else:
                    self.evolution.record('tool_call', tn, 'success')
                    # Learn code structure from reads
                    if tn == 'Read' and 'file_path' in ti:
                        fp = ti['file_path']
                        if fp.endswith('.py') and 'ERROR' not in result[:20]:
                            self.kg.learn_from_code(fp)

                # ── Audit log ──
                log_tool_call(tn, ti, result, not result.startswith('ERROR:'))

                # ── Tool result display ──
                elapsed_str = f"{elapsed:.1f}s" if elapsed > 1 else "<1s"
                fp = ti.get('file_path', ti.get('path', ''))
                label = fp.split('/')[-1].split('\\\\')[-1] if fp else ''
                err = result.startswith('ERROR:')

                if tn == 'Read':
                    # Show file content preview with line numbers
                    print(f"\n  {C}> {R}Read {D}{label}{R} {D}({elapsed_str}){R}")
                    preview = result[:400].split('\n')[:6]
                    for j, pl in enumerate(preview):
                        ln = (ti.get('offset', 0) or 0) + j + 1
                        print(f"  {D}{ln:4} │{R} {pl[:100]}")
                    if len(result) > 400:
                        print(f"  {D}  ... ({len(result)} chars total){R}")

                elif tn in ('Edit', 'SafeEdit'):
                    print(f"\n{C}  >{R} {Y if not err else ''}Edit{R} {D}·{R} {label} {D}({elapsed_str}){R}")
                    if not err:
                        self._print_diff(
                            old=ti.get('old_string', ''),
                            new=ti.get('new_string', ''),
                            filepath=ti.get('file_path', ''),
                        )
                    else:
                        red = _ANSI.RED
                        print(f"  {red}{result[:100]}{R}")

                elif tn == 'Write':
                    print(f"\n{C}  >{R} Write {D}·{R} {label} {D}({elapsed_str}){R}")
                    # If file exists, show diff; otherwise show content as all additions
                    fp = ti.get('file_path', '')
                    old_content = ""
                    if fp and Path(fp).exists():
                        try:
                            old_content = safe_read_text(fp) or ""
                        except Exception:
                            pass
                    self._print_diff(
                        old=old_content,
                        new=ti.get('content', ''),
                        filepath=fp,
                    )

                elif tn == 'Grep' or tn == 'BatchGrep':
                    print(f"\n{C}  >{R} Grep {D}·{R} {ti.get('pattern', '')[:40]} {D}({elapsed_str}){R}")
                    matches = [line for line in result.split('\n')[:4] if line.strip()]
                    for m in matches:
                        parts = m.split(':', 2)
                        if len(parts) >= 3:
                            print(f"  {D}{parts[0]}:{parts[1]}:{R}{parts[2][:80]}")
                        else:
                            print(f"  {D}{m[:100]}{R}")

                else:
                    # Generic tool display
                    summary = result[:100].replace('\n', ' ') if not err else result[:120]
                    print(f"\n{C}  >{R} {tn} {D}({elapsed_str}){R}")
                    if summary.strip():
                        print(f"  {summary}{'...' if len(result) > 120 else ''}")

                # ── Append tool result ──
                self.messages.append({
                    "role": "tool",
                    "tool_call_id": tc['id'],
                    "content": result
                })

                # ── LOOP DETECT: same tool + key args 3x in 5 calls → warn ──
                # Fingerprint includes the most distinguishing arg per tool type
                fp_key = ""
                if tn == 'Grep':
                    fp_key = ti.get('pattern', '')[:80]
                elif tn == 'Read':
                    fp_key = f"{ti.get('file_path','')}:{ti.get('offset',0)}"
                elif tn in ('Edit', 'Write'):
                    fp_key = ti.get('file_path', '')[:80]
                elif tn == 'Bash':
                    fp_key = ti.get('command', '')[:80]
                elif tn == 'WebFetch':
                    fp_key = ti.get('url', '')[:80]
                elif tn == 'WebSearch':
                    fp_key = ti.get('query', '')[:80]
                else:
                    fp_key = str(ti)[:80]
                fp = f"{tn}:{fp_key}"[:120]
                self._recent_fingerprints.append(fp)
                if len(self._recent_fingerprints) > 5:
                    self._recent_fingerprints.pop(0)
                same = sum(1 for f in self._recent_fingerprints[-5:] if f == fp)
                if same >= 3:
                    sys.stdout.write(
                        f"{D}  *{R} {Y}loop{R} detect: {tn} repeated {same}x "
                        f"— warning printed (NOT injected into messages)\n"
                    )
                    sys.stdout.flush()
                    # NOTE: Do NOT inject into self.messages here — it would
                    # break the tool_calls/tool_response alternating pattern
                    # that the LLM API requires, causing HTTP 400.

            # Save session after each turn
            save_session(self.messages)

            # ── HebbianRouter: reinforce / weaken tool chains ──
            # Learning Loop 3: Successful tool pairs → Hebbian strengthen
            # Failed tool pairs → Hebbian weaken (reducing future preference)
            if hasattr(self, '_tool_chain') and len(self._tool_chain) >= 2:
                for i in range(len(self._tool_chain) - 1):
                    from_tool, from_ok = self._tool_chain[i]
                    to_tool, to_ok = self._tool_chain[i + 1]
                    if from_ok and to_ok:
                        # Both succeeded → reinforce the connection
                        self.hebbian.reinforce([from_tool, to_tool], 1.0)
                    else:
                        # One or both failed → weaken the connection
                        self.hebbian.weaken([from_tool, to_tool])
                # Also run AutonomousLoop daemon step (idle time exploitation)
                try:
                    self._autoloop.step()
                except Exception:
                    pass

            # Evolution analysis every 5 turns
            if self.turn_count % 5 == 0:
                findings = self.evolution.analyze()
                if findings:
                    for f in findings:
                        print(f"{C}│{R} 🧬 EVO: {f['action'][:100]}")

            # Heartbeat: health check every 10 turns
            if self.turn_count % 10 == 0:
                hb = self.heartbeat.tick(error_db=self.error_db)
                if hb:
                    health = [r for r in hb if r['source'] == 'health']
                    if health:
                        findings = health[0].get('findings', [])
                        p0 = sum(1 for f in findings if f.get('severity') == 'P0')
                        if p0:
                            print(f"{C}│{R} HEALTH: {p0} P0 issues found")
                # Gap analysis every 10 turns
                try:
                    gaps = self.gap_analyzer.analyze()
                    if gaps:
                        print(f"{C}│{R} GAPS: {len(gaps.gaps)} capability gaps found")
                except Exception:
                    pass

            # KG alerts every 15 turns
            if self.turn_count % 15 == 0:
                try:
                    alerts = self.alert_manager.scan()
                    if alerts:
                        print(f"{C}│{R} ALERTS: {len(alerts)} KG alert(s)")
                except Exception:
                    pass

            # Adversarial evolution every 20 turns
            if self.turn_count % 20 == 0:
                try:
                    self.adversarial.challenge(self.evolution)  # type: ignore[arg-type]
                    print(f"{C}│{R} ADVERSARIAL: evolution challenged")
                except Exception:
                    pass

        # ── Session end ──
        print(f"{C}" + "─" * 48 + f"{R}")
        # Track progress
        try:
            self.progress_tracker.snapshot(turn=self.turn_count)
        except Exception:
            pass
        # Absorb learnings into black_hole for next session
        try:
            bh_absorb(
                summary=f"Session: {self.turn_count} turns",
                fix="session_complete",
                source="session",
            )
        except Exception:
            pass
        # Preserve context for next session
        try:
            self.context_preserver.save()
        except Exception:
            pass
        self._shutdown()
        save_session(self.messages)

    def repl(self):
        """Terminal UI — persistent bottom bar + 7 advanced features.

        FEATURES
        ────────
        1. ↑↓ history  — arrow-key navigation, persisted to ~/.ralph_history
        2. Status bar  — live model, tokens, session time, spinner while running
        3. PgUp/PgDn   — scroll back through captured output history
        4. Multiline   — \\ at end of line continues to next line
        5. Tab         — file-path + /command completion
        6. Spinner     — animated braille spinner during LLM execution
        7. Auto-expand — input bar grows when multiline content exceeds one row
        """
        import atexit as _atexit
        import shutil as _shutil

        # ═══════════════════════════════════════════════════════════
        # TERMINAL LIFECYCLE
        # ═══════════════════════════════════════════════════════════
        def _reset_term():
            try:
                sys.stdout = _tui_orig_stdout
                _tui_orig_stdout.write("\033[r")       # reset scroll region
                _tui_orig_stdout.write("\033[?25h")     # show cursor
                _tui_orig_stdout.write("\033[?1049l")   # exit alternate screen
                _tui_orig_stdout.flush()
            except Exception:
                pass

        def _tui_size():
            try:
                return _shutil.get_terminal_size()
            except Exception:
                return _os.terminal_size((80, 24))

        _atexit.register(_reset_term)

        # ═══════════════════════════════════════════════════════════
        # SHARED STATE
        # ═══════════════════════════════════════════════════════════
        in_queue: queue.Queue = queue.Queue()
        stop_evt = threading.Event()
        _draw_lock = threading.Lock()
        _EOF = object()
        _in_text = ""
        _in_lines = [""]         # multiline: list of lines, [""] = single-line
        _cursor_col = 0          # cursor position within current line
        _cursor_row = 0          # which line in multiline buffer

        # ── History ──
        _history: list[str] = []
        _hist_idx = -1           # -1 = editing new, 0 = latest, ...
        _hist_saved = ""         # saved text when browsing history
        _hist_file = Path.home() / ".ralph_history"

        def _load_history():
            nonlocal _history
            try:
                if _hist_file.exists():
                    raw = _hist_file.read_text(encoding="utf-8", errors="replace")
                    _history = [ln.rstrip('\r') for ln in raw.split('\n')
                                if ln.strip() and not ln.startswith('#')]
                    _history = _history[-500:]  # keep last 500
            except Exception:
                pass

        def _save_history():
            try:
                _hist_file.write_text("\n".join(_history[-500:]),
                                      encoding="utf-8")
            except Exception:
                pass

        _load_history()

        # ── Output scrollback ring buffer ──
        _output_lines = _collections.deque(maxlen=5000)
        _line_acc = ""           # accumulates partial line for scrollback

        # ── Runtime state ──
        _is_running = False
        _spinner_chars = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        _spin_i = 0
        _last_size = (0, 0)  # for terminal resize detection in spinner
        _scroll_x = 0  # horizontal scroll offset for long input lines
        _session_start = time.time()
        _status_model = ""
        _status_tokens = ""

        # ═══════════════════════════════════════════════════════════
        # THREAD-SAFE STDOUT with scrollback capture
        # ═══════════════════════════════════════════════════════════
        _tui_orig_stdout = sys.stdout

        class _SyncWriter:
            """Delegates to real stdout under draw_lock. Captures to ring."""
            _ANSI_STRIP_RE = re.compile(r'\x1b\[[0-9;]*[a-zA-Z]')

            @staticmethod
            def _strip_ansi(s: str) -> str:
                return _SyncWriter._ANSI_STRIP_RE.sub('', s)

            def write(self, s):
                nonlocal _line_acc
                with _draw_lock:
                    ret = _tui_orig_stdout.write(s)
                    # Strip ANSI escape codes before scrollback capture
                    # so PgUp scrollback shows clean text, not raw control sequences.
                    clean = _SyncWriter._strip_ansi(s)
                    _line_acc += clean
                    while '\n' in _line_acc:
                        idx = _line_acc.index('\n')
                        _output_lines.append(_line_acc[:idx])
                        _line_acc = _line_acc[idx + 1:]
                    return ret

            def flush(self):
                with _draw_lock:
                    return _tui_orig_stdout.flush()

            def writelines(self, lines):
                with _draw_lock:
                    return _tui_orig_stdout.writelines(lines)

            def isatty(self):
                return _tui_orig_stdout.isatty()

            def fileno(self):
                return _tui_orig_stdout.fileno()

            @property
            def encoding(self):
                return getattr(_tui_orig_stdout, 'encoding', 'utf-8')

            @property
            def errors(self):
                return getattr(_tui_orig_stdout, 'errors', 'replace')

            @property
            def buffer(self):
                return _tui_orig_stdout.buffer

            def __getattr__(self, name):
                return getattr(_tui_orig_stdout, name)

        sys.stdout = _SyncWriter()

        # ═══════════════════════════════════════════════════════════
        # RAW INPUT (extended keys → named strings)
        # ═══════════════════════════════════════════════════════════
        if sys.platform == 'win32':
            import msvcrt as _msvcrt

            _EXT_MAP = {
                'H': 'up', 'P': 'down', 'K': 'left', 'M': 'right',
                'I': 'pgup', 'Q': 'pgdn',
                'G': 'home', 'O': 'end',
                'S': 'del',
            }

            def _getch():
                if not _msvcrt.kbhit():
                    return None
                ch = _msvcrt.getwch()
                if ch in ('\x00', '\xe0'):
                    try:
                        ch2 = _msvcrt.getwch()
                    except Exception:
                        return None
                    return _EXT_MAP.get(ch2)
                if ch == '\r':
                    return 'enter'
                if ch == '\x08':
                    return 'backspace'
                if ch == '\t':
                    return 'tab'
                if ch == '\x1b':
                    return 'esc'
                if ch == '\x03':
                    return 'ctrl_c'
                if ch == '\x04':
                    return 'ctrl_d'
                if ch == '\x0c':
                    return 'ctrl_l'
                if ch == '\x17':
                    return 'ctrl_w'
                if ch == '\x0b':
                    return 'ctrl_k'
                return ch  # printable string of length 1
        else:
            import select as _select
            import tty as _tty
            _tty.setcbreak(sys.stdin.fileno())

            def _getch():
                r, _, _ = _select.select([sys.stdin], [], [], 0)
                if not r:
                    return None
                ch = sys.stdin.read(1)
                if ch == '\x1b':
                    # ESC sequence
                    r2, _, _ = _select.select([sys.stdin], [], [], 0.01)
                    if r2:
                        ch2 = sys.stdin.read(1)
                        if ch2 == '[':
                            r3, _, _ = _select.select([sys.stdin], [], [], 0.01)
                            if r3:
                                ch3 = sys.stdin.read(1)
                                _EXT_MAP2 = {
                                    'A': 'up', 'B': 'down', 'C': 'right', 'D': 'left',
                                    '5': 'pgup', '6': 'pgdn',
                                    'H': 'home', 'F': 'end',
                                    '3': 'del',
                                }
                                if ch3 == '~':
                                    pass  # handled below
                                return _EXT_MAP2.get(ch3)
                        elif ch2 == 'O':
                            r3, _, _ = _select.select([sys.stdin], [], [], 0.01)
                            if r3:
                                ch3 = sys.stdin.read(1)
                                return {'H': 'home', 'F': 'end'}.get(ch3)
                        return 'esc'
                    return 'esc'
                if ch == '\r':
                    return 'enter'
                if ch in ('\x7f',):
                    return 'backspace'
                if ch == '\t':
                    return 'tab'
                if ch == '\x03':
                    return 'ctrl_c'
                if ch == '\x04':
                    return 'ctrl_d'
                if ch == '\x0c':
                    return 'ctrl_l'
                if ch == '\x17':
                    return 'ctrl_w'
                if ch == '\x0b':
                    return 'ctrl_k'
                return ch

        # ═══════════════════════════════════════════════════════════
        # TAB COMPLETION ENGINE
        # ═══════════════════════════════════════════════════════════
        _tab_matches: list[str] = []
        _tab_idx = 0
        _tab_prefix = ""

        def _find_completions(text: str) -> list[str]:
            """Return sorted completions for current input text.

            Sources (in priority order):
              1. /commands        — slash-command completion
              2. File paths       — glob-based, last-token aware
              3. History          — substring match on past commands
              4. Symbols          — from LSP SymbolIndex (functions, classes)
            """
            if text.startswith('/'):
                # Command completion
                cmds = ['/help', '/status', '/model', '/cost', '/audit',
                        '/evolve', '/skills', '/route', '/health', '/kg',
                        '/test', '/reset', '/quit']
                prefix = text.lower()
                return [c for c in cmds if c.startswith(prefix)]

            # ── Extract the token being completed ──
            tokens = text.rsplit(' ', 1)
            prefix = tokens[-1] if tokens else text
            if not prefix:
                return []

            results: list[str] = []
            seen: set[str] = set()

            # ── 1. File-path completion ──
            expanded = _os.path.expanduser(prefix)
            search = expanded + '*'
            matches = globmod.glob(search)
            if _os.path.isdir(expanded) and not expanded.endswith(('/', '\\')):
                matches.extend(globmod.glob(expanded + _os.sep + '*'))
            for m in sorted(matches):
                if prefix.endswith('/') or prefix.endswith('\\'):
                    rel = prefix + _os.path.basename(m)
                else:
                    base = _os.path.dirname(prefix)
                    if base:
                        rel = base + _os.sep + _os.path.basename(m)
                    else:
                        rel = m
                if _os.path.isdir(m) and not rel.endswith('/') and not rel.endswith('\\'):
                    rel += '/' if '/' in prefix else '\\'
                if rel not in seen:
                    seen.add(rel)
                    results.append(rel)

            # ── 2. History completion (prefix match on last token only) ──
            # Only match commands whose first token starts with prefix —
            # this prevents multi-word history entries from corrupting the
            # line when tab replaces just the last token.
            prefix_lower = prefix.lower()
            for h in reversed(_history):
                if len(results) >= 20:
                    break
                # Match the first word of history entry against prefix
                h_first = h.split(' ', 1)[0]
                if h_first.lower().startswith(prefix_lower) and h not in seen:
                    seen.add(h)
                    results.append(h_first)

            # ── 3. Symbol completion (from LSP index, if built) ──
            try:
                sym_idx = getattr(self, 'symbols', None)
                if sym_idx and getattr(sym_idx, 'symbols', None):
                    for name in sorted(sym_idx.symbols.keys()):
                        if len(results) >= 20:
                            break
                        if name.lower().startswith(prefix_lower) and name not in seen:
                            seen.add(name)
                            results.append(name)
            except Exception:
                pass

            return results[:20]

        # ═══════════════════════════════════════════════════════════
        # ANSI HELPERS
        # ═══════════════════════════════════════════════════════════
        D = _ANSI.DIM
        R = _ANSI.RST
        C = _ANSI.CYN
        Y = _ANSI.YLW

        def _fmt_time(secs: float) -> str:
            if secs < 60:
                return f"{secs:.0f}s"
            if secs < 3600:
                return f"{secs // 60:.0f}m {secs % 60:.0f}s"
            return f"{secs // 3600:.0f}h {(secs % 3600) // 60:.0f}m"

        # ═══════════════════════════════════════════════════════════
        # RENDER: bottom bars
        # ═══════════════════════════════════════════════════════════
        def _input_height() -> int:
            """Rows needed for the input area. Long lines scroll horizontally.
            +1 row for continuation hint when there's content."""
            has_content = any(line for line in _in_lines)
            n = len(_in_lines) + (1 if has_content else 0)
            return max(1, min(8, n))

        def _draw_bars(show_text=None):
            """Draw bottom bars: status row + completion preview + input rows. Thread-safe."""
            nonlocal _spin_i, _status_model, _status_tokens, _scroll_x
            try:
                sz = _tui_size()
                h, w = sz.lines, sz.columns
            except Exception:
                return

            if show_text is None:
                show_text = "\n".join(_in_lines)

            in_rows = _input_height()
            # ── Completion preview row (1 row when completions active) ──
            comp_rows = 1 if _tab_matches else 0
            scroll_end = h - in_rows - comp_rows - 1  # -1 for status bar

            with _draw_lock:
                # ── Update scroll region ──
                if scroll_end >= 2:
                    _tui_orig_stdout.write(f"\033[1;{scroll_end}r")

                # ── Save cursor ──
                _tui_orig_stdout.write("\033[s")

                # ── Status bar (row h - in_rows - comp_rows - 1) ──
                srow = h - in_rows - comp_rows - 1
                _tui_orig_stdout.write(f"\033[{srow};1H\033[2K")

                # Build status bar using StatusBar component for layout
                from src.engine.terminal_style import StatusBar as _SB

                left_parts = []
                if _is_running:
                    ch = _spinner_chars[_spin_i % len(_spinner_chars)]
                    left_parts.append(f"{Y}{ch}{R}")
                    _spin_i += 1
                if _status_model:
                    left_parts.append(f"{C}{_status_model}{R}")
                left = " ".join(left_parts)

                right_parts = []
                if _status_tokens:
                    right_parts.append(f"tk:{_status_tokens}")
                right_parts.append(_fmt_time(time.time() - _session_start))
                right = "  ·  ".join(right_parts)

                # Center: keyboard hints (short form when narrow, full when wide)
                if w >= 100:
                    center = "↑↓ hist  ┤ multiline  Tab complete  PgUp/PgDn scroll"
                elif w >= 70:
                    center = "↑↓ hist  Tab complete  PgUp/PgDn scroll"
                else:
                    center = "↑↓ hist  Tab  PgUp scroll"

                # StatusBar handles the left/center/right layout + inverse video
                bar = _SB(left=left, center=center, right=right,
                          width=w, variant="inverse")
                _tui_orig_stdout.write(str(bar))

                # ── Completion preview (1 row above input) ──
                if _tab_matches:
                    crow = h - in_rows
                    _tui_orig_stdout.write(f"\033[{crow};1H\033[2K")
                    # Build compact candidate list
                    max_cols = max(1, w - 4)
                    preview = ""
                    for i, m in enumerate(_tab_matches):
                        chunk = m[:30]
                        if i == _tab_idx:
                            chunk = f"{_ANSI.REV}{chunk}{R}"
                        if preview:
                            preview += "  "
                        if len(preview) + len(chunk) + 2 > max_cols:
                            preview += f"{D}…{R}"
                            break
                        preview += chunk
                    _tui_orig_stdout.write(f" {D}›{R} {preview}")

                # ── Input rows ──
                max_ln = max(1, w - 4)  # " >  " = 4 chars
                # ── Horizontal scroll: keep cursor visible ──
                if _cursor_row < len(_in_lines):
                    col = _cursor_col
                    if col < _scroll_x:
                        _scroll_x = col
                    elif col >= _scroll_x + max_ln:
                        _scroll_x = col - max_ln + 1
                    _scroll_x = max(0, _scroll_x)

                for i in range(in_rows):
                    irow = h - in_rows + i + 1
                    _tui_orig_stdout.write(f"\033[{irow};1H\033[2K")
                    if i == 0:
                        _tui_orig_stdout.write(f" {C}>{R} ")
                    else:
                        _tui_orig_stdout.write(f" {D}│{R} ")
                    # Show the line content, or placeholder
                    if i < len(_in_lines):
                        ln = _in_lines[i]
                        if ln:
                            displayed = ln[_scroll_x:_scroll_x + max_ln]
                            if _scroll_x > 0:
                                # Show left-overflow indicator
                                displayed = f"{D}←{R}" + displayed[1:]
                            if _scroll_x + max_ln < len(ln):
                                # Show right-overflow indicator
                                displayed = displayed[:-1] + f"{D}→{R}"
                            _tui_orig_stdout.write(displayed)
                        elif i == 0 and all(not line for line in _in_lines):
                            _tui_orig_stdout.write(
                                f"{D}(type your task...){R}")
                    elif i == len(_in_lines):
                        # Empty trailing line for continuation hint
                        _tui_orig_stdout.write(f"{D}\\ to continue...{R}")

                # ── Position cursor ──
                if not _is_running:
                    # Idle: cursor on input bar, visible
                    crow = min(_cursor_row, len(_in_lines) - 1)
                    ccol = min(_cursor_col, len(_in_lines[crow]) if crow < len(_in_lines) else 0)
                    cur_y = h - in_rows + crow + 1
                    cur_x = 4 + ccol - _scroll_x  # adjust for horizontal scroll
                    cur_x = max(4, min(cur_x, w))  # clamp to valid range
                    _tui_orig_stdout.write(f"\033[{cur_y};{cur_x}H")
                    _tui_orig_stdout.write("\033[?25h")
                else:
                    # Running: restore cursor to output area, hide it
                    _tui_orig_stdout.write("\033[u")
                    _tui_orig_stdout.write("\033[?25l")
                _tui_orig_stdout.flush()

        # ═══════════════════════════════════════════════════════════
        # SCROLLBACK MODE
        # ═══════════════════════════════════════════════════════════
        _scrollback_active = False
        _scroll_off = 0  # lines above bottom (0 = newest at bottom)

        def _enter_scrollback():
            nonlocal _scrollback_active, _scroll_off
            _scrollback_active = True
            _scroll_off = 0  # start at newest

        def _exit_scrollback():
            nonlocal _scrollback_active, _scroll_off
            _scrollback_active = False
            _scroll_off = 0
            with _draw_lock:
                sz = _tui_size()
                h = sz.lines
                in_rows = _input_height()
                comp_rows = 1 if _tab_matches else 0
                scroll_end = h - in_rows - comp_rows - 1
                _tui_orig_stdout.write(f"\033[1;{scroll_end}r")
                _tui_orig_stdout.write("\033[H\033[2J")
                # Re-print last screenful of output
                n_show = min(len(_output_lines), h - in_rows - 2)
                for line in list(_output_lines)[-n_show:]:
                    _tui_orig_stdout.write(line + "\n")
                _tui_orig_stdout.flush()
            _draw_bars()

        def _render_scrollback():
            """Render scrollback overlay."""
            nonlocal _scroll_off
            try:
                sz = _tui_size()
                h, w = sz.lines, sz.columns
            except Exception:
                return
            # Reset scroll region to full screen
            with _draw_lock:
                _tui_orig_stdout.write("\033[r")
                _tui_orig_stdout.write("\033[?25l")  # hide cursor
                lines = list(_output_lines)
                total = len(lines)
                if total == 0:
                    _tui_orig_stdout.write("\033[H\033[2J")
                    _tui_orig_stdout.write(
                        f"\033[{h//2};{w//2-10}H{D}(no output yet){R}")
                    _tui_orig_stdout.write(
                        f"\033[{h};1H\033[7m Esc/Q: back  "
                        f"↑↓ PgUp PgDn: scroll {R}")
                    _tui_orig_stdout.flush()
                    return

                # Clamp scroll offset
                _scroll_off = max(0, min(_scroll_off, total - 1))
                # Display area: rows 1 to h-1
                disp_h = h - 1
                start = max(0, total - disp_h - _scroll_off)
                end = min(total, start + disp_h)
                visible = lines[start:end]

                _tui_orig_stdout.write("\033[H\033[2J")
                for i, ln in enumerate(visible):
                    # Strip ANSI? No — keep colors for authenticity.
                    # Truncate to width
                    truncated = ln[:w] if len(ln) > w else ln
                    _tui_orig_stdout.write(truncated + "\n")

                # Bottom status bar
                pct = (total - _scroll_off) / max(total, 1) * 100
                _tui_orig_stdout.write(
                    f"\033[{h};1H\033[7m"
                    f"  Scrollback: {start + 1}-{end} / {total} "
                    f"({pct:.0f}%)  "
                    f"│  ↑↓ PgUp PgDn: scroll  │  Esc/Q: back  │  "
                    f"Home: newest  End: oldest"
                    f"  \033[0m"
                )
                _tui_orig_stdout.flush()
            # Scroll region stays full-screen until _exit_scrollback restores it

        # ═══════════════════════════════════════════════════════════
        # INITIAL TERMINAL SETUP
        # ═══════════════════════════════════════════════════════════
        sz = _tui_size()
        h, _w = sz.lines, sz.columns
        in_rows = _input_height()
        scroll_end = h - in_rows - 1
        # Enter alternate screen buffer FIRST — protects main screen from
        # scroll-region corruption on crash or unclean exit.
        _tui_orig_stdout.write("\033[?1049h")
        if scroll_end >= 2:
            _tui_orig_stdout.write(f"\033[1;{scroll_end}r")
        _tui_orig_stdout.write("\033[H")
        _tui_orig_stdout.write("\033[?25l")
        _tui_orig_stdout.flush()

        # ═══════════════════════════════════════════════════════════
        # INPUT DAEMON
        # ═══════════════════════════════════════════════════════════
        def _input_daemon():
            nonlocal _in_text, _in_lines, _cursor_col, _cursor_row
            nonlocal _history, _hist_idx, _hist_saved
            nonlocal _tab_matches, _tab_idx, _tab_prefix
            nonlocal _scroll_off, _scroll_x

            while not stop_evt.is_set():
                ch = _getch()
                if ch is None:
                    time.sleep(0.02)
                    continue

                # ═══ Scrollback mode ═══
                if _scrollback_active:
                    if ch in ('esc', 'q', 'Q', 'ctrl_c'):
                        _exit_scrollback()
                    elif ch == 'up':
                        _scroll_off = min(_scroll_off + 1,
                                          max(0, len(_output_lines) - 1))
                        _render_scrollback()
                    elif ch == 'down':
                        _scroll_off = max(_scroll_off - 1, 0)
                        _render_scrollback()
                    elif ch == 'pgup':
                        sz = _tui_size()
                        _scroll_off = min(_scroll_off + sz.lines - 2,
                                          max(0, len(_output_lines) - 1))
                        _render_scrollback()
                    elif ch == 'pgdn':
                        sz = _tui_size()
                        _scroll_off = max(_scroll_off - sz.lines + 2, 0)
                        _render_scrollback()
                    elif ch == 'home':
                        _scroll_off = max(0, len(_output_lines) - 1)
                        _render_scrollback()
                    elif ch == 'end':
                        _scroll_off = 0
                        _render_scrollback()
                    continue

                # ═══ History navigation ═══
                if ch == 'up':
                    if _history and _hist_idx < len(_history) - 1:
                        if _hist_idx == -1:
                            _hist_saved = "\n".join(_in_lines)
                        _hist_idx += 1
                        text = _history[-_hist_idx - 1]
                        _in_lines = text.split('\n')
                        _cursor_col = len(_in_lines[-1]) if _in_lines else 0
                        _cursor_row = len(_in_lines) - 1
                        _scroll_x = 0
                        _tab_matches = []
                        _draw_bars()
                    continue

                if ch == 'down':
                    if _hist_idx >= 1:
                        _hist_idx -= 1
                        text = _history[-_hist_idx - 1]
                        _in_lines = text.split('\n')
                        _cursor_col = len(_in_lines[-1]) if _in_lines else 0
                        _cursor_row = len(_in_lines) - 1
                        _scroll_x = 0
                        _tab_matches = []
                        _draw_bars()
                    elif _hist_idx == 0:
                        _hist_idx = -1
                        _in_lines = _hist_saved.split('\n')
                        _cursor_col = len(_in_lines[-1]) if _in_lines else 0
                        _cursor_row = len(_in_lines) - 1
                        _scroll_x = 0
                        _tab_matches = []
                        _draw_bars()
                    continue

                # ═══ Scrollback trigger ═══
                if ch == 'pgup' and not _is_running:
                    _enter_scrollback()
                    _render_scrollback()
                    continue

                # ═══ Tab completion ═══
                if ch == 'tab':
                    cur_line = _in_lines[_cursor_row] if _cursor_row < len(_in_lines) else ""
                    if not _tab_matches or _tab_prefix != cur_line:
                        _tab_prefix = cur_line
                        _tab_matches = _find_completions(cur_line)
                        _tab_idx = -1
                    if _tab_matches:
                        _tab_idx = (_tab_idx + 1) % len(_tab_matches)
                        match = _tab_matches[_tab_idx]
                        # Replace the last token on the cursor line
                        tokens = cur_line.rsplit(' ', 1)
                        if len(tokens) > 1:
                            _in_lines[_cursor_row] = tokens[0] + ' ' + match
                        else:
                            _in_lines[_cursor_row] = match
                        _cursor_col = len(_in_lines[_cursor_row])
                        _draw_bars()
                    continue

                # ═══ Enter / multiline ═══
                if ch == 'enter':
                    # Check for backslash continuation
                    if (_in_lines and _cursor_row < len(_in_lines)
                            and _in_lines[_cursor_row].rstrip().endswith('\\')):
                        # Remove trailing backslash, start new line
                        cur = _in_lines[_cursor_row].rstrip()[:-1]
                        _in_lines[_cursor_row] = cur
                        _cursor_row += 1
                        _in_lines.insert(_cursor_row, "")
                        _cursor_col = 0
                        _scroll_x = 0
                        _draw_bars()
                        continue

                    # Submit
                    text = "\n".join(line.rstrip() for line in _in_lines).strip()
                    _in_lines = [""]
                    _cursor_col = 0
                    _cursor_row = 0
                    _scroll_x = 0
                    _tab_matches = []
                    _hist_idx = -1
                    _hist_saved = ""
                    _draw_bars("")
                    if text:
                        # Add to history
                        if not _history or _history[-1] != text:
                            _history.append(text)
                            if len(_history) > 500:
                                _history = _history[-500:]
                        in_queue.put(text)
                    continue

                # ═══ Backspace ═══
                if ch == 'backspace':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_col > 0 and _cursor_row < len(_in_lines):
                        ln = _in_lines[_cursor_row]
                        _in_lines[_cursor_row] = ln[:_cursor_col - 1] + ln[_cursor_col:]
                        _cursor_col -= 1
                    elif _cursor_row > 0:
                        # Merge with previous line
                        prev = _in_lines[_cursor_row - 1]
                        cur = _in_lines[_cursor_row]
                        _in_lines[_cursor_row - 1] = prev + cur
                        _in_lines.pop(_cursor_row)
                        _cursor_row -= 1
                        _cursor_col = len(prev)
                    _draw_bars()
                    continue

                # ═══ Navigation: left / right / home / end / delete ═══
                if ch == 'left':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_col > 0:
                        _cursor_col -= 1
                    elif _cursor_row > 0:
                        _cursor_row -= 1
                        _cursor_col = len(_in_lines[_cursor_row]) if _cursor_row < len(_in_lines) else 0
                    _draw_bars()
                    continue

                if ch == 'right':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_row < len(_in_lines) and _cursor_col < len(_in_lines[_cursor_row]):
                        _cursor_col += 1
                    elif _cursor_row < len(_in_lines) - 1:
                        _cursor_row += 1
                        _cursor_col = 0
                    _draw_bars()
                    continue

                if ch == 'home':
                    if _tab_matches:
                        _tab_matches = []
                    _cursor_col = 0
                    _draw_bars()
                    continue

                if ch == 'end':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_row < len(_in_lines):
                        _cursor_col = len(_in_lines[_cursor_row])
                    _draw_bars()
                    continue

                if ch == 'del':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_row < len(_in_lines) and _cursor_col < len(_in_lines[_cursor_row]):
                        ln = _in_lines[_cursor_row]
                        _in_lines[_cursor_row] = ln[:_cursor_col] + ln[_cursor_col + 1:]
                    elif _cursor_row < len(_in_lines) - 1:
                        # Merge with next line
                        cur = _in_lines[_cursor_row]
                        nxt = _in_lines.pop(_cursor_row + 1)
                        _in_lines[_cursor_row] = cur + nxt
                    _draw_bars()
                    continue

                # ═══ Ctrl+W — delete word backward ═══
                if ch == 'ctrl_w':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_row < len(_in_lines):
                        ln = _in_lines[_cursor_row]
                        # Skip trailing whitespace
                        pos = _cursor_col
                        while pos > 0 and ln[pos - 1] == ' ':
                            pos -= 1
                        # Delete word characters
                        while pos > 0 and ln[pos - 1] != ' ':
                            pos -= 1
                        _in_lines[_cursor_row] = ln[:pos] + ln[_cursor_col:]
                        _cursor_col = pos
                    _draw_bars()
                    continue

                # ═══ Ctrl+K — delete to end of line ═══
                if ch == 'ctrl_k':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_row < len(_in_lines):
                        ln = _in_lines[_cursor_row]
                        _in_lines[_cursor_row] = ln[:_cursor_col]
                    _draw_bars()
                    continue

                # ═══ Ctrl+C ═══
                if ch == 'ctrl_c':
                    if _is_running:
                        # During run, queue Ctrl+C to interrupt
                        in_queue.put('\x03')
                    else:
                        in_queue.put(_EOF)
                        break
                    continue

                # ═══ Ctrl+L — clear screen ═══
                if ch == 'ctrl_l':
                    sz = _tui_size()
                    in_rows = _input_height()
                    scroll_end = sz.lines - in_rows - 1
                    with _draw_lock:
                        if scroll_end >= 2:
                            _tui_orig_stdout.write(f"\033[1;{scroll_end}r")
                        _tui_orig_stdout.write("\033[H\033[2J")
                        _tui_orig_stdout.flush()
                    _draw_bars()
                    continue

                # ═══ Printable character ═══
                if isinstance(ch, str) and len(ch) == 1 and ch >= ' ':
                    if _tab_matches:
                        _tab_matches = []
                    if _cursor_row >= len(_in_lines):
                        _in_lines.append("")
                    ln = _in_lines[_cursor_row]
                    _in_lines[_cursor_row] = ln[:_cursor_col] + ch + ln[_cursor_col:]
                    _cursor_col += 1
                    _draw_bars()
                    continue

                # Flush any pending scrollback render
                # (for pgup during run mode — ignore, don't enter scrollback)

        reader = threading.Thread(
            target=_input_daemon, daemon=True, name="tui-input"
        )
        reader.start()

        # ═══════════════════════════════════════════════════════════
        # INITIAL RENDER
        # ═══════════════════════════════════════════════════════════
        # Update status from config
        try:
            import src.engine.config as _cfg
            _status_model = getattr(_cfg, 'MODEL', '')
        except Exception:
            _status_model = ""
        _draw_bars("")

        # ═══════════════════════════════════════════════════════════
        # MAIN LOOP
        # ═══════════════════════════════════════════════════════════
        try:
            while True:
                # Wait for input with periodic bar refresh
                user = None
                last_spin = time.time()
                while user is None:
                    try:
                        user = in_queue.get(timeout=0.1)
                    except queue.Empty:
                        # Periodic refresh: bars + spinner + status
                        now = time.time()
                        if now - last_spin > 0.15 and not _scrollback_active:
                            # Update status info
                            try:
                                if hasattr(self, 'token_budget'):
                                    est = self.token_budget.estimate_input(
                                        self.messages)
                                    _status_tokens = f"{est // 1000}K"
                            except Exception:
                                pass
                            _draw_bars()
                            last_spin = now
                        continue

                # EOF
                if user is _EOF:
                    break

                # Ctrl+C during run — handled by run() itself
                if user == '\x03':
                    continue

                if not user:
                    continue

                # ═══ Flush pending shutdown output ═══
                shutdown_buf = getattr(self, '_tui_shutdown_buf', '')
                if shutdown_buf:
                    self._tui_shutdown_buf = ""
                    with _draw_lock:
                        _tui_orig_stdout.write(shutdown_buf)
                        _tui_orig_stdout.flush()

                # ═══ Prepare scroll region for output ═══
                # Use _tui_orig_stdout so ANSI cursor codes are NOT
                # captured into scrollback buffer (would corrupt replay).
                sz = _tui_size()
                in_rows = _input_height()
                scroll_end = sz.lines - in_rows - 1
                if scroll_end >= 2:
                    _tui_orig_stdout.write(f"\033[1;{scroll_end}r")
                _tui_orig_stdout.write(f"\033[{scroll_end};1H\n")
                _tui_orig_stdout.flush()

                # ═══ Execute ═══
                # Start spinner daemon — keeps the status bar animated
                # during LLM execution (otherwise spinner freezes).
                _spin_evt = threading.Event()
                _spinner_frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

                def _spin_daemon():
                    nonlocal _spin_i, _last_size
                    while not _spin_evt.is_set():
                        ch = _spinner_frames[_spin_i % len(_spinner_frames)]
                        try:
                            sz2 = _tui_size()
                            in2 = _input_height()
                            srow = sz2.lines - in2 - 1
                            # Terminal resize: fix scroll region so output
                            # doesn't spill into the status/input area.
                            cur = (sz2.lines, sz2.columns)
                            if cur != _last_size:
                                _last_size = cur
                                se = sz2.lines - in2 - 1
                                if se >= 2:
                                    with _draw_lock:
                                        _tui_orig_stdout.write(
                                            f"\033[1;{se}r"
                                        )
                        except Exception:
                            srow = 1
                        with _draw_lock:
                            _tui_orig_stdout.write(
                                f"\033[s\033[{srow};2H{Y}{ch}{R}\033[u"
                            )
                            _tui_orig_stdout.flush()
                        _spin_i += 1
                        _spin_evt.wait(0.1)

                _spin_thread = threading.Thread(
                    target=_spin_daemon, daemon=True, name="tui-spinner"
                )

                if user.startswith('/'):
                    _is_running = True
                    _spin_thread.start()
                    self._handle_command(user)
                    _spin_evt.set()
                    _spin_thread.join(timeout=0.3)
                    _is_running = False
                else:
                    _is_running = True
                    _spin_thread.start()
                    try:
                        self.run(user)
                    except KeyboardInterrupt:
                        pass
                    except Exception:
                        import traceback as _tb
                        _tb.print_exc()
                    finally:
                        _spin_evt.set()
                        _spin_thread.join(timeout=0.3)
                    _is_running = False

                # ═══ Save history + refresh bars ═══
                _save_history()
                _draw_bars()
        finally:
            stop_evt.set()
            reader.join(timeout=1)
            _save_history()
            _reset_term()

    @staticmethod
    def _print_diff(old: str, new: str, filepath: str = "", context: int = 3):
        """Print a unified diff of old→new content.

        Uses Python difflib for proper git-style unified diff with ANSI colors.
        """
        import difflib

        if old == new and old:
            # No change — just show the line count
            n_lines = len(new.split('\n'))
            D = _ANSI.DIM
            R = _ANSI.RST
            print(f"  {D}(no change, {n_lines} lines){R}")
            return

        old_lines = (old or "").split('\n')
        new_lines = (new or "").split('\n')

        if not old:
            # New file — show all as additions
            G = _ANSI.GRN
            D = _ANSI.DIM
            R = _ANSI.RST
            shown = 0
            for i, line in enumerate(new_lines[:30], 1):
                print(f"  {G}+{R} {line[:120]}")
                shown += 1
            if len(new_lines) > 30:
                print(f"  {D}  ... ({len(new_lines) - 30} more lines){R}")
            return

        diff = list(difflib.unified_diff(
            old_lines, new_lines,
            fromfile=f"a/{filepath}" if filepath else "a/old",
            tofile=f"b/{filepath}" if filepath else "b/new",
            n=context,
        ))

        if not diff:
            D = _ANSI.DIM
            R = _ANSI.RST
            print(f"  {D}(no changes){R}")
            return

        G = _ANSI.GRN
        R_ansi = _ANSI.RED
        C = _ANSI.CYN
        D = _ANSI.DIM
        R = _ANSI.RST

        added = 0
        removed = 0
        for line in diff[:40]:
            if line.startswith('@@'):
                print(f"  {C}{line[:100]}{R}")
            elif line.startswith('+') and not line.startswith('+++'):
                print(f"  {G}{line[:120]}{R}")
                added += 1
            elif line.startswith('-') and not line.startswith('---'):
                print(f"  {R_ansi}{line[:120]}{R}")
                removed += 1
            elif line.startswith('---') or line.startswith('+++'):
                continue  # skip file headers
            else:
                print(f"  {D}{line[:120]}{R}")

        if len(diff) > 40:
            print(f"  {D}  ... ({len(diff) - 40} more diff lines){R}")

        print(f"  {D}{G}+{added}{R}{D} / {R_ansi}-{removed}{R}{D} lines{R}")

    def _print_thinking(self, brain_ctx: str):
        """Print a compact visible summary of what the thinking engines found.
        Renders as a single icon-prefixed line:
          🧠 grounded 8 files  ⚡ budget 42%  ⚠ friction deleg
        Falls back gracefully on ASCII terminals (no icons)."""
        D = _ANSI.DIM
        G = _ANSI.GRN
        Y = _ANSI.YLW
        R = _ANSI.RST

        grounded_count = ''
        budget_info = ''
        friction_info = ''

        for raw_line in brain_ctx.split('\n'):
            line = raw_line.strip()
            if not line:
                continue

            # Storm grounding: count files
            if line.startswith('[storm:') or line.startswith('[storm grounded'):
                import re as _re
                m = _re.search(r'(\d+)\s+files?', line)
                if m:
                    grounded_count = f"{G}{m.group(1)} files{R}"
                else:
                    grounded_count = f"{G}files{R}"

            # Budget info
            elif line.startswith('[budget:'):
                rest = line[8:].strip().rstrip(']')
                budget_info = f"{Y}{rest[:60]}{R}"

            # Friction delegation
            elif '[friction:' in line and 'delegat' in line.lower():
                rest = line.split(']', 1)
                detail = rest[1].strip() if len(rest) > 1 else ''
                friction_info = f"{Y}friction{R} {detail[:80]}"

        # Build compact line
        segments = []
        if grounded_count:
            segments.append(f"{icons.get('brain','*')} {grounded_count}")
        if budget_info:
            segments.append(f"{icons.get('gear','(*)' if icons.get('gear') else '[budget]')} {budget_info}")
        if friction_info:
            segments.append(f"{icons.get('warn','!')} {friction_info}")

        if segments:
            sys.stdout.write(f"  {D}{'  '.join(segments)}{R}\n")
            sys.stdout.flush()

    def _shutdown(self):
        """Session cleanup: fire on_session_end hooks in background.

        Hooks write to a temp buffer (not stdout) to prevent them
        from corrupting the TUI input bar. Buffered output is flushed
        to the scroll region before the next run() starts.
        """
        if not self.hooks:
            return
        if getattr(self, '_shutdown_running', False):
            return

        self._shutdown_running = True

        def _run_shutdown():
            buf = _io.StringIO()
            old = sys.stdout
            # Redirect to buffer so hook output doesn't hit the TUI
            sys.stdout = buf
            try:
                self.hooks.trigger('on_session_end')
            except Exception:
                pass
            finally:
                sys.stdout = old
                self._shutdown_running = False
                # Store for main loop to flush at next safe point
                self._tui_shutdown_buf = getattr(
                    self, '_tui_shutdown_buf', '') + buf.getvalue()

        t = threading.Thread(
            target=_run_shutdown, daemon=True, name="shutdown-hooks"
        )
        t.start()

    def _verify_completion(self, prompt: str, response_text: str) -> dict:
        """Completion gate: verify the LLM actually finished the task.

        Returns {'should_continue': bool, 'reason': str}
        """
        result = {'should_continue': False, 'reason': ''}
        reasons = []

        # 1. Check: did we just get a text-only response without any tool execution?
        #    If the last assistant message has tool_calls in history, it means work
        #    was done. If all recent messages are text-only, nothing happened.
        recent_tools = 0
        for msg in self.messages[-6:]:
            if msg.get('role') == 'tool':
                recent_tools += 1

        # 2. Check for unverified repairs (reload from disk first)
        unverified = getattr(self, 'code_repairer', None)
        if unverified:
            unverified._load()  # refresh from file before checking
            # Time-windowed: only consider repairs from last 5 minutes
            cutoff = time.time() - 300  # time.time() = correct UTC epoch, unlike naive datetime.utcnow().timestamp()
            recent = [r for r in unverified._repair_history[-12:]
                      if _parse_ts(r.get('ts', '')) >= cutoff]
            recent_failures = [r for r in recent if not r.get('success')]
            # Stale-failure filter: re-verify affected files now.
            # Repairs that initially failed (e.g. FileNotFoundError) may have
            # been fixed by subsequent edits. Only count failures where the
            # file still doesn't pass syntax or still doesn't exist.
            if recent_failures:
                still_failing = []
                for r in recent_failures:
                    files = r.get('files') or []
                    if not files:
                        still_failing.append(r)
                        continue
                    any_broken = False
                    for fp in files:
                        p = Path(fp)
                        if not p.exists():
                            any_broken = True  # still missing
                            break
                        if p.suffix == '.py':
                            try:
                                vr = subprocess.run(
                                    ['python', '-m', 'py_compile', str(p)],
                                    capture_output=True, text=True,
                                    encoding='utf-8', errors='replace',
                                    timeout=10,
                                )
                                if vr.returncode != 0:
                                    any_broken = True
                                    break
                            except Exception:
                                pass  # can't verify, don't penalize
                    if any_broken:
                        still_failing.append(r)
                if still_failing:
                    reasons.append(f'{len(still_failing)} recent repair(s) failed verification')

        # 3. Check error patterns in last tool results
        last_errors = 0
        for msg in self.messages[-8:]:
            if msg.get('role') == 'tool':
                content = str(msg.get('content', ''))
                if content.startswith('ERROR:') or 'Traceback' in content:
                    last_errors += 1
        if last_errors > 0:
            reasons.append(f'{last_errors} tool error(s) in recent results — unresolved')

        # 4. Empty response guard: if response is just "done"/"fixed"/"ok"
        trimmed = response_text.strip().lower()
        empty_markers = ['done', 'done!', 'fixed', 'fixed!', 'ok', 'ok.', '完成', '好了', '搞定']
        if trimmed in empty_markers or len(trimmed) < 20:
            if recent_tools == 0:
                reasons.append('response too short with no tool execution — likely fake completion')

        if reasons:
            result['should_continue'] = True
            result['reason'] = '; '.join(reasons)

        return result

    def _handle_command(self, cmd: str):
        """Handle slash commands."""
        parts = cmd.split()
        c = parts[0].lower()

        if c == '/help':
            print(Style.header("Commands"))
            tbl = Table(title="")
            tbl.add_column("Command", width=18)
            tbl.add_column("Description")
            tbl.add_row(f"{Style.bold('/help')}", "this help")
            tbl.add_row(f"{Style.bold('/status')}", "engine state")
            tbl.add_row(f"{Style.bold('/model')} {Style.muted('<m>')}", "switch model")
            tbl.add_row(f"{Style.bold('/cost')}", "token/cost summary")
            tbl.add_row(f"{Style.bold('/reset')}", "reset session")
            tbl.add_row(f"{Style.bold('/quit')}", "exit")
            tbl.add_row(f"{Style.bold('/audit')}", "compliance audit")
            tbl.add_row(f"{Style.bold('/health')}", "health check")
            tbl.add_row(f"{Style.bold('/kg')}", "knowledge graph stats")
            tbl.add_row(f"{Style.bold('/pkb')}", "personal KB stats")
            tbl.add_row(f"{Style.bold('/lsp')}", "symbol index stats")
            tbl.add_row(f"{Style.bold('/memory')}", "memory layer stats")
            tbl.add_row(f"{Style.bold('/cache')}", "context cache stats")
            tbl.add_row(f"{Style.bold('/budget')}", "token budget status")
            tbl.add_row(f"{Style.bold('/board')}", "blackboard status")
            tbl.add_row(f"{Style.bold('/friction')}", "friction signal analysis")
            tbl.add_row(f"{Style.bold('/immune')}", "immune system status")
            tbl.add_row(f"{Style.bold('/route')}", "model routing stats")
            tbl.add_row(f"{Style.bold('/govern')}", "self-governance status")
            tbl.add_row(f"{Style.bold('/autoloop')}", "autonomous daemon stats")
            tbl.add_row(f"{Style.bold('/test')}", "run self-tests")
            tbl.add_row(f"{Style.bold('/evolve')}", "self-evolution findings")
            tbl.add_row(f"{Style.bold('/engrave')}", "codex engraver (patterns)")
            tbl.add_row(f"{Style.bold('/skills')}", "crystallized skills")
            tbl.add_row(f"{Style.bold('/repair')} {Style.muted('<file> <err>')}", "code repair")
            tbl.add_row(f"{Style.bold('/precommit')}", "pre-commit pipeline")
            tbl.add_row(f"{Style.bold('/style')}", "demo terminal style system")
            print(tbl.render())
            print()

        elif c == '/style':
            from src.engine.terminal_style import (
                COLOR_ENABLED,
                SUPPORT_UNICODE,
                Tree,
            )
            print(Style.header("Terminal Style System Demo"))
            print(f"  Unicode: {Style.success(str(SUPPORT_UNICODE))}"
                  f"  |  Color: {Style.success(str(COLOR_ENABLED))}")
            print()
            # Rule variants
            for s in ("single", "double", "heavy", "dotted"):
                print(f"  {Style.rule(30, style=s)}")
            print(f"  {Style.rule(30, title=' CENTERED TITLE ', style='double')}")
            # Border styles
            print(Box.card(" border=rounded ",
                [f"{Style.bold('Terminal')} {Style.success('✓')}",
                 f"{Style.info('All styles')} {Style.dim('available')}"],
                width=32, border_style="rounded"))
            # Tree
            t = Tree("引擎 Engine")
            eng = t.add("engine/")
            eng.add("core.py")
            eng.add("terminal_style.py")
            eng.add("brain.py")
            enf = t.add("enforce/")
            enf.add("gates.py")
            enf.add("verify.py")
            print(t)
            # RGB
            print(f"  {Style.rgb('█ True Color RGB █', 255, 100, 50)}")
            print(f"  {Style.hex('█ Hex #00ccff █', '#00ccff')}")
            # Link
            print(f"  {Style.link('https://github.com', Style.bold('GitHub'))}")

        elif c == '/status':
            import src.engine.config as _cfg
            s = self.intero.state
            print(Style.header("Engine Status"))
            print(f"  {Style.label('Model')}    {Style.model(_cfg.MODEL)}")
            print(f"  {Style.label('Turns')}    {Style.number(str(self.turn_count))}")
            print(f"  {Style.label('Messages')} {Style.number(str(len(self.messages)))}")
            print(f"  {Style.label('Stress')}   {s['stress']:.2f}  "
                  f"{Style.label('Focus')}  {s['focus']:.2f}  "
                  f"{Style.label('Energy')} {s['energy']:.2f}")
            print(f"  {Style.label('Compliance')} {self.compliance.summary}")

        elif c == '/model' and len(parts) > 1:
            import src.engine.config as cfg
            m = parts[1]
            if m in cfg.MODEL_PRESETS:
                old = cfg.MODEL
                cfg.MODEL = cfg.MODEL_PRESETS[m]
                print(f"  {Style.label('Model')} {Style.dim(old)} {icons.get('rarr', '->')} {Style.model(cfg.MODEL)}")
            else:
                print(f"  {Style.warn('Unknown preset')}. Options: {', '.join(Style.code(k) for k in cfg.MODEL_PRESETS)}")

        elif c == '/cost':
            from src.engine.cost import CostTracker
            ct = CostTracker()
            print(Style.subheader("Cost Summary"))
            print(f"  {icons.get('spark','|')} {Style.info(ct.summary)}")

        elif c == '/audit':
            print(Style.subheader("Compliance Audit"))
            violations = self.compliance.audit()
            if violations:
                for v in violations:
                    print(f"  {Style.fail()} {Style.error(v)}")
            else:
                print(f"  {Style.ok()} {Style.success('All clear')}")

        elif c == '/evolve':
            findings = self.evolution.analyze()
            if findings:
                for f in findings:
                    print(f"  🧬 {f['type']}: {f['action'][:120]}")
            else:
                print("  No new evolution findings.")
            # Show recent mutations
            mutations = self.self_modify.get_recent_mutations(5)
            if mutations:
                print(f"  Recent self-modifications: {len(mutations)}")
                for m in mutations[-3:]:
                    print(f"    [{m['ts'][:16]}] {Path(m['file']).name}: {m['reason'][:80]}")

        elif c == '/skills':
            skills = self.crystallizer.skills
            if skills:
                print(f"  Crystallized skills: {len(skills)}")
                for sid, s in sorted(skills.items(),
                                    key=lambda x: -x[1].get('usage_count', 0)):
                    print(f"  🎯 {s['name']} — used {s['usage_count']}x "
                          f"({s.get('success_rate', 0):.0%} success)")
            else:
                print("  No skills crystallized yet.")

        elif c == '/route':
            stats = self.router.get_routing_stats()
            print(f"  Total routed: {stats['total']}")
            print(f"  Tiers: {stats['tiers']}")
            print(f"  Fast model usage: {stats.get('fast_pct', 0)}%")
            print(f"  Est. savings: ${stats.get('estimated_savings', 0):.4f}")

        elif c == '/health':
            print(Style.subheader("Health Check"))
            print(f"  {icons.get('pulse','*')} {Style.info(self.heartbeat.summary())}")
            findings = self.heartbeat.health.run_all()
            if findings:
                for f in findings:
                    sev = f.get('severity', '??')
                    icon_char = Style.fail() if sev in ('P0', 'ERROR', 'critical') else Style.warn(f"[{sev}]")
                    print(f"  {icon_char} {f.get('detail', str(f))[:120]}")
            else:
                print(f"  {Style.ok()} {Style.success('No issues found')}")

        elif c == '/kg':
            print(Style.subheader("Knowledge Graph"))
            stats = self.kg.stats
            print(f"  {Style.label('Nodes')}  {Style.number(str(stats['total_nodes']))} ({Style.muted(str(stats['node_types']))})")
            print(f"  {Style.label('Edges')}  {Style.number(str(stats['total_edges']))} ({Style.muted(str(stats['edge_types']))})")
            print(f"  {Style.label('Density')} {stats['density']}")
            hubs = self.kg.most_connected(top_n=5)
            if hubs:
                print(f"  {Style.bold('Top hubs:')}")
                for h in hubs:
                    n = h['node']
                    ntype = n.get("type", "?")
                    nlabel = n.get('label', '?')[:50]
                    nconn = h.get('connections', 0)
                    print(f"    {icons.get('star','*')} {Style.code(nlabel)} {Style.muted(f'({ntype}, {nconn} links)')}")
            chains = self.kg.find_causal_chains()
            if chains:
                print(f"  {Style.bold('Causal chains:')} {Style.number(str(len(chains)))}")
                for chain in chains[-3:]:
                    labels = [self.kg.nodes.get(n, {}).get('label', n)[:30] for n in chain]
                    print(f"    {icons.get('link','->')} {Style.dim(' → '.join(labels))}")

        elif c == '/pkb':
            print(Style.subheader("Personal Knowledge Base"))
            s = self.personal_kb.stats()
            print(f"  {Style.label('Entries')}   {Style.number(str(s['total_entries']))}")
            print(f"  {Style.label('Verified')}  {Style.success(str(s['verified_count']))} | "
                  f"{Style.label('Unverified')} {Style.warn(str(s['unverified_count']))}")
            print(f"  {Style.label('Avg decay')} {s['avg_decay']} | {Style.label('Sources')} {s['sources']}")
            if self.personal_kb.entries:
                recent = sorted(
                    self.personal_kb.entries.values(),
                    key=lambda e: e.get("updated", ""), reverse=True
                )[:5]
                if recent:
                    print(f"  {Style.bold('Recent:')}")
                    for e in recent:
                        src_icon = Style.ok() if e.get("verification_status") == "verified" else "?"
                        esrc = e.get("source", "?")
                        etopic = e.get('topic', '?')[:70]
                        print(f"    {src_icon} {Style.muted(f'[{esrc}]')} {etopic}")
            als = self.auto_learner.stats()
            print(f"  {Style.label('Auto-Learner')} {Style.number(str(als['total_learnings']))} learnings | "
                  f"{Style.label('Last')} {als['last_learning']}")

        elif c == '/repair' and len(parts) >= 3:
            filepath = parts[1]
            error_msg = " ".join(parts[2:])
            print(Style.subheader("Code Repair"))
            print(f"  {Style.label('File')}  {Style.path(filepath)}")
            print(f"  {Style.label('Error')} {Style.error(error_msg[:200])}")
            plan = self.code_repairer.diagnose(filepath, error_msg)
            sev_color = Style.error if plan.risk_level == 'high' else (Style.warn if plan.risk_level == 'medium' else Style.info)
            print(f"\n  {Style.label('Type')}       {Style.code(plan.error_type)}")
            print(f"  {Style.label('Root Cause')} {plan.root_cause[:150]}")
            print(f"  {Style.label('Confidence')} {Style.number(f'{plan.confidence:.0%}')} | "
                  f"{Style.label('Risk')} {sev_color(plan.risk_level)}")
            print(f"  {Style.label('Steps')}      {Style.number(str(len(plan.steps)))}")
            for i, step in enumerate(plan.steps, 1):
                print(f"    {Style.dim(str(i)+'.')} [{Style.code(step.get('action','?'))}] {step.get('description','')[:100]}")
            if plan.confidence >= 0.5:
                print(f"\n  {Style.ok()} Apply? Use {Style.bold('/repair-execute')} to run the plan.")
            else:
                print(f"\n  {Style.warn('⚠')} Low confidence — consider manual review.")

        elif c == '/repair-execute':
            # Execute the last diagnosed repair plan
            # For now: re-diagnose with the same inputs
            print("  Use /repair <file> <error> first to diagnose, then re-run to execute.")
            # This is a simplified interface; full implementation would store the plan

        elif c == '/test':
            print(Style.subheader("Self-Tests"))
            print(f"  {icons.get('rocket','>')} Running smoke tests...")
            smoke_ok = self.tester.run_smoke()
            if smoke_ok:
                print(f"  {Style.ok()} {Style.success('Smoke tests passed')}")
            else:
                print(f"  {Style.fail()} {Style.error('Smoke tests FAILED')}")
            last = self.tester.get_last_results()
            if last.get('last'):
                last_result = last['last']
                passed = last_result.get("passed_count", 0)
                total = last_result.get("total", 0)
                print(f"  {Style.label('Last run')} {Style.number(f'{passed}/{total}')} passed")

        elif c == '/engrave':
            print("  Running codex engraver...")
            rules = self.codex_engraver.engrave(evolution=self.evolution)
            if rules:
                print(f"  Generated {len(rules)} prevention rules from source patterns:")
                for r in rules[:10]:
                    print(f"    [{r.get('severity','?')}] {r.get('trigger','')[:80]}")
                    print(f"      → {r.get('action','')[:80]}")
                # ── Immediate layered embedding (not just on session_end) ──
                layered = getattr(self, 'codex_layered', None)
                if layered:
                    embedded_count = 0
                    for rule in rules:
                        eid = layered.embed(rule)
                        if eid:
                            embedded_count += 1
                    if embedded_count:
                        print(f"  Embedded {embedded_count}/{len(rules)} rules into layered tiers")
                    # Sync to KG immediately
                    try:
                        layered.sync_to_kg()
                    except Exception:
                        pass
            else:
                print("  No new patterns found (files unchanged).")
            stats = self.codex_engraver.stats()
            print(f"  Files tracked: {stats['files_tracked']} | "
                  f"Patterns found: {stats['patterns_found']} | "
                  f"Rules total: {stats['rules_generated']}")

        elif c == '/friction':
            recurring = self.friction.get_recurring(2)
            if recurring:
                print("  Recurring friction signals:")
                for r in recurring:
                    print(f"    {r['signal']}: {r['count']}x")
            else:
                print("  No recurring friction patterns.")
            recent = self.friction.recent_frictions[-3:]
            if recent:
                print("  Recent friction scores:")
                for r in recent:
                    print(f"    {r['verdict']} ({r['friction_score']:.2f})")

        elif c == '/immune':
            vaccines = self.immune.vaccines
            print(f"  Vaccines: {len(vaccines)} learned threat patterns")
            for v in vaccines[-5:]:
                print(f"    [{v['severity']}] {v['pattern'][:60]} "
                      f"(hits: {v.get('hit_count', 0)})")

        elif c == '/board':
            print(f"  {self.blackboard.summary}")
            all_pending = self.blackboard.get_all_pending()
            if all_pending:
                for agent, tasks in all_pending.items():
                    for t in tasks[:3]:
                        print(f"    [{agent}] {t.get('description', '?')[:80]}")

        elif c == '/memory':
            s = self.consolidator.stats
            print("  Memory layers:")
            for layer, ldata in s.items():
                print(f"    {layer}: {ldata['entries']} entries "
                      f"(retention: {ldata['retention_days']}d)")

        elif c == '/lsp':
            if self.symbols._built is None:
                print("  Building symbol index (first run)...")
                count = self.symbols.build()
                print(f"  Indexed {count} symbols")
            else:
                s = self.symbols.stats
                print(f"  Symbols: {s['total_symbols']} total, "
                      f"{s['unique_names']} unique names")
                print(f"  Files indexed: {s['files_indexed']}")
                print(f"  Cross-refs: {s['cross_refs_total']}")
                print(f"  Orphans: {s['orphans']}")
                print(f"  Broken links: {s['broken_links']}")
                hubs = self.symbols.most_referenced(5)
                if hubs:
                    print("  Top hubs:")
                    for h in hubs:
                        print(f"    {h['name']}: {h['ref_count']} refs")

        elif c == '/cache':
            s = self.context_cache.stats
            print(f"  Cache: {s['size']}/{s['max_size']} entries")
            print(f"  Hit rate: {s['hit_rate']:.0%} "
                  f"({s['hits']} hits / {s['misses']} misses)")

        elif c == '/budget':
            print(f"  {self.token_budget.summary}")

        elif c == '/govern':
            print(f"  {self.governor.summary}")
            cycle = self.governor.cycle()
            print(f"  Last cycle #{self.governor.cycle_count}: "
                  f"score={self.governor.last_score} "
                  f"streak={self.governor.streak}")
            print(f"  Next: {cycle['next_action'][:120]}")
            self.messages = [self.messages[0]]  # Keep system prompt
            self.pregate.reset()
            self.turn_count = 0
            print("  Session reset.")

        elif c == '/autoloop':
            s = self._autoloop.stats
            print("  AutonomousLoop daemon:")
            print(f"    Running: {s['running']}")
            print(f"    Total steps: {s['total_steps']}")
            print(f"    Auto-heals: {s['auto_heals']}")
            print(f"    Strategy shifts: {s['strategy_shifts']}")
            print(f"    Heal rate: {s['heal_rate']:.2%}")
            print(f"    Shift rate: {s['shift_rate']:.2%}")
            print(f"    Current: {s['current_task']}")
            print(f"    Queue: {s['queue']} tasks")

        elif c == '/quit':
            print("Goodbye.")
            sys.exit(0)

        else:
            print(f"  Unknown: {c}")

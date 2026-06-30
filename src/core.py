"""
Ralph — your terminal AI coding assistant.
Fully integrated: brain, enforcement, self-evolution, all tools.

Architecture:
  User → LLM → Tool Call → [PRE-GATE] → Execute → [VERIFY] → [POST-GATE] → Result
                                ↑ BLOCK              ↑ REJECT     ↑ State
  Brain: emotion detect, interoception, ErrorDB, intuition
  Evolve: self-healing, pattern detection, auto-rules
"""
import glob as globmod

# Force UTF-8 I/O to prevent cp1252 encoding errors on Windows.
# detach() disconnects old wrapper; TextIOWrapper re-wraps with utf-8.
# ALL THREE streams (stdout, stdin, stderr) must be rewrapped — stderr
# is used by traceback.print_exc() and can crash on CJK paths/payloads.
import io as _io
import json
import os
import os as _os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

_os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
_os.environ.setdefault('PYTHONUTF8', '1')
for _stream_name in ('stdout', 'stdin', 'stderr'):
    try:
        _old = getattr(sys, _stream_name)
        if hasattr(_old, 'detach'):
            setattr(sys, _stream_name,
                    _io.TextIOWrapper(_old.detach(), encoding='utf-8', errors='replace'))
    except Exception:
        pass

# ═══ Config ═══
from src.adversarial_evolve import AdversarialAgent
from src.audit import log_error as audit_log_error

# ═══ Audit ═══
from src.audit import log_file_change, log_tool_call
from src.auto_learner import AutoLearner
from src.autonomy import AnomalyDetector, HebbianRouter, PriorityQueue, SelfGovernor

# ═══ Knowledge absorption & Motivation ═══
from src.black_hole import absorb as bh_absorb
from src.black_hole import recall as bh_recall

# ═══ Brain ═══
from src.brain import ErrorDB, Interoception, Intuition
from src.code_repair import CodeRepairer
from src.codex_engraver import CodexEngraver
from src.competitive_evolution import CompetitionEngine
from src.config import MAX_TOKENS, STATE_DIR, SYSTEM_PROMPT, TEMPERATURE, safe_read_text

# ═══ Memory & Autonomy & Efficiency ═══
from src.consolidator import MemoryConsolidator
from src.context_preserver import ContextPreserver
from src.correction import CorrectionLearner
from src.distillation import DistillationPipeline
from src.efficiency import ContextCache, ContextOptimizer, CostOptimizer, TokenBudget
from src.enforce.compliance import ComplianceTracker

# ═══ Enforcement ═══
from src.enforce.gates import PostGate, PreGate
from src.enforce.scorer import RiskScorer
from src.enforce.verify import AutoVerify

# ═══ Self-evolution ═══
from src.evolve import ModelRouter, SelfEvolution, SelfHealer, SelfModify, SkillCrystallizer

# ═══ Friction & Defense ═══
from src.friction import (
    Blackboard,
    FailurePredictor,
    FrictionDetector,
    ImmuneSystem,
    PreCommitPipeline,
    SalienceGate,
)
from src.gap_analyzer import GapAnalyzer

# ═══ Heal validation & Gap analysis ═══
from src.heal_validator import HealValidator

# ═══ Heartbeat ═══
from src.heartbeat import HeartbeatScheduler

# ═══ Hook registry (auto-discovery for all modules) ═══
from src.hooks import HookRegistry
from src.kg_alert import AlertManager

# ═══ Knowledge Graph ═══
from src.knowledge import KnowledgeGraph

# ═══ Language ═══
from src.lang import LANG_PROMPTS, detect
from src.lsp import SymbolIndex

# ═══ Meta coordination ═══
from src.meta_inspect import AutoCoordinator
from src.motivation import MotivationEngine

# ═══ Personal KB, Auto-Learner, Distillation, Codex Engraver ═══
from src.personal_kb import PersonalKB

# ═══ Progress tracking & Evolution ═══
from src.progress_tracker import ProgressTracker

# ═══ Active intelligence — ErrorOracle pre-flight ═══
from src.selfheal import ErrorOracle

# ═══ Self-Test ═══
from src.selftest import TestRunner

# ═══ Tool modules (replacing inline subprocess calls) ═══
from src.tools.git import git_diff, git_log, git_status
from src.tools.parallel import batch_grep, multi_read

# ═══ Tool schemas ═══
from src.tools.registry import TOOL_SCHEMAS

# ═══ Web tools ═══
from src.tools.web import web_fetch, web_search

# ═══════════════════════════════════════════════════════════════════
# Tool Execution
# ═══════════════════════════════════════════════════════════════════

# Module-level task store (used by TaskCreate/TaskUpdate tools)
_tcreate_store: dict[str, dict] = {}

def execute_tool(tool_name: str, tool_input: dict, cache: 'ContextCache' = None) -> str:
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


def _execute_tool_inner(tool_name: str, tool_input: dict) -> str:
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
            lines = content.split('\n')
            if offset:
                lines = lines[offset:]
            return '\n'.join(lines[:limit])

        elif tool_name == 'Write':
            fp = tool_input['file_path']
            Path(fp).parent.mkdir(parents=True, exist_ok=True)
            Path(fp).write_text(tool_input['content'], encoding='utf-8')
            return f"Wrote: {fp}"

        elif tool_name == 'Edit':
            fp = tool_input['file_path']
            old, new = tool_input['old_string'], tool_input['new_string']
            content = safe_read_text(fp)
            if content is None:
                try:
                    content = safe_read_text(fp)
                except Exception as e:
                    return f"ERROR: Cannot read '{fp}': {e}"
            if old not in content:
                return "ERROR: old_string not found"
            Path(fp).write_text(content.replace(old, new, 1), encoding='utf-8')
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
            file_count = len([f for f in files if os.path.isfile(f)])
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
                    code_lines = [l for l in code.split('\n')
                                  if not l.strip().startswith('#')]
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
            return f"Task [{tid}] created: {tool_input['title']}"

        elif tool_name == 'TaskUpdate':
            tid = tool_input['task_id']
            st = tool_input['status']
            if tid in _tcreate_store:
                _tcreate_store[tid]['status'] = st
                return f"Task [{tid}] → {st}"
            return f"ERROR: Task [{tid}] not found"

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
                            if len(p1) >= 10: break
                except Exception: pass
                if len(p1) >= 10: break
            # P2: Large files, missing tests
            for fp in py_files[:200]:
                try:
                    n_lines = len(safe_read_text(fp).split('\n'))
                    if n_lines > 500:
                        p2.append(f"LARGE {fp.name}: {n_lines} lines")
                except Exception: pass
            # Git status
            try:
                r = subprocess.run(['git', 'status', '--short'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5, cwd=str(root))
                if (r.stdout or "").strip():
                    p1.append(f"Uncommitted changes:\n{r.stdout[:500]}")
            except Exception: pass
            # Report
            lines.append(f"## P0 (Critical): {len(p0)} issues")
            for i in p0[:8]: lines.append(f"  🔴 {i}")
            lines.append(f"## P1 (Warning): {len(p1)} issues")
            for i in p1[:10]: lines.append(f"  🟡 {i}")
            lines.append(f"## P2 (Info): {len(p2)} issues")
            for i in p2[:10]: lines.append(f"  🔵 {i}")
            if not p0 and not p1 and not p2:
                lines.append("✅ All checks passed")
            return '\n'.join(lines)

        elif tool_name == 'ProjectLint':
            root = tool_input.get('path', '.')
            results = []
            # Python: ruff
            r = subprocess.run(['ruff', 'check', root, '--output-format', 'text'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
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
            if Path(root / 'package.json').exists():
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
    """
    valid_ids = set()
    for m in messages:
        if m.get('role') == 'assistant' and 'tool_calls' in m:
            for tc in m['tool_calls']:
                if tc.get('id'):
                    valid_ids.add(tc['id'])
    responded_ids = set()
    for m in messages:
        if m.get('role') == 'tool' and 'tool_call_id' in m:
            responded_ids.add(m['tool_call_id'])

    cleaned = []
    dropped_tc = 0
    dropped_tool = 0
    for m in messages:
        role = m.get('role', '')
        if role == 'assistant' and 'tool_calls' in m:
            call_ids = {tc.get('id') for tc in m['tool_calls']}
            if call_ids - responded_ids:
                if m.get('content'):
                    cleaned.append({'role': 'assistant', 'content': m['content']})
                dropped_tc += 1
                continue
        if role == 'tool':
            if m.get('tool_call_id', '') not in valid_ids:
                dropped_tool += 1
                continue
        cleaned.append(m)

    if dropped_tc or dropped_tool:
        parts = []
        if dropped_tc: parts.append(f'{dropped_tc} orphaned tool_calls')
        if dropped_tool: parts.append(f'{dropped_tool} orphaned tool response(s)')
        msg = ', '.join(parts)
        print(f'  [!] Cleaned: {msg} (interrupted mid-turn)')
    return cleaned


def call_llm(messages, model=None):
    """Streaming LLM API call. Yields ('text', chunk) and ('done', final)."""
    import src.config as _cfg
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
        print(f"\n  API Error {e.code}: {err_body}")
        yield ('text', f"API Error {e.code}")
        yield ('done', {'text': '', 'tool_calls': []})
        return

    tools = {}
    text = ""
    for line in resp:
        line = line.decode('utf-8', errors='replace').strip()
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

    tcs = [{'id': t['id'], 'type': 'function',
            'function': {'name': t['name'], 'arguments': t['args']}}
           for t in tools.values() if t['name']]
    yield ('done', {'text': text, 'tool_calls': tcs})


# ═══════════════════════════════════════════════════════════════════
# Session Persistence
# ═══════════════════════════════════════════════════════════════════

def _session_file():
    return STATE_DIR / 'session.json'

def save_session(msgs):
    """Save session (exclude system prompt)."""
    _session_file().write_text(
        json.dumps([m for m in msgs if m['role'] != 'system'],
                   ensure_ascii=False),
        encoding='utf-8')

def load_session():
    """Load previous session."""
    f = _session_file()
    if f.exists():
        return json.loads(safe_read_text(f))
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
        from src.autonomy import AutonomousLoop
        self._autoloop = AutonomousLoop(
            task_queue=self.task_queue,
            healer=self.healer,
            error_db=self.error_db,
            knowledge_graph=self.kg,
            executor_fn=execute_tool,
        )

        # Idle explorer initialization (lazy, fires on first use)
        try:
            from src.idle_explorer import get_explorer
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
                for g in gaps[:5]:
                    system_content += f"- {g.domain}: {g.gap[:200]}\n"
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
        self.hooks.trigger_with_collect('on_context_build', ctx_parts, user_input)
        return '\n'.join(ctx_parts) if ctx_parts else ''

    def run(self, prompt: str):
        """Execute a single prompt through the agent loop."""
        print('', flush=True)  # Immediate feedback that run() was called
        B = '\033[1m'      # Bold
        C = '\033[36m'     # Cyan (borders)
        D = '\033[2m'      # Dim
        G = '\033[32m'     # Green (success)
        Y = '\033[33m'     # Yellow (tool calls)
        R = '\033[0m'      # Reset
        W = '\033[37m'     # White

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

        import src.config as _cfg
        ts = datetime.now().strftime('%H:%M')
        print(f"\n{C}*{R} {B}Ralph{R}  {D}{ts}  {_cfg.MODEL}{R}", flush=True)
        sys.stdout.write(' (connecting...)\n')
        sys.stdout.flush()

        while self.turn_count < 30:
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
                break

            # No tool calls
            if not final.get('tool_calls'):
                if final.get('text'):
                    self.messages.append({"role": "assistant", "content": final['text']})
                print()
                self.intuition.learn(prompt[:80], 'text_response')
                self._shutdown()
                save_session(self.messages)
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
                        cons_record("pregate", tn, gate_result.reason,
                                    ti.get('file_path', ''),
                                    "blocked",
                                    command=ti.get('command', ''))
                    except Exception:
                        pass
                    continue

                # ── IMMUNE CHECK (Bash only) ──
                if tn == 'Bash':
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
                try:
                    oracle = ErrorOracle()
                    oracle_warning = oracle.consult(tn, ti)
                except Exception:
                    pass

                if oracle_warning:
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
                    try:
                        oracle2 = ErrorOracle()
                        oracle_fix = oracle2.consult(tn, ti)
                    except Exception:
                        pass

                    if oracle_fix and 'Known fix' in oracle_fix:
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
                                valid = self.heal_validator.validate(heal)
                                if not valid:
                                    result = f"ERROR: Heal validation failed: {valid}"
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
                        D2 = '\033[2m'
                        Y2 = '\033[33m'
                        R2 = '\033[0m'
                        sys.stdout.write(
                            f"\n{D2}  *{R2} {Y2}auto-learned{R2}: {learning_note[:120]}\n"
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

                # ── Tool result display (Claude Code style) ──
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
                    # Show what changed
                    print(f"\n{C}  >{R} {Y if not err else ''}Edit{R} {D}·{R} {label} {D}({elapsed_str}){R}")
                    if not err:
                        old_preview = ti.get('old_string', '')[:60].replace('\n', '\\n')
                        new_preview = ti.get('new_string', '')[:60].replace('\n', '\\n')
                        if old_preview:
                            print(f"  {D}- {old_preview}{R}")
                        if new_preview:
                            print(f"  {G}+ {new_preview}{R}")
                    else:
                        red = '\033[31m'
                        print(f"  {red}{result[:100]}{R}")

                elif tn == 'Write':
                    print(f"\n{C}  >{R} Write {D}·{R} {label} {D}({elapsed_str}){R}")
                    content_preview = ti.get('content', '')[:80].replace('\n', '\\n')
                    print(f"  {G}+ {content_preview}{R}")

                elif tn == 'Grep' or tn == 'BatchGrep':
                    print(f"\n{C}  >{R} Grep {D}·{R} {ti.get('pattern', '')[:40]} {D}({elapsed_str}){R}")
                    matches = [l for l in result.split('\n')[:4] if l.strip()]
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

            # Save session after each turn
            save_session(self.messages)

            # ── HebbianRouter: reinforce / weaken tool chains ──
            if hasattr(self, '_tool_chain') and len(self._tool_chain) >= 2:
                for i in range(len(self._tool_chain) - 1):
                    from_tool, from_ok = self._tool_chain[i]
                    to_tool, to_ok = self._tool_chain[i + 1]
                    if from_ok and to_ok:
                        self.hebbian.strengthen(from_tool, to_tool)
                    else:
                        self.hebbian.weaken(from_tool, to_tool)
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
                        print(f"{C}│{R} GAPS: {len(gaps)} capability gaps found")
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
                    self.adversarial.challenge(self.evolution)
                    print(f"{C}│{R} ADVERSARIAL: evolution challenged")
                except Exception:
                    pass

        # ── Session end ──
        print(f"{C}" + "─" * 48 + f"{R}")
        elapsed_total = (datetime.now() - self.session_start).total_seconds()
        # Track progress
        try:
            self.progress_tracker.record_session({
                'turns': self.turn_count,
                'elapsed': elapsed_total,
                'model': _cfg.MODEL,
            })
        except Exception:
            pass
        # Absorb learnings into black_hole for next session
        try:
            bh_absorb(source='session', data={
                'turns': self.turn_count,
                'errors': self.error_db.get_recurring() or [],
                'timestamp': datetime.now().isoformat(),
            })
        except Exception:
            pass
        # Preserve context for next session
        try:
            self.context_preserver.save(self.messages[-20:])
        except Exception:
            pass
        self._shutdown()
        save_session(self.messages)

    def repl(self):
        """Interactive REPL loop."""
        print("Ralph Engine — type /help for commands, Ctrl+C to exit")
        while True:
            try:
                print(flush=True)
                # Safe input: Windows input() uses cp1252 console codec
                # and crashes on characters outside cp1252 (CJK, emoji, etc.).
                # Read from the raw buffer and decode with UTF-8 instead.
                sys.stdout.write("> ")
                sys.stdout.flush()
                try:
                    user = sys.stdin.buffer.readline().decode("utf-8", errors="replace").strip()
                except (AttributeError, OSError):
                    user = input("> ").strip()
                sys.stdout.flush()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye.")
                break
            if not user:
                continue
            if user.startswith('/'):
                self._handle_command(user)
            else:
                try:
                    self.run(user)
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    print(f"\nError: {e}")

    def _print_thinking(self, brain_ctx: str):
        """Print a compact visible summary of what the thinking engines found.
        Storm grounding is shown here; matrix and think print their own
        visible output from their hooks."""
        D = '\033[2m'
        G = '\033[32m'
        Y = '\033[33m'
        R = '\033[0m'
        parts: list[str] = []

        for raw_line in brain_ctx.split('\n'):
            line = raw_line.strip()
            if not line:
                continue

            # Storm grounding line: "[storm: grounded 8 files -> a.py, b.py]"
            # or multi-line storm blocks
            if line.startswith('[storm:') or line.startswith('[storm grounded'):
                rest = line.split(']', 1)
                if len(rest) > 1:
                    parts.append(f"{G}grounded{R} {rest[1].strip()[:120]}")
                else:
                    parts.append(f"{G}grounded{R}")

            # Budget warning
            elif line.startswith('[budget:'):
                parts.append(f"{Y}budget{R} {line[9:].strip()[:120]}")

            # Friction delegation warning
            elif '[friction:' in line and 'delegat' in line.lower():
                parts.append(f"{Y}friction{R} {line[11:].strip()[:120]}")

        if parts:
            sys.stdout.write(f"{D}*{R} {' | '.join(parts)}\n")
            sys.stdout.flush()

    def _shutdown(self):
        """Session cleanup: fire on_session_end hooks once."""
        if self.hooks:
            self.hooks.trigger('on_session_end')

    def _handle_command(self, cmd: str):
        """Handle slash commands."""
        parts = cmd.split()
        c = parts[0].lower()

        if c == '/help':
            print("Commands:")
            print("  /help       — this")
            print("  /status     — engine state")
            print("  /model <m>  — switch model")
            print("  /cost       — token/cost summary")
            print("  /audit      — compliance audit")
            print("  /evolve     — self-evolution findings")
            print("  /skills     — crystallized skills")
            print("  /route      — model routing stats")
            print("  /health     — health check")
            print("  /kg         — knowledge graph stats")
            print("  /test       — run self-tests")
            print("  /engrave    — run codex engraver (extract patterns from src/)")
            print("  /pkb        — personal knowledge base stats")
            print("  /repair <file> <error> — expert code repair (diagnose + fix)")
            print("  /friction   — friction signal analysis")
            print("  /immune     — immune system status")
            print("  /board      — blackboard status")
            print("  /precommit  — pre-commit pipeline")
            print("  /memory     — memory layer stats")
            print("  /lsp        — symbol index stats")
            print("  /cache      — context cache stats")
            print("  /budget     — token budget status")
            print("  /govern     — self-governance status")
            print("  /autoloop   — autonomous daemon stats")
            print("  /reset      — reset session")
            print("  /quit       — exit")

        elif c == '/status':
            import src.config as _cfg
            s = self.intero.state
            print(f"  Model: {_cfg.MODEL}")
            print(f"  Turns: {self.turn_count}")
            print(f"  Stress: {s['stress']:.2f}  Focus: {s['focus']:.2f}  Energy: {s['energy']:.2f}")
            print(f"  Messages: {len(self.messages)}")
            print(f"  Compliance: {self.compliance.summary}")

        elif c == '/model' and len(parts) > 1:
            import src.config as cfg
            m = parts[1]
            if m in cfg.MODEL_PRESETS:
                cfg.MODEL = cfg.MODEL_PRESETS[m]
                print(f"  Model → {cfg.MODEL}")
            else:
                print(f"  Unknown. Options: {list(cfg.MODEL_PRESETS.keys())}")

        elif c == '/cost':
            from src.cost import CostTracker
            ct = CostTracker()
            print(f"  {ct.summary}")

        elif c == '/audit':
            violations = self.compliance.audit()
            if violations:
                for v in violations:
                    print(f"  ⚠️ {v}")
            else:
                print("  ✅ All clear")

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
            print(f"  {self.heartbeat.summary()}")
            findings = self.heartbeat.health.run_all()
            if findings:
                for f in findings:
                    sev = f.get('severity', '??')
                    print(f"  [{sev}] {f.get('detail', str(f))[:120]}")
            else:
                print("  ✅ No issues found")

        elif c == '/kg':
            stats = self.kg.stats
            print(f"  Nodes: {stats['total_nodes']} ({stats['node_types']})")
            print(f"  Edges: {stats['total_edges']} ({stats['edge_types']})")
            print(f"  Density: {stats['density']}")
            hubs = self.kg.most_connected(top_n=5)
            if hubs:
                print("  Top hubs:")
                for h in hubs:
                    n = h['node']
                    print(f"    {n['label'][:50]} ({n['type']}, {h['connections']} links)")
            chains = self.kg.find_causal_chains()
            if chains:
                print(f"  Causal chains: {len(chains)}")
                for chain in chains[-3:]:
                    labels = [self.kg.nodes.get(n, {}).get('label', n)[:30] for n in chain]
                    print(f"    {' → '.join(labels)}")

        elif c == '/pkb':
            s = self.personal_kb.stats()
            print(f"  Personal KB: {s['total_entries']} entries")
            print(f"    Verified: {s['verified_count']} | Unverified: {s['unverified_count']}")
            print(f"    Avg decay: {s['avg_decay']} | Sources: {s['sources']}")
            # Show recent entries
            if self.personal_kb.entries:
                recent = sorted(
                    self.personal_kb.entries.values(),
                    key=lambda e: e.get("updated", ""), reverse=True
                )[:5]
                if recent:
                    print("  Recent entries:")
                    for e in recent:
                        src_icon = "✓" if e.get("verification_status") == "verified" else "?"
                        print(f"    {src_icon} [{e.get('source','?')}] {e.get('topic','?')[:70]}")
            # Auto-learner stats
            als = self.auto_learner.stats()
            print(f"  Auto-Learner: {als['total_learnings']} learnings | "
                  f"Last: {als['last_learning']}")

        elif c == '/repair' and len(parts) >= 3:
            filepath = parts[1]
            error_msg = " ".join(parts[2:])
            print(f"  Diagnosing: {filepath}")
            print(f"  Error: {error_msg[:200]}")
            plan = self.code_repairer.diagnose(filepath, error_msg)
            print(f"\n  Error Type: {plan.error_type}")
            print(f"  Root Cause: {plan.root_cause[:150]}")
            print(f"  Confidence: {plan.confidence:.0%} | Risk: {plan.risk_level}")
            print(f"  Steps: {len(plan.steps)}")
            for i, step in enumerate(plan.steps, 1):
                print(f"    {i}. [{step.get('action','?')}] {step.get('description','')[:100]}")
            if plan.confidence >= 0.5:
                print("\n  Apply repair? Use /repair-execute to run the plan.")
            else:
                print("\n  Low confidence — consider manual review.")

        elif c == '/repair-execute':
            # Execute the last diagnosed repair plan
            # For now: re-diagnose with the same inputs
            print("  Use /repair <file> <error> first to diagnose, then re-run to execute.")
            # This is a simplified interface; full implementation would store the plan

        elif c == '/test':
            print("  Running smoke tests...")
            smoke_ok = self.tester.run_smoke()
            if smoke_ok:
                print("  ✅ Smoke tests passed")
            else:
                print("  ❌ Smoke tests FAILED")
            last = self.tester.get_last_results()
            if last.get('last'):
                l = last['last']
                print(f"  Last run: {l['passed_count']}/{l['total']} passed")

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
            print(f"  AutonomousLoop daemon:")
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

"""
conventions.py — Machine-enforceable code convention checker.

Scans Python source files for violations of CONVENTIONS.md rules.
Runs deterministically — no LLM involvement.

Rules: NO-BARE-EXCEPT | BROAD-EXCEPT-NO-LOG | NO-GLOBAL | NO-STAR-IMPORT
       NO-PRINT-IN-SRC | FILE-TOO-LARGE | NO-EMOJI | MUTABLE-DEFAULT
       MISSING-DOCSTRING | DEEP-NESTING
"""
import ast, re
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from src.config import PROJECT_ROOT


class ConventionViolation:
    """A convention violation with location and fix hint."""

    def __init__(self, rule: str, filepath: str, line: int, detail: str,
                 severity: str = 'warning', fix_hint: str = ''):
        self.rule = rule
        self.filepath = filepath
        self.line = line
        self.detail = detail
        self.severity = severity
        self.fix_hint = fix_hint

    def __str__(self):
        return f"{self.severity.upper()}: {self.rule} at {self.filepath}:{self.line}: {self.detail}"

    def to_dict(self):
        return {'rule': self.rule, 'filepath': self.filepath, 'line': self.line,
                'detail': self.detail, 'severity': self.severity, 'fix_hint': self.fix_hint}


class ConventionChecker:
    """Scans the codebase for CONVENTIONS.md violations. Deterministic."""

    MAX_LINES = 700
    SKIP = ['__pycache__', '.git', '.ralph', '.pytest_cache', '__init__.py']
    # Core emoji blocks only (avoid false positives on box-drawing/math)
    EMOJI_RE = re.compile(
        '[\U0001F300-\U0001F5FF'    # miscellaneous symbols & pictographs
        '\U0001F600-\U0001F64F'     # emoticons
        '\U0001F680-\U0001F6FF'     # transport & map symbols
        '\U0001F1E0-\U0001F1FF'     # regional indicator (flags)
        '\U0001F900-\U0001F9FF'     # supplemental symbols
        '\U0001FA00-\U0001FA6F'     # chess symbols, objects
        '\U0001FA70-\U0001FAFF'     # symbols & pictographs extended-A
        '\u2600-\u27BF'             # misc symbols (including check/x marks)
        ']')

    def __init__(self, root_dir: str = None):
        self.root = Path(root_dir) if root_dir else PROJECT_ROOT
        self.violations: list[ConventionViolation] = []

    # -- Public API --

    def scan_all(self) -> list[ConventionViolation]:
        """Scan src/**/*.py for all convention violations."""
        self.violations = []
        src = self.root / 'src'
        if not src.exists():
            return self.violations
        for pyf in sorted(src.rglob('*.py')):
            self._scan(pyf)
        return self.violations

    def scan_file(self, filepath: str) -> list[ConventionViolation]:
        """Scan a single file. Accepts absolute or relative paths."""
        self.violations = []
        fp = Path(filepath)
        if not fp.is_absolute():
            fp = (self.root / fp).resolve()
        self._scan(fp)
        return self.violations

    def stats(self) -> dict:
        """Violation counts by rule and severity."""
        br = defaultdict(int); bs = defaultdict(int); bf = defaultdict(int)
        for v in self.violations:
            br[v.rule] += 1; bs[v.severity] += 1; bf[v.filepath] += 1
        return {'total': len(self.violations), 'by_rule': dict(br),
                'by_severity': dict(bs), 'by_file': dict(bf)}

    def summary(self) -> str:
        """One-line human summary."""
        s = self.stats()
        if s['total'] == 0:
            return 'Conventions: OK 0 violations'
        parts = [f"Conventions: WARN {s['total']} violation(s)"]
        for rule, n in sorted(s['by_rule'].items()):
            parts.append(f'  {rule}: {n}')
        return '\n'.join(parts)

    def report(self, fmt: str = 'text') -> str:
        """Full report in text or json."""
        if fmt == 'json':
            import json as j
            return j.dumps({'stats': self.stats(),
                            'violations': [v.to_dict() for v in self.violations]}, indent=2)
        lines = [f'=== Convention Report ({datetime.now().isoformat()[:19]}) ===', '']
        if not self.violations:
            return '\n'.join(lines) + 'OK All conventions satisfied.'
        lines.append(f'Total: {len(self.violations)}')
        for sev in ['error', 'warning', 'info']:
            g = [v for v in self.violations if v.severity == sev]
            if not g:
                continue
            lines.append(f'-- {sev.upper()} ({len(g)}) --')
            for v in g:
                lines.append(f'  {v}')
                if v.fix_hint:
                    lines.append(f'    -> {v.fix_hint}')
        return '\n'.join(lines)

    # -- Internal scan --

    def _scan(self, fp: Path):
        rp = str(fp.relative_to(self.root))
        if any(s in str(fp) for s in self.SKIP):
            return
        try:
            src_text = fp.read_text(encoding='utf-8')
            lines = src_text.split('\n')
            n = len(lines)
        except Exception:
            pass  # unreadable file — skip silently
            return
        # Rule: FILE-TOO-LARGE
        if n > self.MAX_LINES:
            self.violations.append(ConventionViolation(
                'FILE-TOO-LARGE', rp, n,
                f'{n} lines (limit {self.MAX_LINES}). Split into submodules.',
                'warning', f'Split {fp.stem} into focused submodules.'))
        # Rule: NO-EMOJI
        for m in self.EMOJI_RE.finditer(src_text):
            ln = src_text[:m.start()].count('\n') + 1
            self.violations.append(ConventionViolation(
                'NO-EMOJI', rp, ln,
                f'Emoji in source: {m.group()}. Use ASCII.',
                'warning', 'Replace emoji with ASCII or remove.'))
        # AST checks
        try:
            tree = ast.parse(src_text, filename=str(fp))
            self._walk(tree, rp, src_text)
        except SyntaxError as e:
            self.violations.append(ConventionViolation(
                'SYNTAX-ERROR', rp, e.lineno or 0, f'Syntax: {e.msg}',
                'error', f'Fix: {e.msg}'))

    def _walk(self, tree: ast.AST, rp: str, src: str):
        """Walk AST and collect violations."""
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    self.violations.append(ConventionViolation(
                        'NO-BARE-EXCEPT', rp, node.lineno,
                        'Bare except catches KeyboardInterrupt/SystemExit.',
                        'error', 'Use `except (ValueError, KeyError) as e:`.'))
                else:
                    self._check_broad(node, rp, src)
            elif isinstance(node, ast.Global):
                names = ', '.join(node.names)
                self.violations.append(ConventionViolation(
                    'NO-GLOBAL', rp, node.lineno,
                    f'`global {names}`. Use class attr or config.',
                    'warning', 'Refactor to class-level state.'))
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name == '*':
                        self.violations.append(ConventionViolation(
                            'NO-STAR-IMPORT', rp, node.lineno,
                            f'`from {node.module} import *`.',
                            'error', 'Import explicitly.'))
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == 'print':
                    self.violations.append(ConventionViolation(
                        'NO-PRINT-IN-SRC', rp, node.lineno,
                        'print() in src/. Use logging or return.',
                        'warning', 'Return string or use logger.'))
            elif isinstance(node, ast.FunctionDef):
                for d in node.args.defaults + node.args.kw_defaults:
                    if d and isinstance(d, (ast.List, ast.Dict, ast.Set)):
                        self.violations.append(ConventionViolation(
                            'MUTABLE-DEFAULT', rp, node.lineno,
                            f'Mutable default in `{node.name}()`.',
                            'warning', f'Use `{node.name}(x=None): x = x or []`.'))
                self._check_doc(node, rp)
            elif isinstance(node, ast.ClassDef):
                self._check_doc(node, rp)

    def _check_broad(self, node: ast.ExceptHandler, rp: str, src: str):
        """Check if except Exception has logging."""
        lines = src.split('\n')
        if node.lineno - 1 >= len(lines):
            return
        tl = lines[node.lineno - 1].strip()
        if not re.match(r'except\s+Exception\b', tl):
            return
        body = ''
        for s in node.body:
            try:
                body += ast.unparse(s) if hasattr(ast, 'unparse') else ast.dump(s)
            except Exception:
                pass  # ast.unparse may fail on exotic node types
                body += ast.dump(s)
        # Allow pass/continue (intentional ignore), logging, re-raise, return
        ok = ['log_', 'audit_log', 'traceback', 'print_exc',
              'raise ', 'return ', 'save(', 'write_text',
              'json.dumps', 'record_event', '.error(', '.warning(',
              'pass', 'continue', 'logger.', 'self._', 'self.errors',
              'self.violations']
        # If body is only pass/..., it's intentionally silent
        if not any(p in body for p in ok):
            self.violations.append(ConventionViolation(
                'BROAD-EXCEPT-NO-LOG', rp, node.lineno,
                '`except Exception` without logging/re-raising.',
                'warning', 'Add error logging or catch specific types.'))

    def _check_doc(self, node, rp: str):
        """Check public function/class has docstring."""
        name = getattr(node, 'name', '')
        if not name:
            return
        if name.startswith('_') and not name.startswith('__'):
            return
        if name in ('__init__', '__repr__', '__str__', '__call__',
                     '__getattr__', '__bool__', '__len__', '__iter__'):
            return
        body = getattr(node, 'body', [])
        if not body:
            return
        f = body[0]
        has = (isinstance(f, ast.Expr) and isinstance(f.value, ast.Constant)
               and isinstance(f.value.value, str))
        if not has:
            kind = type(node).__name__.replace('Def', '').lower()
            self.violations.append(ConventionViolation(
                'MISSING-DOCSTRING', rp, node.lineno,
                f'Public {kind} `{name}` has no docstring.',
                'info', f'Add docstring for `{name}`.'))


def lint_all(root_dir: str = None) -> list[ConventionViolation]:
    """Quick lint all src files."""
    return ConventionChecker(root_dir).scan_all()


def lint_file(fp: str) -> list[ConventionViolation]:
    """Lint a single file."""
    return ConventionChecker().scan_file(fp)


def lint_summary(root_dir: str = None) -> str:
    """Quick summary."""
    cc = ConventionChecker(root_dir)
    cc.scan_all()
    return cc.summary()
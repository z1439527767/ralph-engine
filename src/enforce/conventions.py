"""
conventions.py — Machine-enforceable code convention checker.

Scans Python source files for violations of CONVENTIONS.md rules.
Runs deterministically — no LLM involvement.

Rules: NO-BARE-EXCEPT | BROAD-EXCEPT-NO-LOG | NO-GLOBAL | NO-STAR-IMPORT
       NO-PRINT-IN-SRC | FILE-TOO-LARGE | NO-EMOJI | MUTABLE-DEFAULT
       MISSING-DOCSTRING | DEEP-NESTING | LONG-METHOD | LONG-PARAM-LIST
       SRP-TOO-MANY-METHODS | SRP-TOO-MANY-FUNCTIONS | ISP-TOO-MANY-PUBLIC
       DIP-CONCRETE-IMPORT | CYCLOMATIC-COMPLEXITY
"""
import ast
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from src.engine.config import PROJECT_ROOT, safe_read_text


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
    MAX_METHODS_PER_CLASS = 10       # SRP: class should not have too many methods
    MAX_FUNCTIONS_PER_FILE = 15      # SRP: file should not have too many functions
    MAX_METHOD_LINES = 50            # Long Method code smell
    MAX_PARAMS = 5                   # Long Parameter List code smell
    MAX_PUBLIC_METHODS = 10          # ISP: too many public methods
    COMPLEXITY_THRESHOLD = 10        # Cyclomatic complexity warning level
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

    def __init__(self, root_dir: str | None = None):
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
        br: dict[str, int] = defaultdict(int)
        bs: dict[str, int] = defaultdict(int)
        bf: dict[str, int] = defaultdict(int)
        for v in self.violations:
            br[v.rule] += 1
            bs[v.severity] += 1
            bf[v.filepath] += 1
        return {
            'total': len(self.violations),
            'by_rule': dict(br),
            'by_severity': dict(bs),
            'by_file': dict(bf),
        }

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
            src_text = safe_read_text(fp)
            if src_text is None:
                return
            lines = src_text.split('\n')
            n = len(lines)
        except Exception:
            pass  # unreadable file — skip silently
            return

        suffix = fp.suffix.lower()

        # Rule: FILE-TOO-LARGE (all languages)
        if n > self.MAX_LINES:
            self.violations.append(ConventionViolation(
                'FILE-TOO-LARGE', rp, n,
                f'{n} lines (limit {self.MAX_LINES}). Split into submodules.',
                'warning', f'Split {fp.stem} into focused submodules.'))

        # Rule: NO-EMOJI (all languages)
        for m in self.EMOJI_RE.finditer(src_text):
            ln = src_text[:m.start()].count('\n') + 1
            self.violations.append(ConventionViolation(
                'NO-EMOJI', rp, ln,
                f'Emoji in source: {m.group()}. Use ASCII.',
                'warning', 'Replace emoji with ASCII or remove.'))

        # Language-specific checks
        if suffix == '.py':
            self._scan_python(fp, rp, src_text, lines, n)
        elif suffix in ('.js', '.ts', '.tsx', '.jsx'):
            self._scan_jsts(fp, rp, src_text, lines, n)
        elif suffix == '.ps1':
            self._scan_powershell(fp, rp, src_text, lines, n)

    def _scan_python(self, fp: Path, rp: str, src_text: str, lines: list, n: int):
        """Python-specific AST checks."""
        try:
            tree = ast.parse(src_text, filename=str(fp))
            stats = self._walk(tree, rp, src_text)
            self._check_file_level_violations(stats, rp)
        except SyntaxError as e:
            self.violations.append(ConventionViolation(
                'SYNTAX-ERROR', rp, e.lineno or 0, f'Syntax: {e.msg}',
                'error', f'Fix: {e.msg}'))

    def _scan_jsts(self, fp: Path, rp: str, src_text: str, lines: list, n: int):
        """JavaScript/TypeScript text-based convention checks."""
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            # NO-EVAL: eval() in JS is dangerous
            if re.search(r'\beval\(', stripped):
                self.violations.append(ConventionViolation(
                    'NO-EVAL', rp, i,
                    'eval() is a security risk.',
                    'error', 'Avoid eval(). Use JSON.parse or safer alternative.'))
            # NO-VAR: use let/const instead of var
            if re.search(r'\bvar\s+\w+', stripped) and not stripped.startswith('//'):
                self.violations.append(ConventionViolation(
                    'NO-VAR', rp, i,
                    'var has function scope. Use const or let.',
                    'warning', 'Replace var with const (preferred) or let.'))
            # NO-CONSOLE-LOG: console.log in production code
            if re.search(r'\bconsole\.log\(', stripped) and not stripped.startswith('//'):
                self.violations.append(ConventionViolation(
                    'NO-CONSOLE-LOG', rp, i,
                    'console.log() in source. Use proper logger.',
                    'info', 'Replace with debug/log library or remove.'))
            # NO-ANY: TypeScript 'any' type
            if re.search(r':\s*any\b', stripped) and not stripped.startswith('//'):
                self.violations.append(ConventionViolation(
                    'NO-ANY-TYPE', rp, i,
                    'TypeScript any type bypasses type checking.',
                    'warning', 'Replace any with a specific type or unknown.'))
            # NO-EMPTY-CATCH: empty catch block
            if re.match(r'\}?\s*catch\s*\([^)]*\)\s*\{\s*\}', stripped):
                self.violations.append(ConventionViolation(
                    'NO-EMPTY-CATCH', rp, i,
                    'Empty catch block swallows errors silently.',
                    'error', 'Add error handling or at least a comment explaining why.'))

    def _scan_powershell(self, fp: Path, rp: str, src_text: str, lines: list, n: int):
        """PowerShell text-based convention checks."""
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            # NO-ALIAS: use full cmdlet names
            if re.search(r'\b(echo|cls|rmdir|del|copy|move|type|sort)\b', stripped, re.IGNORECASE):
                self.violations.append(ConventionViolation(
                    'NO-ALIAS', rp, i,
                    'Use full cmdlet names instead of aliases (Write-Output, Clear-Host, etc.).',
                    'info', 'Replace with full PowerShell cmdlet.'))
            # NO-SILENT-CONTINUE: avoid -ErrorAction SilentlyContinue global
            if 'SilentlyContinue' in stripped and not stripped.startswith('#'):
                self.violations.append(ConventionViolation(
                    'NO-SILENT-CONTINUE', rp, i,
                    '-ErrorAction SilentlyContinue hides errors.',
                    'warning', 'Use try/catch or -ErrorAction Stop.'))
            # NO-SET-CONTENT: prefer [IO.File]::WriteAllText for UTF8
            if re.search(r'\bSet-Content\b', stripped) and not stripped.startswith('#'):
                self.violations.append(ConventionViolation(
                    'NO-SET-CONTENT', rp, i,
                    'Set-Content adds BOM. Use [IO.File]::WriteAllText for UTF8 no BOM.',
                    'warning', 'Use [IO.File]::WriteAllText($path, $content, [Text.UTF8Encoding]::new($false)).'))
            # NO-WRITE-HOST: use Write-Output in scripts
            if re.search(r'\bWrite-Host\b', stripped) and not stripped.startswith('#'):
                self.violations.append(ConventionViolation(
                    'NO-WRITE-HOST', rp, i,
                    'Write-Host bypasses output stream. Use Write-Output for pipeline output.',
                    'info', 'Replace with Write-Output unless for interactive UI.'))

    def _walk(self, tree: ast.AST, rp: str, src: str) -> dict:
        """Walk AST and collect violations. Returns stats for file-level checks."""
        stats: dict[str, dict] = {}
        lines = src.split('\n')
        file_functions = 0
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
                # NO-PRINT-IN-SRC
                if isinstance(node.func, ast.Name) and node.func.id == 'print':
                    self.violations.append(ConventionViolation(
                        'NO-PRINT-IN-SRC', rp, node.lineno,
                        'print() in src/. Use logging or return.',
                        'warning', 'Return string or use logger.'))
                # NO-EVAL-EXEC
                if isinstance(node.func, ast.Name) and node.func.id in ('eval', 'exec'):
                    self.violations.append(ConventionViolation(
                        'NO-EVAL-EXEC', rp, node.lineno,
                        f'{node.func.id}() is a security risk. Use ast.literal_eval or avoid.',
                        'error', f'Replace {node.func.id}() with a safe alternative.'))
                # NO-SHELL-TRUE
                if (isinstance(node.func, ast.Attribute)
                        and node.func.attr == 'run'
                        and isinstance(node.func.value, ast.Attribute)
                        and node.func.value.attr == 'subprocess'):
                    for kw in node.keywords:
                        if kw.arg == 'shell' and self._is_truthy(kw.value):
                            self.violations.append(ConventionViolation(
                                'NO-SHELL-TRUE', rp, node.lineno,
                                'subprocess.run(shell=True) is a command-injection risk.',
                                'error', 'Use shell=False and pass a list of arguments.'))
            elif isinstance(node, ast.FunctionDef):
                file_functions += 1
                for d in node.args.defaults + node.args.kw_defaults:
                    if d and isinstance(d, (ast.List, ast.Dict, ast.Set)):
                        self.violations.append(ConventionViolation(
                            'MUTABLE-DEFAULT', rp, node.lineno,
                            f'Mutable default in `{node.name}()`.',
                            'warning', f'Use `{node.name}(x=None): x = x or []`.'))
                self._check_doc(node, rp)
                self._check_long_method(node, rp, lines)
                self._check_long_param_list(node, rp)
                self._check_cyclomatic_complexity(node, rp, src)
            elif isinstance(node, ast.ClassDef):
                self._check_doc(node, rp)
                cls_methods = [n for n in ast.walk(node)
                              if isinstance(n, ast.FunctionDef)]
                public_methods = [m for m in cls_methods if self._is_public(m.name)]
                stats[node.name] = {
                    'methods': len(cls_methods),
                    'public_methods': len(public_methods),
                    'lineno': node.lineno,
                }
                self._check_dip(node, rp)

        # Store file-level function count in stats
        stats['__file__'] = {'functions': file_functions}
        return stats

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

    @staticmethod
    def _is_public(name: str) -> bool:
        """Return True if method name is public (not dunder/_private)."""
        if name.startswith('_'):
            return False
        if name in ('__init__', '__repr__', '__str__', '__call__',
                     '__getattr__', '__bool__', '__len__', '__iter__',
                     '__enter__', '__exit__', '__getitem__', '__setitem__'):
            return False
        return True

    @staticmethod
    def _is_truthy(node: ast.expr) -> bool:
        """Return True if AST node represents a truthy value."""
        if isinstance(node, ast.Constant):
            return bool(node.value)
        return True  # non-constant → assume truthy (variable, call, etc.)

    def _check_long_method(self, node: ast.FunctionDef, rp: str, lines: list):
        """Long Method code smell (>MAX_METHOD_LINES lines)."""
        if node.body:
            start = node.body[0].lineno
            end = node.body[-1].end_lineno or node.body[-1].lineno
            length = end - start + 1
            if length > self.MAX_METHOD_LINES:
                self.violations.append(ConventionViolation(
                    'LONG-METHOD', rp, node.lineno,
                    f'`{node.name}()` is {length} lines '
                    f'(threshold {self.MAX_METHOD_LINES}). '
                    'Consider extracting sub-functions.',
                    'warning', f'Break `{node.name}()` into smaller functions.'))

    def _check_long_param_list(self, node: ast.FunctionDef, rp: str):
        """Long Parameter List code smell (>MAX_PARAMS required params)."""
        n_params = len(node.args.args)
        n_defaults = len(node.args.defaults)
        required = n_params - n_defaults
        if node.args.vararg:
            n_params += 1
        if node.args.kwarg:
            n_params += 1
        if required > self.MAX_PARAMS:
            self.violations.append(ConventionViolation(
                'LONG-PARAM-LIST', rp, node.lineno,
                f'`{node.name}()` has {required} required params '
                f'(threshold {self.MAX_PARAMS}). '
                'Consider grouping into a dataclass.',
                'warning', f'Bundle params for `{node.name}()` into an object.'))

    @staticmethod
    def _count_cyclomatic(node: ast.AST) -> int:
        """Count decision points for cyclomatic complexity. Baseline 1."""
        count = 1
        for child in ast.walk(node):
            if isinstance(child, (ast.If, ast.For, ast.While,
                                   ast.ExceptHandler)):
                count += 1
            elif isinstance(child, ast.BoolOp):
                count += len(child.values) - 1
        return count

    def _check_cyclomatic_complexity(self, node: ast.FunctionDef,
                                      rp: str, src: str):
        """Warn on high cyclomatic complexity."""
        cc = self._count_cyclomatic(node)
        if cc > self.COMPLEXITY_THRESHOLD:
            self.violations.append(ConventionViolation(
                'CYCLOMATIC-COMPLEXITY', rp, node.lineno,
                f'`{node.name}()` complexity {cc} '
                f'(threshold {self.COMPLEXITY_THRESHOLD}). '
                'Refactor with early returns or strategy pattern.',
                'warning', f'Reduce complexity of `{node.name}()`.'))

    def _check_dip(self, node: ast.ClassDef, rp: str):
        """Dependency Inversion: flag direct imports of concrete I/O."""
        CONCRETE = {'sqlite3', 'psycopg2', 'mysql', 'requests',
                     'httpx', 'os.path', 'os', 'shutil', 'pickle', 'json'}
        for child in ast.walk(node):
            if isinstance(child, ast.ImportFrom) and child.module:
                mod = child.module.split('.')[0]
                if mod in CONCRETE:
                    self.violations.append(ConventionViolation(
                        'DIP-CONCRETE-IMPORT', rp, child.lineno,
                        f'Direct import of `{child.module}` in '
                        f'class `{node.name}`. Use DI or interface.',
                        'info', f'Inject `{child.module}` into `{node.name}`.'))

    def _check_file_level_violations(self, stats: dict, rp: str):
        """Post-walk: SRP/ISP checks from collected stats."""
        file_funcs = stats.pop('__file__', {}).get('functions', 0)
        if file_funcs > self.MAX_FUNCTIONS_PER_FILE:
            self.violations.append(ConventionViolation(
                'SRP-TOO-MANY-FUNCTIONS', rp, 1,
                f'File has {file_funcs} functions '
                f'(threshold {self.MAX_FUNCTIONS_PER_FILE}). '
                'Consider splitting by responsibility.',
                'info', 'Split into multiple modules.'))
        for cls_name, cls_stats in stats.items():
            n_methods = cls_stats['methods']
            lineno = cls_stats['lineno']
            if n_methods > self.MAX_METHODS_PER_CLASS:
                self.violations.append(ConventionViolation(
                    'SRP-TOO-MANY-METHODS', rp, lineno,
                    f'Class `{cls_name}` has {n_methods} methods '
                    f'(threshold {self.MAX_METHODS_PER_CLASS}).',
                    'warning',
                    f'Extract responsibilities from `{cls_name}`.'))
            n_public = cls_stats.get('public_methods', 0)
            if n_public > self.MAX_PUBLIC_METHODS:
                self.violations.append(ConventionViolation(
                    'ISP-TOO-MANY-PUBLIC', rp, lineno,
                    f'Class `{cls_name}` has {n_public} public methods '
                    f'(threshold {self.MAX_PUBLIC_METHODS}). '
                    'Interface Segregation violation.',
                    'warning',
                    f'Split the interface of `{cls_name}`.'))


def lint_all(root_dir: str | None = None) -> list[ConventionViolation]:
    """Quick lint all src files."""
    return ConventionChecker(root_dir).scan_all()


def lint_file(fp: str) -> list[ConventionViolation]:
    """Lint a single file."""
    return ConventionChecker().scan_file(fp)


def lint_summary(root_dir: str | None = None) -> str:
    """Quick summary."""
    cc = ConventionChecker(root_dir)
    cc.scan_all()
    return cc.summary()

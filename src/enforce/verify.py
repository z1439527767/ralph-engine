"""
verify.py — Auto-verification after every Write/Edit.

Syntax check, linting, formatting, reference integrity, import validation.
Runs deterministically — the LLM can't skip this.

Validators: .py .json .toml .yaml .yml .ts .js .ps1
Post-edit: ruff format + ruff check for Python files
Import check: verifies imports still resolve after edit
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Optional

from ..engine.config import safe_read_text

# ── NoneType concat prevention (shared with gates.py) ──
from .gates import _check_none_concat_content


class AutoVerify:
    """Run syntax/reference checks after every file write."""

    @staticmethod
    def check(tool_name: str, tool_input: dict) -> Optional[str]:
        """Auto-verify after Write/Edit. Returns None if all good, or error message."""

        # Only verify Write/Edit operations
        if tool_name not in ("Edit", "Write", "SafeEdit"):
            return None

        fp = tool_input.get("file_path", "")
        if not fp or not Path(fp).exists():
            return None

        ext = Path(fp).suffix.lower()

        # Dispatch per extension (handles multiple extensions for same file type)
        if ext in (".py", ".pyi", ".pyx"):
            return AutoVerify._verify_python(fp)
        elif ext == ".json":
            return AutoVerify._json(fp)
        elif ext == ".toml":
            return AutoVerify._toml(fp)
        elif ext in (".yaml", ".yml"):
            return AutoVerify._yaml(fp)
        elif ext in (".ts", ".tsx"):
            return AutoVerify._typescript(fp)
        elif ext in (".js", ".jsx", ".mjs", ".cjs"):
            return AutoVerify._javascript(fp)
        elif ext == ".ps1":
            return AutoVerify._ps1(fp)
        elif ext in (".sh", ".bash", ".zsh"):
            return AutoVerify._shell(fp)

        return None

    # ═══════════════════════════════════════════════════════════════
    # Python: syntax + ruff check + ruff format (report only) + imports
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _verify_python(fp: str) -> Optional[str]:
        """Full Python verification pipeline."""
        errors = []

        # 1. Syntax check
        syn_err = AutoVerify._python(fp)
        if syn_err:
            errors.append(syn_err)

        # 2. NoneType concat prevention (13x recurrence pattern)
        nc_err = AutoVerify._none_concat(fp)
        if nc_err:
            errors.append(nc_err)

        # 3. Ruff lint check (report only, don't auto-fix)
        ruff_err = AutoVerify._ruff_check(fp)
        if ruff_err:
            errors.append(ruff_err)

        # 4. Import reference integrity
        imp_err = AutoVerify._import_check(fp)
        if imp_err:
            errors.append(imp_err)

        return "; ".join(errors) if errors else None

    @staticmethod
    def _python(fp: str) -> Optional[str]:
        """Python syntax check via py_compile."""
        try:
            r = subprocess.run(

                ["python", "-m", "py_compile", str(fp)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10
            )
            if r.returncode != 0:
                return f"Python syntax error: {(r.stderr or '')[:300]}"
        except FileNotFoundError:
            return None  # Python not available
        except Exception as e:
            return f"Python check failed: {e}"
        return None

    @staticmethod
    def _none_concat(fp: str) -> Optional[str]:
        """
        PREVENTION RULE (13x pattern): Scan file for unsafe
        subprocess output-attribute concatenation without None-guard.

        Delegates to gates module for the actual pattern scan.
        Detects direct concat of output attrs without or-guard
        on both operands (including one-side bypass and cross-line).
        """
        try:
            content = safe_read_text(fp)
            if content is None:
                return None  # placeholder or missing, skip
            if _check_none_concat_content(content):
                return (
                    "NONETYPE-PREVENT: Unsafe subprocess output concatenation. "
                    "Guard both output attrs with 'or \"\"' — "
                    "subprocess.run can return None for either on Windows."
                )
        except Exception:
            return None  # Best-effort, never block verification
        return None

    @staticmethod
    def _ruff_check(fp: str) -> Optional[str]:
        """Ruff lint check. Reports issues without auto-fixing."""
        try:
            r = subprocess.run(
                [
                    "ruff",
                    "check",
                    "--quiet",
                    "--output-format",
                    "concise",
                    "--select",
                    "E,F,W,I",
                    str(fp),
                ],
                capture_output=True,
                text=True, encoding='utf-8', errors='replace',
                timeout=15,
            )
            output = (r.stdout or "").strip()
            if output:
                lines = output.split("\n")
                # Max 5 issues reported
                issues = "; ".join(lines[:5])
                return f"Ruff: {issues}"
        except FileNotFoundError:
            return None  # Ruff not installed
        except Exception:
            return None
        return None

    @staticmethod
    def _import_check(fp: str) -> Optional[str]:
        """Verify that imports in the file still resolve."""
        try:
            content = safe_read_text(fp)
            if content is None:
                return None
            imports = re.findall(
                r"^(?:from\s+(\S+)\s+import|import\s+(\S+))", content, re.MULTILINE
            )
            broken = []
            for from_mod, direct_mod in imports:
                mod_name = from_mod or direct_mod
                if not mod_name:
                    continue
                # Skip relative imports (hard to check statically)
                if mod_name.startswith("."):
                    continue
                # Skip stdlib (always available)
                if mod_name in _STDLIB_MODULES:
                    continue
                # Check top-level package
                top_pkg = mod_name.split(".")[0]
                try:
                    r = subprocess.run(

                        ["python", "-c", f"import {top_pkg}"],
                        capture_output=True,
                        text=True, encoding='utf-8', errors='replace',
                        timeout=5,
                    )
                    if r.returncode != 0:
                        broken.append(mod_name)
                except Exception:
                    pass  # Can't check — skip

            if broken:
                return f"Import unresolved: {', '.join(broken[:5])}"
        except Exception:
            return None
        return None

    # ═══════════════════════════════════════════════════════════════
    # JSON
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _json(fp: str) -> Optional[str]:
        """JSON validation."""
        try:
            content = safe_read_text(fp)
            if content is None:
                return None
            json.loads(content)
        except json.JSONDecodeError as e:
            return f"JSON error: {e}"
        except Exception as e:
            return f"JSON check failed: {e}"
        return None

    # ═══════════════════════════════════════════════════════════════
    # TOML
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _toml(fp: str) -> Optional[str]:
        """TOML validation using stdlib tomllib (Python 3.11+)."""
        try:
            import tomllib

            content = safe_read_text(fp)
            if content is None:
                return None
            tomllib.loads(content)
        except ImportError:
            # Fallback: basic bracket/pair check
            try:
                content = safe_read_text(fp)
                if content is None:
                    return None
                # Check bracket balance
                if content.count("[") != content.count("]"):
                    return "TOML: unbalanced brackets"
                if content.count("{") != content.count("}"):
                    return "TOML: unbalanced braces"
            except Exception as e:
                return f"TOML check failed: {e}"
        except Exception as e:
            return f"TOML error: {e}"
        return None

    # ═══════════════════════════════════════════════════════════════
    # YAML
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _yaml(fp: str) -> Optional[str]:
        """YAML validation (pyyaml if available, else basic check)."""
        try:
            import yaml

            content = safe_read_text(fp)
            if content is None:
                return None
            yaml.safe_load(content)
        except ImportError:
            # Fallback: basic indentation / structure check
            try:
                content = safe_read_text(fp)
                if content is None:
                    return None
                # Check for tab indentation (YAML forbids tabs)
                for i, line in enumerate(content.split("\n"), 1):
                    if line.startswith("\t"):
                        return f"YAML: Tab indentation at line {i}"
            except Exception as e:
                return f"YAML check failed: {e}"
        except Exception as e:
            return f"YAML error: {e}"
        return None

    # ═══════════════════════════════════════════════════════════════
    # TypeScript / JavaScript (node --check for syntax)
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _typescript(fp: str) -> Optional[str]:
        """TypeScript syntax check via tsc or node with --check flag."""
        # Try tsc first
        try:
            r = subprocess.run(

                ["npx", "tsc", "--noEmit", "--pretty", str(fp)],
                capture_output=True,
                text=True, encoding='utf-8', errors='replace',
                timeout=20,
            )
            if r.returncode != 0:
                # Extract first few error lines
                err_lines = [line for line in (r.stdout or "").split("\n")
                             if "error TS" in line]
                if err_lines:
                    return f"TS error: {'; '.join(err_lines[:3])}"
                return f"TS error: {(r.stderr or '')[:200]}"
        except FileNotFoundError:
            pass
        except Exception:
            pass
        # Fallback: basic bracket/brace check
        return AutoVerify._bracket_check(fp, "TypeScript")

    @staticmethod
    def _javascript(fp: str) -> Optional[str]:
        """JavaScript syntax check via node --check."""
        try:
            r = subprocess.run(

                ["node", "--check", str(fp)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10
            )
            if r.returncode != 0:
                return f"JS error: {(r.stderr or '')[:200]}"
        except FileNotFoundError:
            pass
        except Exception:
            pass
        return AutoVerify._bracket_check(fp, "JavaScript")

    @staticmethod
    def _bracket_check(fp: str, lang: str) -> Optional[str]:
        """Basic bracket/quote balance check for any code file."""
        try:
            content = safe_read_text(fp)
            if content is None:
                return None
            pairs = [("(", ")"), ("[", "]"), ("{", "}")]
            for op, cl in pairs:
                if content.count(op) != content.count(cl):
                    return f"{lang}: unbalanced {op}{cl}"
        except Exception:
            return None
        return None

    # ═══════════════════════════════════════════════════════════════
    # PowerShell
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _ps1(fp: str) -> Optional[str]:
        """PowerShell syntax check."""
        try:
            r = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    f"Get-Command {fp} -Syntax -ErrorAction Stop 2>$null; "
                    f"$tokens = [System.Management.Automation.PSParser]::Tokenize"
                    f"((Get-Content {fp} -Raw), [ref]$null)",
                ],
                capture_output=True,
                text=True, encoding='utf-8', errors='replace',
                timeout=15,
            )
            if r.returncode != 0:
                return f"PS syntax error: {(r.stderr or '')[:200]}"
        except Exception as e:
            return f"PS check failed: {e}"
        return None

    # ═══════════════════════════════════════════════════════════════
    # Shell
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _shell(fp: str) -> Optional[str]:
        """Shell script syntax check via bash -n."""
        try:
            r = subprocess.run(["bash", "-n", str(fp)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10)
            if r.returncode != 0:
                return f"Shell error: {(r.stderr or '')[:200]}"
        except FileNotFoundError:
            return None  # bash not available
        except Exception:
            return None
        return None

    # ═══════════════════════════════════════════════════════════════
    # Format: run ruff format after Python edits (safe, idempotent)
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def format(filepath: str) -> Optional[str]:
        """Auto-format a file after edit. Returns None if ok, or warning."""
        fp = Path(filepath)
        if not fp.exists() or fp.suffix != ".py":
            return None
        try:
            r = subprocess.run(

                ["ruff", "format", "--quiet", str(fp)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15
            )
            if r.returncode != 0:
                return f"Format failed: {(r.stderr or '')[:200]}"
        except FileNotFoundError:
            return None  # Ruff not installed, skip
        except Exception as e:
            return f"Format error: {e}"
        return None

# ═══════════════════════════════════════════════════════════════════
# Python stdlib top-level modules (for import check exclusion)
# ═══════════════════════════════════════════════════════════════════

_STDLIB_MODULES = {
    "abc",
    "aifc",
    "argparse",
    "array",
    "ast",
    "asynchat",
    "asyncio",
    "asyncore",
    "atexit",
    "audioop",
    "base64",
    "bdb",
    "binascii",
    "binhex",
    "bisect",
    "builtins",
    "bz2",
    "calendar",
    "cgi",
    "cgitb",
    "chunk",
    "cmath",
    "cmd",
    "code",
    "codecs",
    "codeop",
    "collections",
    "colorsys",
    "compileall",
    "concurrent",
    "configparser",
    "contextlib",
    "contextvars",
    "copy",
    "copyreg",
    "cProfile",
    "crypt",
    "csv",
    "ctypes",
    "curses",
    "dataclasses",
    "datetime",
    "dbm",
    "decimal",
    "difflib",
    "dis",
    "distutils",
    "doctest",
    "email",
    "encodings",
    "enum",
    "errno",
    "faulthandler",
    "fcntl",
    "filecmp",
    "fileinput",
    "fnmatch",
    "formatter",
    "fractions",
    "ftplib",
    "functools",
    "gc",
    "getopt",
    "getpass",
    "gettext",
    "glob",
    "grp",
    "gzip",
    "hashlib",
    "heapq",
    "hmac",
    "html",
    "http",
    "idlelib",
    "imaplib",
    "imghdr",
    "imp",
    "importlib",
    "inspect",
    "io",
    "ipaddress",
    "itertools",
    "json",
    "keyword",
    "lib2to3",
    "linecache",
    "locale",
    "logging",
    "lzma",
    "mailbox",
    "mailcap",
    "marshal",
    "math",
    "mimetypes",
    "mmap",
    "modulefinder",
    "multiprocessing",
    "netrc",
    "nis",
    "nntplib",
    "numbers",
    "operator",
    "optparse",
    "os",
    "ossaudiodev",
    "parser",
    "pathlib",
    "pdb",
    "pickle",
    "pickletools",
    "pipes",
    "pkgutil",
    "platform",
    "plistlib",
    "poplib",
    "posix",
    "posixpath",
    "pprint",
    "profile",
    "pstats",
    "pty",
    "pwd",
    "py_compile",
    "pyclbr",
    "pydoc",
    "queue",
    "quopri",
    "random",
    "re",
    "readline",
    "reprlib",
    "resource",
    "rlcompleter",
    "runpy",
    "sched",
    "secrets",
    "select",
    "selectors",
    "shelve",
    "shlex",
    "shutil",
    "signal",
    "site",
    "smtpd",
    "smtplib",
    "sndhdr",
    "socket",
    "socketserver",
    "spwd",
    "sqlite3",
    "ssl",
    "stat",
    "statistics",
    "string",
    "stringprep",
    "struct",
    "subprocess",
    "sunau",
    "symtable",
    "sys",
    "sysconfig",
    "syslog",
    "tabnanny",
    "tarfile",
    "telnetlib",
    "tempfile",
    "termios",
    "test",
    "textwrap",
    "threading",
    "time",
    "timeit",
    "tkinter",
    "token",
    "tokenize",
    "tomllib",
    "trace",
    "traceback",
    "tracemalloc",
    "tty",
    "turtle",
    "types",
    "typing",
    "unicodedata",
    "unittest",
    "urllib",
    "uu",
    "uuid",
    "venv",
    "warnings",
    "wave",
    "weakref",
    "webbrowser",
    "winreg",
    "winsound",
    "wsgiref",
    "xdrlib",
    "xml",
    "xmlrpc",
    "zipapp",
    "zipfile",
    "zipimport",
    "zlib",
}

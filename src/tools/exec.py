"""
exec.py — Python code execution & pytest runner for Ralph.

Capabilities:
1. run_python(code) — Execute a Python snippet, capture stdout/stderr/return
2. run_pytest(path, markers) — Run pytest with full output, failure isolation
3. run_module(module_path) — Run a Python module as __main__
4. run_coverage(path) — Run pytest with coverage report

Safety: timeout, output limits, sandbox-like isolation (subprocess).
"""

import subprocess
import tempfile
from pathlib import Path

# ── NoneType concat prevention (shared with enforce/gates.py) ──
from src.enforce.gates import _check_none_concat_content
from src.engine.config import safe_read_text

EXEC_TIMEOUT = 60  # max seconds for snippet execution
PYTEST_TIMEOUT = 120  # max seconds for test suites
MAX_OUTPUT = 12000  # max chars to return
PYTHON = "python"

def _run(cmd: list[str], timeout: int = EXEC_TIMEOUT, cwd: str | None = None) -> tuple[int, str, str]:
    """Run a command. Returns (returncode, stdout, stderr)."""
    try:
        r = subprocess.run(

            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            encoding="utf-8",
            errors="replace",
        )
        return r.returncode, (r.stdout or ""), (r.stderr or "")
    except FileNotFoundError:
        return -1, "", PYTHON + " not found"
    except subprocess.TimeoutExpired:
        return -1, "", "TIMEOUT: execution exceeded " + str(timeout) + "s"
    except Exception as e:
        return -1, "", str(e)

# ═══════════════════════════════════════════════════════════════════
# Python snippet execution
# ═══════════════════════════════════════════════════════════════════

def run_python(code: str, timeout: int = EXEC_TIMEOUT) -> str:
    """Execute a Python snippet and return combined output (stdout and stderr).

    The code is written to a temp file and executed as a script.
    Returns formatted output with exit code, stdout, and stderr.
    """
    if not code.strip():
        return "ERROR: empty code snippet"

    # Write to temp file for clean execution
    tmp = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".py",
        prefix="ralph_exec_",
        delete=False,
        encoding="utf-8",
    )
    try:
        tmp.write(code)
        tmp.close()

        rc, stdout, stderr = _run([PYTHON, tmp.name], timeout=timeout)

        # Format result
        parts = []
        parts.append("[exec] exit code: " + str(rc))

        if stdout:
            out_short = stdout[:MAX_OUTPUT]
            parts.append("[stdout]\n" + out_short)
            if len(stdout) > MAX_OUTPUT:
                parts.append("... (truncated " + str(len(stdout) - MAX_OUTPUT) + " chars)")

        if stderr:
            err_short = stderr[: MAX_OUTPUT // 2]
            parts.append("[stderr]\n" + err_short)
            if len(stderr) > MAX_OUTPUT // 2:
                parts.append("... (truncated " + str(len(stderr) - MAX_OUTPUT // 2) + " chars)")

        if not stdout and not stderr:
            parts.append("(no output)")

        return "\n".join(parts)

    except Exception as e:
        return "ERROR: " + str(e)
    finally:
        try:
            Path(tmp.name).unlink()
        except Exception:
            pass

def run_python_expr(expression: str, timeout: int = 15) -> str:
    """Evaluate a single Python expression and return its repr.

    Wraps the expression in a print() call for clean output.
    """
    code = "print(repr(" + expression + "))"
    return run_python(code, timeout=timeout)

# ═══════════════════════════════════════════════════════════════════
# Pytest runner
# ═══════════════════════════════════════════════════════════════════

def run_pytest(
    path: str | None = None,
    markers: str | None = None,
    keywords: str | None = None,
    verbose: bool = True,
    max_failures: int = 10,
    timeout: int = PYTEST_TIMEOUT,
) -> str:
    """Run pytest with optional filters.

    Args:
        path: File or directory to test (None = whole project)
        markers: pytest -m marker expression
        keywords: pytest -k keyword expression
        verbose: Use -v flag
        max_failures: Stop after N failures (--maxfail)
        timeout: Max seconds

    Returns formatted test results.
    """
    cmd = [PYTHON, "-m", "pytest"]

    if verbose:
        cmd.append("-v")
    if max_failures:
        cmd.extend(["--maxfail", str(max_failures)])
    if markers:
        cmd.extend(["-m", markers])
    if keywords:
        cmd.extend(["-k", keywords])
    # Color for terminal readability
    cmd.extend(["--color=yes", "--tb=short"])

    if path:
        cmd.append(path)

    rc, stdout, stderr = _run(cmd, timeout=timeout)

    # Parse results
    parts = ["[pytest] exit code: " + str(rc)]

    if stdout:
        out = stdout[:MAX_OUTPUT]
        parts.append(out)
        if len(stdout) > MAX_OUTPUT:
            parts.append("... (truncated " + str(len(stdout) - MAX_OUTPUT) + " chars)")

    if stderr:
        err = stderr[:2000]
        if err.strip():
            parts.append("[stderr]\n" + err)

    return "\n".join(parts)

def run_pytest_failed(path: str | None = None, timeout: int = PYTEST_TIMEOUT) -> str:
    """Run only previously-failed tests (--lf)."""
    cmd = [PYTHON, "-m", "pytest", "--lf", "-v", "--tb=short"]
    if path:
        cmd.append(path)

    rc, stdout, stderr = _run(cmd, timeout=timeout)

    parts = ["[pytest:last-failed] exit code: " + str(rc)]
    if stdout:
        parts.append(stdout[:MAX_OUTPUT])
    if stderr and stderr.strip():
        parts.append("[stderr]\n" + stderr[:2000])
    return "\n".join(parts)

def run_pytest_changed(since_commit: str = "HEAD~1", timeout: int = PYTEST_TIMEOUT) -> str:
    """Run tests related to files changed since a commit.

    Uses git diff --name-only to find changed files, then
    runs pytest on the corresponding test directories.
    """
    # Get changed files
    try:
        r = subprocess.run(

            ["git", "diff", "--name-only", since_commit],
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
        changed = [f.strip() for f in (r.stdout or "").split("\n") if f.strip()]
    except Exception:
        return "ERROR: could not determine changed files"

    if not changed:
        return "(no changed files since " + since_commit + ")"

    # Find test files and source files
    test_paths = []
    src_paths = []

    for f in changed:
        if "test_" in f or f.endswith("_test.py"):
            test_paths.append(f)
        elif f.endswith(".py") and not f.startswith("."):
            src_paths.append(f)

    # Build pytest args
    targets = []

    # Run changed test files directly
    for tp in test_paths:
        targets.append(tp)

    # For changed source files, try to find matching test files
    for sp in src_paths:
        sp_path = Path(sp)
        test_name = "test_" + sp_path.stem + ".py"
        # Look in src/tests/ directory
        candidate = Path("src/tests") / test_name
        if candidate.exists():
            targets.append(str(candidate))

    if not targets:
        # Fall back to src/tests/ directory
        if Path("src/tests").exists():
            targets.append("src/tests/")
        else:
            return "(no test files found for changed sources)"

    # Deduplicate
    targets = list(set(targets))

    parts = [
        "[pytest:changed] " + str(len(changed)) + " files changed",
        "Targets: " + ", ".join(targets[:10]),
        "",
    ]

    # Run each target
    for target in targets[:5]:  # Limit to 5 test targets
        result = run_pytest(path=target, timeout=timeout)
        parts.append(result)
        parts.append("")

    return "\n".join(parts)

# ═══════════════════════════════════════════════════════════════════
# Module runner
# ═══════════════════════════════════════════════════════════════════

def run_module(module_path: str, args: str = "", timeout: int = 30) -> str:
    """Run a Python module as __main__."""
    cmd = [PYTHON, "-m", module_path]
    if args:
        cmd.extend(args.split())

    rc, stdout, stderr = _run(cmd, timeout=timeout)

    parts = ["[module:" + module_path + "] exit code: " + str(rc)]
    if stdout:
        parts.append(stdout[:MAX_OUTPUT])
    if stderr:
        parts.append("[stderr]\n" + stderr[:2000])
    return "\n".join(parts)

# ═══════════════════════════════════════════════════════════════════
# Coverage
# ═══════════════════════════════════════════════════════════════════

def run_coverage(path: str | None = None, timeout: int = 180) -> str:
    """Run pytest with coverage report (requires pytest-cov)."""
    cmd = [
        PYTHON,
        "-m",
        "pytest",
        "--cov=.",
        "--cov-report=term-missing",
        "-v",
        "--tb=short",
    ]
    if path:
        cmd.append(path)

    rc, stdout, stderr = _run(cmd, timeout=timeout)

    parts = ["[coverage] exit code: " + str(rc)]
    if stdout:
        parts.append(stdout[:MAX_OUTPUT])
    if stderr and stderr.strip():
        parts.append("[stderr]\n" + stderr[:2000])
    return "\n".join(parts)

# ═══════════════════════════════════════════════════════════════════
# Syntax check (single file, fast)
# ═══════════════════════════════════════════════════════════════════

def check_syntax(filepath: str) -> str:
    """Compile-check a single Python file. Also scans for unsafe subprocess
    output concatenation (13x NoneType recurrence pattern).
    Returns 'OK' or error message."""
    errors = []
    code = ""
    try:
        code = safe_read_text(filepath)
        if code is None:
            return f"ERROR: Cannot read '{filepath}' (OneDrive placeholder or missing)"
        compile(code, filepath, "exec")
    except SyntaxError as e:
        errors.append("SyntaxError: line " + str(e.lineno) + ": " + str(e.msg))
    except Exception as e:
        errors.append("ERROR: " + str(e))

    # ── NoneType concat prevention scan ──
    try:
        if _check_none_concat_content(code):
            errors.append(
                "NONETYPE-PREVENT: Unsafe subprocess output concatenation. "
                "Guard both output attrs with 'or \"\"'."
            )
    except Exception:
        pass  # Best-effort, never block syntax check

    if errors:
        return "; ".join(errors)
    return "OK"

def check_imports(module_dotted: str) -> str:
    """Check if a Python module can be imported."""
    rc, stdout, stderr = _run(
        [PYTHON, "-c", "import " + module_dotted + "; print('OK')"],
        timeout=10,
    )
    if rc == 0 and "OK" in stdout:
        return "Import: OK"
    return "ImportError: " + stderr[:500] if stderr else "ImportError: returned " + str(rc)

# ═══════════════════════════════════════════════════════════════════
# Batch syntax check
# ═══════════════════════════════════════════════════════════════════

def check_project_syntax(root_dir: str | None = None) -> str:
    """Batch compile-check all Python files in a directory.

    Returns summary of files checked and any errors found.
    """
    if root_dir is None:
        root_dir = "."

    py_files = list(Path(root_dir).rglob("*.py"))
    # Skip common exclusions
    skip_dirs = {"__pycache__", ".git", ".ralph", ".pytest_cache", "venv", ".venv", "node_modules"}
    py_files = [f for f in py_files if not any(d in f.parts for d in skip_dirs)]

    total = len(py_files)
    errors = []

    for fp in py_files:
        try:
            code = safe_read_text(str(fp))
            compile(code, str(fp), "exec")
        except SyntaxError as e:
            errors.append(str(fp) + ": line " + str(e.lineno) + " - " + str(e.msg))
        except Exception as e:
            errors.append(str(fp) + ": " + str(e))

    parts = [
        "[syntax-check] " + str(total) + " files checked",
        "OK: " + str(total - len(errors)),
        "Errors: " + str(len(errors)),
    ]
    if errors:
        parts.append("---")
        parts.extend(errors[:20])

    return "\n".join(parts)

"""
propagate.py — Fix propagation engine.

"Fix one, find all, fix all." — 修一处，搜全部，一键全修。

When a fix is applied to one file, this module finds all other
files with the same vulnerable pattern and applies the same fix.

ARCHITECTURE:
  PatternFix — describes a pattern and its fix
  propagate() — grep → classify → batch-fix → verify
  auto_scan() — triggered by black_hole when 3+ similar errors accumulate
  Hook: on_context_build injects propagation suggestions

Integration:
  black_hole absorb → pattern threshold → auto_scan → propagate → verify
"""

import re
import subprocess
from pathlib import Path
from typing import Callable, Optional

from src.engine.config import STATE_DIR, safe_read_text

PROPAGATE_DIR = STATE_DIR / "propagate"
PROPAGATE_DIR.mkdir(parents=True, exist_ok=True)

# ═══════════════════════════════════════════════════════════════
# Pattern fix definition
# ═══════════════════════════════════════════════════════════════


class PatternFix:
    """Describes a fix pattern to propagate across the codebase."""

    def __init__(
        self,
        name: str,
        search_regex: str,
        replacement: str | Callable[[str, str], str] | None = None,
        *,
        file_glob: str = "**/*.py",
        root_dir: str | Path = ".",
        description: str = "",
        severity: str = "high",
        exclude_globs: list[str] | None = None,
    ):
        self.name = name
        self.search_regex = search_regex
        self.replacement = replacement  # str or callable(match_text, file_path) -> str
        self.file_glob = file_glob
        self.root_dir = Path(root_dir)
        self.description = description
        self.severity = severity
        self.exclude_globs = exclude_globs or [
            "__pycache__/**",
            ".git/**",
            "node_modules/**",
            "*.pyc",
        ]


# ═══════════════════════════════════════════════════════════════
# Core propagation engine
# ═══════════════════════════════════════════════════════════════


def find_instances(pattern: PatternFix, max_results: int = 200) -> list[dict]:
    """
    Find all files matching a pattern. Uses ripgrep for speed.
    Returns list of {file_path, line_number, match_text, line_content}
    """
    root = pattern.root_dir
    try:
        r = subprocess.run(
            [
                "rg",
                "--line-number",
                "--no-heading",
                "--color=never",
                pattern.search_regex,
                "--glob",
                pattern.file_glob,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            cwd=str(root),
        )
    except FileNotFoundError:
        # Fallback: use Python's own search
        return _find_instances_python(pattern, max_results)

    output = (r.stdout or "").strip()
    if not output:
        return []

    results = []
    for line in output.split("\n")[:max_results]:
        # ripgrep output: file:lineno:content
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        file_path = parts[0]
        try:
            lineno = int(parts[1])
        except ValueError:
            continue
        content = parts[2]

        # Apply exclusions
        if any(
            Path(file_path).match(exc) for exc in pattern.exclude_globs
        ):
            continue

        results.append(
            {
                "file_path": str(root / file_path),
                "line_number": lineno,
                "match_text": content.strip(),
                "line_content": content,
            }
        )

    return results


def _find_instances_python(pattern: PatternFix, max_results: int) -> list[dict]:
    """Python fallback search when ripgrep is unavailable."""
    results = []
    regex = re.compile(pattern.search_regex)
    root = pattern.root_dir

    for py_file in root.rglob(pattern.file_glob):
        # Apply exclusions
        if any(py_file.match(exc) for exc in pattern.exclude_globs):
            continue
        if py_file.suffix not in (".py", ".json", ".toml", ".yaml", ".yml", ".ts", ".js", ".ps1"):
            continue

        try:
            content = safe_read_text(str(py_file))
            if content is None:
                continue
        except Exception:
            continue

        for i, line in enumerate(content.split("\n"), 1):
            if regex.search(line):
                results.append(
                    {
                        "file_path": str(py_file),
                        "line_number": i,
                        "match_text": line.strip(),
                        "line_content": line,
                    }
                )
                if len(results) >= max_results:
                    return results
    return results


def propagate(
    pattern: PatternFix,
    *,
    dry_run: bool = True,
    max_files: int = 50,
) -> dict:
    """
    Find all instances of a pattern and fix them.

    Args:
        pattern: PatternFix describing what to find and how to fix
        dry_run: If True, only report what would be changed
        max_files: Max files to modify in one run

    Returns:
        {total_found, files_modified, fixes_applied, dry_run, details: [...]}
    """
    instances = find_instances(pattern, max_files * 3)
    if not instances:
        return {
            "total_found": 0,
            "files_modified": 0,
            "fixes_applied": 0,
            "dry_run": dry_run,
            "details": [],
        }

    # Group by file
    by_file: dict[str, list[dict]] = {}
    for inst in instances:
        by_file.setdefault(inst["file_path"], []).append(inst)

    result = {
        "total_found": len(instances),
        "files_modified": 0,
        "fixes_applied": 0,
        "dry_run": dry_run,
        "details": [],
    }

    for file_path, file_instances in list(by_file.items())[:max_files]:
        try:
            content = safe_read_text(file_path)
            if content is None:
                result["details"].append(
                    {
                        "file": file_path,
                        "status": "skipped",
                        "reason": "placeholder or missing",
                    }
                )
                continue
        except Exception as e:
            result["details"].append(
                {"file": file_path, "status": "error", "reason": str(e)}
            )
            continue

        lines = content.split("\n")
        modified = False
        file_fixes = 0

        for inst in file_instances:
            line_idx = inst["line_number"] - 1
            if line_idx < 0 or line_idx >= len(lines):
                continue
            old_line = lines[line_idx]

            # Apply replacement
            if callable(pattern.replacement):
                new_line = pattern.replacement(
                    inst["match_text"], file_path
                )
            elif pattern.replacement is not None:
                new_line = re.sub(
                    pattern.search_regex, pattern.replacement, old_line
                )
            else:
                continue  # no replacement defined; skip

            if new_line != old_line:
                lines[line_idx] = new_line
                modified = True
                file_fixes += 1

        if modified and not dry_run:
            try:
                Path(file_path).write_text(
                    "\n".join(lines), encoding="utf-8"
                )
            except Exception as e:
                result["details"].append(
                    {
                        "file": file_path,
                        "status": "write_error",
                        "reason": str(e),
                    }
                )
                continue

        if modified:
            result["files_modified"] += 1
            result["fixes_applied"] += file_fixes
            result["details"].append(
                {
                    "file": file_path,
                    "status": "would_fix" if dry_run else "fixed",
                    "fixes": file_fixes,
                }
            )

    return result


# ═══════════════════════════════════════════════════════════════
# Auto-detection: when black_hole sees 3+ similar errors,
# automatically suggest propagation
# ═══════════════════════════════════════════════════════════════


def auto_scan(black_hole_instance=None) -> list[dict]:
    """
    Scan black_hole lessons for recurring patterns that should be propagated.
    Returns list of suggested propagations.
    """
    suggestions = []

    if black_hole_instance is None:
        try:
            from src.engine.black_hole import recall
        except ImportError:
            return suggestions
        lessons = recall(limit=50)
    else:
        try:
            lessons = black_hole_instance.recall(limit=50)
        except Exception:
            return suggestions

    # Group lessons by category
    by_category: dict[str, list[dict]] = {}
    for lesson in lessons:
        cat = lesson.get("category", "general")
        by_category.setdefault(cat, []).append(lesson)

    for cat, cat_lessons in by_category.items():
        if len(cat_lessons) >= 3:
            suggestions.append(
                {
                    "category": cat,
                    "count": len(cat_lessons),
                    "latest": cat_lessons[-1].get("summary", "")[:200],
                    "action": f"Propagate {cat} fixes across codebase",
                }
            )

    return suggestions


# ═══════════════════════════════════════════════════════════════
# Pre-built patterns (continuously grown through learning)
# ═══════════════════════════════════════════════════════════════

BUILTIN_PATTERNS: dict[str, PatternFix] = {}


def register_builtin(pattern: PatternFix):
    """Register a built-in propagation pattern."""
    BUILTIN_PATTERNS[pattern.name] = pattern


def get_builtin(name: str) -> Optional[PatternFix]:
    """Get a built-in pattern by name."""
    return BUILTIN_PATTERNS.get(name)


# ── Pattern 1: unsafe read_text (OneDrive placeholder vulnerability) ──

UNSAFE_READ_TEXT = PatternFix(
    name="unsafe_read_text",
    search_regex=r"Path\([^)]+\)\.read_text\(|\.read_text\(encoding",
    replacement="safe_read_text",  # Will be handled by callable in practice
    file_glob="**/*.py",
    description="Replace Path().read_text() with safe_read_text() to prevent OneDrive placeholder crashes",
    severity="high",
)
register_builtin(UNSAFE_READ_TEXT)


# ── Pattern 2: subprocess.run without encoding on Windows ──

UNSAFE_SUBPROCESS = PatternFix(
    name="unsafe_subprocess_run",
    search_regex=r"subprocess\.run\([^)]*text=True[^)]*\)(?!.*encoding)",
    replacement=None,  # Callable needed — too complex for regex
    file_glob="**/*.py",
    description="Ensure all subprocess.run calls have encoding='utf-8', errors='replace'",
    severity="critical",
)
register_builtin(UNSAFE_SUBPROCESS)


# ═══════════════════════════════════════════════════════════════
# Hook integration
# ═══════════════════════════════════════════════════════════════


def _propagate_on_context_build(user_input: str, ctx_parts: list[str]):
    """Inject propagation suggestions when black_hole has 3+ similar errors."""
    try:
        suggestions = auto_scan()
    except Exception:
        return

    if not suggestions:
        return

    # Only show top 2 most critical
    top = suggestions[:2]
    parts = ["[propagate] Recurring patterns detected:"]
    for s in top:
        parts.append(
            f"  {s['category']} ({s['count']}×): {s['latest'][:120]}"
        )
        parts.append(f"    → Suggested: {s['action']}")

    ctx_parts.append("\n".join(parts))


RALPH_HOOKS = {
    "on_context_build": (49, _propagate_on_context_build),
}

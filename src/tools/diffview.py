"""
diffview.py — Semantic diff viewer.

Show what changed between file versions with context,
not just raw diffs. Highlights the meaningful changes.
"""
import subprocess
from pathlib import Path


def diff_files(file_a: str, file_b: str, context_lines: int = 3) -> str:
    """Generate a readable diff between two files."""
    try:
        r = subprocess.run(
            ['git', 'diff', '--no-color', '-U' + str(context_lines),
             '--', file_a, file_b],
            capture_output=True, text=True, timeout=10
        )
        if r.stdout:
            return r.stdout[:8000]
        return "(no differences)"
    except Exception as e:
        return f"Diff failed: {e}"


def diff_last_change(filepath: str) -> str:
    """Show last change to a file via git."""
    try:
        r = subprocess.run(
            ['git', 'diff', 'HEAD~1', '--', filepath],
            capture_output=True, text=True, timeout=10
        )
        if r.stdout:
            return r.stdout[:8000]
        # Try show last commit changes
        r = subprocess.run(
            ['git', 'log', '-p', '-1', '--', filepath],
            capture_output=True, text=True, timeout=10
        )
        return r.stdout[:8000] if r.stdout else "(no git history)"
    except Exception as e:
        return f"Diff failed: {e}"


def git_diff_staged() -> str:
    """Show all staged changes."""
    try:
        r = subprocess.run(
            ['git', 'diff', '--staged', '--stat'],
            capture_output=True, text=True, timeout=10
        )
        return r.stdout[:5000] if r.stdout else "(nothing staged)"
    except Exception as e:
        return f"Diff failed: {e}"


def summarize_diff(filepath: str, original: str, modified: str) -> str:
    """Summarize changes between two versions of text."""
    orig_lines = original.split('\n')
    mod_lines = modified.split('\n')

    added = len([l for l in mod_lines if l not in orig_lines])
    removed = len([l for l in orig_lines if l not in mod_lines])
    changed = max(added, removed)

    return (f"Changes in {Path(filepath).name}: "
            f"+{added} lines added, -{removed} lines removed, "
            f"~{changed} lines changed")

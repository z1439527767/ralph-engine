"""
git.py — Full git integration for Ralph.

Operations: status, diff, log, commit, branch, blame, undo, stash.
Safe by default: never --force, never --no-verify, never push to main.
"""

import subprocess
from datetime import datetime
from pathlib import Path

from src.engine.config import safe_read_text


def _run(cmd: list[str], cwd: str | None = None, timeout: int = 30) -> tuple[int, str, str]:
    """Run a git command. Returns (returncode, stdout, stderr)."""
    try:
        r = subprocess.run(

            ["git"] + cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            encoding="utf-8",
            errors="replace",
        )
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except FileNotFoundError:
        return -1, "", "git not found"
    except subprocess.TimeoutExpired:
        return -1, "", "git command timed out"
    except Exception as e:
        return -1, "", str(e)

# ═══════════════════════════════════════════════════════════════════
# Read-only operations
# ═══════════════════════════════════════════════════════════════════

def git_status(porcelain: bool = True) -> str:
    """Show working tree status."""
    cmd = ["status", "--porcelain"] if porcelain else ["status", "--short"]
    rc, stdout, stderr = _run(cmd)
    if rc != 0:
        return "ERROR: git status failed: " + stderr
    return stdout if stdout else "(clean working tree)"

def git_diff(filepath: str | None = None, staged: bool = False) -> str:
    """Show working tree diff or staged diff."""
    cmd = ["diff"]
    if staged:
        cmd.append("--staged")
    if filepath:
        cmd.extend(["--", filepath])
    rc, stdout, stderr = _run(cmd, timeout=60)
    if rc != 0:
        return "ERROR: git diff failed: " + stderr
    return stdout[:8000] if stdout else "(no differences)"

def git_diff_stat() -> str:
    """Show diffstat summary."""
    rc, stdout, stderr = _run(["diff", "--stat"])
    if rc != 0:
        return "ERROR: " + stderr
    return stdout[:3000] if stdout else "(no changes)"

def git_log(max_count: int = 10, oneline: bool = True, filepath: str | None = None) -> str:
    """Show recent commits."""
    cmd = ["log", "-" + str(max_count)]
    if oneline:
        cmd.append("--oneline")
    if filepath:
        cmd.extend(["--", filepath])
    rc, stdout, stderr = _run(cmd)
    if rc != 0:
        return "ERROR: git log failed: " + stderr
    return stdout[:5000] if stdout else "(no commits)"

def git_branch() -> str:
    """Show branches, current marked with *."""
    rc, stdout, stderr = _run(["branch"])
    if rc != 0:
        return "ERROR: git branch failed: " + stderr
    return stdout[:2000] if stdout else "(no branches)"

def git_current_branch() -> str:
    """Get current branch name only."""
    rc, stdout, stderr = _run(["rev-parse", "--abbrev-ref", "HEAD"])
    if rc != 0:
        return "unknown"
    return stdout.strip()

def git_blame(filepath: str, max_lines: int = 30) -> str:
    """Show who last modified each line of a file."""
    if not Path(filepath).exists():
        return "ERROR: file not found: " + filepath
    rc, stdout, stderr = _run(
        ["blame", "--date=short", "-L", "1," + str(max_lines), "--", filepath]
    )
    if rc != 0:
        return "ERROR: git blame failed: " + stderr
    return stdout[:5000]

def git_show(commit_ref: str = "HEAD") -> str:
    """Show details of a commit."""
    rc, stdout, stderr = _run(["show", "--stat", commit_ref], timeout=30)
    if rc != 0:
        return "ERROR: git show failed: " + stderr
    return stdout[:6000]

def git_last_commit() -> str:
    """Show the last commit message and changed files."""
    return git_show("HEAD")

# ═══════════════════════════════════════════════════════════════════
# Write operations (safe by default)
# ═══════════════════════════════════════════════════════════════════

def git_add(filepath: str) -> str:
    """Stage a file for commit."""
    if not Path(filepath).exists():
        return "ERROR: file not found: " + filepath
    rc, stdout, stderr = _run(["add", "--", filepath])
    if rc != 0:
        return "ERROR: git add failed: " + stderr
    return "Staged: " + filepath

def git_add_all() -> str:
    """Stage all changes."""
    rc, stdout, stderr = _run(["add", "-A"])
    if rc != 0:
        return "ERROR: git add failed: " + stderr
    return "Staged all changes"

def git_commit(message: str) -> str:
    """Create a commit. Refuses if nothing is staged."""
    rc, stdout, stderr = _run(["diff", "--staged", "--stat"])
    if rc != 0:
        return "ERROR: " + stderr
    if not stdout.strip():
        return "ERROR: nothing staged for commit. Stage files first."

    rc, stdout, stderr = _run(["commit", "-m", message])
    if rc != 0:
        return "ERROR: git commit failed: " + stderr
    return stdout[:2000] if stdout else "Committed successfully"

def git_undo(filepath: str) -> str:
    """Restore a file to its state in HEAD (discard unstaged changes)."""
    if not Path(filepath).exists():
        return "ERROR: file not found: " + filepath

    rc, _, _ = _run(["ls-files", "--error-unmatch", "--", filepath])
    if rc != 0:
        return "ERROR: " + filepath + " is not tracked by git"

    rc, stdout, _ = _run(["diff", "--name-only", "--", filepath])
    if rc == 0 and not stdout.strip():
        return "No unstaged changes in " + filepath + " (nothing to undo)"

    rc, stdout, stderr = _run(["checkout", "--", filepath])
    if rc != 0:
        return "ERROR: git undo failed: " + stderr
    return "Restored " + filepath + " to HEAD"

def git_undo_staged(filepath: str) -> str:
    """Unstage a file (keep changes in working tree)."""
    rc, stdout, stderr = _run(["reset", "HEAD", "--", filepath])
    if rc != 0:
        return "ERROR: git unstage failed: " + stderr
    return "Unstaged: " + filepath

def git_undo_last_commit() -> str:
    """Undo last commit, keeping changes as unstaged (--soft reset)."""
    branch = git_current_branch()
    if branch in ("main", "master"):
        return "ERROR: refusing to undo last commit on main/master"

    rc, stdout, stderr = _run(["reset", "--soft", "HEAD~1"])
    if rc != 0:
        return "ERROR: git undo commit failed: " + stderr
    return "Undid last commit (changes kept as unstaged)"

def git_stash(message: str = "") -> str:
    """Stash working directory changes."""
    cmd = ["stash", "push"]
    if message:
        cmd.extend(["-m", message])
    rc, stdout, stderr = _run(cmd)
    if rc != 0:
        return "ERROR: git stash failed: " + stderr
    return stdout if stdout else "Changes stashed"

def git_stash_pop() -> str:
    """Pop the most recent stash."""
    rc, stdout, stderr = _run(["stash", "pop"])
    if rc != 0:
        return "ERROR: git stash pop failed: " + stderr
    return stdout[:3000] if stdout else "Stash popped"

def git_stash_list() -> str:
    """List all stashes."""
    rc, stdout, stderr = _run(["stash", "list"])
    if rc != 0:
        return "ERROR: " + stderr
    return stdout[:2000] if stdout else "(no stashes)"

# ═══════════════════════════════════════════════════════════════════
# Safe remote operations
# ═══════════════════════════════════════════════════════════════════

def git_pull(rebase: bool = False) -> str:
    """Pull from remote."""
    cmd = ["pull"]
    if rebase:
        cmd.append("--rebase")
    rc, stdout, stderr = _run(cmd, timeout=120)
    if rc != 0:
        return "ERROR: git pull failed: " + stderr
    return stdout[:3000] if stdout else "Already up to date"

def git_push() -> str:
    """Push to remote. Refuses --force. Refuses push to main/master."""
    branch = git_current_branch()
    if branch in ("main", "master"):
        return (
            "ERROR: refusing to push to main/master directly. Use a feature branch and create a PR."
        )

    rc, stdout, stderr = _run(["push"], timeout=120)
    if rc != 0:
        return "ERROR: git push failed: " + stderr
    return stdout[:2000] if stdout else "Pushed successfully"

def git_fetch() -> str:
    """Fetch from remote (safe, read-only)."""
    rc, stdout, stderr = _run(["fetch"], timeout=60)
    if rc != 0:
        return "ERROR: git fetch failed: " + stderr
    return stdout[:2000] if stdout else "Fetch complete"

# ═══════════════════════════════════════════════════════════════════
# Branch operations
# ═══════════════════════════════════════════════════════════════════

def git_checkout(target: str, create_branch: bool = False) -> str:
    """Checkout a branch or create and switch to a new one."""
    if create_branch:
        safe_name = target.lower().replace(" ", "-").replace("/", "-")[:50]
        rc, stdout, stderr = _run(["checkout", "-b", safe_name])
    else:
        rc, stdout, stderr = _run(["checkout", target])

    if rc != 0:
        return "ERROR: git checkout failed: " + stderr
    return "Switched to: " + git_current_branch()

def git_create_branch(name: str) -> str:
    """Create a new branch from current HEAD."""
    safe_name = name.lower().replace(" ", "-").replace("/", "-")[:50]
    return git_checkout(safe_name, create_branch=True)

# ═══════════════════════════════════════════════════════════════════
# High-level convenience operations
# ═══════════════════════════════════════════════════════════════════

def git_snapshot(message: str = "") -> str:
    """Auto-snapshot: add all and commit with auto-generated message."""
    ts = datetime.now().strftime("%Y-%m-%d_%H:%M")
    msg = message or ("snapshot: " + ts)
    add_r = git_add_all()
    if add_r.startswith("ERROR"):
        return add_r
    return git_commit(msg)

def git_summary() -> str:
    """One-command overview: branch, status, recent commits."""
    branch = git_current_branch()
    status = git_status()
    log = git_log(max_count=5)

    lines = [
        "Branch: " + branch,
        "\nStatus:\n" + status,
        "\nRecent commits:\n" + log,
    ]
    return "\n".join(lines)

def git_undo_safeedit_backup(filepath: str) -> str:
    """Restore from the most recent SafeEdit backup."""
    backup_dir = Path.home() / ".ralph" / "safeedit_backups"
    if not backup_dir.exists():
        return "ERROR: no SafeEdit backups found"

    fname = Path(filepath).name
    backups = sorted(
        [b for b in backup_dir.glob(fname + ".*.bak")],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not backups:
        return "ERROR: no SafeEdit backups for " + fname

    latest = backups[0]
    try:
        content = safe_read_text(latest)
        if content is None:
            return "ERROR: failed to read backup: " + str(latest)
        Path(filepath).write_text(content, encoding="utf-8")
        ts = datetime.fromtimestamp(latest.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        return (
            "Restored " + filepath + " from SafeEdit backup (" + latest.name + ", saved " + ts + ")"
        )
    except Exception as e:
        return "ERROR: restore failed: " + str(e)

def git_list_safeedit_backups(filepath: str | None = None) -> str:
    """List available SafeEdit backups."""
    backup_dir = Path.home() / ".ralph" / "safeedit_backups"
    if not backup_dir.exists():
        return "(no SafeEdit backups)"

    pattern = Path(filepath).name + ".*.bak" if filepath else "*.bak"
    backups = sorted(
        backup_dir.glob(pattern),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    if not backups:
        return "(no backups)"

    lines = []
    for b in backups[:20]:
        ts = datetime.fromtimestamp(b.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        lines.append("  " + b.name + "  (" + ts + ")")
    return "\n".join(lines)

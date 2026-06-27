"""
workspace.py — Workspace awareness.

Knows where you are, what branch you're on, what dependencies you have.
AI doesn't start as an amnesiac — it reads the room first.
"""
import subprocess, json
from pathlib import Path
from typing import Optional


def git_status(project_dir: str = None) -> dict:
    """Get current git state: branch, dirty files, recent commits."""
    cwd = Path(project_dir) if project_dir else Path.cwd()
    info = {'branch': '', 'dirty': [], 'recent_commits': [], 'is_repo': False}

    try:
        r = subprocess.run(['git', '-C', str(cwd), 'branch', '--show-current'],
                          capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            info['branch'] = r.stdout.strip()
            info['is_repo'] = True
    except: pass

    try:
        r = subprocess.run(['git', '-C', str(cwd), 'status', '--porcelain'],
                          capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            info['dirty'] = [l.strip() for l in r.stdout.strip().split('\n') if l][:20]
    except: pass

    try:
        r = subprocess.run(['git', '-C', str(cwd), 'log', '--oneline', '-5'],
                          capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            info['recent_commits'] = [l.strip() for l in r.stdout.strip().split('\n') if l]
    except: pass

    return info


def tech_stack(project_dir: str = None) -> dict:
    """Detect project tech stack from dependency files."""
    cwd = Path(project_dir) if project_dir else Path.cwd()
    stack = {}

    # Python
    req = cwd / 'requirements.txt'
    if req.exists():
        stack['python'] = True
        deps = req.read_text().strip().split('\n')[:20]
        stack['python_deps'] = [d.strip() for d in deps if d.strip() and not d.startswith('#')]

    # Node.js
    pkg = cwd / 'package.json'
    if pkg.exists():
        try:
            pj = json.loads(pkg.read_text())
            stack['node'] = True
            stack['node_deps'] = list(pj.get('dependencies', {}).keys())[:20]
            stack['node_dev_deps'] = list(pj.get('devDependencies', {}).keys())[:20]
        except: pass

    # Rust
    cargo = cwd / 'Cargo.toml'
    if cargo.exists():
        stack['rust'] = True

    # Go
    gomod = cwd / 'go.mod'
    if gomod.exists():
        stack['go'] = True

    return stack


def workspace_context(project_dir: str = None) -> str:
    """Generate workspace context for system prompt."""
    cwd = Path(project_dir) if project_dir else Path.cwd()
    parts = [f"## Workspace: {cwd}"]

    # Git status
    git = git_status(str(cwd))
    if git['is_repo']:
        parts.append(f"Branch: {git['branch']}")
        if git['dirty']:
            parts.append(f"Dirty files ({len(git['dirty'])}):")
            parts.extend(f"  {d}" for d in git['dirty'][:5])
            if len(git['dirty']) > 5:
                parts.append(f"  ... and {len(git['dirty']) - 5} more")
        if git['recent_commits']:
            parts.append("Recent commits:")
            parts.extend(f"  {c}" for c in git['recent_commits'])

    # Tech stack
    tech = tech_stack(str(cwd))
    if tech:
        parts.append("Tech stack detected:")
        if 'python' in tech:
            deps = ', '.join(tech.get('python_deps', [])[:5])
            parts.append(f"  Python (requirements.txt: {deps}...)")
        if 'node' in tech:
            deps = ', '.join(tech.get('node_deps', [])[:5])
            parts.append(f"  Node.js (package.json: {deps}...)")
        if 'rust' in tech: parts.append("  Rust (Cargo.toml)")
        if 'go' in tech: parts.append("  Go (go.mod)")

    return '\n'.join(parts)

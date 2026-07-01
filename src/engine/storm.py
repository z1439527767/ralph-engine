"""
storm.py — Ralph's codebase grounding engine.

NOT a research pipeline. NOT Stanford STORM.
This is MY tool. It runs every turn to ground me in the codebase.

Single job: given a task, find the right files fast.
  rg search → extract imports/functions/classes → map relationships → cache.

Design: single-pass, <50ms, cached. Zero web. Zero perspectives.
Matrix handles multi-perspective thinking. Storm handles file discovery.
"""
import hashlib
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

STORM_DIR = STATE_DIR / "storm"
STORM_DIR.mkdir(exist_ok=True)


@dataclass
class GroundResult:
    """What storm found in the codebase for a task."""
    task_hash: str = ""
    files: list[str] = field(default_factory=list)          # matched .py files
    file_symbols: dict = field(default_factory=dict)        # file → {funcs, classes, imports}
    file_relations: dict = field(default_factory=dict)      # file → [files it imports from]
    hit_count: int = 0                                       # total rg matches


class Grounder:
    """
    Fast single-pass codebase grounding.

    Every turn, _build_context calls ground(task).
    Result is cached by task hash — identical tasks skip re-grounding.
    """

    def __init__(self):
        self._cache: dict[str, GroundResult] = {}
        self._max_files = 12
        self._rg_timeout = 3  # seconds — must be fast

    # ── Public API ──

    def ground(self, task: str, max_files: int = 8) -> GroundResult:
        """Ground a task: find files, extract structure, map relations. Cached."""
        task_hash = hashlib.md5(task[:300].encode()).hexdigest()[:12]
        if task_hash in self._cache:
            return self._cache[task_hash]

        result = GroundResult(task_hash=task_hash)

        # Phase 1: rg search for relevant files
        keywords = self._extract_keywords(task)
        if not keywords:
            self._cache[task_hash] = result
            return result

        result.files = self._rg_search(keywords, max_files)

        # Phase 2: extract symbols from matched files
        for fp in result.files[:max_files]:
            try:
                content = safe_read_text(fp)
                if content is None:
                    result.file_symbols[fp] = {"functions": [], "classes": [], "imports": []}
                    continue
                funcs = re.findall(r"^def\s+(\w+)", content, re.MULTILINE)
                classes = re.findall(r"^class\s+(\w+)", content, re.MULTILINE)
                imports = re.findall(
                    r"^(?:from|import)\s+(\S+)", content, re.MULTILINE
                )
                result.file_symbols[fp] = {
                    "functions": funcs,
                    "classes": classes,
                    "imports": imports[:20],
                }
            except Exception:
                result.file_symbols[fp] = {"functions": [], "classes": [], "imports": []}

        # Phase 3: map file relationships
        for fp in result.files:
            syms = result.file_symbols.get(fp, {})
            imported_from_project = []
            for imp in syms.get("imports", []):
                # Check if it's a project-local import
                imp_mod = imp.lstrip(".")
                candidate = (Path(fp).parent / imp_mod.replace(".", "/")).with_suffix(".py")
                if candidate.exists():
                    imported_from_project.append(str(candidate))
            if imported_from_project:
                result.file_relations[fp] = imported_from_project

        result.hit_count = len(result.files)
        self._cache[task_hash] = result
        return result

    def context_injection(self, task: str) -> str:
        """Return a compact context string for LLM injection."""
        result = self.ground(task)
        if not result.files:
            return ""

        lines = [f"[storm: grounded {len(result.files)} files]"]
        for fp in result.files[:6]:
            syms = result.file_symbols.get(fp, {})
            funcs = syms.get("functions", [])
            classes = syms.get("classes", [])
            imports = syms.get("imports", [])
            parts = []
            if funcs:
                parts.append(f"{len(funcs)}f")
            if classes:
                parts.append(f"{len(classes)}c")
            if imports:
                parts.append(f"{len(imports)}i")
            summary = "/".join(parts) if parts else "scanned"
            lines.append(f"  {fp} ({summary})")

        # Show related file clusters
        relations = result.file_relations
        if relations:
            clusters = self._find_clusters(relations)
            if clusters:
                lines.append(f"  related: {' | '.join(clusters[:3])}")

        return "\n".join(lines)

    # ── Internal ──

    def _extract_keywords(self, task: str) -> list[str]:
        """Extract searchable keywords from a task string."""
        # Remove common noise words
        noise = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "have", "has", "had", "do", "does", "did", "will", "would",
            "can", "could", "should", "may", "might", "must", "shall",
            "to", "of", "in", "for", "on", "with", "at", "by", "from",
            "this", "that", "these", "those", "it", "its", "and", "or",
            "not", "no", "yes", "if", "else", "then", "so", "but",
            "please", "just", "also", "very", "really", "only", "now",
        }
        words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", task.lower())
        keywords = [w for w in words if w not in noise]
        return keywords[:15]

    def _rg_search(self, keywords: list[str], max_files: int) -> list[str]:
        """Run rg to find files matching keywords. src/ files first, then others."""
        if not keywords:
            return []

        pattern = "|".join(re.escape(kw) for kw in keywords[:10])
        files = []

        # ── Priority 1: src/**/*.py (exclude __pycache__) ──
        try:
            r = subprocess.run(
                [
                    "rg", "--no-heading", "-l", "--sort", "path",
                    "-g", "*.py",
                    "--iglob", "!**/__pycache__/**",
                    pattern, str(PROJECT_ROOT / "src"),
                ],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=self._rg_timeout,
                cwd=str(PROJECT_ROOT),
            )
            files = [f.strip() for f in (r.stdout or "").split("\n") if f.strip()][:max_files]
        except Exception:
            pass

        # ── Priority 2: root *.py + *.md (if we need more) ──
        if len(files) < max_files:
            try:
                r = subprocess.run(
                    [
                        "rg", "--no-heading", "-l", "--sort", "path",
                        "-g", "*.py", "-g", "*.md",
                        "--iglob", "!**/__pycache__/**",
                        "--iglob", "!**/_archive/**",
                        "--iglob", "!_*/**",
                        pattern, str(PROJECT_ROOT),
                    ],
                    capture_output=True, text=True,
                    encoding="utf-8", errors="replace",
                    timeout=self._rg_timeout,
                    cwd=str(PROJECT_ROOT),
                )
                extra = [
                    f.strip() for f in (r.stdout or "").split("\n")
                    if f.strip() and f.strip() not in files
                ][:max_files - len(files)]
                files.extend(extra)
            except Exception:
                pass

        return files[:max_files]

    def _find_clusters(self, relations: dict) -> list[str]:
        """Group related files into readable clusters."""
        clusters = []
        seen = set()
        for fp, deps in relations.items():
            if fp in seen:
                continue
            cluster = {fp}
            for dep in deps:
                cluster.add(dep)
                seen.add(dep)
            seen.add(fp)
            if len(cluster) > 1:
                names = [Path(f).name for f in cluster]
                clusters.append(" ↔ ".join(sorted(names)[:3]))
        return clusters


# ── Singleton + Hook ──
_grounder: Grounder | None = None


def get_grounder() -> Grounder:
    global _grounder
    if _grounder is None:
        _grounder = Grounder()
    return _grounder


def _storm_on_context_build(user_input: str, ctx_parts: list):
    """Ground every task: find files, inject compact summary."""
    if len(user_input) < 10:
        return
    g = get_grounder()
    ctx = g.context_injection(user_input[:300])
    if ctx:
        ctx_parts.append(ctx)


RALPH_HOOKS = {
    "on_context_build": _storm_on_context_build,
}

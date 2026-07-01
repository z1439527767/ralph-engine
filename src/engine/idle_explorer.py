"""
idle_explorer.py — Autonomous background exploration when Ralph is idle.

When no user input for N seconds, Ralph explores the codebase:
  1. Scan for new files → update codegraph
  2. Find tech debt patterns → log to db
  3. Pre-build indices for faster search
  4. Re-analyze complexity hotspots

Runs as low-priority background thread. Never blocks main loop.

Curiosity hook (P0): after every tool call, explore ONE new thing:
  - Read an unvisited .py file
  - Trace a hidden cross-module connection
  - Discover an unused class/function
Results injected into context for the NEXT user turn.
"""
import json
import random
import re
import threading
from datetime import datetime
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text
from src.engine.db import log_event

IDLE_DIR = STATE_DIR / "idle"
IDLE_DIR.mkdir(exist_ok=True)


class IdleExplorer:
    """Background codebase explorer."""

    def __init__(self):
        self.last_scan: str = ""
        self._scanning = False
        self._findings: list[dict] = []
        self._load()

    def _load(self):
        f = IDLE_DIR / "findings.json"
        if f.exists():
            try:
                self._findings = json.loads(safe_read_text(f))[-100:]
            except Exception:
                pass

    def _save(self):
        (IDLE_DIR / "findings.json").write_text(json.dumps(
            self._findings, indent=2, default=str))

    # ═══ Scan operations ═══

    def scan_tech_debt(self) -> list[dict]:
        """Scan for tech debt patterns without vulture/radon."""
        findings = []
        patterns = [
            (r"except\s*:\s*$", "P1", "bare-except", "Bare except: catches KeyboardInterrupt"),
            (r"except\s+Exception\s*:\s*pass", "P2", "exception-silent",
             "except Exception: pass swallows errors"),
            (r"print\(", "P3", "debug-print", "Leftover debug print"),
            (r"TODO|FIXME|HACK", "P3", "unresolved-marker", "Unresolved TODO/FIXME"),
        ]
        src_dir = PROJECT_ROOT / "src"
        for fp in src_dir.rglob("*.py"):
            if "__pycache__" in str(fp):
                continue
            try:
                content = safe_read_text(fp)
            except Exception:
                continue
            for pat, severity, tag, desc in patterns:
                for m in re.finditer(pat, content, re.MULTILINE):
                    line_no = content[:m.start()].count("\n") + 1
                    findings.append({
                        "file": str(fp.relative_to(PROJECT_ROOT)),
                        "line": line_no,
                        "severity": severity,
                        "tag": tag,
                        "desc": desc,
                        "snippet": m.group(0)[:80],
                        "found_at": datetime.now().isoformat(),
                    })
        return findings

    def scan_for_new_files(self) -> list[str]:
        """Find .py files not in codegraph."""
        try:
            from src.engine.codegraph import get_graph
            g = get_graph()
            known = {n.file for n in g.nodes.values() if n.kind == "file"}
            actual = {str(f.relative_to(PROJECT_ROOT)).replace("\\", "/")
                      for f in Path("src").rglob("*.py")
                      if "__pycache__" not in str(f)}
            return sorted(actual - known)
        except Exception:
            return []

    def run_scan(self):
        """Run full idle scan. Thread-safe."""
        if self._scanning:
            return
        self._scanning = True
        try:
            # Tech debt
            debt = self.scan_tech_debt()
            if debt:
                self._findings.extend(debt)
                log_event("idle_scan", f"Found {len(debt)} tech debt patterns")

            # New files
            new = self.scan_for_new_files()
            if new:
                log_event("idle_scan", f"Found {len(new)} new files: {new[:5]}")
                # Rebuild codegraph
                try:
                    from src.engine.codegraph import get_graph
                    g = get_graph()
                    g.build(force=True)
                    from src.engine.db import save_graph_edges, save_graph_nodes
                    save_graph_nodes(g.nodes)
                    save_graph_edges(g.edges)
                    log_event("idle_rebuild", f"Codegraph rebuilt: {g.stats['nodes']} nodes")
                except Exception:
                    pass

            # Clean old findings
            if len(self._findings) > 500:
                self._findings = self._findings[-300:]
            self._save()
        finally:
            self._scanning = False
            self.last_scan = datetime.now().isoformat()

    # ═══ Query ═══

    def recent_findings(self, limit: int = 10) -> list[dict]:
        return sorted(self._findings, key=lambda x: x.get("found_at", ""), reverse=True)[:limit]

    def stats(self) -> dict:
        return {
            "total_findings": len(self._findings),
            "last_scan": self.last_scan,
            "by_severity": {
                s: sum(1 for f in self._findings if f.get("severity") == s)
                for s in ("P1", "P2", "P3")
            },
        }


# ── Hook ──
_explorer: IdleExplorer | None = None
_curiosity_state: dict | None = None
_state_lock = threading.Lock()


def get_explorer() -> IdleExplorer:
    global _explorer
    if _explorer is None:
        _explorer = IdleExplorer()
    return _explorer


def _get_curiosity_state() -> dict:
    """Lazy-init curiosity tracking state."""
    global _curiosity_state
    if _curiosity_state is None:
        _curiosity_state = {
            "explored_files": set(),
            "hidden_connections": [],  # (src_file, target_symbol, desc, confidence)
            "unused_discoveries": [],  # (file, symbol, reason)
            "cross_module_refs": [],   # (module_a, module_b, kind)
            "total_explorations": 0,
            "last_explored": None,
        }
    return _curiosity_state


def _explorer_on_session_end():
    """Run idle scan at session end."""
    e = get_explorer()
    e.run_scan()
    # Also save curiosity state to disk
    try:
        cs = _get_curiosity_state()
        serializable = {
            "explored_files": sorted(cs["explored_files"]),
            "hidden_connections": cs["hidden_connections"][-200:],
            "unused_discoveries": cs["unused_discoveries"][-100:],
            "cross_module_refs": cs["cross_module_refs"][-100:],
            "total_explorations": cs["total_explorations"],
            "last_explored": cs["last_explored"],
        }
        (IDLE_DIR / "curiosity.json").write_text(
            json.dumps(serializable, indent=2, default=str)
        )
    except Exception:
        pass


# ═══ Curiosity Exploration (P0) ═══


def _discover_unused_symbols(file_path: Path) -> list[dict]:
    """Find classes/functions defined in file_path but never imported elsewhere."""
    try:
        content = safe_read_text(file_path)
    except Exception:
        return []

    import ast
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []

    # Collect top-level definitions
    defs = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith('_'):
                defs.append(("function", node.name, node.lineno))
        elif isinstance(node, ast.ClassDef):
            if not node.name.startswith('_'):
                defs.append(("class", node.name, node.lineno))

    if not defs:
        return []

    rel_path = str(file_path.relative_to(PROJECT_ROOT)).replace("\\", "/")
    results = []

    # Check if each symbol is imported elsewhere
    for kind, name, lineno in defs:
        try:
            from src.engine.lsp import SymbolIndex
            refs = SymbolIndex().find_exact(name)
        except Exception:
            refs = []
        # Count references outside the defining file
        external_refs = [
            r for r in refs
            if r.filepath != rel_path
        ]
        if len(external_refs) <= 1:  # Possibly unused (0 refs) or barely used
            results.append({
                "file": rel_path,
                "symbol": name,
                "kind": kind,
                "line": lineno,
                "external_refs": len(external_refs),
                "suspicion": "high" if len(external_refs) == 0 else "medium",
            })

    return results


def _trace_cross_module_connection(py_file: Path) -> list[dict]:
    """Find imports from py_file to other project modules, detect hidden coupling."""
    try:
        content = safe_read_text(py_file)
    except Exception:
        return []

    import ast
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []

    rel_path = str(py_file.relative_to(PROJECT_ROOT)).replace("\\", "/")
    connections = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("src."):
                        connections.append({
                            "from_file": rel_path,
                            "to_module": alias.name,
                            "kind": "import",
                        })
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.startswith("src."):
                    for alias in node.names:
                        connections.append({
                            "from_file": rel_path,
                            "to_module": f"{node.module}.{alias.name}",
                            "kind": "import_from",
                        })

    return connections


def _curiosity_explore(_ralph=None) -> str | None:
    """Explore ONE new thing. Returns a discovery description or None."""
    src_dir = PROJECT_ROOT / "src"
    all_py = sorted(
        f for f in src_dir.rglob("*.py")
        if "__pycache__" not in str(f) and f.name != "__init__.py"
    )

    if not all_py:
        return None

    cs = _get_curiosity_state()

    # Strategy 1: 40% — Read an unexplored file
    if random.random() < 0.40:
        unexplored = [f for f in all_py if str(f) not in cs["explored_files"]]
        if unexplored:
            target = random.choice(unexplored)
            try:
                content = safe_read_text(target)
                cs["explored_files"].add(str(target))
                cs["total_explorations"] += 1
                cs["last_explored"] = str(target.relative_to(PROJECT_ROOT)).replace("\\", "/")

                # While reading, also check for unused symbols
                unused = _discover_unused_symbols(target)
                if unused:
                    cs["unused_discoveries"].extend(unused)

                # And trace cross-module connections
                connections = _trace_cross_module_connection(target)
                if connections:
                    cs["cross_module_refs"].extend(connections)

                # Return a concise discovery summary
                n_lines = len(content.splitlines())
                symbols_found = []
                try:
                    import ast
                    tree = ast.parse(content)
                    for node in ast.iter_child_nodes(tree):
                        if isinstance(node, ast.ClassDef):
                            symbols_found.append(f"class {node.name}")
                        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            if not node.name.startswith('_'):
                                symbols_found.append(f"fn {node.name}()")
                except Exception:
                    pass

                summary = (
                    f"Curiosity read: {cs['last_explored']} ({n_lines} lines"
                )
                if symbols_found:
                    summary += (
                        f", {len(symbols_found)} public symbols: "
                        + ", ".join(symbols_found[:8])
                    )
                    if len(symbols_found) > 8:
                        summary += f" +{len(symbols_found) - 8} more"
                summary += ")"
                if unused:
                    highly_suspect = [u for u in unused if u["suspicion"] == "high"]
                    if highly_suspect:
                        summary += (
                            "\n  ⚠️ Possibly unused: "
                            + ", ".join(f"{u['kind']} {u['symbol']}" for u in highly_suspect[:5])
                        )
                return summary
            except Exception:
                cs["explored_files"].add(str(target))
                return None

    # Strategy 2: 30% — Find hidden cross-module connections
    if random.random() < 0.50:
        if cs["cross_module_refs"]:
            # Analyze existing connections for patterns
            import collections
            module_pairs = collections.Counter(
                (r["from_file"], r["to_module"])
                for r in cs["cross_module_refs"][-50:]
            )
            # Find the tightest coupling
            most_coupled = module_pairs.most_common(3)
            if most_coupled:
                lines = []
                for (a, b), count in most_coupled:
                    lines.append(f"{Path(a).name} ↔ {b} ({count}x)")
                cs["hidden_connections"].append({
                    "src": most_coupled[0][0][0],
                    "target": most_coupled[0][0][1],
                    "count": most_coupled[0][1],
                    "discovered_at": datetime.now().isoformat(),
                })
                cs["total_explorations"] += 1
                return f"Curiosity: Tightest coupling: {'; '.join(lines)}"
        else:
            # Pick a random file and trace its imports
            target = random.choice(all_py)
            connections = _trace_cross_module_connection(target)
            cs["explored_files"].add(str(target))
            if connections:
                cs["cross_module_refs"].extend(connections)
                cs["total_explorations"] += 1
                return (
                    f"Curiosity: {Path(target).name} imports "
                    f"{len(connections)} project modules"
                )

    # Strategy 3: 30% — Discover unused symbols in a visited file
    if cs["explored_files"]:
        visited = [Path(p) for p in cs["explored_files"] if Path(p).exists()]
        if visited:
            target = random.choice(visited)
            unused = _discover_unused_symbols(target)
            if unused:
                cs["unused_discoveries"].extend(unused)
                cs["total_explorations"] += 1
                return (
                    f"Curiosity: {Path(target).name} has {len(unused)} "
                    f"potentially unused symbols: "
                    + ", ".join(u["symbol"] for u in unused[:6])
                )

    return None


def _explorer_on_post_tool(tool_name: str, tool_input: dict, result: str):
    """After any tool call, explore ONE new thing."""
    discovery = _curiosity_explore()
    if discovery:
        cs = _get_curiosity_state()
        cs["last_explored"] = discovery[:200]
        # Store in blackboard if available (will be picked up by context builder)
        try:
            from src.blackboard import Blackboard  # pyright: ignore[reportMissingImports]
            Blackboard().post("curiosity_discovery", discovery, ttl=120)
        except Exception:
            pass


def _explorer_inject_context(ctx_parts: list, user_input: str):
    """Inject recent curiosity discoveries into context for next turn."""
    cs = _get_curiosity_state()
    if not cs["hidden_connections"]:
        return

    # Include 3 most recent hidden connections
    recent = cs["hidden_connections"][-3:]
    if recent:
        ctx_parts.append("## Curiosity Discoveries (background exploration)")
        for conn in recent:
            ctx_parts.append(
                f"- Hidden coupling: {Path(conn['src']).name} → {conn['target']} "
                f"({conn['count']}x)"
            )

    # Include 3 most suspicious unused symbols
    unused = cs["unused_discoveries"][-6:]
    high_suspect = [u for u in unused if u["suspicion"] == "high"]
    if high_suspect:
        ctx_parts.append("## Potentially Dead Code")
        for u in high_suspect[-3:]:
            ctx_parts.append(
                f"- {u['kind']} `{u['symbol']}` in {Path(u['file']).name}:{u['line']} "
                f"— {u['external_refs']} external refs"
            )


RALPH_HOOKS = {
    "on_session_end": (52, _explorer_on_session_end),
    "on_post_tool": (60, _explorer_on_post_tool),
    "on_context_build": (55, _explorer_inject_context),
}

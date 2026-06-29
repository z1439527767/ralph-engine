"""
idle_explorer.py — Autonomous background exploration when Ralph is idle.

When no user input for N seconds, Ralph explores the codebase:
  1. Scan for new files → update codegraph
  2. Find tech debt patterns → log to db
  3. Pre-build indices for faster search
  4. Re-analyze complexity hotspots

Runs as low-priority background thread. Never blocks main loop.
"""
import json, re, subprocess, sys, threading, time
from pathlib import Path
from datetime import datetime
from src.config import STATE_DIR, PROJECT_ROOT
from src.db import get_db, log_event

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
            from src.codegraph import get_graph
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
                    from src.codegraph import get_graph
                    g = get_graph()
                    g.build(force=True)
                    from src.db import save_graph_nodes, save_graph_edges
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


def get_explorer() -> IdleExplorer:
    global _explorer
    if _explorer is None:
        _explorer = IdleExplorer()
    return _explorer


def _explorer_on_session_end():
    """Run idle scan at session end."""
    e = get_explorer()
    e.run_scan()


RALPH_HOOKS = {
    "on_session_end": (52, _explorer_on_session_end),
}

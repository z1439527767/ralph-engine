"""
exploration_memory.py — LLM exploration crystallized into permanent knowledge.

Every time LLM successfully uses Glob, Grep, Read, or FindReferences to discover
a file or pattern, the exploration is recorded. When the same discovery repeats
3+ times, it's crystallized into a permanent codegraph edge or oracle lookup.

This is the feedback loop that makes Ralph GET SMARTER every session:
  Session 1: LLM discovers that _check_none_concat_content lives in gates.py
  Session 2: Storm grounding finds it immediately (cached)
  Session 3: Pattern is in codegraph edges, no LLM needed at all

Hermes-like: structured training data from successful tool calls.
NoResearch-like: batch verification before crystallization.
"""
import json
import time

from src.engine.config import STATE_DIR, safe_read_text
from src.engine.db import log_event

EXPLORE_DIR = STATE_DIR / "exploration"
EXPLORE_DIR.mkdir(exist_ok=True)


class ExplorationMemory:
    """
    Watches successful LLM explorations and crystallizes repeating patterns.

    Three tiers:
      L1: raw observation — tool call succeeded, record what was found
      L2: pattern emergence — same file+pattern found 3 times, promote to edge
      L3: crystallization — create permanent codegraph edge / oracle lookup
    """

    def __init__(self):
        self.observations: list[dict] = []
        self.patterns: dict[str, dict] = {}   # signature → {count, crystallized}
        self._crystallized: set = set()        # signatures already promoted
        self._load()

    def _load(self):
        f = EXPLORE_DIR / "observations.json"
        if f.exists():
            try:
                data = json.loads(safe_read_text(f))
                self.observations = data.get("observations", [])[-500:]
                self.patterns = data.get("patterns", {})
                self._crystallized = set(data.get("crystallized", []))
            except Exception:
                pass

    def _save(self):
        (EXPLORE_DIR / "observations.json").write_text(json.dumps({
            "observations": self.observations[-500:],
            "patterns": self.patterns,
            "crystallized": list(self._crystallized),
        }, indent=2, default=str))

    # ═══ Observe ═══

    def observe(self, tool_name: str, tool_input: dict, result: str):
        """Record a successful exploration. Skip ERROR results."""
        if result.startswith("ERROR:") or len(result) < 10:
            return

        entry = {
            "tool": tool_name,
            "input_summary": str(tool_input)[:200],
            "result_summary": result[:300],
            "ts": time.time(),
        }

        # Extract discovered files/patterns
        if tool_name in ("Glob", "Grep", "BatchGrep", "FindReferences"):
            files = self._extract_files(result)
            if files:
                entry["discovered_files"] = files

        if tool_name == "Read":
            fp = tool_input.get("file_path", "")
            if fp:
                entry["discovered_files"] = [fp]

        self.observations.append(entry)

        # Build signature for pattern detection
        if "discovered_files" in entry:
            for f in entry["discovered_files"][:5]:
                sig = f"{tool_name}|{f}"
                if sig not in self.patterns:
                    self.patterns[sig] = {"count": 0, "first_seen": time.time(), "crystallized": False}
                self.patterns[sig]["count"] += 1
                self.patterns[sig]["last_seen"] = time.time()

                # Crystallize at count >= 3
                if self.patterns[sig]["count"] >= 3 and sig not in self._crystallized:
                    self._crystallize(tool_name, f, sig)

        if len(self.observations) > 1000:
            self.observations = self.observations[-500:]
        self._save()

    def _extract_files(self, result: str) -> list[str]:
        """Extract .py file paths from tool output."""
        import re
        files = []
        for line in result.split("\n"):
            m = re.search(r"(src/[\w/]+\.py)", line)
            if m:
                files.append(m.group(1))
        return list(set(files))[:10]

    # ═══ Crystallize ═══

    def _crystallize(self, tool_name: str, filepath: str, sig: str):
        """Promote a repeated exploration into permanent knowledge."""
        self._crystallized.add(sig)
        self.patterns[sig]["crystallized"] = True

        # Add to codegraph if available
        try:
            from src.engine.codegraph import get_graph
            g = get_graph()
            # Ensure file is in graph
            g.build(incremental=True)
        except Exception:
            pass

        # Record as oracle knowledge
        try:
            from src.engine.db import save_oracle_error
            save_oracle_error(
                tool_name,
                f"exploration|{filepath}",
                f"Discovered through exploration: {filepath} via {tool_name}",
                f"Direct access: Read({filepath})"
            )
        except Exception:
            pass

        log_event("crystallize", f"{sig}: {self.patterns[sig]['count']}x exploration → crystallized")

        # ── Learning Loop 4: Exploration→Lesson ──
        # When a file exploration pattern crystallizes (3+ repeated successes),
        # absorb it as a permanent lesson. Future sessions will see this in
        # black_hole context injection — LLM learns "Read(X) works" without
        # needing to re-explore.
        try:
            from src.engine.black_hole import absorb as bh_absorb
            bh_absorb(
                summary=f"Discovered: {filepath} via {tool_name} "
                        f"({self.patterns[sig]['count']}x confirmed)",
                fix=f"Direct access: use Read({filepath}) to find content. "
                    f"No need to search again.",
                category="exploration",
                severity="low",
                source="exploration_memory",
                fingerprints=f"{tool_name} {filepath}"
            )
        except Exception:
            pass

    # ═══ Query ═══

    def known_files(self, min_count: int = 2) -> list[str]:
        """Files that have been explored enough to be considered known."""
        return [
            sig.split("|", 1)[1]
            for sig, p in self.patterns.items()
            if p["count"] >= min_count and "|" in sig
        ]

    def context_injection(self) -> str:
        """Generate context about what explorations have been crystallized."""
        crystallized = [
            (sig, p) for sig, p in self.patterns.items()
            if p.get("crystallized") and "|" in sig
        ]
        if not crystallized:
            return ""

        recent = sorted(crystallized, key=lambda x: -x[1].get("last_seen", 0))[:5]
        lines = ["[exploration] Crystallized knowledge (no LLM search needed):"]
        for sig, p in recent:
            tool, f = sig.split("|", 1)
            lines.append(f"  {f} — found {p['count']}x via {tool}")
        return "\n".join(lines)

    @property
    def stats(self) -> dict:
        return {
            "total_observations": len(self.observations),
            "patterns_tracked": len(self.patterns),
            "crystallized": len(self._crystallized),
        }


# ── Hook ──
_memory: ExplorationMemory | None = None


def get_exploration_memory() -> ExplorationMemory:
    global _memory
    if _memory is None:
        _memory = ExplorationMemory()
    return _memory


def _explore_on_post_tool(tool_name: str, tool_input: dict, result: str):
    """Watch every successful tool call for exploration patterns."""
    if tool_name in ("Read", "Glob", "Grep", "BatchGrep", "FindReferences"):
        em = get_exploration_memory()
        em.observe(tool_name, tool_input, result)


def _explore_on_context_build(user_input: str, ctx_parts: list):
    """Inject crystallized exploration knowledge."""
    em = get_exploration_memory()
    ctx = em.context_injection()
    if ctx:
        ctx_parts.append(ctx)


RALPH_HOOKS = {
    "on_post_tool": (45, _explore_on_post_tool),
    "on_context_build": (48, _explore_on_context_build),
}

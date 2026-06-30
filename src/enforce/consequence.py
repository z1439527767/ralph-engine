"""
consequence.py — Enforcement consequence log & dashboard.

Every gate block, verify failure, or compliance violation leaves a trace.
This module records what happened, why, and what happened next —
turning enforcement from an invisible wall into a visible feedback loop.
"""
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from src.config import STATE_DIR, safe_read_text

_CONS_DIR = STATE_DIR / "enforce_consequences"
_CONS_DIR.mkdir(parents=True, exist_ok=True)
_LOG = _CONS_DIR / "consequences.jsonl"


def record(gate: str, tool: str, reason: str, file_path: str = "",
           consequence: str = "blocked", severity: str = "info",
           command: str = ""):
    """Record a single enforcement action.

    gate: pregate, postgate, verify, compliance, audit, immune, black_hole
    tool: Read, Write, Edit, Bash, etc.
    reason: why blocked/failed
    file_path: affected file (may be empty)
    consequence: blocked, warned, auto_healed, retried, manual_fix
    command: the Bash command text (for DESTRUCTIVE/PRECOMMIT blocks)
    """
    entry = {
        "ts": datetime.now().isoformat(),
        "gate": gate,
        "tool": tool,
        "reason": reason[:200],
        "file": file_path,
        "consequence": consequence,
        "severity": severity,
    }
    if command:
        entry["command"] = command[:500]
    with open(_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def report(hours: float = 24.0) -> str:
    """Generate a human-readable enforcement consequence report."""
    if not _LOG.exists():
        return "No enforcement events recorded yet."

    cutoff = datetime.now() - timedelta(hours=hours)
    entries = []
    try:
        content = safe_read_text(str(_LOG))
        if content is None:
            return "Error reading consequence log."
        for line in content.splitlines():
            if line.strip():
                e = json.loads(line)
                if datetime.fromisoformat(e["ts"]) > cutoff:
                    entries.append(e)
    except Exception:
        return "Error reading consequence log."

    if not entries:
        return "No enforcement events in last {}h.".format(hours)

    gate_counter = Counter(e["gate"] for e in entries)
    tool_counter = Counter(e["tool"] for e in entries)
    blocked = [e for e in entries if e["consequence"] == "blocked"]
    warned = [e for e in entries if e["consequence"] == "warned"]

    lines = [
        f"Enforcement Report (last {hours}h)",
        f"  Total actions: {len(entries)}",
        f"  By gate: {dict(gate_counter.most_common(8))}",
        f"  By tool: {dict(tool_counter.most_common(5))}",
        f"  Blocked: {len(blocked)} | Warned: {len(warned)}",
        "  Recent (last 5):",
    ]
    for e in entries[-5:]:
        lines.append(
            "    [{gate}] {tool} on {file}: {reason} -> {consequence}".format(
                gate=e["gate"],
                tool=e["tool"],
                file=e.get("file", "?") or "?",
                reason=e["reason"][:60],
                consequence=e["consequence"],
            )
        )
    return "\n".join(lines)


def summary_tag():
    """Single-line context tag for LLM injection. Empty if nothing significant."""
    if not _LOG.exists():
        return ""

    cutoff = datetime.now() - timedelta(hours=4)
    recent = []
    try:
        content = safe_read_text(str(_LOG))
        if content is None:
            return ""
        for line in content.splitlines():
            if line.strip():
                e = json.loads(line)
                if datetime.fromisoformat(e["ts"]) > cutoff:
                    recent.append(e)
    except Exception:
        return ""

    blocked = [e for e in recent if e["consequence"] == "blocked"]
    if not blocked:
        return ""

    top_gate = Counter(e["gate"] for e in blocked).most_common(1)[0]
    top_tool = Counter(e["tool"] for e in blocked).most_common(1)[0]
    return (
        "[enforce] {count} blocks in 4h — #{top_gate} on {top_tool} "
        "most frequent. Review enforcement patterns?".format(
            count=len(blocked),
            top_gate=top_gate[0],
            top_tool=top_tool[0],
        )
    )

def consequence_chain(tool: str, file_path: str) -> str:
    """Trace what happens if a tool fails right now.

    Returns a human-readable consequence chain:
      Write src/core.py → syntax error → _post_turn_audit catches it
      → system message injected → LLM sees [audit] COMPILATION FAILURE
      → LLM fixes next turn → verified green

    This is the "worst case visualizer" — turns invisible enforcement
    into a visible cause-effect chain.
    """
    chain = []
    name = str(Path(file_path).name) if file_path else "unknown"

    if tool in ("Write", "Edit", "SafeEdit"):
        chain.append(
            "{} {} — if syntax error, _post_turn_audit() runs py_compile".format(
                tool, name
            )
        )
        chain.append(
            "  → COMPILATION FAILURE injected as system message"
        )
        chain.append(
            "  → LLM sees '[audit] COMPILATION FAILURE' next turn"
        )
        chain.append(
            "  → LLM fixes the error → re-verified → task_queue gets fix task"
        )
        chain.append(
            "  → If unfixed: 2nd turn same error → anomaly_detector fires"
        )
        chain.append(
            "  → If 3x: black_hole absorbs lesson → system prompt warns"
        )
    elif tool == "Bash":
        chain.append(
            "{} — output captured, encoding='utf-8' errors='replace'".format(tool)
        )
        chain.append(
            "  → If crash: selfheal tries auto-fix once"
        )
        chain.append(
            "  → If still fails: error_db.add() → black_hole.absorb()"
        )
        chain.append(
            "  → compliance PATTERN triggers at 3x"
        )
    elif tool == "Read":
        chain.append(
            "{} {} — if file missing, ERROR: returned".format(tool, name)
        )
        chain.append(
            "  → LLM gets the error string immediately"
        )
        chain.append(
            "  → No further enforcement chain (Read is safe)"
        )
    else:
        chain.append(
            "{} {} — ERROR: returned directly to LLM".format(tool, name)
        )
        chain.append(
            "  → If 3x same error: compliance pattern → prevention rule"
        )

    # Always include: what if user frustration
    chain.append(
        "  → If user shows friction: user_adaptation drive fires"
    )

    return "\n".join(chain)


def summary_tag() -> str:
    """Return a compact summary tag of recent enforcement activity.

    Format: 'BLK3/WRN1' meaning 3 blocked + 1 warned in last 4 hours.
    Returns empty string if no log exists.
    """
    if not _LOG.exists():
        return ""

    cutoff = datetime.now() - timedelta(hours=4)
    recent = []
    try:
        content = safe_read_text(str(_LOG))
        if content is None:
            return ""
        for line in content.splitlines():
            if line.strip():
                e = json.loads(line)
                if datetime.fromisoformat(e["ts"]) > cutoff:
                    recent.append(e)
    except Exception:
        return ""

    blocked = [e for e in recent if e["consequence"] == "blocked"]
    if not blocked:
        return ""

    top_gate = Counter(e["gate"] for e in blocked).most_common(1)[0]
    top_tool = Counter(e["tool"] for e in blocked).most_common(1)[0]
    return (
        "[enforce] {count} blocks in 4h — #{top_gate} on {top_tool} "
        "most frequent. Review enforcement patterns?".format(
            count=len(blocked),
            top_gate=top_gate[0],
            top_tool=top_tool[0],
        )
    )

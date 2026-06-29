"""
goal_engine.py — Autonomous goal pursuit with DAG tracking.

Every task assigned to Ralph becomes a Goal with sub-goals.
Matrix decomposes → GoalEngine tracks → SelfEvaluate verifies.

States: pending → decomposed → in_progress → verifying → done | blocked

Hooks: on_context_build injects active goal status.
"""
import hashlib, json
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from src.config import STATE_DIR
from src.db import get_db, log_event

GOAL_DIR = STATE_DIR / "goals"
GOAL_DIR.mkdir(exist_ok=True)


class Goal:
    """A goal Ralph is pursuing."""
    __slots__ = ("id", "title", "status", "sub_goals", "started_at",
                 "completed_at", "verification", "notes")
    def __init__(self, title: str):
        self.id = hashlib.md5(f"{title}:{datetime.now().isoformat()}".encode()).hexdigest()[:10]
        self.title = title[:200]
        self.status = "pending"  # pending, decomposed, in_progress, verifying, done, blocked
        self.sub_goals: list[dict] = []  # [{id, desc, status, agent, result}]
        self.started_at = datetime.now().isoformat()
        self.completed_at = ""
        self.verification: dict = {}
        self.notes: list[str] = []


class GoalEngine:
    """Tracks goal decomposition and progress via DAG."""

    def __init__(self):
        self.active: dict[str, Goal] = {}
        self.history: list[dict] = []
        self._load()

    def _load(self):
        f = GOAL_DIR / "history.json"
        if f.exists():
            try:
                self.history = json.loads(safe_read_text(f))[-50:]
            except Exception:
                pass

    def _save(self):
        (GOAL_DIR / "history.json").write_text(
            json.dumps(self.history, indent=2, default=str))

    def start(self, user_input: str) -> Goal:
        g = Goal(user_input[:200])
        self.active[g.id] = g
        log_event("goal_start", f"{g.id}: {g.title[:100]}")
        return g

    def decompose(self, goal_id: str, sub_goals: list[str], agents: list[str]):
        g = self.active.get(goal_id)
        if not g:
            return
        g.sub_goals = [
            {"id": f"{goal_id}.{i}", "desc": s[:150], "status": "pending",
             "agent": agents[i] if i < len(agents) else "implementer",
             "result": ""}
            for i, s in enumerate(sub_goals)
        ]
        g.status = "decomposed"
        log_event("goal_decomposed", f"{goal_id}: {len(g.sub_goals)} sub-goals")

    def begin(self, goal_id: str):
        g = self.active.get(goal_id)
        if g:
            g.status = "in_progress"

    def mark_step_done(self, goal_id: str, sub_id: str, result: str):
        g = self.active.get(goal_id)
        if not g:
            return
        for sg in g.sub_goals:
            if sg["id"] == sub_id:
                sg["status"] = "done"
                sg["result"] = result[:500]
                break
        if all(sg["status"] == "done" for sg in g.sub_goals):
            g.status = "verifying"
            log_event("goal_verifying", f"{goal_id}: all steps done")

    def verify_and_close(self, goal_id: str, success: bool, evidence: str = ""):
        g = self.active.get(goal_id)
        if not g:
            return
        g.status = "done" if success else "blocked"
        g.completed_at = datetime.now().isoformat()
        g.verification = {"success": success, "evidence": evidence[:500]}
        g.notes.append(evidence[:300])
        self.history.append({
            "id": g.id, "title": g.title, "status": g.status,
            "sub_goals": len(g.sub_goals),
            "started": g.started_at, "completed": g.completed_at,
            "success": success,
        })
        if len(self.history) > 200:
            self.history = self.history[-100:]
        self._save()
        log_event("goal_closed",
                  f"{goal_id}: {'SUCCESS' if success else 'BLOCKED'} — {evidence[:200]}")
        del self.active[goal_id]

    def pending_count(self) -> int:
        return len(self.active)

    def context_injection(self) -> str:
        if not self.active:
            return ""
        parts = ["[goals] Active:"]
        for g in list(self.active.values())[:3]:
            done = sum(1 for sg in g.sub_goals if sg["status"] == "done")
            total = max(len(g.sub_goals), 1)
            bar = "*" * int(done / max(total, 1) * 10) + "-" * (10 - int(done / max(total, 1) * 10))
            parts.append(f"  [{bar}] {g.title[:80]} ({done}/{total})")
        return "\n".join(parts)

    @property
    def stats(self) -> dict:
        total = len(self.history)
        succeeded = sum(1 for h in self.history if h.get("success"))
        return {
            "active": len(self.active),
            "history_total": total,
            "success_rate": round(succeeded / max(total, 1) * 100, 1),
        }


# ── Hook ──
_engine: GoalEngine | None = None


def get_goal_engine() -> GoalEngine:
    global _engine
    if _engine is None:
        _engine = GoalEngine()
    return _engine


def _goal_on_context_build(user_input: str, ctx_parts: list):
    ge = get_goal_engine()
    # Start a new goal for non-trivial input
    if len(user_input) > 30:
        g = ge.start(user_input)

        # Auto-decompose using matrix if available
        try:
            from src.matrix import MatrixOrchestrator
            orch = MatrixOrchestrator()
            orch.decompose(user_input[:300])
            agents = []
            sub_goals = []
            for nid in sorted(orch.dag.nodes, key=lambda n:
                    orch.dag.nodes[n].get("deps", []).__len__()):
                node = orch.dag.nodes[nid]
                agent = node.get("agent", "implementer")
                task = node.get("task", "")[:150]
                if agent and task:
                    agents.append(agent)
                    sub_goals.append(task)
            if len(sub_goals) >= 2:
                ge.decompose(g.id, sub_goals, agents)
                ge.begin(g.id)
        except Exception:
            pass

        ctx = ge.context_injection()
        if ctx:
            ctx_parts.append(ctx)


RALPH_HOOKS = {
    "on_context_build": (55, _goal_on_context_build),
}

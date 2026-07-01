"""
goal_engine.py — Autonomous goal pursuit with DAG tracking.

Every task assigned to Ralph becomes a Goal with sub-goals.
Matrix decomposes → GoalEngine tracks → SelfEvaluate verifies.

States: pending → decomposed → in_progress → verifying → done | blocked

Hooks: on_context_build injects active goal status.
"""
import hashlib
import json
from datetime import datetime

from src.engine.config import STATE_DIR, safe_read_text
from src.engine.db import log_event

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
        title = user_input[:200]
        # Dedup: if an identical title is already active, return the existing goal
        for existing in self.active.values():
            if existing.title == title:
                return existing
        g = Goal(title)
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

    def purge_stale(self, max_age_minutes: int = 30):
        """Remove active goals older than max_age_minutes that have zero progress.

        Called by heartbeat to prevent stale error-echo goals from accumulating.
        """
        now = datetime.now()
        stale_ids = []
        for gid, g in self.active.items():
            try:
                age = (now - datetime.fromisoformat(g.started_at)).total_seconds() / 60
            except (ValueError, TypeError):
                age = 999
            if age > max_age_minutes and all(sg["status"] == "pending" for sg in g.sub_goals):
                stale_ids.append(gid)
        for gid in stale_ids:
            self.verify_and_close(gid, success=False, evidence="Auto-purged: stale with no progress")

    # ── Hook-noise patterns: goal titles that are engine-internal echo ──
    _HOOK_NOISE_PREFIXES = (
        "[hook] on_post_tool error:",
        "[hook] on_post_edit error:",
        "[hook] on_pre_tool error:",
        "[hook] on_context_build error:",
        "[hook] on_init error:",
        "[hook] on_session_end error:",
    )

    def purge_hook_noise(self):
        """Close goals whose titles are hook-error echoes."""
        noise_ids = []
        for gid, g in self.active.items():
            title = g.title.strip()
            for prefix in self._HOOK_NOISE_PREFIXES:
                if title.startswith(prefix):
                    noise_ids.append(gid)
                    break
        for gid in noise_ids:
            self.verify_and_close(gid, success=False, evidence="Auto-purged: hook noise goal")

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
    # Purge any hook-noise goals that accumulated from prior runs
    ge.purge_hook_noise()

    # Start a new goal for non-trivial input, but skip error echoes
    # and hook noise that would create recursive goals.
    if len(user_input) > 30:
        stripped = user_input.strip()
        # Broad filter: any input containing hook error patterns is noise
        if any(noise in stripped for noise in ge._HOOK_NOISE_PREFIXES):
            ctx = ge.context_injection()
            if ctx:
                ctx_parts.append(ctx)
            return
        if stripped.startswith(("[hook]", "ERROR:", "[internal]", "[goals]")):
            # Don't create goals from engine-internal noise.
            ctx = ge.context_injection()
            if ctx:
                ctx_parts.append(ctx)
            return
        g = ge.start(user_input)

        # Auto-decompose using matrix if available
        try:
            from src.engine.matrix import MatrixOrchestrator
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

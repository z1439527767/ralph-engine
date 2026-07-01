"""
autonomy.py — Autonomous decision & self-governance engine.

The engine decides WHAT to do, not just HOW to do it.

Ralph's autonomous self-governance layer.
- neural-orchestrator.md (Hebbian learning, fast pathways, spontaneous activation)
- subconscious.py (cross-domain pattern detection, anomaly detection)
- MISSION.md (self-hosting cycle: EVOLVE→VERIFY→FIX→HANDOFF→SCHEDULE)

Key systems:
1. PriorityQueue — ordered task backlog with urgency scoring
2. HebbianRouter — skill-to-skill connection weights (Hebbian learning)
3. AnomalyDetector — cross-domain pattern + friction cluster detection
4. SelfGovernor — autonomous cycle: assess→plan→execute→verify→learn
"""

import json
import random
from collections import Counter, defaultdict
from datetime import datetime

from src.engine.config import STATE_DIR, safe_read_text

AUTONOMY_DIR = STATE_DIR / "autonomy"
AUTONOMY_DIR.mkdir(exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# 1. PriorityQueue — Ordered task backlog
# ═══════════════════════════════════════════════════════════════════


class PriorityQueue:
    """Ordered task queue with urgency scoring and auto-aging."""

    def __init__(self):
        self.queue_file = AUTONOMY_DIR / "task_queue.json"
        self.tasks: list[dict] = []
        self._load()

    def _load(self):
        if self.queue_file.exists():
            try:
                self.tasks = json.loads(safe_read_text(self.queue_file))
            except Exception:
                pass

    def save(self):
        self.queue_file.write_text(json.dumps(self.tasks, indent=2))

    def push(
        self,
        title: str,
        description: str,
        priority: str = "medium",
        category: str = "general",
        source: str = "",
    ):
        """Add a task with priority scoring."""
        priority_weights = {"critical": 100, "high": 75, "medium": 50, "low": 25, "background": 10}

        task = {
            "id": self._gen_id(),
            "title": title[:200],
            "description": description[:500],
            "priority": priority,
            "category": category,
            "source": source,
            "score": priority_weights.get(priority, 50),
            "created": datetime.now().isoformat(),
            "age_days": 0,
            "status": "pending",
        }
        self.tasks.append(task)
        self.save()
        return task["id"]

    def _gen_id(self) -> str:
        import hashlib

        return hashlib.md5(f"{datetime.now().isoformat()}{random.random()}".encode()).hexdigest()[
            :10
        ]

    def pop_next(self) -> dict | None:
        """Get the highest priority task."""
        self._age_all()
        pending = [t for t in self.tasks if t["status"] == "pending"]
        if not pending:
            return None
        # Age boosts score by 2 per day
        best = max(pending, key=lambda t: t["score"] + t["age_days"] * 2)
        best["status"] = "in_progress"
        self.save()
        return best

    def complete(self, task_id: str, result: str = "", success: bool = True):
        """Mark a task as completed."""
        for t in self.tasks:
            if t["id"] == task_id:
                t["status"] = "done" if success else "failed"
                t["completed"] = datetime.now().isoformat()
                t["result"] = result[:500]
                self.save()
                return

    def _age_all(self):
        """Increase age score for all pending tasks."""
        now = datetime.now()
        for t in self.tasks:
            if t["status"] == "pending":
                created = datetime.fromisoformat(t["created"])
                t["age_days"] = (now - created).total_seconds() / 86400
        self.save()

    def count_by_status(self) -> dict:
        return dict(Counter(t["status"] for t in self.tasks))

    def count_by_category(self) -> dict:
        return dict(Counter(t["category"] for t in self.tasks))

    def suggest_next(self) -> str:
        """Generate a suggestion for what to do next."""
        next_task = self.pop_next()
        if next_task:
            return f"Next task: [{next_task['priority']}] {next_task['title']} — {next_task['description'][:120]}"
        return "No pending tasks. Explore or consolidate."

    @property
    def summary(self) -> str:
        counts = self.count_by_status()
        cats = self.count_by_category()
        return (
            f"Queue: {counts.get('pending', 0)} pending, "
            f"{counts.get('in_progress', 0)} in progress, "
            f"{counts.get('done', 0)} done | "
            f"Top: {max(cats, key=lambda k: cats.get(k, 0)) if cats else 'none'}"
        )


# ═══════════════════════════════════════════════════════════════════
# 2. HebbianRouter — Neural weight learning for skill routing
# ═══════════════════════════════════════════════════════════════════


class HebbianRouter:
    """
    Hebbian learning for skill-to-skill routing.

    Co-success → connection strengthened +0.05
    Co-failure → weakened -0.02
    Global reward (task success) → +0.03 full chain
    LTP: 10+ successes + weight>0.7 → fast pathway
    LTD: 30 days unused → weight x0.8, <0.1 → prune
    """

    def __init__(self):
        self.connectome_file = AUTONOMY_DIR / "connectome.json"
        self.connectome: dict[str, dict[str, float]] = defaultdict(dict)
        self.success_counts: dict[str, int] = defaultdict(int)
        self.last_used: dict[str, datetime] = {}
        self._load()

    def _load(self):
        if self.connectome_file.exists():
            try:
                data = json.loads(safe_read_text(self.connectome_file))
                self.connectome = defaultdict(
                    dict, {k: v for k, v in data.get("weights", {}).items()}
                )
                self.success_counts = defaultdict(int, data.get("successes", {}))
            except Exception:
                pass

    def save(self):
        self.connectome_file.write_text(
            json.dumps(
                {
                    "weights": dict(self.connectome),
                    "successes": dict(self.success_counts),
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    def reinforce(self, skill_chain: list[str], success_score: float = 0.5):
        """Hebbian learning: reinforce connections in a successful chain."""
        if not skill_chain:
            return

        # Pairwise reinforcement
        for i in range(len(skill_chain) - 1):
            a, b = skill_chain[i], skill_chain[i + 1]
            current = self.connectome[a].get(b, 0.5)
            self.connectome[a][b] = min(1.0, current + 0.05 * success_score)
            self.last_used[f"{a}→{b}"] = datetime.now()

        # Global reward: boost all chain edges
        dopamine = 0.03 * success_score
        for i in range(len(skill_chain) - 1):
            a, b = skill_chain[i], skill_chain[i + 1]
            self.connectome[a][b] = min(1.0, self.connectome[a][b] + dopamine)

        # Update success counters
        for skill in skill_chain:
            self.success_counts[skill] += 1

        self.save()

    def weaken(self, skill_chain: list[str]):
        """Weaken connections from a failed chain."""
        for i in range(len(skill_chain) - 1):
            a, b = skill_chain[i], skill_chain[i + 1]
            current = self.connectome[a].get(b, 0.5)
            self.connectome[a][b] = max(0.0, current - 0.02)

        self.save()

    def best_chain(self, start_skill: str, max_depth: int = 5) -> list[str]:
        """Find the highest-weight chain starting from a skill."""
        chain = [start_skill]
        current = start_skill
        visited = {start_skill}

        for _ in range(max_depth - 1):
            neighbors = self.connectome.get(current, {})
            if not neighbors:
                break
            # Pick highest weight unvisited neighbor
            best = max(
                ((k, v) for k, v in neighbors.items() if k not in visited),
                key=lambda x: x[1],
                default=None,
            )
            if best is None or best[1] < 0.2:
                break

            next_skill, weight = best
            chain.append(next_skill)
            visited.add(next_skill)
            current = next_skill

            # Fast pathway: if weight>0.7 and success>10, skip remaining
            if weight > 0.7 and self.success_counts.get(next_skill, 0) >= 10:
                break

        return chain

    def spontaneous_activation(self) -> list[str]:
        """Skills with avg inbound weight >0.7 activate spontaneously."""
        inbound = defaultdict(list)
        for a, targets in self.connectome.items():
            for b, w in targets.items():
                inbound[b].append(w)

        activated = []
        for skill, weights in inbound.items():
            avg = sum(weights) / len(weights) if weights else 0
            if avg > 0.7:
                activated.append(skill)

        return activated

    def decay(self):
        """LTD: decay unused connections."""
        now = datetime.now()
        to_remove = []
        for key, last in self.last_used.items():
            days = (now - last).days
            if days > 30:
                a, b = key.split("→")
                if b in self.connectome.get(a, {}):
                    self.connectome[a][b] *= 0.8
                    if self.connectome[a][b] < 0.1:
                        del self.connectome[a][b]
                        to_remove.append(key)
                self.last_used[key] = now  # Reset timer after decay

        for key in to_remove:
            self.last_used.pop(key, None)

        self.save()
        return len(to_remove)

    @property
    def stats(self) -> dict:
        edges = sum(len(targets) for targets in self.connectome.values())
        high_weight = sum(
            1 for targets in self.connectome.values() for w in targets.values() if w > 0.7
        )
        return {
            "nodes": len(self.connectome),
            "edges": edges,
            "high_weight_edges": high_weight,
            "spontaneous_candidates": len(self.spontaneous_activation()),
        }


# ═══════════════════════════════════════════════════════════════════
# 3. AnomalyDetector — Cross-domain pattern + friction detection
# ═══════════════════════════════════════════════════════════════════


class AnomalyDetector:
    """Detect anomalies across sessions: error clusters, friction patterns, drift."""

    def __init__(self):
        self.pattern_file = AUTONOMY_DIR / "anomaly_patterns.json"
        self.patterns: dict[str, int] = {}
        self._load()

    def _load(self):
        if self.pattern_file.exists():
            try:
                self.patterns = json.loads(safe_read_text(self.pattern_file))
            except Exception:
                pass

    def _save(self):
        self.pattern_file.write_text(json.dumps(self.patterns, indent=2))

    def detect_anomalies(self, events: list[dict]) -> list[dict]:
        """Analyze a batch of events for anomalies."""
        findings = []

        # Error clustering: same error in short time window
        errors = [e for e in events if e.get("type") == "error"]
        error_types = Counter(e.get("detail", "")[:80] for e in errors)
        for msg, count in error_types.most_common(5):
            if count >= 3:
                findings.append(
                    {
                        "type": "error_cluster",
                        "severity": "high" if count >= 5 else "medium",
                        "detail": f'Error "{msg}" occurred {count}x',
                        "suggestion": "Check error-db for known fix or write prevention rule",
                    }
                )

        # Same tool repeated excessively
        tools = [e.get("detail", "") for e in events if e.get("type") == "tool_call"]
        tool_counts = Counter(tools)
        for tool, count in tool_counts.most_common(3):
            if count >= 5:
                findings.append(
                    {
                        "type": "tool_overuse",
                        "severity": "medium",
                        "detail": f"Tool {tool} called {count}x in this session",
                        "suggestion": "Consider delegating to subagent",
                    }
                )

        # New pattern detected
        for msg, count in error_types.most_common(3):
            if msg not in self.patterns and count >= 2:
                self.patterns[msg] = count
                findings.append(
                    {
                        "type": "new_pattern",
                        "severity": "low",
                        "detail": f"New pattern detected: {msg[:100]} ({count}x)",
                        "suggestion": "Monitor. If >=3x, auto-generate rule.",
                    }
                )

        self._save()
        return findings

    def get_known_patterns(self) -> list[dict]:
        return [
            {"pattern": k, "count": v}
            for k, v in sorted(self.patterns.items(), key=lambda x: -x[1])[:20]
        ]


# ═══════════════════════════════════════════════════════════════════
# 4. SelfGovernor — Autonomous work cycle
# ═══════════════════════════════════════════════════════════════════


class SelfGovernor:
    """
    Autonomous self-governance cycle.

    Cycle: ASSESS → PLAN → EXECUTE → VERIFY → LEARN
    Never waits for user. Always finds the next thing.

    Ralph self-governance:
    1. EVOLVE: run evolution analysis
    2. VERIFY: syntax + JSON + hook integrity
    3. FIX: any issues → fix immediately
    4. HANDOFF: update state for next session
    5. SCHEDULE: ScheduleWakeup for next cycle
    """

    def __init__(self):
        self.queue = PriorityQueue()
        self.router = HebbianRouter()
        self.anomaly_detector = AnomalyDetector()
        self.cycle_file = AUTONOMY_DIR / "governance_cycle.json"
        self.cycle_count: int = 0
        self.streak: int = 0
        self.last_score: float = 0
        self._load()

    def _load(self):
        if self.cycle_file.exists():
            try:
                data = json.loads(safe_read_text(self.cycle_file))
                self.cycle_count = data.get("cycle_count", 0)
                self.streak = data.get("streak", 0)
                self.last_score = data.get("last_score", 0)
            except Exception:
                pass

    def _save(self):
        self.cycle_file.write_text(
            json.dumps(
                {
                    "cycle_count": self.cycle_count,
                    "streak": self.streak,
                    "last_score": self.last_score,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    def assess(
        self, health_findings: list[dict] | None = None, error_db=None, knowledge_graph=None
    ) -> dict:
        """
        ASSESS phase: evaluate current state, find what needs attention.

        Returns {score, issues, suggestions, next_actions}
        """
        issues = []
        score = 100

        # Check health
        if health_findings:
            for f in health_findings:
                sev = f.get("severity", "P2")
                if sev == "P0":
                    score -= 20
                    issues.append({"severity": "P0", "detail": f.get("detail", str(f))})
                elif sev == "P1":
                    score -= 10
                    issues.append({"severity": "P1", "detail": f.get("detail", str(f))})
                elif sev == "P2":
                    score -= 5

        # Check error recurrence
        if error_db:
            recurring = error_db.get_recurring(min_count=3)
            if recurring:
                score -= 15
                issues.append(
                    {
                        "severity": "P1",
                        "detail": f"{len(recurring)} recurring error patterns",
                    }
                )

        # Check task queue
        queue_counts = self.queue.count_by_status()
        pending = queue_counts.get("pending", 0)
        if pending > 10:
            issues.append(
                {
                    "severity": "P2",
                    "detail": f"{pending} pending tasks in queue",
                }
            )

        # Decay connectome
        pruned = self.router.decay()
        if pruned:
            issues.append(
                {
                    "severity": "P3",
                    "detail": f"{pruned} stale neural connections pruned",
                }
            )

        suggestions = self._generate_suggestions(issues, score)

        result = {
            "score": max(0, min(100, score)),
            "issues": issues,
            "suggestions": suggestions,
            "next_action": suggestions[0] if suggestions else "No action needed — OPTIMAL",
            "queue_pending": pending,
            "spontaneous_skills": self.router.spontaneous_activation(),
        }

        self.last_score = result["score"]
        self._save()
        return result

    def _generate_suggestions(self, issues: list[dict], score: float) -> list[str]:
        """Generate action suggestions based on issues."""
        suggestions = []

        if score < 70:
            suggestions.insert(0, "CRITICAL: Fix P0/P1 issues immediately")
        elif score < 85:
            suggestions.insert(0, "WARNING: Address P1 issues, then consolidate")

        # Type-specific suggestions
        for issue in issues:
            if issue["severity"] in ("P0", "P1"):
                suggestions.append(f"Fix: {issue['detail'][:120]}")

        if not suggestions:
            suggestions.append("Consolidate memory (distill + index + prune)")
            suggestions.append("Explore project for improvement opportunities")
            suggestions.append("Run knowledge graph analysis")

        # Check queue
        next_task = self.queue.pop_next()
        if next_task:
            suggestions.append(f"Do: {next_task['title']}")

        return suggestions[:5]

    def cycle(self, health_findings=None, error_db=None, knowledge_graph=None) -> dict:
        """Run one full autonomy cycle."""
        self.cycle_count += 1

        # ASSESS
        assessment = self.assess(health_findings, error_db, knowledge_graph)

        # Update streak
        if assessment["score"] >= 90:
            self.streak += 1
        elif assessment["score"] < 70:
            self.streak = 0

        self._save()

        return {
            "cycle": self.cycle_count,
            "streak": self.streak,
            "score": assessment["score"],
            "issues": len(assessment["issues"]),
            "suggestions": assessment["suggestions"],
            "next_action": assessment["next_action"],
            "queue_pending": assessment["queue_pending"],
        }

    @property
    def summary(self) -> str:
        return (
            f"Cycles: {self.cycle_count} | Streak: {self.streak} | "
            f"Score: {self.last_score} | "
            f"Queue: {self.queue.summary}"
        )


class AutonomousLoop:
    """Background daemon that runs autonomous self-healing & evolution steps.

    When an AutoEvolutionManager is wired, the daemon runs real
    autonomous improvement cycles during idle time.
    """

    def __init__(
        self,
        task_queue=None,
        metacognition=None,
        healer=None,
        error_db=None,
        knowledge_graph=None,
        five_gates=None,
        ast_index=None,
        executor_fn=None,
        autoevolve=None,
    ):
        self.task_queue = task_queue
        self.meta = metacognition
        self.healer = healer
        self.error_db = error_db
        self.kg = knowledge_graph
        self.gates = five_gates
        self.ast = ast_index
        self.executor = executor_fn
        self.autoevolve = autoevolve
        self._running = False
        self.total_steps = 0
        self.auto_heals = 0
        self.strategy_shifts = 0
        self._current_task = "idle"
        self._queue = []

    @property
    def stats(self):
        return {
            "running": self._running,
            "total_steps": self.total_steps,
            "auto_heals": self.auto_heals,
            "strategy_shifts": self.strategy_shifts,
            "heal_rate": self.auto_heals / max(self.total_steps, 1),
            "shift_rate": self.strategy_shifts / max(self.total_steps, 1),
            "current_task": self._current_task,
            "queue": len(self._queue),
        }

    def step(self) -> dict:
        """Execute one autonomous step.

        Priority:
        1. If autoevolve is wired -> run evolution cycle
        2. If task_queue has items -> pop and execute
        3. Otherwise -> idle health check
        """
        self.total_steps += 1

        # -- Autonomous evolution step --
        if self.autoevolve and self.autoevolve.cycles_run < self.autoevolve.max_cycles:
            try:
                result = self.autoevolve.run_cycle(auto_apply=False)
                self._current_task = "autoevolve"
                return {
                    "action": "autoevolve-cycle",
                    "status": "success" if result["success"] else "issues-found",
                    "strategy_shifted": False,
                    "detail": result.get("phases", {}).get("assess", {}).get("total_issues", 0),
                }
            except Exception as e:
                self._current_task = "autoevolve-error"
                return {
                    "action": "autoevolve-cycle",
                    "status": "error",
                    "strategy_shifted": False,
                    "detail": str(e)[:100],
                }

        # -- Task queue step --
        if self.task_queue:
            try:
                task = self.task_queue.pop_next()
                if task:
                    self._current_task = task.get("title", "queued-task")[:40]
                    return {
                        "action": "task-execute",
                        "status": "queued",
                        "strategy_shifted": False,
                        "detail": task.get("title", "")[:100],
                    }
            except Exception:
                pass

        # -- Idle health check --
        self._current_task = "health-check"

        if not self.autoevolve:
            return {"action": "health-check", "status": "ok", "strategy_shifted": False}

        return {
            "action": "idle",
            "status": "ok",
            "strategy_shifted": False,
            "detail": str(self.autoevolve.cycles_run) + " cycles run",
        }

    def daemon(self, max_steps: int = 0):
        """Run daemon loop. max_steps=0 means infinite."""
        self._running = True
        steps = 0
        while self._running and (max_steps == 0 or steps < max_steps):
            self.step()
            steps += 1

    def stop(self):
        """Signal daemon to stop."""
        self._running = False

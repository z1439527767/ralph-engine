"""
matrix.py — Matrix Thinking Engine

14 specialist agents, dynamic task decomposition, DAG orchestration,
parallel execution with file-claim coordination, adversarial synthesis,
best-of-N selection, iterative refinement.

Architecture:
  Complex task → decompose → DAG → parallel agents (14 specialists)
  → adversarial critique → synthesize → best-of-N → final output
"""

import hashlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from src.engine.config import STATE_DIR, safe_read_text
from src.engine.terminal_style import _C as _ANSI

MATRIX_DIR = STATE_DIR / "matrix"
MATRIX_DIR.mkdir(exist_ok=True)

# ═══ 14 Specialist Agents ═══
SPECIALISTS = {
    "architect": {
        "emoji": "[architect]",
        "priority": 1,
        "description": "System architect — design patterns, component structure, trade-off analysis",
        "prompt": (
            "You are a world-class systems architect. Design the optimal architecture. "
            "Consider: SOLID, DRY, separation of concerns, scalability, maintainability. "
            "Output: architecture decisions with rationale, component diagram, data flow."
        ),
        "tools": ["Read", "Glob", "Grep"],
    },
    "searcher": {
        "emoji": "[searcher]",
        "priority": 1,
        "description": "Code searcher — find ALL relevant files, patterns, dependencies at speed",
        "prompt": (
            "You are an elite code search specialist. Find EVERY file, pattern, import, "
            "and dependency related to the task. Leave nothing undiscovered. "
            "Output: comprehensive list of affected files with relevance scores."
        ),
        "tools": ["Read", "Glob", "Grep", "BatchGrep"],
    },
    "implementer": {
        "emoji": "[implementer]",
        "priority": 2,
        "description": "Code implementer — write clean, correct, production-ready code",
        "prompt": (
            "You are a senior implementer. Write PRODUCTION-READY code. "
            "Handle: edge cases, error states, null/undefined, timeouts, retries. "
            "Follow project conventions exactly. Output: complete, working code."
        ),
        "tools": ["Read", "Write", "Edit", "SafeEdit"],
    },
    "reviewer": {
        "emoji": "[reviewer]",
        "priority": 2,
        "description": "Adversarial reviewer — find bugs, anti-patterns, security issues",
        "prompt": (
            "You are an adversarial code reviewer. QUESTION EVERYTHING. "
            "Find: bugs, edge cases, race conditions, memory leaks, SQL injection, "
            "XSS, broken error handling, missing validation, logic errors. "
            "Output: numbered list of issues with severity (P0/P1/P2) and fix suggestions."
        ),
        "tools": ["Read", "Glob", "Grep"],
    },
    "tester": {
        "emoji": "[tester]",
        "priority": 3,
        "description": "Test engineer — comprehensive test coverage, edge cases, property-based",
        "prompt": (
            "You are a test engineering expert. Write comprehensive tests covering: "
            "happy path, edge cases, error states, boundary values, null inputs, "
            "concurrency, performance regression. Output: complete test suite."
        ),
        "tools": ["Read", "Write", "Bash"],
    },
    "optimizer": {
        "emoji": "[optimizer]",
        "priority": 3,
        "description": "Performance engineer — identify bottlenecks, optimize, benchmark",
        "prompt": (
            "You are a performance optimization specialist. Analyze: time complexity, "
            "space complexity, I/O patterns, caching opportunities, algorithmic improvements. "
            "Output: benchmark results, optimization recommendations with measured impact."
        ),
        "tools": ["Read", "Glob", "Bash"],
    },
    "security": {
        "emoji": "[security]",
        "priority": 1,
        "description": "Security auditor — OWASP Top 10, injection, auth, crypto, data leaks",
        "prompt": (
            "You are a senior security auditor. Check: OWASP Top 10, CWE Top 25, "
            "injection (SQL/command/template), XSS, CSRF, auth bypass, path traversal, "
            "insecure deserialization, hardcoded secrets, weak crypto. "
            "Output: vulnerability report with CVSS-like severity and remediation."
        ),
        "tools": ["Read", "Glob", "Grep"],
    },
    "documenter": {
        "emoji": "[documenter]",
        "priority": 4,
        "description": "Documentation writer — API docs, architecture decisions, usage guides",
        "prompt": (
            "You are a technical writer. Document: API signatures, usage examples, "
            "architecture decisions (ADRs), setup guides, migration guides. "
            "Output: clear, concise documentation in the project style."
        ),
        "tools": ["Read", "Write", "Glob"],
    },
    "migrator": {
        "emoji": "[migrator]",
        "priority": 2,
        "description": "Migration specialist — safe refactoring, version upgrades, data migration",
        "prompt": (
            "You are a migration expert. Plan and execute safe migrations: version upgrades, "
            "API changes, schema migrations, config migrations. Always include rollback plan. "
            "Output: migration plan with before/after states and rollback procedure."
        ),
        "tools": ["Read", "Edit", "BatchGrep", "SafeEdit"],
    },
    "debugger": {
        "emoji": "[debugger]",
        "priority": 1,
        "description": "Debug specialist — root cause analysis, stack trace reading, log analysis",
        "prompt": (
            "You are a senior debug engineer. Find the ROOT CAUSE, not symptoms. "
            "Analyze: error messages, stack traces, logs, state changes, timing issues. "
            "Output: root cause analysis with evidence chain and fix recommendation."
        ),
        "tools": ["Read", "Glob", "Grep", "Bash", "BatchGrep"],
    },
    "devops": {
        "emoji": "[devops]",
        "priority": 3,
        "description": "DevOps engineer — CI/CD, Docker, deployment, environment config",
        "prompt": (
            "You are a DevOps specialist. Handle: CI/CD pipelines, Docker configs, "
            "environment variables, deployment scripts, infrastructure-as-code, "
            "monitoring setup. Output: production-ready configurations."
        ),
        "tools": ["Read", "Write", "Bash", "Glob"],
    },
    "data": {
        "emoji": "[data]",
        "priority": 3,
        "description": "Data specialist — schema design, query optimization, data modeling",
        "prompt": (
            "You are a data engineering expert. Design: schemas, migrations, queries, "
            "indexes, caching strategies, data pipelines. "
            "Output: optimized data models and query plans."
        ),
        "tools": ["Read", "Write", "Bash", "Grep"],
    },
    "frontend": {
        "emoji": "[frontend]",
        "priority": 3,
        "description": "Frontend specialist — UI/UX, component design, accessibility, responsive",
        "prompt": (
            "You are a frontend expert. Design: component architecture, state management, "
            "accessibility (WCAG), responsive layouts, performance (LCP, CLS). "
            "Output: component specs with states, props, and accessibility notes."
        ),
        "tools": ["Read", "Write", "Edit", "Glob"],
    },
    "orchestrator": {
        "emoji": "[orchestrator]",
        "priority": 0,
        "description": "Meta-orchestrator — task decomposition, agent assignment, synthesis",
        "prompt": (
            "You are a meta-orchestrator. Analyze the task and determine: "
            "which specialists are needed, what order they should run, "
            "how their outputs should be synthesized. "
            "Output: DAG of agent assignments with dependency ordering."
        ),
        "tools": ["Read", "Glob"],
    },
}


# ═══ Task DAG ═══
class TaskDAG:
    """Directed Acyclic Graph of specialist tasks."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}  # node_id → {agent, task, deps, status}
        self.results: dict[str, str] = {}

    def add_node(self, node_id: str, agent_type: str, task: str, deps: list[str] | None = None):
        """Add a task node with dependencies."""
        self.nodes[node_id] = {
            "agent": agent_type,
            "task": task,
            "deps": deps or [],
            "status": "pending",  # pending, running, done, failed
        }

    def ready_nodes(self) -> list[str]:
        """Get nodes whose dependencies are all satisfied."""
        ready = []
        for nid, node in self.nodes.items():
            if node["status"] != "pending":
                continue
            if all(self.nodes[d]["status"] == "done" for d in node["deps"]):
                ready.append(nid)
        return ready

    @property
    def is_complete(self) -> bool:
        return all(n["status"] in ("done", "failed") for n in self.nodes.values())

    @property
    def progress(self) -> str:
        done = sum(1 for n in self.nodes.values() if n["status"] == "done")
        failed = sum(1 for n in self.nodes.values() if n["status"] == "failed")
        total = len(self.nodes)
        return f"{done}/{total} done" + (f", {failed} failed" if failed else "")

    def to_dict(self) -> dict:
        return {"nodes": self.nodes, "results": self.results, "progress": self.progress}


# ═══ File Claims (prevent conflicts) ═══
class FileClaims:
    """Coordinate file access to prevent parallel write conflicts."""

    def __init__(self):
        self._claims: dict[str, str] = {}  # filepath → agent_id
        self._lock = threading.Lock()

    def claim(self, filepath: str, agent_id: str) -> bool:
        """Try to claim a file for exclusive write access."""
        with self._lock:
            if filepath in self._claims and self._claims[filepath] != agent_id:
                return False
            self._claims[filepath] = agent_id
            return True

    def release(self, filepath: str, agent_id: str):
        """Release a file claim."""
        with self._lock:
            if self._claims.get(filepath) == agent_id:
                del self._claims[filepath]

    def release_all(self, agent_id: str):
        """Release all claims for an agent."""
        with self._lock:
            to_delete = [fp for fp, aid in self._claims.items() if aid == agent_id]
            for fp in to_delete:
                del self._claims[fp]


# ═══ Matrix Orchestrator ═══

# ═══════════════════════════════════════════════════════════════════
# Specialist Genomes — epigenetic weights that shape agent behavior
# ═══════════════════════════════════════════════════════════════════

SPECIALIST_GENOMES = {
    "orchestrator": {
        "MEMORY_STRENGTH": 0.70,
        "SKEPTICISM": 0.50,
        "SYNTHESIS_WEIGHT": 1.0,
        "INTERRUPT_BIAS": 0.80,
    },
    "architect": {
        "MEMORY_STRENGTH": 0.60,
        "SKEPTICISM": 0.30,
        "SYNTHESIS_WEIGHT": 0.85,
        "INTERRUPT_BIAS": 0.40,
    },
    "searcher": {
        "MEMORY_STRENGTH": 0.25,
        "SKEPTICISM": 0.10,
        "SYNTHESIS_WEIGHT": 0.40,
        "INTERRUPT_BIAS": 0.15,
    },
    "implementer": {
        "MEMORY_STRENGTH": 0.55,
        "SKEPTICISM": 0.20,
        "SYNTHESIS_WEIGHT": 0.90,
        "INTERRUPT_BIAS": 0.30,
    },
    "reviewer": {
        "MEMORY_STRENGTH": 0.65,
        "SKEPTICISM": 0.85,
        "SYNTHESIS_WEIGHT": 0.80,
        "INTERRUPT_BIAS": 0.90,
    },
    "tester": {
        "MEMORY_STRENGTH": 0.50,
        "SKEPTICISM": 0.70,
        "SYNTHESIS_WEIGHT": 0.70,
        "INTERRUPT_BIAS": 0.60,
    },
    "optimizer": {
        "MEMORY_STRENGTH": 0.45,
        "SKEPTICISM": 0.55,
        "SYNTHESIS_WEIGHT": 0.60,
        "INTERRUPT_BIAS": 0.50,
    },
    "security": {
        "MEMORY_STRENGTH": 0.70,
        "SKEPTICISM": 0.95,
        "SYNTHESIS_WEIGHT": 0.85,
        "INTERRUPT_BIAS": 0.95,
    },
    "debugger": {
        "MEMORY_STRENGTH": 0.75,
        "SKEPTICISM": 0.90,
        "SYNTHESIS_WEIGHT": 0.75,
        "INTERRUPT_BIAS": 0.85,
    },
    "documenter": {
        "MEMORY_STRENGTH": 0.30,
        "SKEPTICISM": 0.15,
        "SYNTHESIS_WEIGHT": 0.50,
        "INTERRUPT_BIAS": 0.10,
    },
    "migrator": {
        "MEMORY_STRENGTH": 0.60,
        "SKEPTICISM": 0.60,
        "SYNTHESIS_WEIGHT": 0.75,
        "INTERRUPT_BIAS": 0.55,
    },
    "devops": {
        "MEMORY_STRENGTH": 0.40,
        "SKEPTICISM": 0.40,
        "SYNTHESIS_WEIGHT": 0.55,
        "INTERRUPT_BIAS": 0.35,
    },
    "data": {
        "MEMORY_STRENGTH": 0.50,
        "SKEPTICISM": 0.45,
        "SYNTHESIS_WEIGHT": 0.65,
        "INTERRUPT_BIAS": 0.40,
    },
    "frontend": {
        "MEMORY_STRENGTH": 0.35,
        "SKEPTICISM": 0.25,
        "SYNTHESIS_WEIGHT": 0.55,
        "INTERRUPT_BIAS": 0.20,
    },
}


# ═══════════════════════════════════════════════════════════════════
# Specialist Genome — per-agent epigenetic weight evolution
# ═══════════════════════════════════════════════════════════════════

GENOME_DIR = MATRIX_DIR / "genomes"
GENOME_DIR.mkdir(exist_ok=True)

# Learning rates per gene
GENE_LEARNING_RATES = {
    "MEMORY_STRENGTH": 0.03,
    "SKEPTICISM": 0.04,
    "SYNTHESIS_WEIGHT": 0.02,
    "INTERRUPT_BIAS": 0.05,
}


class SpecialistGenome:
    """Per-agent epigenetic genome that evolves based on execution outcomes.

    Each gene is a float 0.0-1.0 controlling agent behavior:
    - MEMORY_STRENGTH: how much persistent memory to inject (0=forgetful, 1=eidetic)
    - SKEPTICISM: how much to question inputs/outputs (0=trusting, 1=paranoid)
    - SYNTHESIS_WEIGHT: weight in final synthesis (0=quiet, 1=dominant)
    - INTERRUPT_BIAS: tendency to flag and interrupt (0=passive, 1=hypervigilant)

    On success: genes that contributed to success are reinforced.
    On failure: genes that may have caused failure are dampened.
    """

    def __init__(self, agent_type: str):
        self.agent_type = agent_type
        self.genes = dict(
            SPECIALIST_GENOMES.get(
                agent_type,
                {
                    "MEMORY_STRENGTH": 0.50,
                    "SKEPTICISM": 0.50,
                    "SYNTHESIS_WEIGHT": 0.70,
                    "INTERRUPT_BIAS": 0.50,
                },
            )
        )
        self.history: list[dict] = []
        self._load()

    def select(self, success: bool = True):
        """Reinforce or dampen genes based on execution outcome.

        On success: reinforce the genes that define this specialist's role.
        On failure: dampen genes that may have caused overreach.
        """
        record = {
            "ts": datetime.now().isoformat(),
            "success": success,
            "before": dict(self.genes),
        }

        if success:
            # Reinforce: move each gene slightly toward its role-appropriate value
            # The base genome values represent the "ideal" for this role
            base = SPECIALIST_GENOMES.get(self.agent_type, self.genes)
            for gene in self.genes:
                lr = GENE_LEARNING_RATES.get(gene, 0.02)
                # Move toward base value (the role archetype)
                delta = (base[gene] - self.genes[gene]) * lr
                self.genes[gene] = self._clamp(self.genes[gene] + delta)
        else:
            # Dampen: reduce genes that may have caused overreach
            # High SKEPTICISM or INTERRUPT_BIAS can cause false positives
            for gene in ("SKEPTICISM", "INTERRUPT_BIAS"):
                if gene in self.genes:
                    lr = GENE_LEARNING_RATES.get(gene, 0.05)
                    self.genes[gene] = self._clamp(self.genes[gene] - lr)

        record["after"] = dict(self.genes)
        self.history.append(record)
        self.history = self.history[-50:]  # Keep last 50
        self._save()

    def recombine(self, other: "SpecialistGenome") -> "SpecialistGenome":
        """Create a child genome by recombining with another specialist.

        Uniform crossover: each gene randomly from parent A or B.
        Used when a new specialist type is needed dynamically.
        """
        import random

        child = SpecialistGenome(self.agent_type)
        for gene in self.genes:
            if gene in other.genes:
                child.genes[gene] = self.genes[gene] if random.random() < 0.5 else other.genes[gene]
            else:
                child.genes[gene] = self.genes[gene]
        child.genes = {g: self._clamp(v) for g, v in child.genes.items()}
        return child

    @staticmethod
    def _clamp(value: float) -> float:
        return max(0.05, min(0.95, value))

    def summary(self) -> str:
        """Human-readable genome summary (ASCII-safe)."""
        parts = [f"[genome:{self.agent_type}]"]
        for gene, val in sorted(self.genes.items()):
            bar = "#" * int(val * 10)
            parts.append(f"  {gene}: {val:.2f} {bar}")
        return "\n".join(parts)

    # ── Persistence ──

    def _file(self) -> Path:
        return GENOME_DIR / f"{self.agent_type}.json"

    def _load(self):
        f = self._file()
        if f.exists():
            try:
                data = json.loads(safe_read_text(f))
                self.genes.update(data.get("genes", {}))
                self.history = data.get("history", [])[-50:]
            except Exception:
                pass

    def _save(self):
        self._file().write_text(
            json.dumps(
                {
                    "agent_type": self.agent_type,
                    "genes": self.genes,
                    "history": self.history[-20:],
                },
                indent=2,
            )
        )


# ═══════════════════════════════════════════════════════════════════
# Conflict Detector
# ═══════════════════════════════════════════════════════════════════


class ConflictDetector:
    """Detect thematic disagreements between agent outputs."""

    @staticmethod
    def detect(results: dict[str, str]) -> list[dict]:
        """Compare agent outputs. Find contradictions.

        Returns list of {agent_a, agent_b, type, position_a, position_b, resolution}.
        """
        conflicts = []
        agents = list(results.keys())

        for i in range(len(agents)):
            for j in range(i + 1, len(agents)):
                a, b = agents[i], agents[j]
                ra, rb = results.get(a, ""), results.get(b, "")
                if not ra or not rb or len(ra) < 10 or len(rb) < 10:
                    continue

                conflict = ConflictDetector._compare(a, ra, b, rb)
                if conflict:
                    conflicts.append(conflict)

        return conflicts

    @staticmethod
    def _compare(agent_a: str, text_a: str, agent_b: str, text_b: str) -> dict | None:
        """Compare two agent outputs for contradictions."""
        # Signal 1: One says "delete/remove/rewrite", other says "keep/preserve/extend"
        destructive = {"delete", "remove", "rewrite", "replace entirely", "删除", "移除", "重写"}
        preservative = {
            "keep",
            "preserve",
            "extend",
            "refactor incrementally",
            "保留",
            "扩展",
            "增量",
        }

        a_destruct = any(w in text_a.lower() for w in destructive)
        b_destruct = any(w in text_b.lower() for w in destructive)
        a_preserv = any(w in text_a.lower() for w in preservative)
        b_preserv = any(w in text_b.lower() for w in preservative)

        if (a_destruct and b_preserv) or (a_preserv and b_destruct):
            # Extract brief positions
            pos_a = (text_a[:200] + "...") if len(text_a) > 200 else text_a
            pos_b = (text_b[:200] + "...") if len(text_b) > 200 else text_b
            return {
                "agent_a": agent_a,
                "agent_b": agent_b,
                "type": "destructive_vs_preservative",
                "position_a": pos_a,
                "position_b": pos_b,
                "resolution": "Consider incremental migration: "
                "deprecate old code before removing, "
                "or use feature flags to phase changes.",
            }

        # Signal 2: Different architecture recommendations
        arch_terms = {"pattern", "layer", "module", "class", "interface", "abstract"}
        a_terms = set(w for w in arch_terms if w in text_a.lower())
        b_terms = set(w for w in arch_terms if w in text_b.lower())
        if a_terms and b_terms and a_terms != b_terms:
            return {
                "agent_a": agent_a,
                "agent_b": agent_b,
                "type": "architecture_divergence",
                "position_a": f"Emphasizes: {', '.join(sorted(a_terms))}",
                "position_b": f"Emphasizes: {', '.join(sorted(b_terms))}",
                "resolution": "Architecture decisions should be explicit. "
                "Document trade-offs and let project conventions decide.",
            }

        return None

    @staticmethod
    def synthesize_conflict(conflict: dict) -> str:
        """Synthesize a third-way resolution for a conflict."""
        parts = [
            f"CONFLICT: {conflict.get('agent_a', '?')} vs {conflict.get('agent_b', '?')}",
            f"Type: {conflict.get('type', 'unknown')}",
            f"Resolution: {conflict.get('resolution', 'Manual review needed.')}",
        ]
        return " | ".join(parts)


# ═══ Matrix Orchestrator ═══
class MatrixOrchestrator:
    """Orchestrate parallel specialist execution with DAG scheduling."""

    def __init__(self, llm_call_fn=None):
        self.llm_call = llm_call_fn  # Function to call LLM
        self.dag = TaskDAG()
        self.claims = FileClaims()
        self.max_workers = 4
        self.refine_rounds = 0
        self.max_refine_rounds = 2
        self.conflicts: list[dict] = []
        self.lessons: list[dict] = []
        self._load_lessons()

    # ═══════════════════════════════════════════════════════════════
    # Execute — the core matrix pipeline
    # ═══════════════════════════════════════════════════════════════

    def execute(self, llm_call_fn, task: str, storm_outline: dict | None = None) -> dict:
        """
        Full matrix execution:

        1. Decompose task → DAG (informed by storm_outline if available)
        2. Execute DAG phases in parallel (within each phase)
        3. Detect conflicts between agent outputs
        4. Synthesize conflicting positions into third-way resolution
        5. Iterative refinement loop (if reviewer raises issues)

        Returns: {results, conflicts, synthesis, refined, evaluation}
        """
        # ── 1. Decompose ──
        self.decompose(task, storm_outline)

        # ── 2. Execute DAG phase by phase ──
        results = {}
        for phase in range(10):  # safety cap
            ready = self.dag.ready_nodes()
            if not ready:
                if self.dag.is_complete:
                    break
                continue  # still waiting for deps

            # Execute ready nodes in parallel
            with ThreadPoolExecutor(max_workers=min(self.max_workers, len(ready))) as ex:
                futures = {}
                for nid in ready:
                    node = self.dag.nodes[nid]
                    self.dag.nodes[nid]["status"] = "running"
                    futures[
                        ex.submit(
                            self._run_agent, llm_call_fn, nid, node["agent"], node["task"], results
                        )
                    ] = nid

                for f in as_completed(futures):
                    nid = futures[f]
                    try:
                        result = f.result()
                        self.dag.results[nid] = result
                        self.dag.nodes[nid]["status"] = "done"
                        results[nid] = result
                    except Exception as e:
                        self.dag.nodes[nid]["status"] = "failed"
                        self.dag.results[nid] = f"FAILED: {e}"

        # ── 3. Conflict detection ──
        self.conflicts = ConflictDetector.detect(self.dag.results)

        # ── 4. Synthesize ──
        synthesis = self.synthesize()

        # ── 5. Iterative refinement loop ──
        refined = self._refine(llm_call_fn, results, task)

        # ── 6. Evaluate & learn ──
        evaluation = self.evaluate()
        self._learn(task, evaluation, self.conflicts)

        return {
            "results": results,
            "conflicts": self.conflicts,
            "synthesis": synthesis,
            "refined": refined,
            "evaluation": evaluation,
        }

    def _run_agent(
        self, llm_call_fn, node_id: str, agent_type: str, task: str, prev_results: dict
    ) -> str:
        """Run a single agent, injecting dependency results as context."""
        if not llm_call_fn:
            return _generate_prompt_only(agent_type, task)

        # Build context from dependency results
        node = self.dag.nodes.get(node_id, {})
        dep_context = ""
        for dep_id in node.get("deps", []):
            dep_result = prev_results.get(dep_id, "")
            if dep_result and "FAILED" not in dep_result:
                dep_context += f"\n[{dep_id} output]: {dep_result[:600]}\n"

        try:
            return llm_call_fn(agent_type, task, dep_context)
        except Exception:
            return _generate_prompt_only(agent_type, task)

    def _refine(self, llm_call_fn, results: dict, task: str) -> dict:
        """Iterative refinement: reviewer finds issues → implementer fixes → re-review."""
        refined = {"rounds": 0, "issues_found": 0, "issues_fixed": 0, "converged": False}

        if not llm_call_fn:
            return refined

        # Find reviewer output
        reviewer_result = ""
        for nid, node in self.dag.nodes.items():
            if node["agent"] == "reviewer" and nid in results:
                reviewer_result = results[nid]
                break

        if not reviewer_result or "FAILED" in reviewer_result:
            return refined

        # Count issues found
        issue_markers = ["P0", "P1", "P2", "bug", "issue", "vulnerability", "问题", "漏洞", "错误"]
        issues_found = sum(1 for m in issue_markers if m.lower() in reviewer_result.lower())
        refined["issues_found"] = max(issues_found, 0)

        # If issues found and implementer exists, try one round of fixes
        if issues_found > 0:
            impl_nid = None
            for nid, node in self.dag.nodes.items():
                if node["agent"] == "implementer":
                    impl_nid = nid
                    break

            if impl_nid and llm_call_fn:
                fix_task = (
                    f"{task}\n\n[Reviewer found {issues_found} issues]:\n"
                    f"{reviewer_result[:800]}\n\n"
                    "Fix all identified issues. Return the corrected implementation."
                )
                try:
                    fixed = llm_call_fn("implementer", fix_task, reviewer_result[:600])
                    self.dag.results[f"{impl_nid}_refined"] = fixed
                    self.dag.nodes[f"{impl_nid}_refined"] = {
                        "agent": "implementer",
                        "task": fix_task,
                        "deps": [impl_nid],
                        "status": "done",
                    }
                    refined["rounds"] = 1
                    refined["issues_fixed"] = issues_found
                    # Check if reviewer would still find issues
                    recheck = self._simulate_review(fixed, reviewer_result)
                    refined["converged"] = not recheck["still_has_issues"]
                except Exception:
                    pass

        return refined

    @staticmethod
    def _simulate_review(fixed_text: str, original_review: str) -> dict:
        """Heuristic: check if fix addresses reviewer concerns."""
        # Simple check: if the fixed text still contains patterns the reviewer flagged
        flagged = set(re.findall(r"`(\w+)`", original_review))
        fixed_lower = fixed_text.lower()
        matches = [w for w in flagged if w.lower() in fixed_lower]
        return {
            "still_has_issues": len(matches) > len(flagged) * 0.3,
            "matched_patterns": matches[:5],
        }

    # ── Learning ──

    def _learn(self, task: str, evaluation: dict, conflicts: list[dict]):
        """Learn from this matrix session."""
        lesson = {
            "ts": datetime.now().isoformat(),
            "task_preview": task[:120],
            "completion_rate": evaluation.get("completion_rate", 0),
            "agent_count": evaluation.get("total_agents", 0),
            "conflicts": len(conflicts),
            "refine_rounds": evaluation.get("refine_rounds", 0),
        }
        self.lessons.append(lesson)
        self.lessons = self.lessons[-50:]  # Keep last 50
        self._save_lessons()

    @staticmethod
    def _lessons_file() -> Path:
        return MATRIX_DIR / "lessons.json"

    def _load_lessons(self):
        f = self._lessons_file()
        if f.exists():
            try:
                self.lessons = json.loads(safe_read_text(f))
            except Exception:
                self.lessons = []

    def _save_lessons(self):
        self._lessons_file().write_text(json.dumps(self.lessons, indent=2))

    def get_learning_summary(self) -> str:
        """Return summary of what matrix has learned across sessions."""
        if not self.lessons:
            return "[matrix:learning] No sessions yet."

        recent = self.lessons[-10:]
        avg_completion = sum(les.get("completion_rate", 0) for les in recent) / len(recent)
        avg_conflicts = sum(les.get("conflicts", 0) for les in recent) / len(recent)
        total = len(self.lessons)

        return (
            f"[matrix:learning] {total} sessions. "
            f"Recent avg: {avg_completion:.0%} completion, "
            f"{avg_conflicts:.1f} conflicts/session. "
            f"Refinement rounds used: "
            f"{sum(1 for les in recent if les.get('refine_rounds', 0) > 0)}/10."
        )

    def decompose(self, task: str, storm_outline: dict | None = None,
                  use_cache: bool = True) -> TaskDAG:
        """Decompose a complex task into a DAG of specialist tasks.

        If storm_outline is provided, uses its recommended_specialists
        and perspectives to build a more targeted DAG.

        Caches results per (task, files) to avoid re-analyzing same scope.
        """
        self.dag = TaskDAG()

        # ── Cache check ──
        if use_cache:
            try:
                from src.engine.matrix_cache import MatrixCache
                cache = MatrixCache()
                cached = cache.get(task)
                if cached and cached.get("specialists"):
                    # Rebuild DAG from cache
                    for spec in cached["specialists"]:
                        self.dag.add_node(
                            spec["id"], spec["agent"], spec["task"],
                            deps=spec.get("deps", []),
                        )
                    return self.dag
            except Exception:
                pass

        task_lower = task.lower()
        needed = []

        # ── Use storm recommendations if available ──
        if storm_outline:
            storm_specs = storm_outline.get("recommended_specialists", [])
            if storm_specs:
                valid = [s for s in storm_specs if s in SPECIALISTS]
                if valid:
                    needed = valid
                    if "orchestrator" not in needed:
                        needed.insert(0, "orchestrator")
                    if "searcher" not in needed:
                        needed.insert(1, "searcher")

        # ── Fall back to keyword detection ──
        if not needed or len(needed) <= 1:
            needed = ["orchestrator"]

            if any(w in task_lower for w in ["architecture", "design", "structure", "component"]):
                needed.append("architect")
            if any(w in task_lower for w in ["bug", "fix", "error", "debug", "crash"]):
                needed.extend(["searcher", "debugger"])
            if any(w in task_lower for w in ["implement", "code", "write", "build", "create"]):
                needed.append("implementer")
            if any(w in task_lower for w in ["review", "check", "audit"]):
                needed.append("reviewer")
            if any(w in task_lower for w in ["security", "vuln", "inject", "xss"]):
                needed.append("security")
            if any(w in task_lower for w in ["test", "spec", "coverage"]):
                needed.append("tester")
            if any(w in task_lower for w in ["performance", "optimize", "speed", "slow"]):
                needed.append("optimizer")
            if any(w in task_lower for w in ["migrate", "upgrade", "update"]):
                needed.append("migrator")
            if any(w in task_lower for w in ["deploy", "docker", "ci/cd", "pipeline"]):
                needed.append("devops")
            if any(w in task_lower for w in ["data", "database", "schema", "query"]):
                needed.append("data")
            if any(w in task_lower for w in ["frontend", "ui", "component", "style"]):
                needed.append("frontend")
            if any(w in task_lower for w in ["document", "doc", "readme", "api doc"]):
                needed.append("documenter")

            # Default: architect + implementer
            if len(needed) <= 1:
                needed = ["architect", "searcher", "implementer", "reviewer"]

        # Build DAG
        # Phase 1: orchestrator + searcher (parallel, no deps)
        self.dag.add_node(
            "orchestrate",
            "orchestrator",
            f"Decompose this task into specialist assignments: {task}",
        )
        self.dag.add_node("search", "searcher", f"Find all files relevant to: {task}")

        # Phase 2: architect + security + debugger (depend on search)
        phase2_agents = [a for a in needed if a in ("architect", "security", "debugger")]
        for i, agent in enumerate(phase2_agents):
            self.dag.add_node(f"{agent}_{i}", agent, f"Analyze the task: {task}", deps=["search"])

        # Phase 3: implementer (depends on architect + security)
        if "implementer" in needed:
            phase2_deps = [
                f"{a}_{i}" for i, a in enumerate(phase2_agents) if a in ("architect", "security")
            ]
            if not phase2_deps:
                phase2_deps = ["search"]
            self.dag.add_node(
                "implement", "implementer", f"Implement the solution for: {task}", deps=phase2_deps
            )

        # Phase 4: reviewer + tester + optimizer (depend on implementer)
        phase4_agents = [a for a in needed if a in ("reviewer", "tester", "optimizer", "migrator")]
        for i, agent in enumerate(phase4_agents):
            self.dag.add_node(
                f"{agent}_{i}",
                agent,
                f"Review/test/optimize the implementation for: {task}",
                deps=["implement"],
            )

        # Phase 5: documenter (depends on everything)
        if "documenter" in needed:
            all_deps = list(self.dag.nodes.keys())
            self.dag.add_node(
                "document",
                "documenter",
                f"Document the solution for: {task}",
                deps=all_deps[:-1],  # All except itself
            )

        # ── Cache the decomposition ──
        if use_cache:
            try:
                from src.engine.matrix_cache import MatrixCache
                cache = MatrixCache()
                specialists_data = [
                    {"id": nid, "agent": n["agent"], "task": n["task"],
                     "deps": n.get("deps", [])}
                    for nid, n in self.dag.nodes.items()
                ]
                cache.set(task, {"specialists": specialists_data})
            except Exception:
                pass

        return self.dag

    def synthesize(self) -> str:
        """Synthesize all agent outputs into a final result."""
        parts = ["# Matrix Synthesis\n"]

        for nid, node in self.dag.nodes.items():
            if nid in self.dag.results:
                agent = node["agent"]
                emoji = SPECIALISTS.get(agent, {}).get("emoji", "•")
                result = self.dag.results[nid][:500]
                parts.append(f"## {emoji} {agent} ({nid})\n{result}\n")

        parts.append("\n## Summary\n")
        parts.append(f"Total agents: {len(self.dag.nodes)}")
        parts.append(f"Progress: {self.dag.progress}")

        return "\n".join(parts)

    def evaluate(self) -> dict:
        """Evaluate matrix session quality."""
        metrics = {
            "total_agents": len(self.dag.nodes),
            "completed": sum(1 for n in self.dag.nodes.values() if n["status"] == "done"),
            "failed": sum(1 for n in self.dag.nodes.values() if n["status"] == "failed"),
            "completion_rate": 0.0,
            "specialists_used": list(set(n["agent"] for n in self.dag.nodes.values())),
            "phases": self._count_phases(),
        }
        if metrics["total_agents"] > 0:
            metrics["completion_rate"] = metrics["completed"] / metrics["total_agents"]
        return metrics

    def _count_phases(self) -> int:
        """Count the number of phases in the DAG."""
        phases = set()
        for node in self.dag.nodes.values():
            depth = len(node["deps"])
            phases.add(depth)
        return len(phases)

    def save_session(self, task: str):
        """Save matrix session to disk."""
        session = {
            "task": task,
            "ts": datetime.now().isoformat(),
            "dag": self.dag.to_dict(),
            "evaluation": self.evaluate(),
        }
        session_id = hashlib.md5(task.encode()).hexdigest()[:8]
        f = MATRIX_DIR / f"session_{session_id}.json"
        f.write_text(json.dumps(session, indent=2))
        return session_id


# ═══════════════════════════════════════════════════════════════════
# Prompt-only fallback — generates specialist output without LLM
# ═══════════════════════════════════════════════════════════════════


def _generate_prompt_only(agent_type: str, task: str) -> str:
    """Generate a prompt-only specialist response when LLM is unavailable.

    This is the fallback that gets injected into the user message as context.
    Each specialist produces a structured analysis template.
    """
    spec = SPECIALISTS.get(agent_type, {})
    emoji = spec.get("emoji", "*")
    desc = spec.get("description", "specialist")

    templates = {
        "orchestrator": (
            f"{emoji} ORCHESTRATOR ANALYSIS\n"
            f"Task: {task[:200]}\n"
            "Decomposition:\n"
            "1. Understand the core requirement and constraints\n"
            "2. Identify affected modules and dependencies\n"
            "3. Map the implementation path with checkpoints\n"
            "4. List risks and mitigation strategies\n"
            "[This is a prompt-only template. LLM should fill in specifics.]"
        ),
        "architect": (
            f"{emoji} ARCHITECTURE ASSESSMENT\n"
            f"Task: {task[:200]}\n"
            "Design considerations:\n"
            "- SOLID principles, separation of concerns\n"
            "- Component boundaries and interfaces\n"
            "- Data flow and state management\n"
            "- Trade-off analysis\n"
            "[Template — real analysis should be LLM-generated.]"
        ),
        "searcher": (
            f"{emoji} CODEBASE SEARCH\n"
            f"Task: {task[:200]}\n"
            "Relevant areas to search:\n"
            "- src/engine/core.py — main engine\n"
            "- src/enforce/ — enforcement gates\n"
            "- src/engine/matrix.py — matrix thinking\n"
            "- Use Grep/BatchGrep to find concrete references\n"
        ),
        "implementer": (
            f"{emoji} IMPLEMENTATION PLAN\n"
            f"Task: {task[:200]}\n"
            "Approach:\n"
            "1. Read affected files before editing\n"
            "2. Make minimal, correct changes (one concern per edit)\n"
            "3. Handle edge cases and error states\n"
            "4. Verify syntax after each change\n"
            "[Template — actual implementation should follow project conventions.]"
        ),
        "reviewer": (
            f"{emoji} CODE REVIEW\n"
            f"Task: {task[:200]}\n"
            "Checklist:\n"
            "- All error states handled?\n"
            "- Edge cases covered?\n"
            "- Consistent with project style?\n"
            "- Breaking changes flagged?\n"
            "- Tests updated?\n"
        ),
        "debugger": (
            f"{emoji} DEBUG ANALYSIS\n"
            f"Task: {task[:200]}\n"
            "Root cause investigation:\n"
            "1. What is the exact symptom?\n"
            "2. What state leads to this?\n"
            "3. Has this occurred before? (Check KnowledgeGraph)\n"
            "4. What is the minimal fix?\n"
        ),
        "security": (
            f"{emoji} SECURITY AUDIT\n"
            f"Task: {task[:200]}\n"
            "OWASP Top 10 checklist:\n"
            "- Injection vectors?\n"
            "- Authentication/authorization gaps?\n"
            "- Sensitive data exposure?\n"
            "- Hardcoded credentials?\n"
        ),
        "tester": (
            f"{emoji} TEST PLAN\n"
            f"Task: {task[:200]}\n"
            "Test coverage:\n"
            "- Happy path\n"
            "- Edge cases (null, empty, boundary)\n"
            "- Error states\n"
            "- Integration points\n"
        ),
        "optimizer": (
            f"{emoji} PERFORMANCE ANALYSIS\n"
            f"Task: {task[:200]}\n"
            "Optimization targets:\n"
            "- Time complexity bottlenecks\n"
            "- I/O and network patterns\n"
            "- Caching opportunities\n"
            "- Algorithmic alternatives\n"
        ),
        "migrator": (
            f"{emoji} MIGRATION PLAN\n"
            f"Task: {task[:200]}\n"
            "Migration checklist:\n"
            "- Before/after state documentation\n"
            "- Rollback procedure\n"
            "- Affected downstream consumers\n"
            "- Data compatibility verification\n"
        ),
    }

    return templates.get(
        agent_type,
        f"{emoji} {agent_type.upper()} ({desc})\nTask: {task[:200]}\n"
        "[Prompt-only template — LLM should provide detailed analysis.]",
    )


# ── Hook registration ──
_perspective_cache: dict[str, str] = {}  # task_hash → perspectives


def _matrix_on_context_build(user_input: str, ctx_parts: list):
    """Matrix multi-perspective: decompose task → specialist prompts → inject context.

    Uses MatrixOrchestrator.decompose() to determine which specialists
    are needed, then generates structured prompt templates for each.
    The main LLM sees all perspectives before deciding what action to take.
    This is the core of matrix thinking — a panel of experts, not a monologue.
    """
    if len(user_input) < 20:
        return  # too short for meaningful decomposition

    import hashlib
    task_hash = hashlib.md5(user_input[:200].encode()).hexdigest()[:8]

    # Avoid re-generating for the same task in the same session
    if task_hash in _perspective_cache:
        ctx_parts.append(_perspective_cache[task_hash])
        return

    orch = MatrixOrchestrator()
    orch.decompose(user_input[:300])

    # Collect specialists assigned in the DAG (unique, ordered by phase)
    seen = set()
    ordered = []
    for nid in sorted(orch.dag.nodes, key=lambda n: SPECIALISTS.get(
            orch.dag.nodes[n].get("agent", ""), {}).get("priority", 99)):
        agent = orch.dag.nodes[nid].get("agent", "")
        if agent and agent not in seen:
            seen.add(agent)
            ordered.append(agent)

    if len(ordered) < 2:
        return  # not complex enough for multi-perspective

    # Generate structured prompt for each specialist
    parts = ["[matrix] Task decomposition:\n"]
    for agent in ordered:
        spec = SPECIALISTS.get(agent, {})
        emoji = spec.get("emoji", f"[{agent}]")
        template = _generate_prompt_only(agent, user_input[:200])
        # Extract the first actionable line after the header
        lines = template.strip().split("\n")
        key_line = ""
        for line in lines[2:]:
            stripped = line.strip()
            if stripped and not stripped.startswith("[") and len(stripped) > 5:
                key_line = stripped[:140]
                break
        if key_line:
            parts.append(f"  {emoji} {key_line}")
        else:
            parts.append(f"  {emoji} Analyze: {user_input[:120]}")

    # Inject into context
    perspective_text = "\n".join(parts)
    _perspective_cache[task_hash] = perspective_text
    ctx_parts.append(perspective_text)

    # ── Visible output: show decomposition ──
    import sys
    D = _ANSI.DIM
    R = _ANSI.RST
    agent_labels = ", ".join(ordered[:6])
    sys.stdout.write(f"{D}  *{R} decomposed → {len(ordered)} agents: {agent_labels}\n")
    sys.stdout.flush()


RALPH_HOOKS = {
    "on_context_build": _matrix_on_context_build,
}

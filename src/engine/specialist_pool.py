"""Specialist Pool — practical multi-agent execution engine.

Based on proven patterns from Cursor 2.0, Specialists framework, AgentMesh,
and IEEE 2025 multi-agent studies:

1. Orchestrator decomposes → Specialist Pool executes in parallel
2. Fresh context per specialist (no "context rot")
3. Contract-bound I/O (structured input → structured output)
4. Model routing by role (fast for search, best for architect/review)
5. Best-of-N selection (run N specialists, pick best result)
6. Step budgets (max 5 iterations per specialist)

Architecture:
    Complex Task
      ↓
    Orchestrator.decompose() → Specialist DAG
      ↓
    Phase 1 (parallel): searcher + security + debugger
      ↓ gather
    Phase 2 (parallel): architect + implementer
      ↓ gather
    Phase 3 (parallel): reviewer + tester
      ↓ synthesize
    Final Output
"""
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from src.engine.config import STATE_DIR

POOL_DIR = STATE_DIR / "specialist_pool"
POOL_DIR.mkdir(exist_ok=True)

# ── Specialist role → model routing ──
ROLE_MODEL = {
    "searcher": "fast",       # cheap, fast model for grep/glob
    "architect": "best",      # best model for design decisions
    "implementer": "best",    # best model for code generation
    "reviewer": "best",       # best model for adversarial review
    "security": "best",       # best model for security audit
    "tester": "fast",         # fast model for test generation
    "debugger": "best",       # best model for root cause analysis
    "optimizer": "fast",      # fast model for perf suggestions
    "documenter": "fast",     # fast model for docs
    "migrator": "best",       # best model for safe refactoring
    "data": "fast",
    "devops": "fast",
    "api": "best",
    "ux": "fast",
}

# ── Specialist input/output contracts ──
SPECIALIST_CONTRACTS = {
    "searcher": {
        "input": ["task_description", "target_directory", "file_patterns"],
        "output": {"files_found": "list[str]", "relevance_scores": "dict",
                   "key_patterns": "list[str]", "summary": "str"},
    },
    "architect": {
        "input": ["task_description", "files_context", "constraints"],
        "output": {"architecture_decision": "str", "component_plan": "list",
                   "trade_offs": "list[str]", "risk_assessment": "str"},
    },
    "implementer": {
        "input": ["task_description", "architecture_plan", "files_to_modify"],
        "output": {"changes": "list[dict]", "files_modified": "list[str]",
                   "edge_cases_handled": "list[str]"},
    },
    "reviewer": {
        "input": ["task_description", "implementation_diff", "files_changed"],
        "output": {"bugs_found": "list[dict]", "security_issues": "list[dict]",
                   "style_violations": "list[dict]", "verdict": "str"},
    },
    "security": {
        "input": ["code_to_review", "file_list", "dependency_list"],
        "output": {"vulnerabilities": "list[dict]", "severity_scores": "dict",
                   "remediation_steps": "list[str]"},
    },
    "tester": {
        "input": ["implementation_code", "edge_cases", "expected_behavior"],
        "output": {"test_cases": "list[dict]", "coverage_gaps": "list[str]",
                   "test_code": "str"},
    },
    "debugger": {
        "input": ["error_message", "stack_trace", "file_context", "recent_changes"],
        "output": {"root_cause": "str", "evidence_chain": "list[str]",
                   "fix_suggestion": "str", "confidence": "float"},
    },
}


class SpecialistTask:
    """A single specialist task with contract and budget."""

    def __init__(self, role: str, task: str, inputs: dict = None,
                 max_iterations: int = 3):
        self.role = role
        self.task = task[:500]
        self.inputs = inputs or {}
        self.max_iterations = max_iterations
        self.iteration = 0
        self.result: dict = {}
        self.status = "pending"  # pending → running → done/failed
        self.started_at: float = 0
        self.completed_at: float = 0
        self.error: str = ""

    @property
    def contract(self) -> dict:
        return SPECIALIST_CONTRACTS.get(self.role, {})

    @property
    def model_tier(self) -> str:
        return ROLE_MODEL.get(self.role, "fast")

    @property
    def elapsed(self) -> float:
        if self.started_at and self.completed_at:
            return self.completed_at - self.started_at
        return 0

    def to_dict(self) -> dict:
        return {
            "role": self.role, "task": self.task, "status": self.status,
            "iteration": self.iteration, "elapsed": self.elapsed,
            "model_tier": self.model_tier, "error": self.error,
        }


class SpecialistResult:
    """Aggregated result from a specialist execution."""

    def __init__(self, task: SpecialistTask):
        self.task = task
        self.output: str = ""
        self.quality_score: float = 0.0
        self.tool_calls_made: int = 0
        self.files_touched: list[str] = []

    @property
    def success(self) -> bool:
        return self.task.status == "done" and self.quality_score > 0


class SpecialistPool:
    """Executes specialist tasks in parallel with gather-and-synthesize.

    The practical engine behind matrix thinking.
    """

    def __init__(self, execute_fn=None, max_parallel: int = 5):
        self.execute = execute_fn  # (role, task, inputs) → SpecialistResult
        self.max_parallel = max_parallel
        self.sessions: list[dict] = []
        self._lock = threading.Lock()

    def run_phase(self, tasks: list[SpecialistTask]) -> list[SpecialistResult]:
        """Execute a phase of specialist tasks in parallel.

        All tasks in a phase are independent (no cross-dependencies).
        Returns results in submission order.
        """
        results: dict[int, SpecialistResult] = {}

        with ThreadPoolExecutor(max_workers=min(self.max_parallel, len(tasks))) as pool:
            futures = {}
            for i, task in enumerate(tasks):
                task.status = "running"
                task.started_at = time.time()
                fut = pool.submit(self._run_single, task)
                futures[fut] = i

            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    result = fut.result()
                    results[idx] = result
                except Exception as e:
                    task = tasks[idx]
                    task.status = "failed"
                    task.error = str(e)[:200]
                    results[idx] = SpecialistResult(task)

        return [results[i] for i in sorted(results)]

    def _run_single(self, task: SpecialistTask) -> SpecialistResult:
        """Execute a single specialist task."""
        result = SpecialistResult(task)

        if self.execute:
            try:
                output = self.execute(task.role, task.task, task.inputs)
                result.output = str(output)[:8000] if output else ""
                task.status = "done"
            except Exception as e:
                task.status = "failed"
                task.error = str(e)[:200]
        else:
            task.status = "failed"
            task.error = "no execute function"

        task.completed_at = time.time()
        return result

    def run_all_phases(self, phases: list[list[SpecialistTask]]) -> list[SpecialistResult]:
        """Execute all phases sequentially (within each phase: parallel)."""
        all_results = []
        for i, phase in enumerate(phases):
            results = self.run_phase(phase)
            all_results.extend(results)
            # Stop if critical phase failed
            if any(r.task.status == "failed" for r in results if r.task.role in ("architect", "implementer")):
                break
        return all_results

    def synthesize(self, results: list[SpecialistResult], task: str) -> str:
        """Synthesize specialist outputs into a final result."""
        parts = [f"# Specialist Analysis: {task[:100]}\n"]

        done = [r for r in results if r.task.status == "done"]
        failed = [r for r in results if r.task.status == "failed"]

        parts.append(f"## Completed ({len(done)} specialists)\n")
        for r in done:
            role_icon = {"architect": "[architect]", "searcher": "[searcher]",
                        "implementer": "[implementer]", "reviewer": "[reviewer]",
                        "security": "[security]", "debugger": "[debugger]",
                        "tester": "[tester]", "optimizer": "[optimizer]"}.get(r.task.role, "•")
            parts.append(f"### {role_icon} {r.task.role} ({r.task.elapsed:.1f}s)")
            parts.append(r.output[:600])
            parts.append("")

        if failed:
            parts.append(f"## Failed ({len(failed)} specialists)")
            for r in failed:
                parts.append(f"- {r.task.role}: {r.task.error[:100]}")

        return "\n".join(parts)

    def save_session(self, task: str, results: list[SpecialistResult]):
        """Persist specialist session for learning."""
        session_id = hashlib.md5(task.encode()).hexdigest()[:8]
        data = {
            "task": task[:300],
            "ts": datetime.now().isoformat(),
            "results": [
                {"role": r.task.role, "status": r.task.status,
                 "elapsed": r.task.elapsed, "output": r.output[:2000]}
                for r in results
            ],
        }
        (POOL_DIR / f"session_{session_id}.json").write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

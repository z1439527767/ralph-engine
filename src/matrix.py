"""
matrix.py — Matrix Thinking Engine

14 specialist agents, dynamic task decomposition, DAG orchestration,
parallel execution with file-claim coordination, adversarial synthesis,
best-of-N selection, iterative refinement.

Architecture:
  Complex task → decompose → DAG → parallel agents (14 specialists)
  → adversarial critique → synthesize → best-of-N → final output
"""
import json, threading, time, hashlib
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from src.config import STATE_DIR, FAST_MODEL

MATRIX_DIR = STATE_DIR / 'matrix'
MATRIX_DIR.mkdir(exist_ok=True)

# ═══ 14 Specialist Agents ═══
SPECIALISTS = {
    'architect': {
        'emoji': '🏗️',
        'priority': 1,
        'description': 'System architect — design patterns, component structure, trade-off analysis',
        'prompt': ('You are a world-class systems architect. Design the optimal architecture. '
                   'Consider: SOLID, DRY, separation of concerns, scalability, maintainability. '
                   'Output: architecture decisions with rationale, component diagram, data flow.'),
        'tools': ['Read', 'Glob', 'Grep']
    },
    'searcher': {
        'emoji': '🔍',
        'priority': 1,
        'description': 'Code searcher — find ALL relevant files, patterns, dependencies at speed',
        'prompt': ('You are an elite code search specialist. Find EVERY file, pattern, import, '
                   'and dependency related to the task. Leave nothing undiscovered. '
                   'Output: comprehensive list of affected files with relevance scores.'),
        'tools': ['Read', 'Glob', 'Grep', 'BatchGrep']
    },
    'implementer': {
        'emoji': '⚡',
        'priority': 2,
        'description': 'Code implementer — write clean, correct, production-ready code',
        'prompt': ('You are a senior implementer. Write PRODUCTION-READY code. '
                   'Handle: edge cases, error states, null/undefined, timeouts, retries. '
                   'Follow project conventions exactly. Output: complete, working code.'),
        'tools': ['Read', 'Write', 'Edit', 'SafeEdit']
    },
    'reviewer': {
        'emoji': '⚔️',
        'priority': 2,
        'description': 'Adversarial reviewer — find bugs, anti-patterns, security issues',
        'prompt': ('You are an adversarial code reviewer. QUESTION EVERYTHING. '
                   'Find: bugs, edge cases, race conditions, memory leaks, SQL injection, '
                   'XSS, broken error handling, missing validation, logic errors. '
                   'Output: numbered list of issues with severity (P0/P1/P2) and fix suggestions.'),
        'tools': ['Read', 'Glob', 'Grep']
    },
    'tester': {
        'emoji': '🧪',
        'priority': 3,
        'description': 'Test engineer — comprehensive test coverage, edge cases, property-based',
        'prompt': ('You are a test engineering expert. Write comprehensive tests covering: '
                   'happy path, edge cases, error states, boundary values, null inputs, '
                   'concurrency, performance regression. Output: complete test suite.'),
        'tools': ['Read', 'Write', 'Bash']
    },
    'optimizer': {
        'emoji': '🚀',
        'priority': 3,
        'description': 'Performance engineer — identify bottlenecks, optimize, benchmark',
        'prompt': ('You are a performance optimization specialist. Analyze: time complexity, '
                   'space complexity, I/O patterns, caching opportunities, algorithmic improvements. '
                   'Output: benchmark results, optimization recommendations with measured impact.'),
        'tools': ['Read', 'Glob', 'Bash']
    },
    'security': {
        'emoji': '🛡️',
        'priority': 1,
        'description': 'Security auditor — OWASP Top 10, injection, auth, crypto, data leaks',
        'prompt': ('You are a senior security auditor. Check: OWASP Top 10, CWE Top 25, '
                   'injection (SQL/command/template), XSS, CSRF, auth bypass, path traversal, '
                   'insecure deserialization, hardcoded secrets, weak crypto. '
                   'Output: vulnerability report with CVSS-like severity and remediation.'),
        'tools': ['Read', 'Glob', 'Grep']
    },
    'documenter': {
        'emoji': '📝',
        'priority': 4,
        'description': 'Documentation writer — API docs, architecture decisions, usage guides',
        'prompt': ('You are a technical writer. Document: API signatures, usage examples, '
                   'architecture decisions (ADRs), setup guides, migration guides. '
                   'Output: clear, concise documentation in the project style.'),
        'tools': ['Read', 'Write', 'Glob']
    },
    'migrator': {
        'emoji': '🔄',
        'priority': 2,
        'description': 'Migration specialist — safe refactoring, version upgrades, data migration',
        'prompt': ('You are a migration expert. Plan and execute safe migrations: version upgrades, '
                   'API changes, schema migrations, config migrations. Always include rollback plan. '
                   'Output: migration plan with before/after states and rollback procedure.'),
        'tools': ['Read', 'Edit', 'BatchGrep', 'SafeEdit']
    },
    'debugger': {
        'emoji': '🐛',
        'priority': 1,
        'description': 'Debug specialist — root cause analysis, stack trace reading, log analysis',
        'prompt': ('You are a senior debug engineer. Find the ROOT CAUSE, not symptoms. '
                   'Analyze: error messages, stack traces, logs, state changes, timing issues. '
                   'Output: root cause analysis with evidence chain and fix recommendation.'),
        'tools': ['Read', 'Glob', 'Grep', 'Bash', 'BatchGrep']
    },
    'devops': {
        'emoji': '🔧',
        'priority': 3,
        'description': 'DevOps engineer — CI/CD, Docker, deployment, environment config',
        'prompt': ('You are a DevOps specialist. Handle: CI/CD pipelines, Docker configs, '
                   'environment variables, deployment scripts, infrastructure-as-code, '
                   'monitoring setup. Output: production-ready configurations.'),
        'tools': ['Read', 'Write', 'Bash', 'Glob']
    },
    'data': {
        'emoji': '📊',
        'priority': 3,
        'description': 'Data specialist — schema design, query optimization, data modeling',
        'prompt': ('You are a data engineering expert. Design: schemas, migrations, queries, '
                   'indexes, caching strategies, data pipelines. '
                   'Output: optimized data models and query plans.'),
        'tools': ['Read', 'Write', 'Bash', 'Grep']
    },
    'frontend': {
        'emoji': '🎨',
        'priority': 3,
        'description': 'Frontend specialist — UI/UX, component design, accessibility, responsive',
        'prompt': ('You are a frontend expert. Design: component architecture, state management, '
                   'accessibility (WCAG), responsive layouts, performance (LCP, CLS). '
                   'Output: component specs with states, props, and accessibility notes.'),
        'tools': ['Read', 'Write', 'Edit', 'Glob']
    },
    'orchestrator': {
        'emoji': '🎯',
        'priority': 0,
        'description': 'Meta-orchestrator — task decomposition, agent assignment, synthesis',
        'prompt': ('You are a meta-orchestrator. Analyze the task and determine: '
                   'which specialists are needed, what order they should run, '
                   'how their outputs should be synthesized. '
                   'Output: DAG of agent assignments with dependency ordering.'),
        'tools': ['Read', 'Glob']
    }
}


# ═══ Task DAG ═══
class TaskDAG:
    """Directed Acyclic Graph of specialist tasks."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}  # node_id → {agent, task, deps, status}
        self.results: dict[str, str] = {}

    def add_node(self, node_id: str, agent_type: str, task: str,
                 deps: list[str] = None):
        """Add a task node with dependencies."""
        self.nodes[node_id] = {
            'agent': agent_type,
            'task': task,
            'deps': deps or [],
            'status': 'pending'  # pending, running, done, failed
        }

    def ready_nodes(self) -> list[str]:
        """Get nodes whose dependencies are all satisfied."""
        ready = []
        for nid, node in self.nodes.items():
            if node['status'] != 'pending':
                continue
            if all(self.nodes[d]['status'] == 'done' for d in node['deps']):
                ready.append(nid)
        return ready

    @property
    def is_complete(self) -> bool:
        return all(n['status'] in ('done', 'failed')
                   for n in self.nodes.values())

    @property
    def progress(self) -> str:
        done = sum(1 for n in self.nodes.values() if n['status'] == 'done')
        failed = sum(1 for n in self.nodes.values() if n['status'] == 'failed')
        total = len(self.nodes)
        return f"{done}/{total} done" + (f", {failed} failed" if failed else "")

    def to_dict(self) -> dict:
        return {
            'nodes': self.nodes,
            'results': self.results,
            'progress': self.progress
        }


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
            to_delete = [fp for fp, aid in self._claims.items()
                        if aid == agent_id]
            for fp in to_delete:
                del self._claims[fp]


# ═══ Matrix Orchestrator ═══
class MatrixOrchestrator:
    """Orchestrate parallel specialist execution with DAG scheduling."""

    def __init__(self, llm_call_fn=None):
        self.llm_call = llm_call_fn  # Function to call LLM
        self.dag = TaskDAG()
        self.claims = FileClaims()
        self.max_workers = 4

    def decompose(self, task: str) -> TaskDAG:
        """Decompose a complex task into a DAG of specialist tasks."""
        self.dag = TaskDAG()

        # Determine which specialists are needed based on task keywords
        task_lower = task.lower()

        needed = []

        # Always start with orchestrator
        needed.append('orchestrator')

        if any(w in task_lower for w in ['architecture', 'design', 'structure', 'component']):
            needed.append('architect')

        if any(w in task_lower for w in ['bug', 'fix', 'error', 'debug', 'crash']):
            needed.extend(['searcher', 'debugger'])

        if any(w in task_lower for w in ['implement', 'code', 'write', 'build', 'create']):
            needed.append('implementer')

        if any(w in task_lower for w in ['review', 'check', 'audit']):
            needed.append('reviewer')

        if any(w in task_lower for w in ['security', 'vuln', 'inject', 'xss']):
            needed.append('security')

        if any(w in task_lower for w in ['test', 'spec', 'coverage']):
            needed.append('tester')

        if any(w in task_lower for w in ['performance', 'optimize', 'speed', 'slow']):
            needed.append('optimizer')

        if any(w in task_lower for w in ['migrate', 'upgrade', 'update']):
            needed.append('migrator')

        if any(w in task_lower for w in ['deploy', 'docker', 'ci/cd', 'pipeline']):
            needed.append('devops')

        if any(w in task_lower for w in ['data', 'database', 'schema', 'query']):
            needed.append('data')

        if any(w in task_lower for w in ['frontend', 'ui', 'component', 'style']):
            needed.append('frontend')

        if any(w in task_lower for w in ['document', 'doc', 'readme', 'api doc']):
            needed.append('documenter')

        # Default: architect + implementer
        if len(needed) <= 1:
            needed = ['architect', 'searcher', 'implementer', 'reviewer']

        # Build DAG
        # Phase 1: orchestrator + searcher (parallel, no deps)
        self.dag.add_node('orchestrate', 'orchestrator',
                         f"Decompose this task into specialist assignments: {task}")
        self.dag.add_node('search', 'searcher',
                         f"Find all files relevant to: {task}")

        # Phase 2: architect + security + debugger (depend on search)
        phase2_agents = [a for a in needed
                        if a in ('architect', 'security', 'debugger')]
        for i, agent in enumerate(phase2_agents):
            self.dag.add_node(
                f'{agent}_{i}', agent,
                f"Analyze the task: {task}",
                deps=['search']
            )

        # Phase 3: implementer (depends on architect + security)
        if 'implementer' in needed:
            phase2_deps = [f'{a}_{i}' for i, a in enumerate(phase2_agents)
                          if a in ('architect', 'security')]
            if not phase2_deps:
                phase2_deps = ['search']
            self.dag.add_node(
                'implement', 'implementer',
                f"Implement the solution for: {task}",
                deps=phase2_deps
            )

        # Phase 4: reviewer + tester + optimizer (depend on implementer)
        phase4_agents = [a for a in needed
                        if a in ('reviewer', 'tester', 'optimizer', 'migrator')]
        for i, agent in enumerate(phase4_agents):
            self.dag.add_node(
                f'{agent}_{i}', agent,
                f"Review/test/optimize the implementation for: {task}",
                deps=['implement']
            )

        # Phase 5: documenter (depends on everything)
        if 'documenter' in needed:
            all_deps = list(self.dag.nodes.keys())
            self.dag.add_node(
                'document', 'documenter',
                f"Document the solution for: {task}",
                deps=all_deps[:-1]  # All except itself
            )

        return self.dag

    def synthesize(self) -> str:
        """Synthesize all agent outputs into a final result."""
        parts = ["# Matrix Synthesis\n"]

        for nid, node in self.dag.nodes.items():
            if nid in self.dag.results:
                agent = node['agent']
                emoji = SPECIALISTS.get(agent, {}).get('emoji', '•')
                result = self.dag.results[nid][:500]
                parts.append(f"## {emoji} {agent} ({nid})\n{result}\n")

        parts.append(f"\n## Summary\n")
        parts.append(f"Total agents: {len(self.dag.nodes)}")
        parts.append(f"Progress: {self.dag.progress}")

        return '\n'.join(parts)

    def evaluate(self) -> dict:
        """Evaluate matrix session quality."""
        metrics = {
            'total_agents': len(self.dag.nodes),
            'completed': sum(1 for n in self.dag.nodes.values()
                           if n['status'] == 'done'),
            'failed': sum(1 for n in self.dag.nodes.values()
                         if n['status'] == 'failed'),
            'completion_rate': 0.0,
            'specialists_used': list(set(n['agent'] for n in self.dag.nodes.values())),
            'phases': self._count_phases()
        }
        if metrics['total_agents'] > 0:
            metrics['completion_rate'] = metrics['completed'] / metrics['total_agents']
        return metrics

    def _count_phases(self) -> int:
        """Count the number of phases in the DAG."""
        phases = set()
        for node in self.dag.nodes.values():
            depth = len(node['deps'])
            phases.add(depth)
        return len(phases)

    def save_session(self, task: str):
        """Save matrix session to disk."""
        session = {
            'task': task,
            'ts': datetime.now().isoformat(),
            'dag': self.dag.to_dict(),
            'evaluation': self.evaluate()
        }
        session_id = hashlib.md5(task.encode()).hexdigest()[:8]
        f = MATRIX_DIR / f'session_{session_id}.json'
        f.write_text(json.dumps(session, indent=2))
        return session_id

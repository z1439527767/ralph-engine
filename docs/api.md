# Ralph Engine API

## Entry Point

### `ralph.py`
```
python ralph.py [prompt] [--resume]
```
- `prompt`: Run a single prompt non-interactively
- `--resume`: Resume previous session from `~/.ralph/session.json`

## Core Engine

### `src.core.Ralph`
```python
class Ralph:
    def __init__(self, resume: bool = False)
    def run(self, prompt: str)              # Single prompt execution
    def repl(self)                          # Interactive loop
```

### `src.core.execute_tool`
```python
def execute_tool(tool_name: str, tool_input: dict) -> str
```
Execute any of the 14 registered tools.

### `src.core.call_llm`
```python
def call_llm(messages: list, model: str = None) -> Generator
```
Streaming LLM API call. Yields `('text', chunk)` and `('done', final)`.

## Enforcement

### `src.enforce.gates.PreGate`
```python
class PreGate:
    def check(self, tool_name: str, tool_input: dict) -> GateResult
    def mark_read(self, filepath: str)
    def reset(self)
```

### `src.enforce.gates.PostGate`
```python
class PostGate:
    def check(self, tool_name: str, tool_input: dict, tool_result: str) -> GateResult
```

### `src.enforce.gates.GateResult`
```python
@dataclass
class GateResult:
    allowed: bool
    reason: str
    action_required: str
```

### `src.enforce.verify.AutoVerify`
```python
class AutoVerify:
    @staticmethod
    def check(tool_name: str, tool_input: dict) -> str | None
```
Returns error message or None if clean.

### `src.enforce.compliance.ComplianceTracker`
```python
class ComplianceTracker:
    def mark_read(self, filepath: str)
    def add_error(self, tool: str, msg: str)
    def audit(self) -> list[str]       # Returns violations
    def save(self)
    summary: str                       # Human-readable
```

## Brain

### `src.brain.detect_emotion`
```python
def detect_emotion(text: str) -> str
# Returns: URGENT | CONFUSED | FRUSTRATED | CURIOUS | CONFIDENT | TIRED | FLOW
```

### `src.brain.Interoception`
```python
class Interoception:
    def record_event(self, event_type: str, detail: str)
    state: dict  # {stress, focus, energy, attention_span, events}
```

### `src.brain.ErrorDB`
```python
class ErrorDB:
    def add(self, error_type: str, message: str, fix: str = '')
    def lookup(self, error_msg: str) -> list[dict]
    def get_recurring(self, min_count: int = 3) -> list[dict]
```

### `src.brain.Intuition`
```python
class Intuition:
    def learn(self, trigger: str, outcome: str)
    def predict(self, context: str) -> str
    def get_insights(self) -> list[str]
```

## Self-Evolution

### `src.evolve.SelfHealer`
```python
class SelfHealer:
    @staticmethod
    def heal(filepath: str, error_msg: str) -> dict
    # Returns {fixed: bool, action: str}
```

### `src.evolve.SelfModify`
```python
class SelfModify:
    def backup(self, filepath: str) -> str
    def rollback(self, filepath: str, backup_path: str) -> bool
    def mutate(self, filepath: str, old_content: str, new_content: str,
               reason: str = '') -> dict
    # Returns {success: bool, backup: str, error: str, changed_bytes: int}
```

### `src.evolve.SkillCrystallizer`
```python
class SkillCrystallizer:
    def crystalize(self, task_pattern: str, solution_template: str,
                   category: str = 'general') -> dict
    def match(self, task_description: str) -> list[dict]
    def record_usage(self, skill_id: str, success: bool)
```

### `src.evolve.SelfEvolution`
```python
class SelfEvolution:
    def record(self, event_type: str, detail: str, outcome: str)
    def analyze(self) -> list[dict]
    def get_rules_for_context(self) -> str
    def evolve_prompt(self) -> str
```

### `src.evolve.ModelRouter`
```python
class ModelRouter:
    def route(self, user_input: str, task_context: dict = None) -> dict
    # Returns {model, tier, complexity, reason, estimated_savings_per_1k}
```

## Heartbeat

### `src.heartbeat.HeartbeatScheduler`
```python
class HeartbeatScheduler:
    def tick(self, force: bool = False, error_db=None) -> list[dict]
    # Returns all findings/suggestions/insights
```

### `src.heartbeat.HealthMonitor`
```python
class HealthMonitor:
    def run_all(self) -> list[dict]
    # 6 checks: syntax, state integrity, disk, stale backups, errors, deps
```

### `src.heartbeat.IdleExplorer`
```python
class IdleExplorer:
    def explore(self, root_dir: str = '.') -> list[dict]
    # 5 scans: TODOs, large files, untested, duplicates, hardcoded config
```

### `src.heartbeat.DreamEngine`
```python
class DreamEngine:
    def dream(self, error_db=None) -> list[dict]
    # Rehearses past errors, generates hypothetical scenarios
```

## Knowledge Graph

### `src.knowledge.KnowledgeGraph`
```python
class KnowledgeGraph:
    def add_node(self, node_type: str, label: str, data: dict = None) -> str
    def add_edge(self, source: str, target: str, edge_type: str,
                 weight: float = 1.0, data: dict = None) -> str
    def learn_from_error(self, error_msg, root_cause, fix, affected_files)
    def learn_from_code(self, filepath: str)
    def suggest_fix(self, error_msg: str) -> str
    def traverse(self, start_id: str, max_depth: int = 3) -> dict  # BFS
    def find_causal_chains(self) -> list[list[str]]
    stats: dict  # {total_nodes, node_types, total_edges, edge_types, density}
```

## Self-Testing

### `src.selftest.TestRunner`
```python
class TestRunner:
    def run_smoke(self) -> bool          # 7 tests, ~60ms
    def run_all(self) -> dict            # Smoke + Integrity + Regression
    def get_last_results(self) -> dict
```

### `src.selftest.SmokeTests`
```python
class SmokeTests(TestSuite):
    # test_tool_read, test_tool_write, test_tool_glob, test_tool_grep,
    # test_tool_edit, test_module_imports, test_state_persistence
```

### `src.selftest.IntegrityTests`
```python
class IntegrityTests(TestSuite):
    # test_gates_pre, test_gates_post, test_verify_syntax,
    # test_compliance, test_brain_emotion, test_brain_intuition,
    # test_self_heal, test_self_modify_safety,
    # test_knowledge_graph, test_heartbeat
```

## Tools

### `src.tools.web`
```python
def web_search(query: str, max_results: int = 5) -> str
def web_fetch(url: str) -> str
```

### `src.tools.parallel`
```python
def multi_read(file_paths: list[str], max_lines: int = 100,
               max_workers: int = 8) -> dict[str, str]
def batch_grep(pattern: str, file_paths: list[str],
               root_dir: str = '.', max_workers: int = 8) -> str

class FileIndex:
    def build(self) -> int              # Returns file count
    def load(self) -> bool
    def search(self, query: str) -> list[str]
    def stats(self) -> dict
```

### `src.tools.diffview`
```python
def diff_files(file_a: str, file_b: str, context_lines: int = 3) -> str
def diff_last_change(filepath: str) -> str
def summarize_diff(filepath: str, original: str, modified: str) -> str
```

## Diagnostics

### `src.diagnose`
```python
def detect_intent(text: str) -> dict     # 8 intent types
def scan_smells(filepath: str) -> list[dict]  # 9 smell patterns
def auto_diagnose(root_dir: str = '.', scope: str = 'all') -> list[dict]
def pipeline(user_input: str, root_dir: str = '.') -> dict
```

### `src.plan.TaskPlan`
```python
class TaskPlan:
    def decompose(self, prompt: str) -> list[str]
    def start_step(self, index: int)
    def complete_step(self, index: int)
    def fail_step(self, index: int, reason: str = '')
    def tick(self) -> bool
    progress: str
    is_complete: bool
```

### `src.diverge.DivergentExplorer`
```python
class DivergentExplorer:
    def explore(self, problem: str, num_paths: int = 3) -> dict
    def compare(self, results: dict[str, str]) -> str
    def stuck_detect(self, iterations: int, errors: list[str]) -> bool
    def unstuck_prompt(self) -> str
```

## Matrix Engine

### `src.matrix.MatrixOrchestrator`
```python
class MatrixOrchestrator:
    def decompose(self, task: str) -> TaskDAG
    def synthesize(self) -> str
    def evaluate(self) -> dict
```

14 specialist agents: architect, searcher, implementer, reviewer, tester,
optimizer, security, documenter, migrator, debugger, devops, data, frontend, orchestrator.

## Utilities

### `src.lang`
```python
def detect(text: str) -> str             # 'zh' | 'en' | 'mixed'
def response_language(user_text: str, default: str = 'en') -> str
```

### `src.cost.CostTracker`
```python
class CostTracker:
    def record(self, messages_sent: int, response_text: str)
    def set_budget(self, limit_usd: float)
    summary: str
```

### `src.workspace`
```python
def git_status(project_dir: str = None) -> dict
def tech_stack(project_dir: str = None) -> dict
def workspace_context(project_dir: str = None) -> str
```

### `src.compact`
```python
def should_compact(messages: list[dict]) -> bool
def compact(messages: list[dict]) -> list[dict]
```

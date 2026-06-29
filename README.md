# Ralph Engine

**Deterministic self-evolving AI coding agent.**

> Not prompts. Code. Enforcement lives in the tool execution layer, not in the LLM context.

## Architecture

```
User Prompt → LLM → Tool Call → [PRE-GATE] → Execute → [VERIFY] → [POST-GATE] → Result
                                   ↑ BLOCK          ↑ REJECT     ↑ State update

Brain Layer: Emotion → Interoception → ErrorDB → Intuition
Evolve Layer: SelfHeal → SelfModify → SkillCrystallize → ModelRouter
Knowledge: Causal chains → Concept graphs → Fix suggestions
Heartbeat: Health checks → Idle exploration → Dream rehearsal
```

The LLM never sees the gates, the verifier, or the compliance tracker. It cannot forget them, argue with them, or bypass them.

## Quick Start

```bash
pip install -r requirements.txt
python core/ralph.py
```

Double-click `launch.bat` on Windows.

## Features

### Tool Suite (14 tools)
| Tool | Description |
|------|-------------|
| `Read` | Read files with offset/limit |
| `Write` | Write/overwrite files |
| `Edit` | Exact string replacement |
| `Bash` | Shell command execution |
| `Glob` | File pattern matching |
| `Grep` | Regex search (ripgrep) |
| `MultiRead` | Parallel multi-file read (8x faster) |
| `BatchGrep` | Parallel multi-pattern grep |
| `SafeEdit` | Edit with git snapshot backup |
| `IndexBuild` | Build project file index |
| `WebSearch` | DuckDuckGo web search |
| `WebFetch` | URL content extraction |
| `StructuralSearch` | AST-level code search (ast-grep) |
| `Agent` | Subagent delegation |

### Enforcement Layer (28 deterministic constraints)
- **Pre-Gate**: Blocks operations before execution
  - Must Read before Edit/Write
  - Security auditor required for sensitive files
  - Git --force / --no-verify blocked
  - Pre-commit self-review enforced
- **Post-Gate**: Records errors, saves compliance state, triggers verification
- **Auto-Verify**: Syntax check after every Write/Edit (Python, JSON, PowerShell)

### Brain System
- **Emotion Detection**: 8 emotions from natural language (URGENT, CONFUSED, FRUSTRATED, CURIOUS, CONFIDENT, TIRED, FLOW)
- **Interoception**: Internal state monitoring (stress, focus, energy)
- **ErrorDB**: Persistent error knowledge base with recurrence detection
- **Intuition Engine**: Pattern matching from past experiences, N repetitions → auto-suggestion

### Self-Evolution
- **SelfHealer**: Auto-fix 5 common issues (UTF-8 BOM, PowerShell encoding, JSON trailing commas, Python syntax, missing imports)
- **SelfModify**: Safe self-code modification (backup → mutate → syntax check → auto-rollback on failure → audit log)
- **SkillCrystallizer**: Same task 3+ times → auto-generate reusable skill definition → inject into context
- **ModelRouter**: Simple tasks → fast/cheap model, complex tasks → strong model (70%+ cost savings)

### Autonomous Heartbeat
- **Health Monitor**: 6 periodic checks (syntax, state integrity, disk, stale backups, error patterns, dependency drift)
- **Idle Explorer**: Scans for TODOs, large files, untested code, duplication, hardcoded config
- **Dream Engine**: Rehearses past error fixes, simulates hypothetical scenarios

### Knowledge Graph
- Entity-relationship graph (files, functions, errors, concepts, fixes)
- Causal chains: root cause → error → fix
- BFS traversal for dependency analysis
- Auto-suggest fixes for known error patterns

### Self-Testing Framework
- **Smoke Tests** (7 tests, ~60ms): Tool execution, module imports, state persistence
- **Integrity Tests** (10 tests, ~1.2s): Gates, verification, brain, evolution, knowledge
- **Regression Tests**: Import speed + Read speed baseline comparison

### Specialist Matrix (14 agents)
Architect, Searcher, Implementer, Reviewer, Tester, Optimizer, Security Auditor, Documenter, Migrator, Debugger, DevOps, Data, Frontend, Orchestrator — with DAG-based parallel execution and file-claim coordination.

### Other
- Language detection (Chinese/English)
- Token cost tracking
- Context window compaction
- Full audit logging (tool calls, LLM calls, file changes, errors)
- Session persistence and resume
- Multi-backend (DeepSeek, Anthropic, OpenRouter)

## Commands

| Command | Description |
|---------|-------------|
| `/help` | Show all commands |
| `/status` | Engine state (model, turns, stress, energy) |
| `/model <name>` | Switch model (v4, v4-fast, sonnet, haiku) |
| `/cost` | Token and cost summary |
| `/audit` | Compliance audit |
| `/evolve` | Self-evolution findings + recent mutations |
| `/skills` | Crystallized skills list |
| `/route` | Model routing statistics |
| `/health` | Run health check |
| `/kg` | Knowledge graph stats |
| `/test` | Run smoke tests |
| `/reset` | Reset session |
| `/quit` | Exit |

## Design Principles

1. **Deterministic enforcement** — Gates are CODE, not prompts. LLM cannot bypass.
2. **Comprehensive verification** — Every Write/Edit triggers syntax + reference check.
3. **Persistent compliance** — State survives sessions, errors accumulate.
4. **Self-auditing** — Built-in TestRunner the engine can invoke.
5. **Clean architecture** — Enforcement is a separate layer from reasoning.
6. **Self-evolution** — The engine learns from its own mistakes and improves autonomously.
7. **Safety-first modification** — Every self-mutation creates a backup and auto-rolls back on failure.

## Requirements

- Python >= 3.11
- ripgrep (`rg`) — for Grep tool
- ast-grep (`sg`, optional) — for StructuralSearch
- No heavy dependencies. LLM API calls use `urllib` (no SDK dependency).

## Project Structure

```
core/ralph.py         # Entry point
scripts/
├── launch.bat        # Windows double-click launcher
└── launch.ps1        # PowerShell launcher
config/
├── RALPH.md              # AI identity & guidance for this project
├── config.json           # Engine configuration
├── compliance.json       # Compliance state
├── evolution-history.md  # Evolution gap analysis
├── architecture.md       # Architecture deep-dive
└── api.md                # Full API reference
tests/
├── conftest.py       # Pytest fixtures
├── test_smoke.py     # 7 fast smoke tests
└── test_integrity.py # 10 subsystem integrity tests
src/
├── core.py           # Central hub — all module integration
├── config.py         # Configuration — multi-backend
├── brain.py          # Brain system
├── evolve.py         # Self-evolution + self-modify + model router
├── heartbeat.py      # Autonomous health + exploration
├── knowledge.py      # Knowledge graph
├── selftest.py       # Testing framework
├── matrix.py         # 14-specialist matrix engine
├── rules.py          # 28 deterministic constraints
├── audit.py          # Full audit logging
├── memory.py         # Project memory
├── friction.py       # Friction analysis + mitigation
├── autonomy.py       # Autonomous decision engine
├── storm.py          # Storm grounding engine
├── codegraph.py      # Code knowledge graph
├── lang.py           # Language detection
├── cost.py           # Cost tracking
├── efficiency.py     # Token/cache/compaction
├── enforce/
│   ├── gates.py              # Pre/Post execution gates
│   ├── verify.py             # Auto-verify after writes
│   ├── compliance.py         # Persistent compliance state
│   ├── conventions.py        # 10-rule convention checker
│   └── prevention_registry.py # Recurring error pattern registry
└── tools/
    ├── registry.py   # Tool schemas (14 tools)
    ├── web.py        # Web search + fetch
    ├── parallel.py   # Parallel operations + file index
    ├── exec.py       # Safe code execution
    └── git.py        # Git operations
```

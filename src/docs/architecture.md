# Ralph Engine Architecture

## Data Flow

```
User Input → src/ralph.py → src/engine/core.py → Ralph.run()
                                    │
            ┌───────────────────────┼───────────────────────┐
            │                       │                       │
   ┌────────▼────────┐    ┌────────▼────────┐    ┌────────▼────────┐
   │ src/engine/      │    │ src/enforce/    │    │ src/tools/       │
   │ brain/evolve/    │    │ gates/verify/   │    │ registry/web/    │
   │ heartbeat/repair │    │ compliance/     │    │ git/parallel/    │
   └─────────────────┘    └─────────────────┘    └─────────────────┘
            │                       │                       │
            └───────────────────────┼───────────────────────┘
                                    │
                          ┌─────────▼─────────┐
                          │    LLM Response    │
                          └───────────────────┘
```

## Layer Model

| Layer | Path | Purpose |
|-------|------|---------|
| Entry | `src/ralph.py` | Main entry point |
| Core | `src/engine/core.py` | Central hub, main loop, REPL |
| Config | `src/engine/config.py` | Pure config, LLM cannot see |
| Intelligence | `src/engine/brain.py`, `src/engine/evolve.py`, `src/engine/matrix.py`, `src/engine/think.py`, `src/engine/storm.py`, `src/engine/autonomy.py` | Decision making, reasoning, self-governance |
| Knowledge | `src/engine/knowledge.py`, `src/engine/codegraph.py`, `src/engine/semantic_index.py`, `src/engine/memory.py` | Knowledge graph, code index, memory |
| Evolution | `src/engine/evolution_loop.py`, `src/engine/refactor.py`, `src/engine/selfheal.py`, `src/engine/correction.py`, `src/engine/code_repair.py` | Self-healing, repair, auto-fix |
| Heartbeat | `src/engine/heartbeat.py`, `src/engine/friction.py`, `src/engine/efficiency.py`, `src/engine/cost.py` | Health, cost, efficiency |
| Enforcement | `src/enforce/gates.py`, `src/enforce/verify.py`, `src/enforce/compliance.py`, `src/enforce/conventions.py` | Gates, verification, compliance |
| Tools | `src/tools/registry.py`, `src/tools/web.py`, `src/tools/git.py`, `src/tools/parallel.py`, `src/tools/exec.py` | Tool implementations |

## State Management

All runtime state in `~/.ralph/`:

```
~/.ralph/
├── session.json
├── costs.json
├── error_db.json
├── evolution/
├── knowledge_graph/
├── heart beat/
├── backups/
└── skills/
```

## Design Principles

1. **Enforcement is code, not prompt** — LLM cannot see or bypass gates
2. **Verify completion, don't trust "I'm done"** — Completion gate checks real results
3. **Real repair verification** — Re-run original tool after fix, not just syntax check
4. **One config folder** — `src/config/`, no scattered config files
5. **No stub folders** — Don't create directories for unimplemented code
6. **No cache in workspace** — `__pycache__/`, `.mypy_cache/`, etc. are gitignored and cleaned

# Ralph Engine Architecture

## Layer Model

```
┌─────────────────────────────────────────────────┐
│                   User Input                     │
└─────────────────┬───────────────────────────────┘
                  ▼
┌─────────────────────────────────────────────────┐
│              ModelRouter (routing)               │
│   Simple → fast/cheap   Complex → strong model   │
└─────────────────┬───────────────────────────────┘
                  ▼
┌─────────────────────────────────────────────────┐
│              Brain Layer (context)                │
│   Emotion • Interoception • ErrorDB • Intuition   │
│   Language detect • Knowledge Graph              │
└─────────────────┬───────────────────────────────┘
                  ▼
┌─────────────────────────────────────────────────┐
│                 LLM API Call                      │
│            (DeepSeek / Anthropic / OpenRouter)    │
└─────────────────┬───────────────────────────────┘
                  ▼
          ┌─────── Tool Call ───────┐
          ▼                         ▼
┌─────────────────┐       ┌─────────────────┐
│    PRE-GATE     │       │   Rules Engine   │
│  28 constraints │       │  (28 built-in)   │
│  • read-before  │       │  + auto-evolved  │
│  • security     │       └─────────────────┘
│  • git safety   │
│  • precommit    │
└────────┬────────┘
         ▼ BLOCKED?
    ┌────┴────┐
    │   NO    │──→ Return violation to LLM
    └────┬────┘
         ▼ ALLOWED
┌─────────────────────────────────────────────────┐
│              Execute Tool (14 tools)              │
│  Read • Write • Edit • SafeEdit • Bash • Glob   │
│  Grep • MultiRead • BatchGrep • Agent           │
│  IndexBuild • WebSearch • WebFetch              │
│  StructuralSearch                                │
└─────────────────┬───────────────────────────────┘
                  ▼ ERROR?
         ┌────────┴────────┐
         │      YES        │──→ SelfHealer (auto-fix)
         └────────┬────────┘       │
                  │         ┌──────┴───────┐
                  │         │   FIXED?     │
                  │         ├── YES: retry │
                  │         └── NO: log    │
                  ▼
┌─────────────────────────────────────────────────┐
│             Auto-Verify (syntax check)            │
│  Python: py_compile   JSON: parse                │
│  PowerShell: PSParser                            │
└─────────────────┬───────────────────────────────┘
                  ▼
┌─────────────────────────────────────────────────┐
│               POST-GATE                           │
│  • Record errors → ErrorDB                        │
│  • Save compliance state → ~/.ralph/              │
│  • Log file changes → audit/                      │
└─────────────────┬───────────────────────────────┘
                  ▼
┌─────────────────────────────────────────────────┐
│            Self-Evolution Feedback                │
│  • Pattern detection (same error 3x → rule)      │
│  • Skill crystallization (same task 3x → skill)  │
│  • Knowledge graph learning (cause→error→fix)    │
│  • Heartbeat health check (every 10 turns)       │
└─────────────────┬───────────────────────────────┘
                  ▼
              LLM continues
```

## Module Dependency Graph

```
core/ralph.py (entry point)
  └── src/core.py (central hub)
        │
        ├── Foundation (no internal deps)
        │     ├── src/config.py (pure config)
        │     ├── src/lang.py (pure function)
        │     ├── src/rules.py (pure constraints)
        │     └── src/cost.py (depends on config)
        │
        ├── Intelligence Layer
        │     ├── src/brain.py (depends on config)
        │     ├── src/evolve.py (depends on config)
        │     │     ├── SelfHealer, SelfModify
        │     │     ├── SkillCrystallizer, SelfEvolution
        │     │     └── ModelRouter
        │     ├── src/matrix.py (14 specialists)
        │     ├── src/think.py (reasoning engine)
        │     ├── src/storm.py (grounding engine)
        │     └── src/autonomy.py (self-governance)
        │
        ├── Knowledge Layer
        │     ├── src/knowledge.py → KnowledgeGraph
        │     ├── src/codegraph.py (code knowledge graph)
        │     ├── src/semantic_index.py (semantic search)
        │     ├── src/memory.py (project memory)
        │     └── src/introspect.py (runtime introspection)
        │
        ├── Evolution Layer
        │     ├── src/evolution_loop.py (evolution cycle)
        │     ├── src/refactor.py (auto-refactoring)
        │     ├── src/consolidator.py (pattern consolidation)
        │     ├── src/adversarial_evolve.py (adversarial challenges)
        │     ├── src/competitive_evolution.py (competitive pressure)
        │     ├── src/black_hole.py (pattern learning from blocks)
        │     ├── src/selfheal.py (self-healing repairs)
        │     └── src/correction.py (error correction)
        │
        ├── Operation Layer
        │     ├── src/heartbeat.py (autonomous health)
        │     │     ├── HealthMonitor, IdleExplorer
        │     │     └── HeartbeatScheduler
        │     ├── src/friction.py (friction analysis)
        │     ├── src/efficiency.py (token/cache/compaction)
        │     ├── src/audit.py (audit logging)
        │     ├── src/brain_pipeline.py (pipeline orchestration)
        │     └── src/goal_engine.py (goal tracking)
        │
        ├── Context Layer
        │     ├── src/context_preserver.py (context fingerprints)
        │     ├── src/hooks.py (lifecycle hooks)
        │     ├── src/progress_tracker.py (progress tracking)
        │     ├── src/decision_archive.py (decision history)
        │     ├── src/design_intent.py (design intent tracking)
        │     └── src/exploration_memory.py (exploration log)
        │
        ├── Analysis Layer
        │     ├── src/selftest.py (smoke/integrity/regression)
        │     ├── src/kg_alert.py (knowledge graph alerts)
        │     ├── src/gap_analyzer.py (gap detection)
        │     ├── src/coverage_map.py (code coverage)
        │     ├── src/meta_inspect.py (meta-inspection)
        │     ├── src/motivation.py (motivation scoring)
        │     ├── src/pattern_distiller.py (pattern extraction)
        │     └── src/heal_validator.py (heal validation)
        │
        ├── Storage Layer
        │     └── src/db.py (database abstraction)
        │
        ├── Enforcement Layer
        │     └── src/enforce/
        │           ├── gates.py (pre/post execution gates)
        │           ├── verify.py (syntax/reference verification)
        │           ├── compliance.py (persistent compliance state)
        │           ├── conventions.py (10-rule convention checker)
        │           ├── prevention_registry.py (error pattern registry)
        │           ├── scorer.py (risk scoring 0.0-1.0)
        │           └── consequence.py (block consequence log)
        │
        └── Tools Layer
              └── src/tools/
                    ├── registry.py (14 tool schemas)
                    ├── web.py (WebSearch + WebFetch)
                    ├── parallel.py (MultiRead + FileIndex)
                    ├── exec.py (safe code execution)
                    └── git.py (git operations)
```

## Data Flow

```
User Input
    │ emotion detect, lang detect
    ▼
Enriched Context
    │ intuition prediction, compliance audit, KG context
    ▼
LLM (DeepSeek V4 Pro / Fast)
    │ tool call
    ▼
Pre-Gate → Execute → Verify → Post-Gate
    │                           │
    ▼                           ▼
Self-Evolution Feedback    Audit Logs
    │                           │
    ├── Pattern → Rule          ├── tool_calls.jsonl
    ├── Task → Skill            ├── errors.jsonl
    ├── Error → KG node         ├── file_changes.jsonl
    └── Context injection       └── llm_calls.jsonl
```

## State Management

All state lives in `~/.ralph/`:

```
~/.ralph/
├── session.json           # Current conversation
├── compliance.json        # Edits, reviews, errors
├── memory.json            # Project learnings + conventions
├── costs.json             # Cumulative token/cost
├── error_db.json          # Known errors + fixes
├── intuition.json         # Learned patterns
├── evolution/
│   ├── learnings.jsonl    # Raw event stream
│   ├── auto_rules.json    # Auto-generated rules
│   ├── mutations.jsonl    # Self-modification audit
│   └── routing_log.jsonl  # Model routing decisions
├── knowledge_graph/
│   └── graph.json         # Entity-relationship graph
├── heartbeat/
│   ├── health_checks.jsonl
│   ├── explore_log.jsonl
│   └── dreams.jsonl
├── selftest/
│   ├── results.jsonl      # Test run history
│   └── baseline.json      # Performance baseline
├── backups/               # Self-modify safety net
├── audit/
│   ├── tool_calls.jsonl
│   ├── llm_calls.jsonl
│   ├── file_changes.jsonl
│   └── errors.jsonl
├── compaction_log.jsonl
├── task_plan.json
├── file_index.json
└── skills/
    └── skills.json        # Crystallized skills
```

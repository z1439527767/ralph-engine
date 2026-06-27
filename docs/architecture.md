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
ralph.py
  └── src/core.py (central hub)
        ├── src/config.py (pure config, no deps)
        ├── src/lang.py (pure function, no deps)
        ├── src/brain.py (depends on config)
        ├── src/evolve.py (depends on config)
        │     ├── SelfHealer
        │     ├── SelfModify
        │     ├── SkillCrystallizer
        │     ├── SelfEvolution
        │     └── ModelRouter
        ├── src/heartbeat.py (depends on config)
        │     ├── HealthMonitor
        │     ├── IdleExplorer
        │     ├── DreamEngine
        │     └── HeartbeatScheduler
        ├── src/knowledge.py (depends on config)
        │     └── KnowledgeGraph
        ├── src/selftest.py (depends on config, core)
        │     ├── SmokeTests
        │     ├── IntegrityTests
        │     └── RegressionTests
        ├── src/matrix.py (depends on config)
        ├── src/rules.py (pure, no deps)
        ├── src/diagnose.py (depends on config)
        ├── src/plan.py (depends on config)
        ├── src/diverge.py (depends on config)
        ├── src/audit.py (depends on config)
        ├── src/memory.py (depends on config)
        ├── src/compact.py (depends on config)
        ├── src/cost.py (depends on config)
        ├── src/workspace.py (no internal deps)
        ├── src/enforce/
        │     ├── gates.py (depends on compliance)
        │     ├── verify.py (pure function, no deps)
        │     └── compliance.py (depends on config)
        └── src/tools/
              ├── registry.py (pure schemas)
              ├── web.py (pure functions, stdlib)
              ├── parallel.py (depends on config)
              └── diffview.py (pure functions, stdlib)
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

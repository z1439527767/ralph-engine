# What Ralph Engine Learned from Claude Code Framework

## Source: `~/.claude/` — 1078 pulses, 38+ active sessions, Streak: 38

---

## A. Already Implemented (comparable maturity)

| Claude Code Feature | Ralph Engine Equivalent | Status |
|---------------------|------------------------|--------|
| 28 enforce.md 否定约束 | `rules.py` 28 CONSTRAINTS | ✅ equal maturity |
| 情绪检测 8种 | `brain.py` detect_emotion() | ✅ equal |
| ErrorDB | `brain.py` ErrorDB | ✅ equal |
| 直觉引擎 | `brain.py` Intuition | ✅ equal |
| 自动语法验证 | `enforce/verify.py` AutoVerify | ✅ equal |
| 自我修复 | `evolve.py` SelfHealer | ✅ equal |
| SelfModify + 回滚 | `evolve.py` SelfModify | ✅ equal |
| 技能结晶化 | `evolve.py` SkillCrystallizer | ✅ equal |
| Pre/Post-Gate | `enforce/gates.py` | ✅ equal |
| 14 专家矩阵 | `matrix.py` MatrixOrchestrator | ✅ equal |
| 意图检测 | `diagnose.py` detect_intent() | ✅ equal |
| 任务规划 | `plan.py` TaskPlan | ✅ equal |

## B. Gap Analysis — What Ralph is Missing

### 🔴 P0 — Critical Gaps

#### 1. Blackboard System (Agent Communication)
Claude Code uses a filesystem-based blackboard for agent coordination:
```
~/.claude/blackboard/<agent>/inbox/task-<id>.json
~/.claude/blackboard/<agent>/outbox/task-<id>.json
~/.claude/blackboard/status.json
```
Ralph has the `Agent` tool schema but no actual subagent dispatch. The execute_tool just returns a summary string. No real agent spawning, no result collection, no blackboard.

#### 2. Salience Gate (Attention Filter)
Like the brain's thalamus — filters incoming signals through 3 layers:
- **L1 Relevance**: Is this relevant to current task?
- **L2 Novelty**: Is this new or already known?
- **L3 Urgency**: Does it need attention NOW?

Adaptive thresholds that adjust based on context pressure. Ralph treats all input equally.

#### 3. Immune System (Adaptive Threat Defense)
Three layers of defense:
- **L1 Innate**: Pre-execution pattern checks (always active) — 8 rules
- **L2 Adaptive**: Vaccination — learned threat patterns from past incidents
- **L3 Memory**: Never let the same bug infect twice

Ralph's gates only handle Read-before-Edit and Git safety. No adaptive threat learning.

### 🟡 P1 — Important Gaps

#### 4. Sense-Signals (Friction Detection)
Detects user friction signals:
- **repetition**: "又/还是/again/still" → check KG, try different approach
- **correction**: "不是/不对/wrong" → immediately correct, write prevention rule
- **dissatisfaction**: "太慢/没用/useless" → change strategy
- **confusion**: "不懂/不明白" → simplify, give examples
- **imperative**: "不要/别/don't" → reduce explanation, increase execution speed

Ralph only has basic emotion detection, not friction-aware.

#### 5. Neural Orchestrator (Hebbian Learning)
Skills wire together based on outcomes:
- Co-success → connection strengthened +0.05
- Co-failure → weakened -0.02
- Global reward (task success) → +0.03 to all
- LTP: 10+ successes + weight >0.7 → fast path (skip checks)
- LTD: 30 days unused → weight ×0.8, <0.1 → prune

Ralph's intuition is simple Counter-based, no connection weights.

#### 6. Pre-Commit Pipeline
Full verification chain before git commit:
```
自审(4问) → 语法检查 → 引用完整性 → 跨模型审查(可选) → 提交
```
Ralph has verify.py but it only checks syntax. No reference integrity check, no cross-model review pipeline.

#### 7. Failure Predictor (Pre-Mortem)
Before high-risk operations:
1. Assume failure already happened → describe bad outcome
2. Work backwards → direct causes → root causes → hidden assumptions
3. Score each cause × likelihood × impact
4. Dispose: Kill (eliminate) / Prevent (gate) / Detect (monitor)
5. Verdict: Go / Go-with-fixes / No-Go

Ralph has no pre-mortem analysis.

### 🔵 P2 — Enhancement Gaps

#### 8. Five-Layer Memory Architecture
```
L0: 元规则  (CLAUDE.md + settings.json) — permanent, never compressed
L1: 路由索引 (keyword → memory file) — 7 day refresh
L2: 全局事实 (knowledge graph) — 30 days
L3: 任务技能 (skills/ + scripts/) — permanent accumulation
L4: 会话归档 (sessions/) — 90 days
```
Ralph has KG (L2) and skills (L3) but no structured layer model.

#### 9. Thinking Dimensions (5D Pre-Processor)
Before complex tasks, explode into 5 dimensions:
1. 视角矩阵: stakeholders × attributes
2. 因果图: nodes + edges
3. 时间轴: now/near/far × optimistic/baseline/pessimistic
4. 权衡图: options on competing axes
5. 对抗视角: optimist/pessimist/stranger simultaneously

Ralph's diverge.py only does divergent paths, not this structured pre-processing.

#### 10. Semantic Evolution
Reads friction logs → semantically understands what behavior was wrong → writes precise rule. Ralph's SelfEvolution does pattern counting but not semantic understanding.

#### 11. Interoception Depth
Claude Code tracks: token_pressure, error_rate, success_rate, energy_level, mood_valence, friction_heat, coherence — with time-series, trend detection, alerts. Ralph's is simpler.

#### 12. Subagent models (different models for different agents)
- main agent: sonnet (strong)
- reviewer: haiku (independent, clean context)
- security-auditor: sonnet (thorough)
Ralph has model routing but only for simple vs complex tasks, not per-agent model selection.

## C. Integration Plan

### Immediate (this session): `src/friction.py`

| New Feature | Source |
|-------------|--------|
| `FrictionDetector` | sense-signals.py patterns |
| `SalienceGate` | salience-gate.py 3-layer filter |
| `ImmuneSystem` | immune-system.py L1 innate + L2 adaptive |
| `Blackboard` | .claude/blackboard/ filesystem pattern |
| `FailurePredictor` | failure-predictor.md pre-mortem |
| `PreCommitPipeline` | precommit-pipeline.md full chain |
| `NeuralOrchestrator` | neural-orchestrator.md Hebbian weights |

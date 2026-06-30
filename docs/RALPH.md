# Ralph Engine — Coding Standards

> 📘 提示詞架構 → [docs/PROMPT.md](docs/PROMPT.md)
> 📕 執法體系 → [docs/ENFORCEMENT.md](docs/ENFORCEMENT.md)
> 📙 Python 風格 → [docs/CONVENTIONS.md](docs/CONVENTIONS.md)
> 📗 架構深潛 → [architecture.md](architecture.md)

## Path Conventions
```
引擎/
├── core/
│   └── ralph.py       ← Entry point
├── docs/
│   ├── RALPH.md       ← Coding standards (this file)
│   ├── api.md
│   ├── architecture.md
│   └── evolution-history.md
├── config/
│   └── config.json
├── src/
│   ├── core.py        ← Main loop + tool execution
│   ├── config.py      ← Configuration (~/.ralph/config.json)
│   ├── brain.py       ← Cognitive systems
│   ├── evolve.py      ← Self-evolution
│   ├── friction.py    ← Friction detection + defense
│   ├── autonomy.py    ← Autonomous subsystems
│   ├── efficiency.py  ← Token/cache optimization
│   ├── knowledge.py   ← Knowledge graph
│   ├── heartbeat.py   ← Health monitoring
│   ├── memory.py      ← Project + cross-project memory
│   ├── consolidator.py← Memory consolidation
│   ├── lang.py        ← Language detection
│   ├── audit.py       ← Audit logging
│   ├── cost.py        ← Cost tracking
│   ├── selftest.py    ← Self-testing
│   ├── lsp.py         ← Symbol index
│   ├── rules.py       ← Deterministic constraints
│   ├── hotreload.py   ← Hot reload watcher
│   ├── enforce/
│   │   ├── gates.py   ← 5-gate pipeline
│   │   ├── verify.py  ← Auto-verification
│   │   ├── compliance.py
│   │   ├── scorer.py  ← Risk scoring
│   │   ├── consequence.py
│   │   └── conventions.py
│   └── tools/
│       ├── registry.py ← Tool schemas (LLM sees these)
│       ├── web.py      ← Web search + fetch
│       ├── git.py      ← Git operations
│       ├── exec.py     ← Code execution + testing
│       └── parallel.py ← Parallel file operations
└── tests/
```

## Critical Rules

### 1. subprocess.run() MUST include encoding
```python
# CORRECT
r = subprocess.run(cmd, capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=15)
# WRONG — crashes on Windows with non-ASCII output
r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
```

### 2. stdout/stderr MUST guard against None
```python
# CORRECT
return ((r.stdout or "") + (r.stderr or ""))[:10000]
# WRONG
return (r.stdout + r.stderr)[:10000]
```

### 3. json.dumps() does NOT accept encoding (Python 3)
```python
# CORRECT
json.dumps(data, indent=2)
# WRONG — TypeError
json.dumps(data, indent=2, encoding="utf-8")
```

### 4. Path I/O uses encoding="utf-8"
```python
path.read_text(encoding="utf-8")
path.write_text(content, encoding="utf-8")
```

### 5. f-strings: NO backslash escapes (Python <3.12)
```python
# CORRECT
red = "\033[31m"
print(f"{red}ERROR{reset}")
# WRONG — SyntaxError in Python 3.11
print(f"{\033[31m}ERROR{reset}")
```

### 6. encoding= ONLY for I/O functions
Valid: `open()`, `Path.read_text()`, `Path.write_text()`, `subprocess.run()`
Invalid: `json.dumps()`, `datetime.now()`, `str()`, `list()`, `dict()`, `.join()`, `.isoformat()`, `.replace()`

### 7. CheckSyntax after every Python edit
Scans for both syntax errors AND encoding misuse.

### 8. Module organization
- One responsibility per module
- No circular imports
- Dead code gets deleted immediately
- `__init__.py` only re-exports, no logic

### 9. Error handling
- Tools return strings, never raise
- Error strings start with "ERROR: " (for self-heal integration)
- Catch specific exceptions; use `except Exception` only at boundaries

### 10. Terminal output
- ASCII-safe characters only
- ANSI colors: cyan `\033[36m`, green `\033[32m`, red `\033[31m`, reset `\033[0m`, dim `\033[2m`, bold `\033[1m`

## Architecture

```
core/ralph.py → src/core.py → Ralph.run()
                │
    ┌───────────┼───────────┐
    ▼           ▼           ▼
 enforce/    evolve/     brain/
 (執法層)    (進化層)    (大腦層)
    │           │           │
 gates.py   SelfHealer  Interoception
 verify.py  SelfModify  ErrorDB
```

### 分層原則
1. **src/core.py** — 唯一中樞。所有模組在此集成。
2. **src/enforce/** — 執法層。LLM 永遠看不見。詳見 [ENFORCEMENT.md](docs/ENFORCEMENT.md)。
3. **src/evolve.py** — 自進化。SelfHeal/SelfModify 等。
4. **src/brain.py** — 大腦。情緒、直覺、錯誤記憶。純數據，不做決策。
5. **src/tools/** — 工具層。只定義 Schema + 執行。不碰執法。

## Modification Rules

### 修改自身源碼
1. `SelfModify.backup()` → 原子寫入備份
2. `SelfModify.mutate()` → 自動語法檢查 → 失敗即回滾
3. 永遠不要直接 Write/Edit 引擎自身的 `.py` 文件
4. 改完跑 SmokeTests — 7/7 必須通過

### 新增功能
1. 不新建頂層模組。放既有模組內或 `src/` 下新增
2. 新工具 → `src/tools/registry.py` 加 schema → `src/core.py` 加執行邏輯
3. 新約束 → `src/rules.py` 的 `CONSTRAINTS` 列表
4. 新模組 → 必須在測試中加對應覆蓋

### 語法門禁
- 每次修改 `.py` 後 → CheckSyntax
- 每次編輯 core.py → SmokeTests
- 每次重構 → 全量測試
- 提交前 → 全部 `.py` 語法通過 + 7/7 測試通過

## Test Layers

```
Smoke Tests (7項) — 每次 SelfModify 後
  ├─ Tool: Read/Write/Edit/Glob/Grep
  ├─ Module: All imports
  └─ State: Persistence
```

## Key Constants

| 常數 | 來源 |
|------|------|
| `STATE_DIR` | `src/config.py` → `~/.ralph/` |
| `PROJECT_ROOT` | `src/config.py` → 引擎目錄 |
| `TOOL_SCHEMAS` | `src/tools/registry.py` |
| `SYSTEM_PROMPT` | `src/config.py` |
| `MODEL` | 環境變數 `RALPH_MODEL` |
| `API_KEY` | 環境變數 `DEEPSEEK_API_KEY` |

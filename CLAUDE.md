# CLAUDE.md — Ralph Engine Project Conventions

@CONVENTIONS.md ← 程式碼規範

## 架構概覽

```
ralph.py → src/core.py → Ralph.run()
                │
    ┌───────────┼───────────┐
    ▼           ▼           ▼
 enforce/    evolve/     brain/
 (執法層)    (進化層)    (大腦層)
    │           │           │
 gates.py   SelfHealer  Interoception
 verify.py  SelfModify  ErrorDB
 compli..py SkillCryst  Intuition
```

### 分層原則
1. **src/core.py** — 唯一中樞。所有模組在此集成。不新增獨立入口。
2. **src/enforce/** — 執法層。LLM 永遠看不見。所有修改必經過 Pre-Gate → Verify → Post-Gate。
3. **src/evolve.py** — 自進化。SelfHeal/SelfModify/SkillCrystallize/ModelRouter 都在這裡。
4. **src/brain.py** — 大腦。情緒、直覺、錯誤記憶。純數據，不做決策。
5. **src/tools/** — 工具層。只定義 Schema + 執行。不碰執法。

## 修改規則

### 修改自身源碼 (SelfModify)
1. 先用 `SelfModify.backup()` → 原子寫入備份
2. 再用 `SelfModify.mutate()` → 自動語法檢查 → 失敗即回滾
3. 永遠不要直接 `Write` 或 `Edit` 引擎自身的 `.py` 文件
4. 改完跑 `SmokeTests` — 7/7 必須通過才可提交

### 新增功能
1. 不新建頂層模組。放在既有模組內或 `src/` 下新增。
2. 新工具 → `src/tools/registry.py` 加 schema → `src/core.py` 的 `execute_tool()` 加執行邏輯。
3. 新約束 → `src/rules.py` 的 `CONSTRAINTS` 列表。
4. 新模組 → 必須在 `src/selftest.py` 的 `IntegrityTests` 裡加對應測試。

### 語法門禁
- 每次修改 `.py` 後 → `python -m py_compile` 
- 每次編輯 `core.py` → 跑 `SmokeTests`
- 每次重構 → 跑 `IntegrityTests`
- 提交前 → 全部 28 個 `.py` 語法通過 + 17/17 測試通過

## 不該做的事

- ❌ 在 LLM 上下文中放執法規則 → 執法在 `gates.py`，LLM 看不見
- ❌ 手寫 JSON 或硬編碼路徑 → 用 `src/config.py` 的 `STATE_DIR`
- ❌ 裸 `except:` → 指定異常類型
- ❌ `import *` → 明確導入
- ❌ 跳過 `execute_tool()` 直接操作文件 → 所有操作走 `core.py` 的工具層
- ❌ 用 emoji 在程式碼中 → Windows 終端不支援

## 關鍵常數來源

| 常數 | 來源 |
|------|------|
| `STATE_DIR` | `src/config.py` → `~/.ralph/` |
| `PROJECT_ROOT` | `src/config.py` → 引擎目錄 |
| `TOOL_SCHEMAS` | `src/tools/registry.py` |
| `SYSTEM_PROMPT` | `src/config.py` |
| `MODEL` | 環境變數 `RALPH_MODEL` 或 `deepseek-v4-pro` |
| `API_KEY` | 環境變數 `DEEPSEEK_API_KEY` 或 `~/.claude/settings.json` |

## 測試層級

```
Smoke Tests (7項, ~60ms) → 每次 SelfModify 後
  ├─ Tool: Read/Write/Edit/Glob/Grep
  ├─ Module: All imports
  └─ State: Persistence

Integrity Tests (10項, ~1.2s) → 每次重構後
  ├─ Gates: Pre/Post
  ├─ Verify: Syntax
  ├─ Brain: Emotion/Intuition
  ├─ Evolve: Heal/Modify
  ├─ Knowledge: Graph
  └─ Heartbeat: Health check

Regression Tests → 每次大改動後
  └─ Import speed + Read speed + Baseline comparison
```

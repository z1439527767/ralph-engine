# Ralph Engine 架構

```
                    ┌─────────────────────────┐
                    │      User Input          │
                    └───────────┬─────────────┘
                                │
                    ┌───────────▼─────────────┐
                    │     src/ralph.py          │  入口點
                    │     → src/engine/core.py  │  Ralph.run()
                    └───────────┬─────────────┘
                                │
            ┌───────────────────┼───────────────────┐
            │                   │                   │
   ┌────────▼────────┐ ┌───────▼───────┐ ┌────────▼────────┐
   │ src/engine/      │ │ src/enforce/  │ │ src/tools/       │
   │ brain/evolve/    │ │ gates/verify/ │ │ registry/web/    │
   │ heartbeat/repair │ │ compliance/   │ │ git/parallel/    │
   └─────────────────┘ └───────────────┘ └─────────────────┘
            │                   │                   │
            └───────────────────┼───────────────────┘
                                │
                    ┌───────────▼─────────────┐
                    │      LLM Response        │
                    └─────────────────────────┘
```

## 三層結構

### `src/engine/` — 引擎核心
所有決策、學習、進化邏輯。50+ 模組：
- `core.py` — 主循環、REPL、工具執行
- `brain.py` — 情感檢測、直覺、錯誤DB
- `evolve.py` — 自進化、自修復、模型路由
- `heartbeat.py` — 自主心跳、健康檢查
- `code_repair.py` — 代碼修復引擎
- `autonomy.py` — 自主決策、任務隊列
- `config.py` — 配置（不可被 LLM 修改）
- 其他 40+ 模組

### `src/enforce/` — 執行層
確定性門控，代碼執行，LLM 不可繞過：
- `gates.py` — Pre/Post 執行門
- `verify.py` — 語法/引用驗證
- `compliance.py` — 跨會話合規狀態
- `conventions.py` — 10 條規範檢查器
- `scorer.py` — 風險評分
- `consequence.py` — 違規後果記錄

### `src/tools/` — 工具實現
LLM 可調用的 14 個工具：
- `registry.py` — 工具 Schema 註冊
- `web.py` — WebSearch + WebFetch
- `git.py` — Git 操作
- `parallel.py` — 並行操作 + 文件索引
- `exec.py` — 安全代碼執行

## 數據流

### 請求流
```
User Input → core.run()
  → brain (情感/直覺)
  → enforce.PreGate (門控檢查)
  → tools.*.execute (工具執行)
  → enforce.PostGate (驗證/記錄)
  → LLM → Response
```

### 修復流
```
Tool Error → code_repair.diagnose()
  → execute (備份→修改→語法驗證→重跑原工具)
  → heal_validator (追蹤修復是否真正有效)
  → circuit_breaker (同文件同錯 3 次 → 熔斷)
```

### 心跳流
```
heartbeat.tick()
  → health.run_all()     (語法/狀態/磁盤/依賴)
  → explorer.explore()   (TODO/大文件/未測試/重複/硬編碼)
```

## 設計原則

1. **執行層與推理層分離** — Gates 是代碼，LLM 看不到也繞不過
2. **不信任 LLM 的"做好了"** — 完成門控驗證任務真正完成
3. **修復後真實驗證** — 不只看語法，重跑原工具確認
4. **零靜默異常** — 所有 `except` 必須記錄
5. **配置一個文件夾** — `config/config.json`，不再分散
6. **不建空殼文件夾** — 沒實現的代碼不建目錄

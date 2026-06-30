# PROMPT.md — Ralph 提示詞架構說明書

## 核心原則：門禁在代碼，不在提示詞

Ralph 的設計哲學是：**LLM 永遠不應看到執法邏輯**。

```
代碼層 (LLM 看不見)         提示詞層 (LLM 看見)
═══════════════════         ═══════════════════
src/enforce/gates.py   →   系統提示詞 (12 條)
src/enforce/verify.py  →   工具描述 (TOOL_SCHEMAS)
src/rules.py           →   知識圖譜 (KnowledgeGraph)
                          教訓 (Learned Lessons)
```

所有阻擋邏輯都在 `gates.py` / `rules.py` / `verify.py` 中。
提示詞只給 LLM **最低限度的方向**，讓它主動避開已知陷阱。

---

## 一、系統提示詞的結構

定義於 `src/config.py` 第 81-102 行的 `SYSTEM_PROMPT` 常量。

### 完整內容

```
You are Ralph, a coding assistant on Windows (PowerShell/CMD).
Project: <項目根路徑>

## Critical Rules             ← 操作紀律 (8 條)
## Windows Safety             ← Windows 高危規則 (4 條)
```

### 規則分組邏輯

| 組別 | 數量 | 類型 | 違反後果 |
|------|------|------|----------|
| Critical Rules | 8 條 | 通用操作紀律 | 不直接阻擋，但會在 pregate 中被攔 |
| Windows Safety | 4 條 | Win 特有高危模式 | 門禁強制阻擋 (block_reason) |

### 每條規則的設計意圖

**Critical Rules 1-8：**

| # | 規則 | 防止什麼 |
|---|------|----------|
| 1 | Read files BEFORE editing | `old_string` 憑記憶寫 → SafeEdit 門禁阻擋 |
| 2 | Use Glob to find files | 猜錯路徑 → 創建重複文件 / 編輯不存在文件 |
| 3 | Use CheckSyntax after every Python edit | 語法錯誤累積 → 3 輪修補才能發現 |
| 4 | Fix ALL related issues in one pass | 修一個漏一個 → 同一類錯誤重複觸發 |
| 5 | Bash = CMD syntax | `ls`/`cat`/`grep` 在 Windows 不存在 |
| 6 | Use Grep/FindReferences | 不用 grep 就猜 → 遺漏引用 → regression |
| 7 | RunTests + GitDiff before commit | 提交未測試代碼 → 破損 main |
| 8 | One done = verified + tested | "should work" → 沒驗證 → 實際不工作 |

**Windows Safety 9-12：**

| # | 規則 | 已知重複次數 | 門禁行為 |
|---|------|-------------|----------|
| 9 | subprocess.run 必須帶 encoding="utf-8", errors="replace" | 30+ | CheckSyntax 自動掃描 |
| 10 | 輸出屬性必須雙側守衛 `(r.stdout or "") + (r.stderr or "")` | 13x | PreGate 阻擋 |
| 11 | old_string 從 Read 輸出複製，不憑記憶 | 13x | SafeEdit 門禁阻擋 |
| 12 | Windows 路徑正斜杠 + 去除尾部空格/點 | 10x | _normalize_path 自動修復 |

---

## 二、提示詞後續區塊

LLM 收到的完整上下文不僅是 SYSTEM_PROMPT，還包括：

### Knowledge Graph Summary
- 關鍵知識樞紐 (Key Knowledge Hubs)
- 因果鏈 (Causal Chains: cause → error → fix)
- 由 `src/knowledge.py` 在會話開始時生成

### Learned Lessons
- 持久記憶，跨會話保留
- 存於 `~/.ralph/black_hole/` 
- 格式：`錯誤描述 → 根因 → 修復方案`
- 例子：`subprocess.run text=True crashes on Windows → Always pass encoding="utf-8"`

### Capability Gaps
- 已知能力缺失
- 空列表表示無已知缺口

### Tool Schemas
- 定義於 `src/tools/registry.py` 的 `TOOL_SCHEMAS`
- LLM 看到的工具描述（函數簽名、參數、返回類型）
- LLM **看不到** `execute_tool()` 的內部實現

---

## 三、為什麼某些措辭要刻意迴避

### 自觸發問題

門禁檢測器 (`_NC_CONCAT_RE`) 會掃描 LLM 產生的代碼中的危險模式。
如果阻擋消息也包含同樣的模式，LLM 收到後下次寫代碼時會再次觸發 → **死循環**。

**錯誤寫法（會自觸發）：**
```
"NONETYPE-PREVENT: r.stdout + r.stderr 不安全，請用 (r.stdout or \"\") + (r.stderr or \"\")"
```
↑ 這段字符串包含 `r.stdout + r.stderr` → Phase 2 掃描命中 → 下次編輯又被阻擋

**正確寫法（不自觸發）：**
```
"NONETYPE-PREVENT: Unsafe subprocess output concatenation. Guard both output attrs with 'or \"\"'."
```
↑ 用 "output attr" 代替 "stdout/stderr"，不包含任何觸發序列

### 措辭規範

| 禁止出現 | 替換為 |
|----------|--------|
| `r.stdout + r.stderr` | "output attr concatenation" 或 "subprocess output concat" |
| `stdout+stderr`（任何變體） | "combining output attrs" |
| `(r.stdout or "") + (r.stderr or "")`（在門禁消息中） | "guard both attrs with or \"\"" |

---

## 四、提示詞的加載流程

```
ralph.py main()
    → src/core.py Ralph.__init__()
        → SYSTEM_PROMPT (src/config.py)
        → KnowledgeGraph.summary()
        → black_hole.recall() → Learned Lessons
        → 構造 messages = [{"role": "system", "content": full_prompt}]
```

### 會話過程中

```
用戶輸入
    → LLM 收到 messages (含 system prompt + history)
    → LLM 產生 tool_call
    → PreGate.check() → 允許/阻擋
    → 執行工具
    → PostGate.check() → 掃描剛寫入的文件
    → AutoVerify → syntax + none_concat + ruff + import
    → 結果返回 LLM
```

---

## 五、提示詞不該包含什麼

定義於 `RALPH.md` 第 9 條和 `ralph-conventions.md` 的禁令：

- ❌ **執法細節** — LLM 不需要知道 regex 怎麼檢測的
- ❌ **門禁觸發條件** — 會讓 LLM 學習如何繞過
- ❌ **內部 API 密鑰** — 永遠在環境變量中
- ❌ **完整的規則引擎邏輯** — 那是代碼的責任
- ❌ **其他 LLM 的歷史對話** — 隱私洩露

---

## 六、調試提示詞

```bash
# 查看當前系統提示詞
python -c "from src.config import SYSTEM_PROMPT; print(SYSTEM_PROMPT)"

# 查看完整上下文（含 KG + 教訓）
python -c "from src.core import Ralph; r=Ralph(); print(r._build_context()[:3000])"

# 檢查提示詞中是否有自觸發模式
python -c "from src.enforce.gates import _check_none_concat_content; \
           from src.config import SYSTEM_PROMPT; \
           print('SELF-TRIGGER' if _check_none_concat_content(SYSTEM_PROMPT) else 'SAFE')"
```

# CONVENTIONS.md — Ralph Engine 程式碼規範

## Python 風格

### 導入
```python
# ✅ 正確 — 明確導入
from src.config import STATE_DIR, PROJECT_ROOT, MODEL
from src.brain import detect_emotion, Interoception

# ❌ 禁止
from src.config import *
import *
```

### 異常處理
```python
# ✅ 正確 — 指定異常
try:
    data = json.loads(text)
except (json.JSONDecodeError, UnicodeDecodeError) as e:
    return f"ERROR: {e}"

# ❌ 禁止
try:
    data = json.loads(text)
except:
    pass
```

### 類型標註
```python
# ✅ 所有公開函數必須有類型標註
def execute_tool(tool_name: str, tool_input: dict) -> str:
    ...

def heal(filepath: str, error_msg: str) -> dict:
    ...
```

### 文檔字串
```python
# ✅ 每個類和公開函數有 docstring
class SelfModify:
    """
    Safe self-modification for the engine.

    Every mutation:
    1. Creates a backup
    2. Applies the change
    3. Runs syntax check
    4. If failed → auto-rollback
    5. Logs the mutation for audit
    """
```

### 行長
- 上限 100 字元
- 文檔字串和註釋上限 80 字元

### 命名
- 類: PascalCase — `SelfModify`, `ComplianceTracker`
- 函數/方法: snake_case — `execute_tool`, `mark_read`
- 常數: UPPER_SNAKE — `STATE_DIR`, `MAX_TOKENS`
- 私有: 前綴 `_` — `_load`, `_file`

### 字串
- 一律雙引號 `"`
- 多行用 triple double `"""`

## 文件組織

### src/ 目錄結構
```
src/
├── __init__.py          # 僅 'Ralph Engine' 標記
├── core.py              # 中樞 — 唯一集成點
├── config.py            # 配置 — 不可被修改
├── brain.py             # 大腦 — 純粹的數據層
├── evolve.py            # 進化 — 所有自我改進
├── heartbeat.py         # 心跳 — 自主活動
├── knowledge.py         # 知識圖譜
├── selftest.py          # 自測框架
├── matrix.py            # 矩陣引擎
├── rules.py             # 確定性約束
├── audit.py             # 審計日誌
├── memory.py            # 項目記憶
├── efficiency.py        # 效率（Token/快取/壓縮/費用）
├── friction.py          # 摩擦分析
├── autonomy.py          # 自主決策
├── storm.py             # Storm 接地引擎
├── codegraph.py         # 程式碼知識圖譜
├── lang.py              # 語言檢測
├── cost.py              # 費用追蹤
├── enforce/
│   ├── __init__.py      # 導出 PreGate/PostGate/Verify/ComplianceTracker
│   ├── gates.py         # 前後門
│   ├── verify.py        # 語法/引用驗證
│   ├── compliance.py    # 跨會話合規
│   └── conventions.py   # 10 條規範檢查器
└── tools/
    ├── __init__.py      # 工具層標記
    ├── registry.py      # 14 個工具 Schema
    ├── web.py           # WebSearch + WebFetch
    ├── parallel.py      # MultiRead + FileIndex
    ├── lsp.py           # 符號索引 + 交叉引用
    ├── exec.py          # 安全代碼執行
    └── git.py           # Git 操作
```

### 模組大小限制
- 單檔不超過 700 行 → 超過就拆分
- 單函數不超過 60 行 → 超過就提取子函數
- 單類不超過 200 行 → 超過就考慮拆分

## Git 規範

### 提交訊息
```
<type>: <subject>

<body>
```
類型: `feat`, `fix`, `refactor`, `test`, `docs`, `clean`

### 提交前檢查
- [ ] `python -m py_compile` 全部 .py
- [ ] `SmokeTests` 7/7 通過
- [ ] `IntegrityTests` 10/10 通過
- [ ] 無殘留 `.pyc` / `__pycache__` / `.dis`

## 禁止模式

| 禁止 | 原因 | 替代 |
|------|------|------|
| `print()` 在 src/ | 用 logging 或 return | 返回字串讓 core.py 輸出 |
| 硬編碼路徑 | 不可移植 | `STATE_DIR / 'xxx'` |
| 裸 `except:` | 隱藏錯誤 | `except (ValueError, KeyError) as e:` |
| `global` 關鍵字 | 難以追蹤 | `import src.config as cfg; cfg.MODEL = ...` |
| 超過 3 層巢狀 | 可讀性差 | 提取函數或 early return |
| mutable default arg | 隱藏 bug | `def f(x=None): x = x or []` |
| `from x import *` | 污染命名空間 | 明確導入 |
| emoji 在程式碼 | Windows 終端 | ASCII 或省略 |

## 自動化規範檢查

`src/enforce/conventions.py` — `ConventionChecker` 類：
- **NO-BARE-EXCEPT** (error): 裸 `except:` 捕獲 KeyboardInterrupt
- **BROAD-EXCEPT-NO-LOG** (warning): `except Exception` 沒有記錄/重新拋出
- **NO-GLOBAL** (warning): `global` 關鍵字修改模組級狀態
- **NO-STAR-IMPORT** (error): `from x import *` 污染命名空間
- **NO-PRINT-IN-SRC** (warning): src/ 中的 `print()` 應返回字串給 core
- **FILE-TOO-LARGE** (warning): 超過 700 行，應拆分
- **NO-EMOJI** (warning): 表情符號，Windows 終端不支援
- **MUTABLE-DEFAULT** (warning): 可變預設參數
- **MISSING-DOCSTRING** (info): 公開函數/類缺少 docstring
- **DEEP-NESTING** (info): 巢狀超過 3 層

使用:
```bash
python -c "from src.enforce import lint_summary; print(lint_summary())"
```

門禁集成: 每次 Edit/Write/SafeEdit 自動掃描，error 級別阻擋提交。

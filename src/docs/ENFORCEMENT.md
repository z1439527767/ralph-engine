# ENFORCEMENT.md — Ralph 執法體系說明書

## 核心設計：LLM 永遠看不見這層

```
LLM 產生 tool_call
        │
        ▼
┌──────────────────────────────────────────────┐
│              執 法 層                         │
│                                              │
│  PreGate ──→ Execute ──→ AutoVerify ──→ PostGate │
│   (阻擋)       (執行)      (驗證)        (掃描)  │
│                                              │
│  所有邏輯在 src/enforce/ + src/rules.py       │
│  LLM 不能閱讀、修改、繞過此層                  │
└──────────────────────────────────────────────┘
        │
        ▼
   結果返回 LLM
```

---

## 一、五門管道 (Five-Gate Pipeline)

| 門 | 名稱 | 時機 | 作用 | 可阻擋 |
|----|------|------|------|--------|
| 1a | READ | 執行前 | 意圖分析、作用域、風險等級 | ✅ |
| 1b | DESIGN INTENT | 執行前 | 編輯是否符合原始設計意圖 | ❌ 僅警示 |
| 1c | REGRESSION | 執行前 | 基於歷史推斷回歸風險 | ❌ 管線關閉 |
| 1d | IMPACT | 執行前 | 受影響的符號和引用 | ❌ 僅報告 |
| 2 | PRE-MORTEM | 執行前 | 假設失敗 → 枚舉原因 → 風險分數 | ✅ |
| 3 | CAUSAL | 執行前 | 查詢 KG：此錯誤曾經發生過嗎 | ❌ 僅注入上下文 |
| 4 | ANALOG | 執行前 | 查詢 KG：類似情況如何處理 | ❌ 僅建議 |
| 5 | COUNTERFACTUAL | 執行前 | 如果不做？如果反向？如果錯誤？ | ❌ 僅思考 |

**只有 Gate 1a 和 Gate 2 可以阻擋操作。**

---

## 二、門禁阻擋規則 (PreGate)

定義於 `src/enforce/gates.py` → `PreGate.check()` 和 `FiveGatePipeline._gate_read()`。

### 所有阻擋觸發條件

| 優先級 | 觸發條件 | 阻擋原因 | 要求動作 |
|--------|----------|----------|----------|
| P0 | 編輯文件但從未 Read | READ-REQUIRED | `Read(file)` |
| P0 | 編輯數 > 10 未審查 | HARD-BLOCK | spawn review |
| P0 | 編輯數 > 5 未審查 | WARNING | spawn review |
| P0 | 安全敏感文件 | SECURITY | spawn auditor |
| P0 | old_string 在文件中找不到 | SAFEEDIT-PREVENT | `Read(file)` 並複製 |
| P0 | 寫入內容含輸出屬性拼接 | NONETYPE-PREVENT | 雙側守衛 |
| P0 | git --force push main | GIT-SAFETY | 移除危險標誌 |
| P0 | rm -rf / DROP TABLE 等 | DESTRUCTIVE | 審查確認 |
| P1 | git commit 無審查 | PRECOMMIT | 先跑 review |
| P1 | 免疫系統檢測到威脅 | IMMUNE-BLOCK | 移除危險模式 |

---

## 三、防禦規則體系 (Prevention Rules)

### 規則來源格式

每條 PREVENTION RULE 記錄：
- **模式**：具體的錯誤簽名
- **重複次數**：跨會話出現的次數
- **檢測位置**：在哪個文件中檢測
- **修復方案**：標準化的修正代碼

### 當前活躍的防禦規則

#### R1: subprocess.run 缺少 encoding
- **簽名**：`subprocess.run(..., text=True)` 但無 `encoding=`
- **重複**：30+ 次
- **檢測**：`src/core.py` → CheckSyntax Pattern C
- **修復**：`encoding="utf-8", errors="replace"`
- **阻擋**：CheckSyntax 報錯返回

#### R2: 輸出屬性拼接無 None-guard
- **簽名**：`r.stdout + r.stderr` 或只守衛一側
- **重複**：13x
- **檢測**：`src/enforce/gates.py` → `_check_none_concat_content()` 三階段掃描
- **修復**：`(r.stdout or "") + (r.stderr or "")`
- **阻擋**：PreGate 阻擋 + AutoVerify 檢測 + CheckSyntax 檢測

#### R3: old_string 憑記憶寫
- **簽名**：SafeEdit/Edit 的 old_string 在目標文件中找不到
- **重複**：13x
- **檢測**：`PreGate._check_oldstring_absent()`
- **修復**：`Read(file)` 後從輸出複製精確文本
- **阻擋**：PreGate 阻擋

#### R4: Windows 反斜杠路徑
- **簽名**：`file_path` 含 `\` 而非 `/`
- **重複**：4x → Errno 2
- **檢測**：`_normalize_path()` 入口歸一化
- **修復**：自動替換為正斜杠
- **阻擋**：自動修復，不阻擋

#### R5: Windows 路徑尾部空格/點
- **簽名**：路徑組件以空格或 `.` 結尾
- **重複**：6x → Errno 22
- **檢測**：`_normalize_path()` 入口歸一化
- **修復**：自動 strip
- **阻擋**：自動修復，不阻擋

#### R6: OneDrive 佔位符文件
- **簽名**：`st_size == 0` 的雲端佔位符
- **重複**：1x
- **檢測**：`os.open(path, O_RDONLY|O_BINARY)` 測試
- **修復**：提示 `attrib -p -u path` 水化文件
- **阻擋**：ValueError → 提示用戶

---

## 四、NoneType Concat 三階段掃描

這是最複雜的防禦規則。從 13 次重複 → 4 次繞過 → 最終穩定。

### 檢測層次

| 層 | 位置 | 時機 | 方法 |
|----|------|------|------|
| 第 1 層 | `gates.py` PreGate | 編輯前 | 掃描 content/new_string |
| 第 2 層 | `gates.py` FiveGatePipeline | 編輯前 | 同邏輯，獨立校驗 |
| 第 3 層 | `verify.py` AutoVerify | 編輯後 | 掃描剛寫入的文件 |
| 第 4 層 | `exec.py` check_syntax | 手動調用 | 掃描指定文件 |

### 掃描算法

**Phase 1：逐行掃描（命中率 90%）**
- 跳過注釋行 (`#`)
- 跳過原始字符串 (`r'...'`)
- 跳過 regex compile 行
- 跳過三引號起始行
- 匹配 `_NC_CONCAT_RE` regex
- 檢驗匹配到的左右操作數各自有 `or ""` 守衛

**Phase 2：平鋪掃描（防跨行逃逸）**
- 過濾：排除 `r'...'` / `r"..."` 原始字符串行
- 合併所有有效行為一個字符串
- 找所有 stdout/stderr 引用位置
- 檢查異類型配對（stdout + stderr，而非 stdout + stdout）
- 三重過濾：跨度 ≤ 100 + `+` 緊鄰第一個 ref + 雙側守衛檢查

### 自觸發防護

Phase 1 和 Phase 2 的所有過濾規則確保：
- 門禁消息本身不觸發檢測
- 文檔中的教學示例不觸發
- regex 源碼中的模式不觸發

---

## 五、PostGate — 事後安全網

定義於 `src/enforce/gates.py` → `PostGate.check()`。

### 執行的檢查

| 檢查 | 方法 | 阻擋？ |
|------|------|--------|
| NoneType concat 掃描 | `_scan_none_concat_post()` 掃描剛寫入文件 | ❌ 僅記錄 |
| 錯誤模式記錄 | 提取錯誤 → 知識圖譜 | ❌ 僅記錄 |

---

## 六、AutoVerify — 自動驗證

定義於 `src/enforce/verify.py` → `AutoVerify.check()`。

### Python 文件的驗證管道

```
1. py_compile 語法檢查
2. NoneType concat 掃描
3. Ruff lint (F/E/W/I)
4. 導入完整性檢查
```

### 支持的文件類型

| 擴展名 | 驗證方法 |
|--------|----------|
| `.py` | py_compile + none_concat + ruff + import |
| `.json` | json.loads |
| `.toml` | tomllib.loads |
| `.yaml/.yml` | yaml.safe_load |
| `.ts/.tsx` | tsc --noEmit |
| `.js` | node --check |
| `.ps1` | PowerShell Parser::ParseFile |
| `.sh` | bash -n |

---

## 七、合規追蹤 (ComplianceTracker)

定義於 `src/enforce/compliance.py`。

- 跨會話持久化
- 追蹤：編輯計數、讀取記錄、審查間隔
- 復位條件：spawn adversarial-reviewer subagent 後重置計數
- 違反 > 5 編輯 → 警告
- 違反 > 10 編輯 → 硬阻擋

---

## 八、調試命令

```bash
# 查看 PreGate 會阻擋什麼
python -c "from src.enforce.gates import PreGate; pg=PreGate(); \
           r=pg.check('Edit', {'file_path':'test.py','old_string':'x','new_string':'y'}); \
           print(r.allowed, r.reason)"

# 掃描文件是否有 NoneType concat
python -c "from src.enforce.gates import _check_none_concat_content; \
           from pathlib import Path; \
           c=Path('src/core.py').read_text('utf-8'); \
           print('VIOLATION' if _check_none_concat_content(c) else 'CLEAN')"

# 查看所有 src/*.py 的自觸發狀態
python -c "from src.enforce.gates import _check_none_concat_content; \
           from pathlib import Path; \
           [print(f'{f}: HIT') for f in Path('src').rglob('*.py') \
            if _check_none_concat_content(f.read_text(encoding='utf-8'))]"
```

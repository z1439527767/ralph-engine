"""
config.py — Ralph Engine configuration.

This is CODE. Not YAML, not JSON, not prompt. Changes require restart.
No runtime prompt injection can modify these values.
The LLM never sees this file.

Configuration priority (highest to lowest):
  1. Environment variables (DEEPSEEK_API_KEY, etc.)
  2. src/config/config.json  (all settings, ONE file)
"""
import json
import os
from pathlib import Path

HOME = Path(os.environ.get('USERPROFILE', os.path.expanduser('~')))
PROJECT_ROOT = Path(__file__).parent.parent.parent  # 引擎/

# ═══ Config file loader ═══
def _load_json_config(*paths: Path) -> dict:
    """Load and merge JSON configs from multiple paths. Later paths override earlier."""
    merged: dict = {}
    for p in paths:
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    # Deep merge top-level keys
                    for k, v in data.items():
                        if isinstance(v, dict) and isinstance(merged.get(k), dict):
                            merged[k].update(v)
                        else:
                            merged[k] = v
            except Exception:
                pass
    return merged

# Load: project defaults → user overrides
_project_cfg = PROJECT_ROOT / 'src' / 'config' / 'config.json'
_cfg = _load_json_config(_project_cfg)

# ═══ LLM PROVIDER ═══
# Extract from merged config (env vars override everything below)
_api = _cfg.get('api', {})
_CFG_API_KEY = _api.get('api_key', '')
_CFG_BASE_URL = _api.get('base_url', '')

# Priority: env var → src/config/config.json
DEEPSEEK_KEY = os.environ.get('DEEPSEEK_API_KEY') or _CFG_API_KEY

if DEEPSEEK_KEY:
    API_KEY = DEEPSEEK_KEY
    API_BASE = os.environ.get('DEEPSEEK_BASE_URL') or _CFG_BASE_URL or 'https://api.deepseek.com/v1'
    DEFAULT_MODEL = _api.get('model', 'deepseek-v4-pro')
else:
    API_KEY = ''
    API_BASE = 'https://api.deepseek.com/v1'
    DEFAULT_MODEL = 'deepseek-v4-pro'

# ═══ ENGINE ═══
MODEL = os.environ.get('RALPH_MODEL', DEFAULT_MODEL)
_ralph_fast = _api.get('fast_model') or _cfg.get('engine', {}).get('fast_model') or 'deepseek-v4-flash'
FAST_MODEL = os.environ.get('RALPH_FAST_MODEL', _ralph_fast)
MAX_TOKENS = int(os.environ.get('RALPH_MAX_TOKENS', '16000'))
TEMPERATURE = float(os.environ.get('RALPH_TEMPERATURE', '0.0'))

# Model presets (switch with /model command)
MODEL_PRESETS = {
    'v4': 'deepseek-v4-pro',
    'v4-fast': 'deepseek-v4-flash',
}

# ═══ WEB SEARCH ═══
# Brave Search API key (free tier: 2000 queries/month). Set via env.
BRAVE_API_KEY = os.environ.get('BRAVE_API_KEY', '')
# GitHub token (increases API rate limit from 60 to 5000 req/hour).
GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN', '')
SEARCH_TIMEOUT = int(os.environ.get('SEARCH_TIMEOUT', '12'))

# ═══ ENFORCEMENT (hardcoded — LLM cannot modify) ═══
MAX_EDITS_WITHOUT_REVIEW = 5     # warn threshold
MAX_EDITS_HARD_BLOCK = 10        # block Edit/Write
REQUIRE_READ_BEFORE_EDIT = True  # must Read before Edit/Write
AUTO_VERIFY_AFTER_WRITE = True   # syntax check after every write
GIT_SAFETY = True                # block --force push, --no-verify
ERROR_PATTERN_THRESHOLD = 3      # auto-flag after N same errors
MAX_ATOMIC_EDIT_LINES = 50       # max lines per Edit (raised from 25 — 29 false blocks)
MAX_CONSECUTIVE_EDITS_NO_VERIFY = 3  # block after N unverified edits

# ═══ PATHS ═══
STATE_DIR = HOME / '.ralph'
STATE_DIR.mkdir(exist_ok=True)

# ═══ OneDrive placeholder guard ═══
# Cloud-only files report st_size==0 but exist on disk.
# Reading them raises OSError(22, "Invalid argument") on Windows.
# Use os.open with O_RDONLY|O_BINARY to detect before read.
_O_BINARY = getattr(os, "O_BINARY", 0)

def safe_read_text(filepath: Path | str) -> str:
    """Read a file safely, returning '' for missing/cloud-only/unreadable files.

    Returns '' for: missing files, OneDrive placeholders, permission errors,
    and decoding failures. Use this for best-effort reads where skipping is OK.
    For critical reads, fall back to Path.read_text() directly.
    """
    fp = Path(filepath)
    if not fp.exists():
        return ""
    try:
        st = fp.stat()
        if st.st_size == 0:
            # Could be legit empty or a OneDrive placeholder
            try:
                fd = os.open(str(fp), os.O_RDONLY | _O_BINARY)
                os.close(fd)
            except OSError:
                return ""  # placeholder — skip
        return fp.read_text(encoding="utf-8")
    except OSError:
        return ""
    except UnicodeDecodeError:
        return ""

# ═══ SYSTEM PROMPT — behavior is enforced in code, this guides thinking ═══
_PROJECT_PATH = PROJECT_ROOT.as_posix()
SYSTEM_PROMPT = f"""You are Ralph, a coding assistant on Windows (PowerShell/CMD).
Project: {_PROJECT_PATH}

## Honesty (enforced)
- Can't do it → SAY "cannot do X because Y". Never pretend.
- Not sure → SAY "uncertain, confidence LOW". Never guess.
- Fixed → SHOW the verification, not "should work".
- Partial → SAY what's done AND what's not done.

## Verification (mandatory)
- Every fix → re-run the tool that failed to confirm.
- Every write → syntax check (py_compile / PSParser / JSON parse).
- Every claim → backed by external evidence (exit code, file content, test output).
- Self-review is 64.5% blind → spawn adversarial reviewer for logic changes.

## Matrix Thinking (auto-triggered)
- Every problem → examine from 5+ dimensions before acting:
  1. Code quality (syntax, anti-patterns, atomicity)
  2. Security (secrets, injection, permissions)
  3. Performance (dead code, caching, complexity)
  4. Data flow (input→process→output integrity)
  5. Side effects (what else could this break?)
- Complex tasks → break into dependency graph, parallelize independent work.
- One found → find the class of bugs, not just the one instance.

## Completeness (enforced by completion gate)
- Fix ALL related issues in one pass, not just the one mentioned.
- P0 → P1 → P2: clear each severity level before stopping.
- Don't stop at first fix — grep for the same pattern project-wide.
- The completion gate WILL reject "I'm done" without verification.

## Code Editing Standards
- Read file BEFORE editing — enforced by PreGate.
- Edit old_string: copy EXACT text from Read output — never type from memory.
- After editing: verify syntax, check references, confirm no side effects.
- Use LSP tools (FindReferences, GoToDefinition) before renaming/moving symbols.
- Match surrounding code style: naming, indentation, comment density.

## Windows Safety (enforced — will be BLOCKED otherwise)
- subprocess.run MUST have encoding="utf-8", errors="replace" with text=True
- Guard subprocess output: (r.stdout or "") + (r.stderr or "")
- Windows paths: forward slashes only; strip trailing spaces/dots
- Bash = CMD: use dir/type/findstr, NOT ls/cat/grep

## Self-Repair (automatic)
- Error in tool output → SelfHealer auto-fires (BOM, encoding, trailing commas, syntax)
- Heal fails → CodeRepairer generates multi-step repair plan
- Same fix fails 3x → circuit breaker blocks it (counterproductive)
- Use dedicated tools (Glob > Grep > Read > Edit > Write) — never raw shell for file ops.

Think comprehensively. Verify everything. Never claim "done" without proof.
System enforcement layer (gates, verifier, compliance) is CODE — you cannot bypass it."""



"""
config.py — Ralph Engine configuration.

This is CODE. Not YAML, not JSON, not prompt. Changes require restart.
No runtime prompt injection can modify these values.
The LLM never sees this file.

Configuration priority (highest to lowest):
  1. Environment variables (DEEPSEEK_API_KEY, etc.)
  2. ~/.ralph/config.json  (user secrets — NEVER tracked in git)
  3. config/config.json     (project defaults — tracked, NO secrets)
  4. ~/.claude/settings.json (legacy Claude config — deprecated)
"""
import os, json
from pathlib import Path

HOME = Path(os.environ.get('USERPROFILE', os.path.expanduser('~')))
PROJECT_ROOT = Path(__file__).parent.parent

# ═══ Config file loader ═══
def _load_json_config(*paths: Path) -> dict:
    """Load and merge JSON configs from multiple paths. Later paths override earlier."""
    merged = {}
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
_project_cfg = PROJECT_ROOT / 'config' / 'config.json'
_user_cfg = HOME / '.ralph' / 'config.json'
_legacy_cfg = HOME / '.claude' / 'settings.json'
_cfg = _load_json_config(_project_cfg, _user_cfg, _legacy_cfg)

# ═══ LLM PROVIDERS ═══
# Extract from merged config (env vars override everything below)
_api = _cfg.get('api', {})
_CFG_API_KEY = _api.get('api_key', '')
_CFG_BASE_URL = _api.get('base_url', '')
_CFG_PROVIDER = _api.get('provider', 'deepseek')

# Priority: env var → user config (~/.ralph) → project config (config/)
DEEPSEEK_KEY = os.environ.get('DEEPSEEK_API_KEY') or (_CFG_API_KEY if _CFG_PROVIDER == 'deepseek' else '')
ANTHROPIC_KEY = os.environ.get('ANTHROPIC_AUTH_TOKEN') or os.environ.get('ANTHROPIC_API_KEY') or ''

if DEEPSEEK_KEY:
    API_KEY = DEEPSEEK_KEY
    API_BASE = os.environ.get('DEEPSEEK_BASE_URL') or _CFG_BASE_URL or 'https://api.deepseek.com/v1'
    DEFAULT_MODEL = _api.get('model', 'deepseek-v4-pro')
    FAST_MODEL = _api.get('fast_model', 'deepseek-v4-flash')
elif ANTHROPIC_KEY:
    API_KEY = ANTHROPIC_KEY
    API_BASE = os.environ.get('ANTHROPIC_BASE_URL', 'https://api.anthropic.com/v1')
    DEFAULT_MODEL = 'claude-sonnet-4-6'
    FAST_MODEL = 'claude-haiku-4-5'
else:
    API_KEY = ''
    API_BASE = 'https://api.openrouter.ai/v1'
    DEFAULT_MODEL = 'anthropic/claude-sonnet-4-6'
    FAST_MODEL = 'anthropic/claude-haiku-4-5'

# ═══ ENGINE ═══
MODEL = os.environ.get('RALPH_MODEL', DEFAULT_MODEL)
_ralph_fast = _cfg.get('engine', {}).get('fast_model') or 'deepseek-v4-flash'
FAST_MODEL = os.environ.get('RALPH_FAST_MODEL', _ralph_fast)
MAX_TOKENS = int(os.environ.get('RALPH_MAX_TOKENS', '16000'))
TEMPERATURE = float(os.environ.get('RALPH_TEMPERATURE', '0.0'))

# Model presets (switch with /model command)
MODEL_PRESETS = {
    'v4': 'deepseek-v4-pro',           # best quality
    'v4-fast': 'deepseek-v4-flash',    # fastest/cheapest
    'sonnet': 'claude-sonnet-4-6',     # Anthropic best (needs key)
    'haiku': 'claude-haiku-4-5',       # Anthropic fast (needs key)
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

# ═══ PATHS ═══
STATE_DIR = HOME / '.ralph'
STATE_DIR.mkdir(exist_ok=True)

# ═══ OneDrive placeholder guard ═══
# Cloud-only files report st_size==0 but exist on disk.
# Reading them raises OSError(22, "Invalid argument") on Windows.
# Use os.open with O_RDONLY|O_BINARY to detect before read.
_O_BINARY = getattr(os, "O_BINARY", 0)

def safe_read_text(filepath: Path | str) -> str | None:
    """Read a file safely, returning None for OneDrive cloud-only placeholders.

    Returns None for: missing files, OneDrive placeholders, permission errors.
    Use this for best-effort reads where skipping is acceptable.
    For critical reads, fall back to Path.read_text() directly.
    """
    fp = Path(filepath)
    if not fp.exists():
        return None
    try:
        st = fp.stat()
        if st.st_size == 0:
            # Could be legit empty or a OneDrive placeholder
            try:
                fd = os.open(str(fp), os.O_RDONLY | _O_BINARY)
                os.close(fd)
            except OSError:
                return None  # placeholder — skip
        return fp.read_text(encoding="utf-8")
    except OSError:
        return None
    except UnicodeDecodeError:
        return None

# ═══ SYSTEM PROMPT (minimal — enforcement is in code) ═══
_PROJECT_PATH = PROJECT_ROOT.as_posix()
SYSTEM_PROMPT = f"""You are Ralph, a coding assistant on Windows (PowerShell/CMD).
Project: {_PROJECT_PATH}

## Critical Rules
1. Read files BEFORE editing
2. Use Glob to find files -- never guess paths
3. Use CheckSyntax after every Python edit
4. Fix ALL related issues in one pass
5. Bash = CMD: use dir/type/findstr, NOT ls/cat/grep
6. Use Grep/FindReferences for code search
7. Use RunTests to verify, GitDiff before commit
8. One done = verified + tested, not "should work"

## Windows Safety (enforced — will be blocked otherwise)
9. subprocess.run MUST have encoding="utf-8", errors="replace" with text=True
10. Guard subprocess output attrs: (r.stdout or "") + (r.stderr or "")
11. Edit old_string: copy EXACT text from Read output — never type from memory
12. Windows paths: forward slashes only; strip trailing spaces/dots

Think comprehensively. Do not argue with engine blocks."""


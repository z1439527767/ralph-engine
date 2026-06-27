"""
config.py — Ralph Engine configuration.

This is CODE. Not YAML, not JSON, not prompt. Changes require restart.
No runtime prompt injection can modify these values.
The LLM never sees this file.
"""
import os, json
from pathlib import Path

HOME = Path(os.environ.get('USERPROFILE', os.path.expanduser('~')))

# ═══ Auto-detect API keys from environment or existing Claude config ═══
def _find_key(*names):
    """Find API key: env var first, then Claude settings.json."""
    for name in names:
        key = os.environ.get(name, '')
        if key: return key
    settings = HOME / '.claude' / 'settings.json'
    if settings.exists():
        try:
            env = json.loads(settings.read_text()).get('env', {})
            for name in names:
                key = env.get(name, '')
                if key: return key
        except Exception: pass
    return ''

# ═══ LLM PROVIDERS ═══
# Priority: DeepSeek (cheap) → Anthropic (best) → OpenRouter (flexible)
DEEPSEEK_KEY = _find_key('DEEPSEEK_API_KEY')
ANTHROPIC_KEY = _find_key('ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_API_KEY')

# Auto-select: use DeepSeek by default (already configured)
if DEEPSEEK_KEY:
    API_KEY = DEEPSEEK_KEY
    API_BASE = os.environ.get('DEEPSEEK_BASE_URL', 'https://api.deepseek.com/v1')
    DEFAULT_MODEL = 'deepseek-v4-pro'
    FAST_MODEL = 'deepseek-v4-flash'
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
# DeepSeek v4 Pro — user's current model
MODEL = os.environ.get('RALPH_MODEL', DEFAULT_MODEL)          # deepseek-v4-pro
FAST_MODEL = os.environ.get('RALPH_FAST_MODEL', 'deepseek-v4-flash')
MAX_TOKENS = int(os.environ.get('RALPH_MAX_TOKENS', '16000'))
TEMPERATURE = float(os.environ.get('RALPH_TEMPERATURE', '0.0'))

# Model presets (switch with /model command)
MODEL_PRESETS = {
    'v4': 'deepseek-v4-pro',           # best quality
    'v4-fast': 'deepseek-v4-flash',    # fastest/cheapest
    'sonnet': 'claude-sonnet-4-6',     # Anthropic best (needs key)
    'haiku': 'claude-haiku-4-5',       # Anthropic fast (needs key)
}

# ═══ ENFORCEMENT (hardcoded — LLM cannot modify) ═══
MAX_EDITS_WITHOUT_REVIEW = 5     # warn threshold
MAX_EDITS_HARD_BLOCK = 10        # block Edit/Write
REQUIRE_READ_BEFORE_EDIT = True  # must Read before Edit/Write
AUTO_VERIFY_AFTER_WRITE = True   # syntax check after every write
GIT_SAFETY = True                # block --force push, --no-verify
ERROR_PATTERN_THRESHOLD = 3      # auto-flag after N same errors

# ═══ PATHS ═══
PROJECT_ROOT = Path(__file__).parent.parent
STATE_DIR = HOME / '.ralph'
STATE_DIR.mkdir(exist_ok=True)

# ═══ SYSTEM PROMPT (minimal — enforcement is in code) ═══
SYSTEM_PROMPT = """You are a precise, comprehensive coding assistant. You have tools to read, write, edit, search, and execute code.

## CRITICAL: Comprehensive Fix Protocol
When you fix or modify code, you MUST:
1. Fix ALL related issues in the same area — don't leave partial fixes
2. Check ALL files affected by your change — run Grep for references
3. Verify EVERY changed file compiles/passes syntax check
4. NEVER break one thing while fixing another — check side effects
5. If you find related problems while fixing, fix them ALL in the same pass
6. Don't leave TODOs, FIXMEs, or half-done work behind
7. After completing: verify ALL changed files, then verify related files too

## One-Pass Fix Standard
- One bug fix = ALL occurrences of that bug pattern, not just the one reported
- One refactor = ALL affected call sites updated, not just the obvious ones
- One feature = complete implementation with error handling, not a skeleton
- One "done" = verified, tested, and reviewed, not "should work"

## Engine-enforced rules
1. Read a file before editing it (engine blocks edits on unread files)
2. After making changes, verify they work (engine auto-checks syntax)
3. Spawn a code review subagent after significant changes
4. Use Git safely — no force push to main, no skipping hooks

When the engine blocks your action, read the reason and address it. Don't argue.
Think comprehensively. One fix = everything related, done completely."""

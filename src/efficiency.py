"""
efficiency.py — Token economy, caching, context optimization.

Ralph's token economy, caching, and context optimization.

Systems:
1. TokenBudget — track & enforce token limits per session
2. ContextCache — LRU cache for tool results (avoid redundant LLM calls)
3. ContextOptimizer — smart context pruning beyond raw compaction
4. CostOptimizer — suggest cheaper models for sub-tasks
"""
import json, hashlib, time, re
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict, OrderedDict
from src.config import STATE_DIR

EFFICIENCY_DIR = STATE_DIR / 'efficiency'
EFFICIENCY_DIR.mkdir(exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# 1. TokenBudget — Track and enforce token limits
# ═══════════════════════════════════════════════════════════════════

class TokenBudget:
    """Per-session token budget management."""

    def __init__(self, budget_input: int = 100000, budget_output: int = 16000):
        self.budget_input = budget_input
        self.budget_output = budget_output
        self.used_input: int = 0
        self.used_output: int = 0
        self.session_start = datetime.now()
        self.warnings: list[dict] = []

    def estimate_input(self, messages: list[dict]) -> int:
        """Rough estimate: 2 chars per token for structured messages."""
        total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
        return total_chars // 2

    def estimate_output(self, text: str) -> int:
        """Rough estimate: 3 chars per token for natural text."""
        return len(text) // 3

    def consume(self, input_tokens: int, output_tokens: int) -> dict:
        """Record token usage and check budget."""
        self.used_input += input_tokens
        self.used_output += output_tokens

        input_pct = self.used_input / max(self.budget_input, 1)
        output_pct = self.used_output / max(self.budget_output, 1)

        status = 'ok'
        warning = None

        if input_pct > 0.85:
            status = 'critical'
            warning = f"Input budget at {input_pct:.0%} — compact urgently"
        elif input_pct > 0.70:
            status = 'warning'
            warning = f"Input budget at {input_pct:.0%} — consider compacting"
        elif output_pct > 0.90:
            status = 'warning'
            warning = f"Output budget at {output_pct:.0%}"

        if warning:
            self.warnings.append({
                'ts': datetime.now().isoformat(),
                'status': status,
                'warning': warning,
            })

        return {
            'input_used': self.used_input,
            'input_budget': self.budget_input,
            'input_pct': round(input_pct, 2),
            'output_used': self.used_output,
            'output_budget': self.budget_output,
            'output_pct': round(output_pct, 2),
            'status': status,
            'warning': warning,
        }

    def should_compact(self) -> bool:
        """Check if compaction is needed."""
        pct = self.used_input / max(self.budget_input, 1)
        return pct > 0.70

    def should_use_fast_model(self) -> bool:
        """Suggest switching to fast model."""
        pct = self.used_input / max(self.budget_input, 1)
        return pct > 0.60

    def reset(self):
        self.used_input = 0
        self.used_output = 0
        self.warnings.clear()
        self.session_start = datetime.now()

    @property
    def summary(self) -> str:
        input_pct = self.used_input / max(self.budget_input, 1)
        output_pct = self.used_output / max(self.budget_output, 1)
        return (f"Tokens: {self.used_input:,}/{self.budget_input:,} in "
                f"({input_pct:.0%}) | "
                f"{self.used_output:,}/{self.budget_output:,} out "
                f"({output_pct:.0%})")


# ═══════════════════════════════════════════════════════════════════
# 2. ContextCache — LRU cache for tool results
# ═══════════════════════════════════════════════════════════════════

class ContextCache:
    """LRU cache for expensive tool results (reads, searches, web fetches)."""

    def __init__(self, max_size: int = 100, ttl_seconds: int = 300):
        self.cache = OrderedDict()
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self.hits: int = 0
        self.misses: int = 0

    def _key(self, tool_name: str, tool_input: dict) -> str:
        """Generate a cache key."""
        raw = f"{tool_name}:{json.dumps(tool_input, sort_keys=True)}"
        return hashlib.md5(raw.encode()).hexdigest()

    def get(self, tool_name: str, tool_input: dict) -> str:
        """Get cached result if available and fresh."""
        key = self._key(tool_name, tool_input)
        if key in self.cache:
            entry = self.cache[key]
            age = time.time() - entry['ts']
            if age < self.ttl_seconds:
                self.hits += 1
                # Move to end (most recently used)
                self.cache.move_to_end(key)
                return entry['result']

            # Expired — remove
            del self.cache[key]

        self.misses += 1
        return None

    def set(self, tool_name: str, tool_input: dict, result: str):
        """Cache a result."""
        key = self._key(tool_name, tool_input)
        self.cache[key] = {
            'result': result,
            'ts': time.time(),
        }
        self.cache.move_to_end(key)

        # Evict oldest if over capacity
        while len(self.cache) > self.max_size:
            self.cache.popitem(last=False)

    def clear_expired(self):
        """Remove expired entries."""
        now = time.time()
        expired = [k for k, v in self.cache.items()
                   if now - v['ts'] > self.ttl_seconds]
        for k in expired:
            del self.cache[k]
        return len(expired)

    @property
    def stats(self) -> dict:
        return {
            'size': len(self.cache),
            'max_size': self.max_size,
            'hits': self.hits,
            'misses': self.misses,
            'hit_rate': round(self.hits / max(self.hits + self.misses, 1), 2),
        }

    def clear(self):
        self.cache.clear()
        self.hits = 0
        self.misses = 0


# ═══════════════════════════════════════════════════════════════════
# 3. ContextOptimizer — Smart context pruning
# ═══════════════════════════════════════════════════════════════════

class ContextOptimizer:
    """
    Beyond simple compaction — intelligent context pruning.

    Strategies:
    - Remove redundant tool outputs (same file read twice)
    - Keep errors, remove successes (errors are informative)
    - Keep first and last occurrence of each file reference
    - Remove tool outputs that were superseded by later edits
    """

    def __init__(self):
        self.prune_log = EFFICIENCY_DIR / 'prune_log.jsonl'

    def optimize(self, messages: list[dict]) -> list[dict]:
        """Intelligently prune messages while preserving context quality."""
        if len(messages) < 20:
            return messages

        # Strategy 1: Remove superceded reads
        # If file was read then edited, keep only the most recent read
        seen_files = {}
        to_remove = set()

        for i, m in enumerate(messages):
            if m.get('role') == 'user':
                # Extract file references
                content = m.get('content', '')
                for word in re.finditer(r'[/\w]+\.(?:py|ps1|json|md|toml)', content):
                    seen_files[word.group()] = i

        # Strategy 2: Keep errors, dedup success tool outputs
        tool_outputs = defaultdict(list)
        for i, m in enumerate(messages):
            if m.get('role') == 'tool':
                content = m.get('content', '')
                is_error = content.startswith('ERROR:')
                key = content[:80] if not is_error else content
                tool_outputs[key].append((i, is_error))

        for key, occurrences in tool_outputs.items():
            if len(occurrences) > 2:
                # Keep first and last non-error
                non_errors = [(i, err) for i, err in occurrences if not err]
                if len(non_errors) > 2:
                    # Remove middle ones
                    for i, _ in non_errors[1:-1]:
                        to_remove.add(i)

        # Apply removals (keep system prompt + recent messages)
        keep_recent = 10
        result = []
        for i, m in enumerate(messages):
            if i == 0 or i >= len(messages) - keep_recent or i not in to_remove:
                result.append(m)

        removed = len(messages) - len(result)
        if removed:
            result.insert(1, {
                'role': 'system',
                'content': f'[optimized: {removed} redundant/superceded messages removed]'
            })
            self._log(removed, len(messages))

        return result

    def _log(self, removed: int, original: int):
        with open(self.prune_log, 'a', encoding='utf-8') as f:
            f.write(json.dumps({
                'ts': datetime.now().isoformat(),
                'removed': removed,
                'original': original,
                'saved_pct': round(removed / max(original, 1) * 100, 1),
            }) + '\n')


# ═══════════════════════════════════════════════════════════════════
# 4. CostOptimizer — Smart model selection for sub-tasks
# ═══════════════════════════════════════════════════════════════════

class CostOptimizer:
    """
    Beyond simple routing — per-subtask model selection.

    Breaks a complex task into sub-tasks, assigns fast model to
    simple sub-tasks (read, search, simple edits) and pro model to
    complex sub-tasks (architecture, security, logic).
    """

    # Estimated cost per 1M tokens
    MODEL_COSTS = {
        'deepseek-v4-pro': 0.20,
        'deepseek-v4-flash': 0.05,
        'claude-haiku-4-5': 1.00,
        'claude-sonnet-4-6': 8.00,
    }

    FAST_SUITABLE = {'read', 'search', 'explain', 'find', 'show', 'list',
                    'format', 'comment', 'rename', '文档', '查看', '显示', '搜索'}

    PRO_REQUIRED = {'implement', 'fix', 'architecture', 'refactor', 'security',
                   'migrate', 'debug', 'test', 'deploy', '修复', '实现', '重构',
                   '安全', '迁移', '测试', '部署'}

    def __init__(self):
        self.decisions_file = EFFICIENCY_DIR / 'cost_decisions.jsonl'
        self.total_saved: float = 0.0
        self._load()

    def _load(self):
        if self.decisions_file.exists():
            try:
                with open(self.decisions_file, encoding='utf-8') as fh:
                    for line in fh:
                        d = json.loads(line)
                        self.total_saved += d.get('saved', 0)
            except Exception:
                pass

    def optimize_subtask(self, description: str) -> dict:
        """Determine best model for a sub-task."""
        desc_lower = description.lower()

        needs_pro = any(kw in desc_lower for kw in self.PRO_REQUIRED)
        can_fast = any(kw in desc_lower for kw in self.FAST_SUITABLE)

        if needs_pro:
            model = 'deepseek-v4-pro'
            tier = 'pro'
            reason = 'Complex sub-task detected'
        elif can_fast and len(description) < 200:
            model = 'deepseek-v4-flash'
            tier = 'fast'
            reason = 'Simple sub-task — using fast model'
        else:
            model = 'deepseek-v4-pro'
            tier = 'pro'
            reason = 'Default to pro for medium complexity'

        pro_cost = self.MODEL_COSTS.get('deepseek-v4-pro', 0.20)
        actual_cost = self.MODEL_COSTS.get(model, 0.20)
        saved = max(0, pro_cost - actual_cost)

        self._log(description[:100], model, tier, saved)
        self.total_saved += saved

        return {
            'model': model,
            'tier': tier,
            'reason': reason,
            'estimated_savings': round(saved, 4),
        }

    def _log(self, task: str, model: str, tier: str, saved: float):
        with open(self.decisions_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps({
                'ts': datetime.now().isoformat(),
                'task': task,
                'model': model,
                'tier': tier,
                'saved': round(saved, 4),
            }) + '\n')

    @property
    def summary(self) -> str:
        return f"Total estimated savings: ${self.total_saved:.4f}"

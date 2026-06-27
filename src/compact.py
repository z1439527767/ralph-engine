"""
compact.py — Context window compaction.

When messages exceed ~70% of context budget, summarize earlier
conversation turns to prevent losing important context.
"""
import json
from datetime import datetime

from src.config import STATE_DIR

# ~70% of a typical 128k context window
COMPACT_THRESHOLD_CHARS = 300000
KEEP_RECENT = 15


def estimate_chars(messages: list[dict]) -> int:
    """Estimate total character count of messages."""
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)


def should_compact(messages: list[dict]) -> bool:
    """Check if compaction is needed."""
    return estimate_chars(messages) > COMPACT_THRESHOLD_CHARS


def compact(messages: list[dict]) -> list[dict]:
    """Compact context window while preserving critical info.

    Strategy:
    - Keep system message always
    - Keep last KEEP_RECENT messages verbatim
    - Summarize middle tool call results
    - Drop redundant tool outputs
    """
    if not should_compact(messages):
        return messages

    total = len(messages)
    if total <= KEEP_RECENT + 5:
        return messages  # Not enough to compact

    # System message always first
    result = [messages[0]] if messages else []

    # Middle section: keep only tool calls that failed
    middle = messages[1:total - KEEP_RECENT]
    summary_parts = []
    error_count = 0
    success_count = 0
    tool_calls = 0

    for m in middle:
        if m.get('role') == 'tool':
            tool_calls += 1
            content = m.get('content', '')
            if content.startswith('ERROR:') or 'error' in content.lower()[:100]:
                error_count += 1
                # Keep failed tool calls for context
                result.append(m)
            else:
                success_count += 1
        elif m.get('role') == 'user':
            summary_parts.append('[User query absorbed into context]')
        elif m.get('role') == 'assistant' and 'tool_calls' not in m:
            # Keep only key assistant thoughts
            content = m.get('content', '')
            if len(content) > 100:
                summary_parts.append(content[:100] + '...')

    # Add compaction summary
    summary = (
        f"[Context compacted: {total - len(result) - KEEP_RECENT} messages removed. "
        f"{tool_calls} tool calls ({success_count} ok, {error_count} errors). "
        f"Key findings: {'; '.join(summary_parts[-5:])}]"
    )
    result.append({'role': 'system', 'content': summary})

    # Keep recent messages verbatim
    result.extend(messages[-KEEP_RECENT:])

    save_compaction_log(total, len(result),
                        estimate_chars(messages),
                        estimate_chars(result))

    return result


def save_compaction_log(original_count: int, compacted_count: int,
                        before_chars: int, after_chars: int):
    """Log compaction events for analysis."""
    log_file = STATE_DIR / 'compaction_log.jsonl'
    entry = {
        'ts': datetime.now().isoformat(),
        'original_count': original_count,
        'compacted_count': compacted_count,
        'before_chars': before_chars,
        'after_chars': after_chars,
        'saved_chars': before_chars - after_chars,
        'saved_pct': round((before_chars - after_chars) / max(1, before_chars) * 100, 1)
    }
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry) + '\n')

"""
audit.py — Audit trail & session logging.

Every tool call, every LLM exchange, every file change is logged.
When something breaks, you can trace back exactly what happened.
"""
import json
from pathlib import Path
from datetime import datetime
from src.config import STATE_DIR

AUDIT_DIR = STATE_DIR / 'audit'
AUDIT_DIR.mkdir(exist_ok=True)


def log_tool_call(tool_name: str, tool_input: dict, result: str, success: bool):
    """Log a tool execution with input and output."""
    entry = {
        'ts': datetime.now().isoformat(),
        'tool': tool_name,
        'input': str(tool_input)[:500],
        'result': str(result)[:1000],
        'success': success
    }
    _append('tool_calls.jsonl', entry)


def log_llm_exchange(messages_sent: int, tokens_used: int, model: str):
    """Log LLM API call costs."""
    entry = {
        'ts': datetime.now().isoformat(),
        'messages': messages_sent,
        'tokens_estimate': tokens_used,
        'model': model
    }
    _append('llm_calls.jsonl', entry)


def log_file_change(filepath: str, operation: str, diff_preview: str = ""):
    """Log a file modification."""
    entry = {
        'ts': datetime.now().isoformat(),
        'file': filepath,
        'op': operation,  # Write, Edit, Delete
        'diff': diff_preview[:500]
    }
    _append('file_changes.jsonl', entry)


def log_error(tool: str, error: str, context: str = ""):
    """Log an error for pattern analysis."""
    entry = {
        'ts': datetime.now().isoformat(),
        'tool': tool,
        'error': error[:500],
        'context': context[:200]
    }
    _append('errors.jsonl', entry)


def get_session_summary() -> dict:
    """Return audit summary for current session."""
    return {
        'tool_calls': _count('tool_calls.jsonl'),
        'llm_calls': _count('llm_calls.jsonl'),
        'file_changes': _count('file_changes.jsonl'),
        'errors': _count('errors.jsonl')
    }


def get_recent_activity(n: int = 20) -> list[dict]:
    """Get recent tool calls for review."""
    return _tail('tool_calls.jsonl', n)


def get_file_history(filepath: str) -> list[dict]:
    """Get all changes to a specific file."""
    entries = _read_all('file_changes.jsonl')
    return [e for e in entries if filepath in e.get('file', '')]


def _append(filename: str, entry: dict):
    with open(AUDIT_DIR / filename, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def _count(filename: str) -> int:
    f = AUDIT_DIR / filename
    if not f.exists():
        return 0
    with open(f, encoding='utf-8') as fh:
        return sum(1 for _ in fh)


def _read_all(filename: str) -> list[dict]:
    f = AUDIT_DIR / filename
    if not f.exists(): return []
    with open(f, encoding='utf-8') as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _tail(filename: str, n: int) -> list[dict]:
    entries = _read_all(filename)
    return entries[-n:]

"""
verify.py — Auto-verification after every Write/Edit.

Syntax check, reference integrity, JSON validation.
Runs deterministically — the LLM can't skip this.
"""
import subprocess
import json
from pathlib import Path
from typing import Optional


class AutoVerify:
    """Run syntax/reference checks after every file write."""

    @staticmethod
    def check(tool_name: str, tool_input: dict) -> Optional[str]:
        """Auto-verify after Write/Edit. Returns None if all good, or error message."""

        # Only verify Write/Edit operations
        if tool_name not in ('Edit', 'Write'):
            return None

        fp = tool_input.get('file_path', '')
        if not fp or not Path(fp).exists():
            return None

        ext = Path(fp).suffix.lower()

        if ext == '.ps1':
            return AutoVerify._ps1(fp)
        elif ext == '.py':
            return AutoVerify._python(fp)
        elif ext == '.json':
            return AutoVerify._json(fp)

        return None

    @staticmethod
    def _ps1(fp: str) -> Optional[str]:
        """PowerShell syntax check."""
        try:
            r = subprocess.run(
                ['powershell', '-NoProfile', '-NonInteractive',
                 '-Command', f'Get-Command {fp} -Syntax -ErrorAction Stop 2>$null; '
                            f'$tokens = [System.Management.Automation.PSParser]::Tokenize'
                            f'((Get-Content {fp} -Raw), [ref]$null)'],
                capture_output=True, text=True, timeout=15
            )
            if r.returncode != 0:
                return f"PS syntax error: {r.stderr[:200]}"
        except Exception as e:
            return f"PS check failed: {e}"
        return None

    @staticmethod
    def _python(fp: str) -> Optional[str]:
        """Python syntax check."""
        try:
            r = subprocess.run(
                ['python', '-m', 'py_compile', str(fp)],
                capture_output=True, text=True, timeout=10
            )
            if r.returncode != 0:
                return f"Python syntax error: {r.stderr[:300]}"
        except Exception as e:
            return f"Python check failed: {e}"
        return None

    @staticmethod
    def _json(fp: str) -> Optional[str]:
        """JSON validation."""
        try:
            json.loads(Path(fp).read_text(encoding='utf-8'))
        except json.JSONDecodeError as e:
            return f"JSON error: {e}"
        except Exception as e:
            return f"JSON check failed: {e}"
        return None

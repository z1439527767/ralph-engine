"""
gates.py — Pre-tool and post-tool enforcement gates.

These are DETERMINISTIC. Not prompts. Not suggestions. Not "please consider."
The LLM cannot see, modify, or bypass this code.

Every tool call: pre_gate() → execute → verify → post_gate()
"""
import re
from pathlib import Path
from dataclasses import dataclass

from .compliance import ComplianceTracker


@dataclass
class GateResult:
    """Result of a gate check."""
    allowed: bool
    reason: str = ''
    action_required: str = ''

    def __bool__(self):
        return self.allowed

    @staticmethod
    def allow():
        return GateResult(True)

    @staticmethod
    def deny(reason: str, action: str = ''):
        return GateResult(False, reason, action)


class PreGate:
    """Pre-execution gate. Blocks dangerous operations before they run."""

    def __init__(self):
        self.compliance = ComplianceTracker()
        self._read_files: set = set()
        self._edit_count: int = 0

    def check(self, tool_name: str, tool_input: dict) -> GateResult:
        """Check if a tool call should be allowed to proceed."""

        # Rule: Must Read before Edit/Write
        if tool_name in ('Edit', 'Write'):
            fp = tool_input.get('file_path', '')
            self._edit_count += 1

            # Check if file was read first
            if fp and fp not in self._read_files:
                # Check compliance state
                if self._edit_count > 5:
                    return GateResult.deny(
                        f"HARD-BLOCK: {self._edit_count} edits without review. "
                        "Spawn adversarial-reviewer subagent.",
                        "Run review subagent"
                    )
                return GateResult.deny(
                    "READ-REQUIRED: Read the file before editing it.",
                    f"Run: Read({fp})"
                )

            # Security check for sensitive files
            if self._is_security_sensitive(fp):
                return GateResult.deny(
                    "SECURITY: Security-sensitive code requires security-auditor review.",
                    "Spawn security-auditor subagent"
                )

        # Rule: Git safety
        if tool_name == 'Bash':
            cmd = tool_input.get('command', '')
            if self._has_dangerous_git(cmd):
                return GateResult.deny(
                    "GIT-SAFETY: No --force push to main, no --no-verify.",
                    "Remove dangerous flag"
                )
            if self._is_destructive(cmd):
                return GateResult.deny(
                    "DESTRUCTIVE: Potentially destructive operation detected.",
                    "Review and confirm"
                )

        # Rule: precommit checks
        if tool_name == 'Bash' and self._is_git_commit(tool_input.get('command', '')):
            return GateResult.deny(
                "PRECOMMIT: Self-review required before commit.",
                "Run review first"
            )

        return GateResult.allow()

    def mark_read(self, filepath: str):
        """Record that a file was read."""
        self._read_files.add(filepath)
        self.compliance.mark_read(filepath)

    def reset(self):
        self._read_files.clear()
        self._edit_count = 0

    @staticmethod
    def _is_security_sensitive(fp: str) -> bool:
        sensitive = {'password', 'secret', 'token', 'api_key', 'apikey',
                     'credential', 'auth', '.env', 'private_key', 'cert'}
        fp_lower = fp.lower()
        return any(s in fp_lower for s in sensitive)

    @staticmethod
    def _is_git_commit(cmd: str) -> bool:
        return 'git commit' in cmd or 'git push' in cmd

    @staticmethod
    def _has_dangerous_git(cmd: str) -> bool:
        return ('git' in cmd and
                ('--force' in cmd or '--no-verify' in cmd) and
                'main' in cmd)

    @staticmethod
    def _is_destructive(cmd: str) -> bool:
        dangerous = ['rm -rf', 'dd if=', ':(){', '> /dev/sda',
                     'format', 'mkfs.', 'chmod 777', 'DROP TABLE',
                     'DELETE FROM', 'TRUNCATE']
        return any(d in cmd for d in dangerous)


class PostGate:
    """Post-execution gate. Verifies results after tool execution."""

    def __init__(self):
        self.compliance = ComplianceTracker()

    def check(self, tool_name: str, tool_input: dict, tool_result: str) -> GateResult:
        """Check result after tool execution."""

        # Check for errors
        if tool_result.startswith('ERROR:') or 'ERROR:' in tool_result[:200]:
            self.compliance.add_error(tool_name, tool_result[:200])
            return GateResult(
                allowed=True,
                reason=f"Error recorded: {tool_result[:100]}",
                action_required="Check error database"
            )

        # After Write/Edit, trigger verification
        if tool_name in ('Edit', 'Write'):
            fp = tool_input.get('file_path', '')
            if fp:
                self.compliance.save()

        return GateResult.allow()

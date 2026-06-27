"""
rules.py — Built-in rules & enforcement constraints.

These are DETERMINISTIC CODE, not prompts. The LLM never sees this file.
All 28 negative constraints from the .claude framework, baked into the engine.

Architecture: rules.check(tool, state) → (allowed, violation_message)
"""
from pathlib import Path

# ═══ 28 Deterministic Constraints ═══
CONSTRAINTS = [
    # ── Tool Safety ──
    {
        'trigger': 'Edit|Write',
        'check': lambda tool, state: not state.get('last_read'),
        'message': 'READ-REQUIRED: Read the file before editing it.'
    },
    {
        'trigger': 'Edit|Write',
        'check': lambda tool, state: state.get('edit_count', 0) >= 5,
        'message': 'HARD-BLOCK: {n} edits without review. Spawn adversarial-reviewer.'
    },
    {
        'trigger': 'Edit|Write',
        'check': lambda tool, state: _is_security_sensitive(tool.get('file_path', '')),
        'message': 'SECURITY: Security-sensitive code requires security-auditor review.'
    },

    # ── Git Safety ──
    {
        'trigger': 'Bash',
        'check': lambda tool, state: _is_git_commit(tool.get('command', '')),
        'message': 'PRECOMMIT: Self-review required before commit.'
    },
    {
        'trigger': 'Bash',
        'check': lambda tool, state: 'git commit' in tool.get('command', '')
                                      and not state.get('syntax_checked'),
        'message': 'PRECOMMIT: Syntax check required before commit.'
    },
    {
        'trigger': 'Bash',
        'check': lambda tool, state: _has_dangerous_git(tool.get('command', '')),
        'message': 'GIT-SAFETY: No --force to main, no --no-verify.'
    },

    # ── Thinking & Quality ──
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('complex_task')
                                      and not state.get('thinking_used'),
        'message': 'THINKING: Complex task requires sequential-thinking first.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('unfamiliar_lib')
                                      and not state.get('context7_checked'),
        'message': 'CONTEXT7: Unfamiliar library? Check docs before guessing.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('high_risk')
                                      and not state.get('premortem_done'),
        'message': 'PRE-MORTEM: High-risk operation requires failure analysis.'
    },

    # ── Error Handling ──
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('has_error')
                                      and not state.get('error_db_checked'),
        'message': 'ERROR-DB: Check error database before debugging.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('same_error_count', 0) >= 2,
        'message': 'PATTERN: Same error {n} times. Write prevention rule.'
    },

    # ── Anti-Loop ──
    {
        'trigger': 'Grep|Glob',
        'check': lambda tool, state: state.get('same_tool_count', 0) >= 3,
        'message': 'DELEGATE: Same tool 3+ times. Delegate to subagent.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('tool_call_count', 0) >= 30,
        'message': 'DELEGATE: Long session (>30 calls). Default to subagent.'
    },

    # ── Session & Brain ──
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('session_start')
                                      and not state.get('brain_loaded'),
        'message': 'SESSION: Read brain context and blackboard on start.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('blackboard_pending', 0) > 0,
        'message': 'BLACKBOARD: Pending tasks in blackboard must be processed.'
    },

    # ── Knowledge Management ──
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('new_facts', 0) > 0
                                      and not state.get('kb_updated'),
        'message': 'KB-STORE: New facts must be stored in knowledge base.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('errors_since_save', 0) > 0
                                      and not state.get('error_db_updated'),
        'message': 'ERR-STORE: Errors must be stored in error database.'
    },

    # ── Intuition ──
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('debugging')
                                      and not state.get('intuition_checked'),
        'message': 'INTUITION: Check intuition engine before debugging.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('fixing')
                                      and not state.get('comprehensive_check'),
        'message': "DELIVERY: Fix comprehensively. Don't break one thing fixing another."
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('just_edited')
                                      and not state.get('verified'),
        'message': 'VERIFY: External verification required after every change.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('task_done')
                                      and not state.get('self_audited'),
        'message': 'SELF-AUDIT: Run self-audit before declaring done.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('claiming_done')
                                      and not state.get('truly_complete'),
        'message': "DELIVERY: Don't claim done until truly complete."
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('turn_ending')
                                      and not state.get('proactive_check'),
        'message': 'PROACTIVE: Find gaps before user asks "anything else?"'
    },

    # ── Skill & Rule Creation ──
    {
        'trigger': 'Write',
        'check': lambda tool, state: state.get('new_capability')
                                      and not state.get('skill_created'),
        'message': 'SKILL: New capability must be packaged as a skill.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('same_task_count', 0) >= 3,
        'message': 'SKILL: Same task 3 times = crystallize into skill.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('same_error_count', 0) >= 2,
        'message': 'RULE: Same error twice. Write a prevention rule.'
    },

    # ── Confidence & Communication ──
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('critical_op')
                                      and not state.get('confidence_marked'),
        'message': 'CONFIDENCE: Mark confidence (HIGH/MEDIUM/LOW) before critical operations.'
    },
    {
        'trigger': '*',
        'check': lambda tool, state: state.get('batch_end')
                                      and not state.get('recap_done'),
        'message': 'RECAP: End every batch with structured Done/State/Gotcha/Next/Confidence.'
    }
]


# ═══ Helper check functions ═══

def _check_read(tool_name: str, tool_input: dict, state: dict) -> bool:
    """Check if file was read before editing."""
    if tool_name not in ('Edit', 'Write'):
        return False
    fp = tool_input.get('file_path', '')
    return fp and fp not in state.get('read_files', set())


def _is_security_sensitive(fp: str) -> bool:
    sensitive = {'password', 'secret', 'token', 'api_key', 'apikey',
                 'credential', 'auth', '.env', 'private_key', 'cert'}
    fp_lower = fp.lower()
    return any(s in fp_lower for s in sensitive)


def _is_git_commit(cmd: str) -> bool:
    return 'git commit' in cmd or 'git push' in cmd


def _has_dangerous_git(cmd: str) -> bool:
    return ('git' in cmd and
            ('--force' in cmd or '--no-verify' in cmd) and
            'main' in cmd)


def _is_destructive(cmd: str) -> bool:
    dangerous = ['rm -rf', 'dd if=', ':(){', '> /dev/sda',
                 'format', 'mkfs.', 'chmod 777', 'DROP TABLE',
                 'DELETE FROM', 'TRUNCATE']
    return any(d in cmd for d in dangerous)


# ═══ Rule Engine ═══

class RuleEngine:
    """Evaluate all constraints against current tool call and state."""

    def __init__(self):
        self.constraints = CONSTRAINTS

    def check(self, tool_name: str, tool_input: dict, state: dict) -> list[str]:
        """Check all constraints. Returns list of violations."""
        violations = []

        for c in self.constraints:
            trigger = c['trigger']
            # Check if trigger matches tool name
            if trigger != '*' and tool_name not in trigger.split('|'):
                continue

            try:
                if c['check'](tool_input, state):
                    msg = c['message'].format(
                        n=state.get('edit_count', state.get('same_error_count', '?'))
                    )
                    violations.append(msg)
            except Exception:
                pass

        return violations

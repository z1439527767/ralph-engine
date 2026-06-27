"""
plan.py — Task planning & decomposition.

Before executing a complex task, the engine generates a plan,
tracks progress, and verifies completion.
"""
import json
from pathlib import Path
from datetime import datetime
from src.config import STATE_DIR


class TaskPlan:
    """Task planning with decomposition, progress tracking, and completion."""

    def __init__(self, goal: str = ''):
        self.goal = goal
        self.steps: list[dict] = []
        self.current_step: int = -1
        self.created = datetime.now().isoformat()
        self.updated = datetime.now().isoformat()
        self._load()

    def _file(self) -> Path:
        return STATE_DIR / 'task_plan.json'

    def _load(self):
        """Load existing plan from disk."""
        f = self._file()
        if not f.exists():
            return
        try:
            d = json.loads(f.read_text())
            self.goal = d.get('goal', '')
            self.steps = d.get('steps', [])
            self.current_step = d.get('current_step', -1)
            self.created = d.get('created', self.created)
            self.updated = d.get('updated', self.updated)
        except Exception:
            pass

    def save(self):
        """Persist plan to disk."""
        self.updated = datetime.now().isoformat()
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(json.dumps({
            'goal': self.goal,
            'steps': self.steps,
            'current_step': self.current_step,
            'created': self.created,
            'updated': self.updated
        }, indent=2))

    def decompose(self, prompt: str) -> list[str]:
        """Decompose a task into steps based on the prompt."""
        self.goal = prompt

        # Pattern-based decomposition
        steps = []

        # Detect task type from prompt
        prompt_lower = prompt.lower()

        if any(w in prompt_lower for w in ['fix', 'bug', 'error', '修', '錯']):
            steps = [
                'Understand the error: read relevant files and error messages',
                'Identify root cause: trace the error to its source',
                'Design fix: plan the minimal change needed',
                'Implement fix: make the code change',
                'Verify fix: check syntax, run tests, confirm resolution',
                'Review: ensure no side effects, check related code'
            ]
        elif any(w in prompt_lower for w in ['create', 'build', 'new', '建', '創']):
            steps = [
                'Analyze requirements: understand what needs to be built',
                'Design architecture: plan component structure',
                'Implement core: write the main code',
                'Add error handling: edge cases, validation',
                'Test: verify correctness',
                'Document: add comments and usage info'
            ]
        elif any(w in prompt_lower for w in ['refactor', 'clean', '重構']):
            steps = [
                'Understand current code: read and analyze',
                'Identify improvement areas: smells, duplication, complexity',
                'Plan refactor: what changes, what stays',
                'Execute refactor: make changes incrementally',
                'Verify behavior: ensure nothing broke',
                'Clean up: remove dead code, update imports'
            ]
        else:
            steps = [
                'Analyze: understand the task fully',
                'Plan: break down into sub-tasks',
                'Execute: implement the solution',
                'Verify: check correctness',
                'Review: ensure completeness'
            ]

        self.steps = [{
            'index': i,
            'description': s,
            'status': 'pending',  # pending, in_progress, done, failed
            'started': None,
            'completed': None
        } for i, s in enumerate(steps)]

        self.current_step = 0
        self.save()
        return [s['description'] for s in self.steps]

    def start_step(self, index: int):
        """Mark a step as in-progress."""
        if 0 <= index < len(self.steps):
            self.steps[index]['status'] = 'in_progress'
            self.steps[index]['started'] = datetime.now().isoformat()
            self.current_step = index
            self.save()

    def complete_step(self, index: int):
        """Mark a step as done."""
        if 0 <= index < len(self.steps):
            self.steps[index]['status'] = 'done'
            self.steps[index]['completed'] = datetime.now().isoformat()
            # Auto-advance to next pending step
            for i, s in enumerate(self.steps):
                if s['status'] == 'pending':
                    self.current_step = i
                    break
            self.save()

    def fail_step(self, index: int, reason: str = ''):
        """Mark a step as failed with reason."""
        if 0 <= index < len(self.steps):
            self.steps[index]['status'] = 'failed'
            self.steps[index]['completed'] = datetime.now().isoformat()
            if reason:
                self.steps[index]['reason'] = reason
            self.save()

    def tick(self) -> bool:
        """Progress the plan: complete current step if all sub-steps done.
        Returns True if plan is complete."""
        if self.is_complete:
            return True
        if self.current_step >= 0 and self.current_step < len(self.steps):
            if self.steps[self.current_step]['status'] == 'done':
                # Find next pending
                for i, s in enumerate(self.steps):
                    if s['status'] == 'pending':
                        self.current_step = i
                        self.start_step(i)
                        break
        return self.is_complete

    @property
    def progress(self) -> str:
        """Progress bar string."""
        if not self.steps:
            return 'No plan'
        done = sum(1 for s in self.steps if s['status'] == 'done')
        failed = sum(1 for s in self.steps if s['status'] == 'failed')
        total = len(self.steps)
        bar_len = 20
        filled = int((done / max(total, 1)) * bar_len)
        bar = '█' * filled + '░' * (bar_len - filled)
        return f"[{bar}] {done}/{total} done" + (f', {failed} failed' if failed else '')

    @property
    def is_complete(self) -> bool:
        """Check if all steps are done or failed."""
        if not self.steps:
            return False
        return all(s['status'] in ('done', 'failed') for s in self.steps)

    def display(self) -> str:
        """Display the plan in a readable format."""
        lines = [f"Plan: {self.goal[:100]}"]
        for s in self.steps:
            icon = {'pending': '⬜', 'in_progress': '🔄', 'done': '✅', 'failed': '❌'}
            lines.append(f"  {icon.get(s['status'], '?')} [{s['index']}] {s['description'][:80]}")
        lines.append(f"  {self.progress}")
        return '\n'.join(lines)

    def reset(self):
        """Reset the plan."""
        self.goal = ''
        self.steps = []
        self.current_step = -1
        if self._file().exists():
            self._file().unlink()

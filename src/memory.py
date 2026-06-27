"""
memory.py — Project memory & long-term state.

Reads project conventions from CLAUDE.md, remembers project-specific
rules, and injects them into context so the LLM doesn't act like a new hire.
"""
import json
from pathlib import Path
from datetime import datetime, timedelta
from src.config import STATE_DIR, HOME

class ProjectMemory:
    """Project-specific memory. Survives sessions. LLM sees this as context."""

    def __init__(self, project_dir: str = None):
        self.cwd = Path(project_dir) if project_dir else Path.cwd()
        self._load()

    def _file(self): return STATE_DIR / 'memory.json'

    def _load(self):
        f = self._file()
        self.data = {'conventions': {}, 'learnings': [], 'errors': []}
        if f.exists():
            try: self.data = json.loads(f.read_text())
            except: pass

    def save(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(json.dumps(self.data, indent=2))

    # ═══ Project conventions (from CLAUDE.md) ═══
    def load_project_rules(self) -> str:
        """Load project CLAUDE.md and AGENTS.md as context."""
        parts = []

        claude_md = self.cwd / 'CLAUDE.md'
        if claude_md.exists():
            text = claude_md.read_text(encoding='utf-8')
            parts.append(f"## Project CLAUDE.md\n{text}")

        agents_md = self.cwd / 'AGENTS.md'
        if agents_md.exists():
            text = agents_md.read_text(encoding='utf-8')
            parts.append(f"## Project AGENTS.md\n{text}")

        # Also check .claude/CLAUDE.md in project
        dot_claude = self.cwd / '.claude' / 'CLAUDE.md'
        if dot_claude.exists():
            text = dot_claude.read_text(encoding='utf-8')
            parts.append(f"## Project .claude/CLAUDE.md\n{text}")

        return '\n\n'.join(parts) if parts else ""

    # ═══ Learnings ═══
    def learn(self, topic: str, detail: str):
        """Record a learning — project-specific knowledge."""
        self.data['learnings'].append({
            'topic': topic,
            'detail': detail,
            'ts': datetime.now().isoformat()
        })
        # Keep last 50
        self.data['learnings'] = self.data['learnings'][-50:]
        self.save()

    def recall(self, query: str = "") -> list[dict]:
        """Retrieve relevant learnings."""
        if not query:
            return self.data['learnings'][-10:]
        return [l for l in self.data['learnings']
                if query.lower() in l['topic'].lower()
                or query.lower() in l['detail'].lower()]

    # ═══ Conventions ═══
    def set_convention(self, key: str, value: str):
        self.data['conventions'][key] = {
            'value': value,
            'ts': datetime.now().isoformat()
        }
        self.save()

    def get_convention(self, key: str) -> str:
        c = self.data['conventions'].get(key, {})
        return c.get('value', '')

    # ═══ Context injection ═══
    def inject_context(self) -> str:
        """Generate context string for system prompt injection."""
        parts = []

        # Project rules
        rules = self.load_project_rules()
        if rules:
            parts.append(rules)

        # Recent learnings
        recent = self.recall()[-5:]
        if recent:
            learnings_text = '\n'.join(
                f"- {l['topic']}: {l['detail'][:100]}" for l in recent
            )
            parts.append(f"## Recent Learnings\n{learnings_text}")

        # Conventions
        if self.data['conventions']:
            conv_text = '\n'.join(
                f"- {k}: {v['value']}" for k, v in self.data['conventions'].items()
            )
            parts.append(f"## Project Conventions\n{conv_text}")

        return '\n\n'.join(parts)

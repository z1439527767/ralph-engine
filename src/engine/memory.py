"""
memory.py — Project memory, long-term state, and CROSS-PROJECT transfer.

All data stored under ~/.ralph/ — persists across projects automatically.

Two layers:
  1. ProjectMemory       — scoped to current project, tagged with project_id
  2. CrossProjectMemory  — queries across ALL projects. "In project X, you
                           solved this with pattern Y. Apply it here."

Ralph remembers:
  - Conventions from project A → suggested as defaults for project B
  - Bug patterns solved in project C → transferred to similar code in project D
  - Architecture decisions from project E → referenced when designing project F
"""
import hashlib
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

CROSS_MEMORY_DIR = STATE_DIR / 'cross_memory'
CROSS_MEMORY_DIR.mkdir(exist_ok=True)


def _project_id(project_dir: Path | None = None) -> str:
    """Stable project identity from root path. Same project → same ID always."""
    root = str(project_dir or PROJECT_ROOT)
    return hashlib.md5(root.encode()).hexdigest()[:10]


class ProjectMemory:
    """Project-specific memory. Survives sessions. LLM sees this as context."""

    def __init__(self, project_dir: str | None = None):
        self.cwd = Path(project_dir) if project_dir else Path.cwd()
        self.pid = _project_id(self.cwd)
        self._load()

    def _file(self): return STATE_DIR / 'memory.json'

    def _load(self):
        f = self._file()
        self.data = {'conventions': {}, 'learnings': [], 'errors': [],
                     'projects_seen': []}
        if f.exists():
            try:
                self.data = json.loads(safe_read_text(f))
            except Exception:
                pass
        # Track this project
        if self.pid not in self.data.get('projects_seen', []):
            self.data.setdefault('projects_seen', []).append(self.pid)
            if len(self.data['projects_seen']) > 50:
                self.data['projects_seen'] = self.data['projects_seen'][-50:]

    def save(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(json.dumps(self.data, indent=2))

    # ═══ Project conventions (from RALPH.md) ═══
    def load_project_rules(self) -> str:
        """Load project RALPH.md and AGENTS.md as context."""
        parts = []

        for name, path in [('RALPH.md', self.cwd / 'RALPH.md'),
                           ('AGENTS.md', self.cwd / 'AGENTS.md'),
                           ('src/docs/RALPH.md', self.cwd / 'src' / 'docs' / 'RALPH.md')]:
            if path.exists():
                try:
                    text = safe_read_text(path)
                    parts.append(f"## Project {name}\n{text}")
                except Exception:
                    pass

        return '\n\n'.join(parts) if parts else ""

    # ═══ Learnings ═══
    def learn(self, topic: str, detail: str):
        """Record a learning — tagged with current project."""
        self.data['learnings'].append({
            'topic': topic,
            'detail': detail,
            'project_id': self.pid,
            'project_name': self.cwd.name,
            'ts': datetime.now().isoformat()
        })
        self.data['learnings'] = self.data['learnings'][-200:]
        self.save()

    def recall(self, query: str = "", project_only: bool = True) -> list[dict]:
        """Retrieve relevant learnings. project_only=True → only current project."""
        items = self.data['learnings']
        if project_only:
            items = [item for item in items if item.get('project_id') == self.pid]
        if not query:
            return items[-10:]
        q = query.lower()
        return [item for item in items
                if q in item.get('topic', '').lower()
                or q in item.get('detail', '').lower()]

    def set_convention(self, name: str, value: str):
        """Record a project convention (naming, formatting, pattern preference)."""
        self.data['conventions'][name] = {
            'value': value,
            'project_id': self.pid,
            'ts': datetime.now().isoformat(),
        }
        self.save()

    def get_conventions(self) -> dict:
        """Get all conventions for current project."""
        return {
            k: v['value'] for k, v in self.data['conventions'].items()
            if v.get('project_id') == self.pid
        }

    # ═══ Context injection ═══
    def inject_context(self) -> str:
        """Generate context string for system prompt injection."""
        parts = []

        rules = self.load_project_rules()
        if rules:
            parts.append(rules)

        recent = self.recall()[-5:]
        if recent:
            lines = [f"- {item['topic']}: {item['detail'][:100]}" for item in recent]
            parts.append("## Recent Learnings\n" + '\n'.join(lines))

        convs = self.get_conventions()
        if convs:
            lines = [f"- {k}: {v}" for k, v in convs.items()]
            parts.append("## Project Conventions\n" + '\n'.join(lines))

        return '\n\n'.join(parts)


class CrossProjectMemory:
    """
    Cross-project memory. Queries memories from OTHER projects.

    When you switch projects, Ralph remembers:
    - "In your last project, you used pytest + coverage. Same here?"
    - "You solved a similar null-guard bug in project X. The fix was..."
    - "Your naming convention in 3 previous projects was snake_case."
    """

    def __init__(self, project_memory: ProjectMemory | None = None):
        self.memory = project_memory or ProjectMemory()
        self.pid = self.memory.pid
        self.index_file = CROSS_MEMORY_DIR / 'cross_index.json'
        self._load_index()

    def _load_index(self):
        if self.index_file.exists():
            try:
                self.index = json.loads(safe_read_text(self.index_file))
            except Exception:
                self.index = {'project_names': {}, 'convention_frequency': {},
                              'pattern_transfers': []}
        else:
            self.index = {'project_names': {}, 'convention_frequency': {},
                          'pattern_transfers': []}

    def _save_index(self):
        self.index_file.write_text(json.dumps(self.index, indent=2))

    # ═══ Cross-project queries ═══

    def cross_recall(self, query: str, max_results: int = 5) -> list[dict]:
        """
        Find learnings from OTHER projects matching the query.

        "I'm debugging an auth bug in project B.
         Did I solve something similar in project A?"
        """
        all_learnings = self.memory.data.get('learnings', [])
        q = query.lower()
        matches = []

        for item in all_learnings:
            pid = item.get('project_id', '')
            if pid == self.pid:
                continue  # Skip current project
            if q in item.get('topic', '').lower() or q in item.get('detail', '').lower():
                matches.append({
                    **item,
                    'from_project': item.get('project_name', pid),
                    'relevance': 1 if q in item.get('topic', '').lower() else 0.5,
                })

        matches.sort(key=lambda x: (-x['relevance'], x.get('ts', '')))
        return matches[:max_results]

    def transfer_conventions(self, min_frequency: int = 2) -> list[dict]:
        """
        Find conventions from other projects that appear in multiple projects.
        "3 of your 5 projects use snake_case — consider using it here."

        Returns [{name, value, frequency, projects}]
        """
        conventions = self.memory.data.get('conventions', {})
        freq: dict = defaultdict(lambda: {'value': '', 'count': 0, 'projects': []})

        for name, info in conventions.items():
            pid = info.get('project_id', '')
            if pid == self.pid:
                continue
            val = info.get('value', '')
            key = f"{name}={val}"
            freq[key]['value'] = val
            freq[key]['count'] += 1
            if pid not in freq[key]['projects']:
                freq[key]['projects'].append(pid)

        results = []
        for key, data in freq.items():
            if data['count'] >= min_frequency:
                name = key.split('=')[0]
                results.append({
                    'name': name,
                    'value': data['value'],
                    'frequency': data['count'],
                    'project_count': len(data['projects']),
                })

        results.sort(key=lambda x: -x['frequency'])
        return results

    def cross_errors(self, error_msg: str, max_results: int = 3) -> list[dict]:
        """
        Find similar errors from other projects.
        "This regex error also happened in project X. The fix was..."
        """
        all_errors = self.memory.data.get('errors', [])
        msg_words = set(error_msg.lower().split())
        matches = []

        for e in all_errors:
            pid = e.get('project_id', '')
            if pid == self.pid:
                continue
            err_words = set(e.get('message', '').lower().split())
            overlap = len(msg_words & err_words)
            if overlap >= 2:
                matches.append({
                    **e,
                    'from_project': e.get('project_name', pid),
                    'word_overlap': overlap,
                })

        matches.sort(key=lambda x: -x['word_overlap'])
        return matches[:max_results]

    def record_pattern_transfer(self, pattern: str, from_project: str,
                                to_project: str, success: bool = True):
        """Record that a pattern was transferred from one project to another."""
        self.index['pattern_transfers'].append({
            'pattern': pattern[:200],
            'from': from_project,
            'to': to_project,
            'success': success,
            'ts': datetime.now().isoformat(),
        })
        self.index['pattern_transfers'] = self.index['pattern_transfers'][-100:]
        self._save_index()

    def context_injection(self) -> str:
        """
        Generate cross-project context for system prompt.

        Injected at session start so the LLM knows what it learned before.
        """
        parts = []

        # Recent cross-project pattern transfers
        transfers = self.index.get('pattern_transfers', [])[-5:]
        if transfers:
            parts.append("[cross-project] Pattern transfers from other projects:")
            for t in transfers:
                parts.append(
                    f"  {t['from']} → {t['to']}: "
                    f"{t['pattern'][:120]} "
                    f"({'OK' if t.get('success') else 'FAILED'})"
                )

        # Transferrable conventions
        conventions = self.transfer_conventions(min_frequency=2)
        if conventions:
            parts.append("[cross-project] Conventions from 2+ other projects:")
            for c in conventions[:5]:
                parts.append(
                    f"  {c['name']} = {c['value']} "
                    f"(used in {c['project_count']} other projects)"
                )

        return '\n'.join(parts) if len(parts) > 1 else ''

    @property
    def stats(self) -> dict:
        all_learnings = self.memory.data.get('learnings', [])
        pids = set(item.get('project_id', '') for item in all_learnings)
        # Count learnings from other projects
        foreign = sum(1 for item in all_learnings
                     if item.get('project_id') != self.pid)
        return {
            'total_learnings': len(all_learnings),
            'projects_with_memories': len(pids),
            'cross_project_learnings': foreign,
            'convention_transfers': len(
                self.index.get('pattern_transfers', [])
            ),
        }

    def snapshot_current_project(self):
        """
        Snapshot the current project's patterns into the cross-project index.
        Called on project exit or periodically.
        """
        # Extract key patterns from current project learnings
        recent = self.memory.recall(project_only=True)
        project_name = self.memory.cwd.name

        for item in recent[-10:]:
            topic = item.get('topic', '')
            detail = item.get('detail', '')
            if topic and detail:
                # Record in index for future cross-project queries
                key = f"{topic}={detail[:100]}"
                if key not in self.index:
                    self.index[key] = {
                        'topic': topic,
                        'detail': detail[:200],
                        'first_seen_project': project_name,
                        'seen_count': 1,
                        'last_seen': datetime.now().isoformat(),
                    }
                else:
                    self.index[key]['seen_count'] += 1
                    self.index[key]['last_seen'] = datetime.now().isoformat()

        self.index['project_names'][self.pid] = project_name
        self._save_index()


# ── Hook registration ──
_memory_instance: "ProjectMemory | None" = None


def _memory_on_init(ralph):
    """Initialize project memory once at session start."""
    global _memory_instance
    _memory_instance = ProjectMemory()
    rules = _memory_instance.load_project_rules()
    if rules:
        ralph._memory_rules = rules


def _memory_on_session_end():
    """Persist memory at session end."""
    global _memory_instance
    if _memory_instance:
        _memory_instance.save()


RALPH_HOOKS = {
    "on_init": _memory_on_init,
    "on_session_end": _memory_on_session_end,
}

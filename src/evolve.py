"""
evolve.py — Self-healing & self-evolution engine.

The engine learns from its mistakes. Every error is analyzed.
Every fix is remembered. Over time, it gets better without human input.

Self-healing: auto-fix common issues (syntax, encoding, references)
Self-evolution: pattern detection → auto-rule generation → behavior change
Self-modify: engine can safely modify its own source code with rollback
Skill-crystallize: auto-generate reusable skill modules from repeated tasks
"""
import json, re, subprocess, shutil, hashlib
from pathlib import Path
from datetime import datetime, timedelta
from collections import Counter
from src.config import STATE_DIR, PROJECT_ROOT

EVOLVE_DIR = STATE_DIR / 'evolution'
EVOLVE_DIR.mkdir(exist_ok=True)

SKILLS_DIR = STATE_DIR / 'skills'
SKILLS_DIR.mkdir(exist_ok=True)

BACKUP_DIR = STATE_DIR / 'backups'
BACKUP_DIR.mkdir(exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# Self-Healing
# ═══════════════════════════════════════════════════════════════════

class SelfHealer:
    """Auto-fix common issues without LLM involvement."""

    @staticmethod
    def heal(filepath: str, error_msg: str) -> dict:
        """Try to auto-fix a file. Returns {fixed: bool, action: str}."""
        path = Path(filepath)
        if not path.exists():
            return {'fixed': False, 'action': 'file does not exist'}

        # Heal 1: UTF-8 BOM issues
        if 'encoding' in error_msg.lower() or 'UnicodeDecodeError' in error_msg:
            try:
                content = path.read_bytes()
                if content.startswith(b'\xef\xbb\xbf'):
                    path.write_bytes(content[3:])
                    return {'fixed': True, 'action': 'stripped UTF-8 BOM'}
            except Exception:
                pass

        # Heal 2: PowerShell encoding
        if path.suffix == '.ps1' and ('ParserError' in error_msg or 'unexpected token' in error_msg):
            try:
                content = path.read_text(encoding='utf-8-sig')
                path.write_text(content, encoding='utf-8')
                return {'fixed': True, 'action': 'fixed UTF-8 encoding (BOM removed)'}
            except Exception:
                pass

        # Heal 3: JSON trailing commas
        if path.suffix == '.json' and ('trailing comma' in error_msg.lower() or 'Expecting' in error_msg):
            try:
                text = path.read_text()
                fixed = re.sub(r',\s*([}\]])', r'\1', text)
                if fixed != text:
                    path.write_text(fixed)
                    try:
                        json.loads(fixed)
                        return {'fixed': True, 'action': 'removed trailing commas'}
                    except Exception:
                        pass
            except Exception:
                pass

        # Heal 4: Python SyntaxError — try py_compile for exact error
        if path.suffix == '.py' and 'SyntaxError' in error_msg:
            try:
                r = subprocess.run(['python', '-m', 'py_compile', str(path)],
                                  capture_output=True, text=True, timeout=5)
                return {'fixed': False, 'action': f'compile error: {r.stderr[:200]}'}
            except Exception:
                pass

        # Heal 5: Missing import — auto-add common patterns
        if path.suffix == '.py' and 'NameError' in error_msg:
            try:
                content = path.read_text()
                name = re.search(r"name '(\w+)' is not defined", error_msg)
                if name:
                    missing = name.group(1)
                    # Check if it's a common stdlib module
                    stdlib = {
                        'json', 'os', 'sys', 're', 'time', 'datetime',
                        'Path', 'subprocess', 'json', 'hashlib', 'threading',
                        'urllib', 'collections', 'itertools', 'functools'
                    }
                    if missing in stdlib:
                        lines = content.split('\n')
                        # Find last import line
                        last_import = 0
                        for i, l in enumerate(lines):
                            if l.startswith('import ') or l.startswith('from '):
                                last_import = i
                        lines.insert(last_import + 1, f'import {missing}')
                        path.write_text('\n'.join(lines))
                        return {'fixed': True, 'action': f'added "import {missing}"'}
            except Exception:
                pass

        return {'fixed': False, 'action': 'no auto-heal available'}


# ═══════════════════════════════════════════════════════════════════
# Self-Modify — Safe engine self-modification with rollback
# ═══════════════════════════════════════════════════════════════════

class SelfModify:
    """
    Safe self-modification for the engine.

    Every mutation:
    1. Creates a backup
    2. Applies the change
    3. Runs syntax check
    4. If failed → auto-rollback
    5. Logs the mutation for audit
    """

    def __init__(self):
        self.mutation_log = EVOLVE_DIR / 'mutations.jsonl'
        self.rollback_history: list[dict] = []

    def backup(self, filepath: str) -> str:
        """Create a timestamped backup of a file. Returns backup path."""
        src = Path(filepath)
        if not src.exists():
            return ''

        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        name_hash = hashlib.md5(str(filepath).encode()).hexdigest()[:8]
        backup_name = f"{ts}_{name_hash}_{src.name}"
        backup_path = BACKUP_DIR / backup_name

        shutil.copy2(src, backup_path)
        return str(backup_path)

    def rollback(self, filepath: str, backup_path: str) -> bool:
        """Restore a file from backup."""
        try:
            shutil.copy2(backup_path, filepath)
            return True
        except Exception:
            return False

    def mutate(self, filepath: str, old_content: str, new_content: str,
               reason: str = '') -> dict:
        """
        Apply a self-modification with full safety net.

        Returns: {success: bool, backup: str, error: str}
        """
        path = Path(filepath)

        # 1. Read current content
        try:
            current = path.read_text(encoding='utf-8')
        except Exception as e:
            return {'success': False, 'error': f'read failed: {e}'}

        # 2. Verify old_content matches
        if old_content not in current:
            return {'success': False, 'error': 'old_content not found in file'}

        # 3. Create backup
        backup = self.backup(filepath)
        if not backup:
            return {'success': False, 'error': 'backup failed'}

        # 4. Apply change
        modified = current.replace(old_content, new_content, 1)
        try:
            path.write_text(modified, encoding='utf-8')
        except Exception as e:
            return {'success': False, 'backup': backup, 'error': f'write failed: {e}'}

        # 5. Syntax check for Python files
        if path.suffix == '.py':
            try:
                r = subprocess.run(
                    ['python', '-m', 'py_compile', str(path)],
                    capture_output=True, text=True, timeout=10
                )
                if r.returncode != 0:
                    # Auto-rollback
                    self.rollback(filepath, backup)
                    return {
                        'success': False,
                        'backup': backup,
                        'error': f'syntax check failed: {r.stderr[:200]}. ROLLED BACK.'
                    }
            except Exception as e:
                self.rollback(filepath, backup)
                return {
                    'success': False,
                    'backup': backup,
                    'error': f'check failed: {e}. ROLLED BACK.'
                }

        # 6. Log mutation
        self._log_mutation(filepath, reason, len(old_content), len(new_content),
                          backup, success=True)

        return {
            'success': True,
            'backup': backup,
            'changed_bytes': len(new_content) - len(old_content)
        }

    def _log_mutation(self, filepath: str, reason: str,
                      old_size: int, new_size: int,
                      backup: str, success: bool):
        """Log a mutation for audit trail."""
        entry = json.dumps({
            'ts': datetime.now().isoformat(),
            'file': filepath,
            'reason': reason[:200],
            'delta_bytes': new_size - old_size,
            'backup': backup,
            'success': success
        })
        with open(self.mutation_log, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')

    def get_recent_mutations(self, n: int = 20) -> list[dict]:
        """Get recent self-modifications."""
        if not self.mutation_log.exists():
            return []
        entries = []
        for line in open(self.mutation_log):
            try:
                entries.append(json.loads(line))
            except Exception:
                pass
        return entries[-n:]

    def list_backups(self, filepath: str = None) -> list[str]:
        """List available backups, optionally filtered by original file."""
        backups = sorted(BACKUP_DIR.glob('*.py'), reverse=True)
        if filepath:
            name = Path(filepath).name
            backups = [b for b in backups if name in b.name]
        return [str(b) for b in backups[:20]]


# ═══════════════════════════════════════════════════════════════════
# Skill Crystallization
# ═══════════════════════════════════════════════════════════════════

class SkillCrystallizer:
    """
    Auto-generate reusable skill modules from repeated task patterns.

    Same task 3+ times → analyze pattern → generate skill definition → register.
    """

    def __init__(self):
        self.skills_file = SKILLS_DIR / 'skills.json'
        self.skills: dict[str, dict] = {}
        self._load()

    def _load(self):
        if self.skills_file.exists():
            try:
                self.skills = json.loads(self.skills_file.read_text())
            except Exception:
                pass

    def save(self):
        self.skills_file.write_text(json.dumps(self.skills, indent=2))

    def crystalize(self, task_pattern: str, solution_template: str,
                   category: str = 'general') -> dict:
        """
        Crystallize a repeated task into a reusable skill.

        task_pattern: description of what triggers this skill
        solution_template: the approach/fix pattern
        category: skill category (fix, create, refactor, etc.)
        """
        skill_id = hashlib.md5(task_pattern.encode()).hexdigest()[:12]
        skill_name = self._derive_name(task_pattern)

        skill = {
            'id': skill_id,
            'name': skill_name,
            'category': category,
            'trigger': task_pattern[:200],
            'solution': solution_template[:500],
            'usage_count': self.skills.get(skill_id, {}).get('usage_count', 0) + 1,
            'created': self.skills.get(skill_id, {}).get('created',
                         datetime.now().isoformat()),
            'last_used': datetime.now().isoformat(),
            'success_rate': self._calc_success_rate(skill_id)
        }

        self.skills[skill_id] = skill
        self.save()
        return skill

    def _derive_name(self, pattern: str) -> str:
        """Derive a short skill name from the pattern."""
        words = re.findall(r'\w{3,}', pattern.lower())
        stopwords = {'the', 'and', 'for', 'that', 'this', 'with', 'from',
                    'when', 'what', 'how', 'why', 'where', 'which', 'then'}
        key_words = [w for w in words if w not in stopwords][:3]
        return '-'.join(key_words) if key_words else 'unnamed-skill'

    def _calc_success_rate(self, skill_id: str) -> float:
        """Calculate success rate for a skill."""
        if skill_id not in self.skills:
            return 0.0
        s = self.skills[skill_id]
        successes = s.get('successes', 0)
        total = s.get('usage_count', 1)
        return round(successes / max(total, 1), 2)

    def record_usage(self, skill_id: str, success: bool):
        """Record a skill usage."""
        if skill_id in self.skills:
            self.skills[skill_id]['usage_count'] += 1
            self.skills[skill_id]['last_used'] = datetime.now().isoformat()
            if success:
                self.skills[skill_id]['successes'] = (
                    self.skills[skill_id].get('successes', 0) + 1
                )
            self.skills[skill_id]['success_rate'] = self._calc_success_rate(skill_id)
            self.save()

    def match(self, task_description: str) -> list[dict]:
        """Find matching skills for a task description."""
        desc_lower = task_description.lower()
        matches = []

        for sid, skill in self.skills.items():
            trigger_words = set(re.findall(r'\w{3,}', skill['trigger'].lower()))
            desc_words = set(re.findall(r'\w{3,}', desc_lower))
            overlap = len(trigger_words & desc_words)

            if overlap >= 2:
                matches.append({
                    **skill,
                    'match_score': overlap
                })

        matches.sort(key=lambda m: -m['match_score'])
        return matches[:5]

    def get_context_prompt(self) -> str:
        """Get crystallized skills to inject into system prompt."""
        if not self.skills:
            return ''

        top_skills = sorted(
            self.skills.values(),
            key=lambda s: s.get('usage_count', 0),
            reverse=True
        )[:10]

        lines = ['## Crystallized Skills (auto-learned from experience)']
        for s in top_skills:
            if s.get('usage_count', 0) >= 2:
                lines.append(
                    f"- **{s['name']}**: {s['solution'][:120]} "
                    f"(used {s['usage_count']}x, {s.get('success_rate', 0):.0%} success)"
                )
        return '\n'.join(lines) if len(lines) > 1 else ''


# ═══════════════════════════════════════════════════════════════════
# Self-Evolution
# ═══════════════════════════════════════════════════════════════════

class SelfEvolution:
    """Learn from mistakes. Generate prevention rules automatically."""

    def __init__(self):
        self.learnings_file = EVOLVE_DIR / 'learnings.jsonl'
        self.rules_file = EVOLVE_DIR / 'auto_rules.json'
        self.patterns = self._load_patterns()
        self.modifier = SelfModify()
        self.crystallizer = SkillCrystallizer()

    def _load_patterns(self) -> dict:
        if self.rules_file.exists():
            try:
                return json.loads(self.rules_file.read_text())
            except Exception:
                pass
        return {}

    def _save_patterns(self):
        self.rules_file.write_text(json.dumps(self.patterns, indent=2))

    def record(self, event_type: str, detail: str, outcome: str):
        """Record an event for pattern analysis."""
        entry = json.dumps({
            'ts': datetime.now().isoformat(),
            'type': event_type,
            'detail': detail[:300],
            'outcome': outcome
        })
        with open(self.learnings_file, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')

    def analyze(self) -> list[dict]:
        """Analyze recent learnings. Find patterns that need rules."""
        if not self.learnings_file.exists():
            return []

        events = []
        cutoff = datetime.now() - timedelta(days=7)
        for line in open(self.learnings_file):
            try:
                ev = json.loads(line)
                ts = datetime.fromisoformat(ev['ts'])
                if ts > cutoff:
                    events.append(ev)
            except Exception:
                pass

        findings = []

        # Pattern 1: Same error 3+ times → auto-rule
        errors = [e for e in events if e['outcome'] == 'error']
        error_types = Counter(e['detail'][:80] for e in errors)
        for msg, count in error_types.most_common():
            if count >= 3 and msg not in self.patterns:
                self.patterns[msg] = {
                    'type': 'auto-rule',
                    'trigger': msg,
                    'occurrences': count,
                    'created': datetime.now().isoformat(),
                    'action': 'Warn and suggest known fix'
                }
                findings.append({
                    'type': 'new-rule',
                    'pattern': msg,
                    'occurrences': count,
                    'action': 'Auto-rule generated: warn on this error pattern'
                })

        # Pattern 2: Same task 3+ times → crystallize skill
        tasks = [e for e in events if e['type'] == 'task']
        task_types = Counter(e['detail'][:80] for e in tasks)
        for task, count in task_types.most_common():
            if count >= 3:
                skill = self.crystallizer.crystalize(
                    task,
                    f"Auto-generated from {count} repetitions of: {task[:100]}",
                    'auto'
                )
                findings.append({
                    'type': 'skill-crystallized',
                    'pattern': task[:80],
                    'occurrences': count,
                    'action': f'Skill crystallized: {skill["name"]} (used {count}x)'
                })

        if findings:
            self._save_patterns()

        return findings

    def get_rules_for_context(self) -> str:
        """Get auto-generated rules to inject into system prompt."""
        rules_text = []

        if self.patterns:
            rules = ["## Auto-Generated Prevention Rules (from self-evolution)"]
            for pattern, rule in list(self.patterns.items())[-5:]:
                rules.append(f"- When '{rule['trigger'][:60]}': {rule['action']}")
            rules_text.extend(rules)

        skills_text = self.crystallizer.get_context_prompt()
        if skills_text:
            rules_text.append(skills_text)

        return '\n'.join(rules_text)

    def evolve_prompt(self) -> str:
        """Generate a self-evolution prompt for the LLM."""
        recent = self.analyze()
        if not recent:
            return ""

        parts = ["## Self-Evolution Findings\n"]
        for f in recent:
            parts.append(
                f"- {f['type']}: {f['pattern'][:80]} "
                f"({f['occurrences']}x) → {f['action']}"
            )

        parts.append("\nApply these findings to improve your behavior. ")
        parts.append("Don't repeat patterns that have auto-rules.")
        return '\n'.join(parts)


# ═══════════════════════════════════════════════════════════════════
# Multi-Model Strategy Router
# ═══════════════════════════════════════════════════════════════════

class ModelRouter:
    """
    Intelligent model selection based on task complexity.

    Saves 70%+ cost by routing simple tasks to fast/cheap models
    and complex tasks to strong/expensive models.
    """

    # Task complexity heuristics
    COMPLEX_INDICATORS = [
        'architecture', 'refactor', 'migrate', 'security audit',
        '从零', '重写', '架构', '安全审查',
        'design pattern', 'system design', 'from scratch',
        'multi-file', 'breaking change', 'database migration'
    ]

    SIMPLE_INDICATORS = [
        'explain', 'what is', 'how to', 'read', 'show',
        '解释', '查看', '显示', '什么是',
        'find', 'search', 'grep', 'locate',
        'comment', 'rename', 'format', 'lint'
    ]

    def __init__(self):
        self.routing_log = EVOLVE_DIR / 'routing_log.jsonl'
        from src.config import MODEL_PRESETS
        self.presets = MODEL_PRESETS

    def route(self, user_input: str, task_context: dict = None) -> dict:
        """
        Determine the best model for a given task.

        Returns: {model, tier, reason, estimated_savings}
        """
        input_lower = user_input.lower()
        complexity = self._assess_complexity(input_lower)

        if complexity == 'high':
            model = self.presets.get('v4', 'deepseek-v4-pro')
            tier = 'premium'
            reason = 'Complex task detected (architecture/refactor/security)'
            savings = 0
        elif complexity == 'medium':
            model = self.presets.get('v4', 'deepseek-v4-pro')
            tier = 'standard'
            reason = 'Standard complexity — using default model'
            savings = 0
        else:
            model = self.presets.get('v4-fast', 'deepseek-v4-flash')
            tier = 'fast'
            reason = 'Simple task — routing to fast/cheap model'
            savings = 0.15  # ~$0.15/M savings vs pro

        result = {
            'model': model,
            'tier': tier,
            'complexity': complexity,
            'reason': reason,
            'estimated_savings_per_1k': savings
        }

        self._log_route(user_input[:100], result)
        return result

    def _assess_complexity(self, text: str) -> str:
        """Assess task complexity: high, medium, or low."""
        high_score = sum(1 for i in self.COMPLEX_INDICATORS if i in text)
        low_score = sum(1 for i in self.SIMPLE_INDICATORS if i in text)

        # Length heuristic: long prompts = complex
        if len(text) > 500:
            high_score += 1
        elif len(text) < 50:
            low_score += 1

        if high_score >= 2:
            return 'high'
        elif high_score >= 1 and low_score == 0:
            return 'high'
        elif low_score >= 3 and high_score == 0:
            return 'low'
        elif high_score > low_score:
            return 'medium'
        elif low_score > high_score:
            return 'low'
        else:
            return 'medium'

    def _log_route(self, prompt_preview: str, result: dict):
        """Log routing decision for analysis."""
        entry = json.dumps({
            'ts': datetime.now().isoformat(),
            'prompt': prompt_preview[:150],
            'model': result['model'],
            'tier': result['tier'],
            'complexity': result['complexity'],
            'reason': result['reason']
        })
        with open(self.routing_log, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')

    def get_routing_stats(self) -> dict:
        """Get routing statistics."""
        if not self.routing_log.exists():
            return {'total': 0, 'tiers': {}}

        routes = []
        for line in open(self.routing_log):
            try:
                routes.append(json.loads(line))
            except Exception:
                pass

        tiers = Counter(r['tier'] for r in routes)
        return {
            'total': len(routes),
            'tiers': dict(tiers),
            'fast_pct': round(tiers.get('fast', 0) / max(len(routes), 1) * 100, 1),
            'estimated_savings': round(tiers.get('fast', 0) * 0.15, 2)
        }

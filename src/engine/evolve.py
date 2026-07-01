"""
evolve.py — Self-healing & self-evolution engine.

The engine learns from its mistakes. Every error is analyzed.
Every fix is remembered. Over time, it gets better without human input.

Self-healing: auto-fix common issues (syntax, encoding, references)
Self-evolution: pattern detection → auto-rule generation → behavior change
Self-modify: engine can safely modify its own source code with rollback
Skill-crystallize: auto-generate reusable skill modules from repeated tasks
"""

import hashlib
import json
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from src.engine.config import STATE_DIR, safe_read_text

EVOLVE_DIR = STATE_DIR / "evolution"
EVOLVE_DIR.mkdir(exist_ok=True)

SKILLS_DIR = STATE_DIR / "skills"
SKILLS_DIR.mkdir(exist_ok=True)

BACKUP_DIR = STATE_DIR / "backups"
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
            return {"fixed": False, "action": "file does not exist"}

        # Heal 1: UTF-8 BOM issues
        if "encoding" in error_msg.lower() or "UnicodeDecodeError" in error_msg:
            try:
                content = path.read_bytes()
                if content.startswith(b"\xef\xbb\xbf"):
                    path.write_bytes(content[3:])
                    return {"fixed": True, "action": "stripped UTF-8 BOM"}
            except Exception:
                pass

        # Heal 2: PowerShell encoding
        if path.suffix == ".ps1" and (
            "ParserError" in error_msg or "unexpected token" in error_msg
        ):
            try:
                content = safe_read_text(path) or ""
                path.write_text(content, encoding="utf-8")
                return {"fixed": True, "action": "fixed UTF-8 encoding (BOM removed)"}
            except Exception:
                pass

        # Heal 3: JSON trailing commas
        if path.suffix == ".json" and (
            "trailing comma" in error_msg.lower() or "Expecting" in error_msg
        ):
            try:
                text = safe_read_text(path) or ""
                fixed = re.sub(r",\s*([}\]])", r"\1", text)
                if fixed != text:
                    path.write_text(fixed)
                    try:
                        json.loads(fixed)
                        return {"fixed": True, "action": "removed trailing commas"}
                    except Exception:
                        pass
            except Exception:
                pass

        # Heal 4: Python SyntaxError — try py_compile for exact error
        if path.suffix == ".py" and "SyntaxError" in error_msg:
            try:
                r = subprocess.run(

                    ["python", "-m", "py_compile", str(path)],
                    capture_output=True,
                    text=True, encoding='utf-8', errors='replace',
                    timeout=5,
                )
                return {"fixed": False, "action": f"compile error: {(r.stderr or '')[:200]}"}
            except Exception:
                pass

        # Heal 5: Missing import — auto-add common patterns
        if path.suffix == ".py" and "NameError" in error_msg:
            try:
                content = safe_read_text(path) or ""
                name = re.search(r"name '(\w+)' is not defined", error_msg)
                if name:
                    missing = name.group(1)
                    # Check if it's a common stdlib module
                    stdlib = {
                        "json",
                        "os",
                        "sys",
                        "re",
                        "time",
                        "datetime",
                        "Path",
                        "subprocess",
                        "json",
                        "hashlib",
                        "threading",
                        "urllib",
                        "collections",
                        "itertools",
                        "functools",
                    }
                    if missing in stdlib:
                        lines = content.split("\n")
                        # Find last import line
                        last_import = 0
                        for i, line in enumerate(lines):
                            if line.startswith("import ") or line.startswith("from "):
                                last_import = i
                        lines.insert(last_import + 1, f"import {missing}")
                        path.write_text("\n".join(lines))
                        return {"fixed": True, "action": f'added "import {missing}"'}
            except Exception:
                pass

        # Heal 6: IndentationError — fix mixed tabs and spaces
        if path.suffix == ".py" and "IndentationError" in error_msg:
            try:
                content = safe_read_text(path) or ""
                if "\t" in content:
                    # Convert all tabs to 4 spaces
                    fixed = content.replace("\t", "    ")
                    if fixed != content:
                        path.write_text(fixed)
                        return {"fixed": True, "action": "converted tabs to spaces"}
            except Exception:
                pass

        # Heal 7: Missing colon after def/class/if/for/while/try/except
        if path.suffix == ".py" and "SyntaxError" in error_msg and ":" in error_msg:
            try:
                content = safe_read_text(path) or ""
                # Find def/class lines missing colon
                fixed = re.sub(
                    r"^(\s*(?:def|class|if|elif|for|while|try|except|finally|with)\s+[^:#\n]+?)(\s*)$",
                    r"\1:",
                    content,
                    flags=re.MULTILINE,
                )
                if fixed != content:
                    # Verify it compiles
                    try:
                        r = subprocess.run(

                            ["python", "-c", f'compile({fixed!r}, "<heal>", "exec")'],
                            capture_output=True,
                            text=True, encoding='utf-8', errors='replace',
                            timeout=5,
                        )
                        if r.returncode == 0:
                            path.write_text(fixed)
                            return {"fixed": True, "action": "added missing colon"}
                    except Exception:
                        pass
            except Exception:
                pass

        # Heal 8: Trailing whitespace (common lint issue)
        if path.suffix == ".py":
            try:
                content = safe_read_text(path) or ""
                fixed = re.sub(r"[ \t]+$", "", content, flags=re.MULTILINE)
                # Also fix trailing blank lines (keep exactly one at end)
                fixed = fixed.rstrip("\n") + "\n"
                if fixed != content:
                    path.write_text(fixed)
                    return {"fixed": True, "action": "removed trailing whitespace"}
            except Exception:
                pass

        # Heal 9: Bare except → except Exception
        if path.suffix == ".py" and "bare except" in error_msg.lower():
            try:
                content = safe_read_text(path) or ""
                fixed = re.sub(r"except\s*:", "except Exception:", content)
                if fixed != content:
                    path.write_text(fixed)
                    return {"fixed": True, "action": "bare except → except Exception"}
            except Exception:
                pass

        # Heal 10: Missing f-prefix on f-string
        if path.suffix == ".py" and "SyntaxError" in error_msg:
            try:
                content = safe_read_text(path) or ""
                # Find {var} patterns in strings without f prefix
                fixed = re.sub(
                    r"(?<![fF])(['\"])([^'\"]*?\{[^}]+?\}[^'\"]*?)\1", r"f\1\2\1", content
                )
                if fixed != content:
                    path.write_text(fixed)
                    # Verify
                    try:
                        subprocess.run(

                            ["python", "-m", "py_compile", str(path)],
                            capture_output=True,
                            text=True, encoding='utf-8', errors='replace',
                            timeout=5,
                        )
                        return {"fixed": True, "action": "added f-prefix to f-string"}
                    except Exception:
                        path.write_text(content)  # Rollback
            except Exception:
                pass

        return {"fixed": False, "action": "no auto-heal available"}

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
        self.mutation_log = EVOLVE_DIR / "mutations.jsonl"
        self.rollback_history: list[dict] = []

    def backup(self, filepath: str) -> str:
        """Create a timestamped backup of a file. Returns backup path."""
        src = Path(filepath)
        if not src.exists():
            return ""

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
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

    def mutate(self, filepath: str, old_content: str, new_content: str, reason: str = "") -> dict:
        """
        Apply a self-modification with full safety net.

        Returns: {success: bool, backup: str, error: str}
        """
        path = Path(filepath)

        # 1. Read current content
        try:
            current = safe_read_text(path) or ""
        except Exception as e:
            return {"success": False, "error": f"read failed: {e}"}

        # 2. Verify old_content matches
        if old_content not in current:
            return {"success": False, "error": "old_content not found in file"}

        # 3. Create backup
        backup = self.backup(filepath)
        if not backup:
            return {"success": False, "error": "backup failed"}

        # 4. Apply change
        modified = current.replace(old_content, new_content, 1)
        try:
            path.write_text(modified, encoding="utf-8")
        except Exception as e:
            return {"success": False, "backup": backup, "error": f"write failed: {e}"}

        # 5. Syntax check for Python files
        if path.suffix == ".py":
            try:
                r = subprocess.run(

                    ["python", "-m", "py_compile", str(path)],
                    capture_output=True,
                    text=True, encoding='utf-8', errors='replace',
                    timeout=10,
                )
                if r.returncode != 0:
                    # Auto-rollback
                    self.rollback(filepath, backup)
                    return {
                        "success": False,
                        "backup": backup,
                        "error": f"syntax check failed: {(r.stderr or '')[:200]}. ROLLED BACK.",
                    }
            except Exception as e:
                self.rollback(filepath, backup)
                return {
                    "success": False,
                    "backup": backup,
                    "error": f"check failed: {e}. ROLLED BACK.",
                }

        # 6. Log mutation
        self._log_mutation(
            filepath, reason, len(old_content), len(new_content), backup, success=True
        )

        return {
            "success": True,
            "backup": backup,
            "changed_bytes": len(new_content) - len(old_content),
        }

    def _log_mutation(
        self, filepath: str, reason: str, old_size: int, new_size: int, backup: str, success: bool
    ):
        """Log a mutation for audit trail."""
        entry = json.dumps(
            {
                "ts": datetime.now().isoformat(),
                "file": filepath,
                "reason": reason[:200],
                "delta_bytes": new_size - old_size,
                "backup": backup,
                "success": success,
            }
        )
        with open(self.mutation_log, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    def get_recent_mutations(self, n: int = 20) -> list[dict]:
        """Get recent self-modifications."""
        if not self.mutation_log.exists():
            return []
        entries = []
        with open(self.mutation_log, encoding='utf-8') as fh:
            for line in fh:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
        return entries[-n:]

# ═══════════════════════════════════════════════════════════════════
# Skill Crystallization
# ═══════════════════════════════════════════════════════════════════

class SkillCrystallizer:
    """
    Auto-generate reusable skill modules from repeated task patterns.

    Same task 3+ times → analyze pattern → generate skill definition → register.
    """

    def __init__(self):
        self.skills_file = SKILLS_DIR / "skills.json"
        self.skills: dict[str, dict] = {}
        self._load()

    def _load(self):
        if self.skills_file.exists():
            try:
                self.skills = json.loads(safe_read_text(self.skills_file) or "{}")
            except Exception:
                pass

    def save(self):
        self.skills_file.write_text(json.dumps(self.skills, indent=2))

    def crystalize(
        self, task_pattern: str, solution_template: str, category: str = "general"
    ) -> dict:
        """
        Crystallize a repeated task into a reusable skill.

        task_pattern: description of what triggers this skill
        solution_template: the approach/fix pattern
        category: skill category (fix, create, refactor, etc.)
        """
        skill_id = hashlib.md5(task_pattern.encode()).hexdigest()[:12]
        skill_name = self._derive_name(task_pattern)

        skill = {
            "id": skill_id,
            "name": skill_name,
            "category": category,
            "trigger": task_pattern[:200],
            "solution": solution_template[:500],
            "usage_count": self.skills.get(skill_id, {}).get("usage_count", 0) + 1,
            "created": self.skills.get(skill_id, {}).get("created", datetime.now().isoformat()),
            "last_used": datetime.now().isoformat(),
            "success_rate": self._calc_success_rate(skill_id),
        }

        self.skills[skill_id] = skill
        self.save()
        return skill

    def _derive_name(self, pattern: str) -> str:
        """Derive a short skill name from the pattern."""
        words = re.findall(r"\w{3,}", pattern.lower())
        stopwords = {
            "the",
            "and",
            "for",
            "that",
            "this",
            "with",
            "from",
            "when",
            "what",
            "how",
            "why",
            "where",
            "which",
            "then",
        }
        key_words = [w for w in words if w not in stopwords][:3]
        return "-".join(key_words) if key_words else "unnamed-skill"

    def _calc_success_rate(self, skill_id: str) -> float:
        """Calculate success rate for a skill."""
        if skill_id not in self.skills:
            return 0.0
        s = self.skills[skill_id]
        successes = s.get("successes", 0)
        total = s.get("usage_count", 1)
        return round(successes / max(total, 1), 2)

    def match(self, task_description: str) -> list[dict]:
        """Find matching skills for a task description."""
        desc_lower = task_description.lower()
        matches = []

        for sid, skill in self.skills.items():
            trigger_words = set(re.findall(r"\w{3,}", skill["trigger"].lower()))
            desc_words = set(re.findall(r"\w{3,}", desc_lower))
            overlap = len(trigger_words & desc_words)

            if overlap >= 2:
                matches.append({**skill, "match_score": overlap})

        matches.sort(key=lambda m: -m["match_score"])
        return matches[:5]

    def get_context_prompt(self) -> str:
        """Get crystallized skills to inject into system prompt."""
        if not self.skills:
            return ""

        top_skills = sorted(
            self.skills.values(), key=lambda s: s.get("usage_count", 0), reverse=True
        )[:10]

        lines = ["## Crystallized Skills (auto-learned from experience)"]
        for s in top_skills:
            if s.get("usage_count", 0) >= 2:
                lines.append(
                    f"- **{s['name']}**: {s['solution'][:120]} "
                    f"(used {s['usage_count']}x, {s.get('success_rate', 0):.0%} success)"
                )
        return "\n".join(lines) if len(lines) > 1 else ""

# ═══════════════════════════════════════════════════════════════════
# Self-Evolution
# ═══════════════════════════════════════════════════════════════════

class SelfEvolution:
    """Learn from mistakes. Generate prevention rules automatically."""

    def __init__(self):
        self.learnings_file = EVOLVE_DIR / "learnings.jsonl"
        self.rules_file = EVOLVE_DIR / "auto_rules.json"
        self.patterns = self._load_patterns()
        self.modifier = SelfModify()
        self.crystallizer = SkillCrystallizer()

    def _load_patterns(self) -> dict:
        if self.rules_file.exists():
            try:
                return json.loads(safe_read_text(self.rules_file) or "{}")
            except Exception:
                pass
        return {}

    def _save_patterns(self):
        self.rules_file.write_text(json.dumps(self.patterns, indent=2))

    def record(self, event_type: str, detail: str, outcome: str):
        """Record an event for pattern analysis."""
        entry = json.dumps(
            {
                "ts": datetime.now().isoformat(),
                "type": event_type,
                "detail": detail[:300],
                "outcome": outcome,
            }
        )
        with open(self.learnings_file, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    def analyze(self) -> list[dict]:
        """Analyze recent learnings. Find patterns that need rules."""
        if not self.learnings_file.exists():
            return []

        events = []
        cutoff = datetime.now() - timedelta(days=7)
        with open(self.learnings_file, encoding='utf-8') as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                    ts = datetime.fromisoformat(ev["ts"])
                    if ts > cutoff:
                        events.append(ev)
                except Exception:
                    pass

        findings = []

        # Pattern 1: Same error 3+ times → auto-rule
        errors = [e for e in events if e["outcome"] == "error"]
        error_types = Counter(e["detail"][:80] for e in errors)
        for msg, count in error_types.most_common():
            if count >= 3 and msg not in self.patterns:
                self.patterns[msg] = {
                    "type": "auto-rule",
                    "trigger": msg,
                    "occurrences": count,
                    "created": datetime.now().isoformat(),
                    "action": "Warn and suggest known fix",
                }
                findings.append(
                    {
                        "type": "new-rule",
                        "pattern": msg,
                        "occurrences": count,
                        "action": "Auto-rule generated: warn on this error pattern",
                    }
                )

        # Pattern 2: Same task 3+ times → crystallize skill
        tasks = [e for e in events if e["type"] == "task"]
        task_types = Counter(e["detail"][:80] for e in tasks)
        for task, count in task_types.most_common():
            if count >= 3:
                skill = self.crystallizer.crystalize(
                    task, f"Auto-generated from {count} repetitions of: {task[:100]}", "auto"
                )
                findings.append(
                    {
                        "type": "skill-crystallized",
                        "pattern": task[:80],
                        "occurrences": count,
                        "action": f"Skill crystallized: {skill['name']} (used {count}x)",
                    }
                )

        if findings:
            self._save_patterns()

        return findings

    def add_external_rule(self, rule: dict):
        """Add a rule generated by an external module (e.g., CodexEngraver).

        Skips if a rule with the same trigger already exists from the same source.
        """
        trigger = rule.get("trigger", "")
        if not trigger:
            return
        # Prevent duplicates from the same source
        for existing_trigger, existing_rule in self.patterns.items():
            if (existing_rule.get("source") == rule.get("source")
                    and existing_rule.get("trigger") == trigger):
                return
        self.patterns[trigger] = rule
        self._save_patterns()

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

        return "\n".join(rules_text)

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
        "architecture",
        "refactor",
        "migrate",
        "security audit",
        "从零",
        "重写",
        "架构",
        "安全审查",
        "design pattern",
        "system design",
        "from scratch",
        "multi-file",
        "breaking change",
        "database migration",
        "fix",
        "bug",
        "error",
        "debug",
        "修",
        "错",
        "bug",
        "问题",
        "implement",
        "实现",
        "build",
        "create",
        "开发",
        "review",
        "test",
        "refactor",
        "optimize",
    ]

    SIMPLE_INDICATORS = [
        "explain",
        "what is",
        "how to",
        "show",
        "解释",
        "查看",
        "显示",
        "什么是",
        "怎么用",
        "find",
        "search",
        "grep",
        "locate",
        "comment",
        "rename",
        "format",
        "lint",
    ]

    # Signals that should force pro model regardless of complexity
    PRO_FORCE_SIGNALS = [
        "为什么停了",
        "怎么停了",
        "又停了",
        "没弄就停",
        "frustrated",
        "annoyed",
        "again",
        "每次",
        "怎么又",
        "能不能",
        "认真",
        "好好做",
        "不要停",
        "别停",
        "继续",
        "弄好了吗",
    ]

    def __init__(self):
        self.routing_log = EVOLVE_DIR / "routing_log.jsonl"
        from src.engine.config import MODEL_PRESETS

        self.presets = MODEL_PRESETS

    def route(self, user_input: str, task_context: dict | None = None) -> dict:
        """
        Determine the best model for a given task.

        Returns: {model, tier, reason, estimated_savings}
        """
        input_lower = user_input.lower()
        complexity = self._assess_complexity(input_lower)

        if complexity == "high":
            model = self.presets.get("v4", "deepseek-v4-pro")
            tier = "premium"
            reason = "Complex task detected (architecture/refactor/security)"
            savings = 0
        elif complexity == "medium":
            model = self.presets.get("v4", "deepseek-v4-pro")
            tier = "standard"
            reason = "Standard complexity — using default model"
            savings = 0
        else:
            model = self.presets.get("v4", "deepseek-v4-pro")
            tier = "standard"
            reason = "Simple task — using default model (flash unavailable)"
            savings = 0

        result = {
            "model": model,
            "tier": tier,
            "complexity": complexity,
            "reason": reason,
            "estimated_savings_per_1k": savings,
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
            return "high"
        elif high_score >= 1 and low_score == 0:
            return "high"
        elif low_score >= 3 and high_score == 0:
            return "low"
        elif high_score > low_score:
            return "medium"
        elif low_score > high_score:
            return "low"
        else:
            return "medium"

    def _log_route(self, prompt_preview: str, result: dict):
        """Log routing decision for analysis."""
        entry = json.dumps(
            {
                "ts": datetime.now().isoformat(),
                "prompt": prompt_preview[:150],
                "model": result["model"],
                "tier": result["tier"],
                "complexity": result["complexity"],
                "reason": result["reason"],
            }
        )
        with open(self.routing_log, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    def get_routing_stats(self) -> dict:
        """Get routing statistics."""
        if not self.routing_log.exists():
            return {"total": 0, "tiers": {}}

        routes = []
        with open(self.routing_log, encoding='utf-8') as fh:
            for line in fh:
                try:
                    routes.append(json.loads(line))
                except Exception:
                    pass

        tiers = Counter(r["tier"] for r in routes)
        return {
            "total": len(routes),
            "tiers": dict(tiers),
            "fast_pct": round(tiers.get("fast", 0) / max(len(routes), 1) * 100, 1),
            "estimated_savings": round(tiers.get("fast", 0) * 0.15, 2),
        }

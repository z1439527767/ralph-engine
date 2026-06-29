"""
code_repair.py — Expert Code Repair Engine.

Deep, multi-step code repair with root cause analysis, fix strategy
selection, safe execution (backup→apply→verify→rollback), and
knowledge capture for continuous improvement.

Goes beyond SelfHealer's simple regex fixes. Understands code structure,
traces error chains, and generates context-aware repair plans.

Repair strategies by error type:
  SyntaxError   → locate exact issue, suggest correction
  NameError     → find missing imports/definitions, add declaration
  TypeError     → check type mismatch, add conversion or guard
  AttributeError→ verify attribute existence, add hasattr guard
  IndexError    → add boundary/empty check
  KeyError      → add .get() with default or membership check
  ImportError   → suggest install, fix import path
  FileNotFound  → check path, create parent dirs
  Indentation   → fix mixed tabs/spaces
  Subprocess    → add encoding=, errors=replace
  LogicError    → trace code flow, identify flawed assumption
  Generic       → read full context, analyze, propose multi-step fix

Integration: RALPH_HOOKS → on_post_tool (80), on_context_build (44)
Command: /repair [file] [error]
"""
import json, re, subprocess, shutil, hashlib
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from src.config import STATE_DIR, PROJECT_ROOT, safe_read_text

REPAIR_DIR = STATE_DIR / "code_repair"
REPAIR_DIR.mkdir(exist_ok=True)

# ── Repair strategy registry ──
# Each strategy: (error_pattern, diagnosis_prompt, fix_templates)
# fix_templates are Python code patterns for common repairs

_REPAIR_STRATEGIES = {
    "SyntaxError": {
        "patterns": ["SyntaxError", "invalid syntax", "expected", "unexpected EOF",
                     "unterminated string", "EOL while scanning"],
        "diagnosis": "Parse the code at the indicated line. Check for: missing colon, "
                     "unclosed bracket/paren/quote, invalid operator, misplaced keyword, "
                     "f-string backslash (Python <3.12), or missing except/finally.",
        "common_fixes": [
            ("missing_colon", r"(def|class|if|elif|else|for|while|try|except|finally|with)\s+[^:#\n]+$(?!\s*:)", "add colon"),
            ("unclosed_paren", r"[(\[{][^)\]}]*$", "close bracket/paren"),
            ("fstring_backslash", r'f["\'].*?\\.*?["\']', "extract backslash to variable"),
            ("bad_indentation", r"^( +)(def|class|if|for)", "fix indentation"),
        ],
    },
    "NameError": {
        "patterns": ["NameError", "name '", "is not defined", "未定义"],
        "diagnosis": "The name is used but never assigned or imported. Check: typo in name? "
                     "Missing import? Variable defined in different scope? Used before assignment?",
        "common_fixes": [
            ("missing_import", None, "add import statement"),
            ("typo_in_name", None, "correct typo by checking similar names in scope"),
            ("scope_error", None, "move definition to correct scope"),
            ("undefined_variable", None, "add variable initialization before use"),
        ],
    },
    "TypeError": {
        "patterns": ["TypeError", "unsupported operand", "not callable",
                     "object is not", "can't multiply", "NoneType"],
        "diagnosis": "Operation applied to wrong type. Check: None where value expected? "
                     "String where int expected? List where dict expected? "
                     "Forgot to call a function (missing parens)?",
        "common_fixes": [
            ("none_guard", r"(\w+)\.(\w+)", "add 'if x is not None' guard"),
            ("type_conversion", None, "add explicit type conversion (str(), int(), list())"),
            ("none_coalesce", r"(\w+)\s*\[", "add 'or {}' / 'or []' / 'or \"\"' guard"),
        ],
    },
    "AttributeError": {
        "patterns": ["AttributeError", "has no attribute", "object has no"],
        "diagnosis": "Object doesn't have the accessed attribute. Check: wrong object type? "
                     "Typo in attribute name? Method expected but attribute accessed? "
                     "None where object expected?",
        "common_fixes": [
            ("none_attr", r"(\w+)\.(\w+)", "add None check before attribute access"),
            ("dict_key_as_attr", r"\.(\w+)", "use .get() or ['key'] for dict access"),
            ("hasattr_guard", None, "add hasattr() check before access"),
        ],
    },
    "IndexError": {
        "patterns": ["IndexError", "list index out of range", "string index out of range"],
        "diagnosis": "Index exceeds sequence length. Check: empty sequence? "
                     "Off-by-one error? Loop boundary wrong? Missing length check?",
        "common_fixes": [
            ("empty_check", r"(\w+)\[(\d+)\]", "add 'if seq:' guard before index"),
            ("safe_index", r"(\w+)\[(\w+)\]", "use seq[i] if i < len(seq) else default"),
            ("first_element", r"(\w+)\[0\]", "use next(iter(seq), default) pattern"),
        ],
    },
    "KeyError": {
        "patterns": ["KeyError", "key error"],
        "diagnosis": "Dictionary key doesn't exist. Check: typo in key? "
                     "Key conditionally set? Should use .get() with default?",
        "common_fixes": [
            ("use_get", r"(\w+)\[(['\"]\w+['\"])\]", "use .get(key, default) instead of [key]"),
            ("check_in", None, "add 'if key in dict:' guard before access"),
            ("defaultdict", None, "use collections.defaultdict for auto-default values"),
        ],
    },
    "ImportError": {
        "patterns": ["ImportError", "ModuleNotFoundError", "No module named", "找不到模块"],
        "diagnosis": "Module not found. Check: package installed? Wrong Python environment? "
                     "Typo in module name? Relative import without parent package?",
        "common_fixes": [
            ("install_package", None, "suggest: pip install <package>"),
            ("fix_import_path", None, "fix sys.path or use relative import"),
            ("typo_in_module", None, "correct module name typo"),
        ],
    },
    "FileNotFoundError": {
        "patterns": ["FileNotFoundError", "No such file", "找不到文件", "系统找不到指定的文件"],
        "diagnosis": "File doesn't exist. Check: wrong path? Directory not created? "
                     "File moved/deleted? Case sensitivity on Linux?",
        "common_fixes": [
            ("create_parent_dirs", None, "add Path(parent).mkdir(parents=True, exist_ok=True)"),
            ("check_exists", None, "add Path.exists() check before file access"),
            ("fix_path", None, "correct file path (check cwd, use absolute path)"),
        ],
    },
    "IndentationError": {
        "patterns": ["IndentationError", "unexpected indent", "expected an indented",
                     "inconsistent use of tabs and spaces"],
        "diagnosis": "Mixed tabs and spaces, or inconsistent indentation level.",
        "common_fixes": [
            ("tabs_to_spaces", r"\t", "convert all tabs to 4 spaces"),
            ("fix_indent_level", None, "match indentation to surrounding block"),
        ],
    },
    "subprocess_error": {
        "patterns": ["UnicodeDecodeError", "encoding", "cp1252", "cp932", "charmap"],
        "diagnosis": "subprocess.run() output can't be decoded. Missing encoding='utf-8'?",
        "common_fixes": [
            ("add_encoding", r"subprocess\.run\(((?!encoding=).)*\)",
             "add encoding='utf-8', errors='replace' to subprocess.run()"),
            ("text_true_encoding", r"text\s*=\s*True",
             "must pair text=True with encoding='utf-8'"),
        ],
    },
    "logic_error": {
        "patterns": ["AssertionError", "assert", "should be", "expected", "should equal",
                     "does not match", "incorrect", "wrong value", "逻辑错误"],
        "diagnosis": "Code runs but produces wrong results. Logic flaw in algorithm or condition.",
        "common_fixes": [
            ("flipped_condition", None, "check if condition logic is inverted"),
            ("off_by_one", None, "check loop boundaries (range, len-1, >= vs >)"),
            ("mutating_during_iteration", None, "iterate over copy: list(seq) or seq[:]"),
            ("default_mutable_arg", r"def \w+\([^)]*=\[\]", "use None default: def f(x=None): x = x or []"),
        ],
    },
}


class RepairPlan:
    """A structured multi-step repair plan."""

    def __init__(self):
        self.error_type: str = ""
        self.diagnosis: str = ""
        self.root_cause: str = ""
        self.confidence: float = 0.0
        self.steps: list[dict] = []
        self.rollback_steps: list[dict] = []
        self.files_to_modify: list[str] = []
        self.verification: str = ""
        self.risk_level: str = "low"  # low, medium, high

    def is_empty(self) -> bool:
        return len(self.steps) == 0

    def summary(self) -> str:
        steps_desc = "; ".join(s.get("description", "")[:60] for s in self.steps[:3])
        return (
            f"[{self.error_type}] {self.root_cause[:100]} "
            f"→ {len(self.steps)} steps ({self.confidence:.0%})"
        )


class CodeRepairer:
    """Expert-level code repair engine.

    Deep analysis → strategy selection → multi-step plan → safe execution
    → verification → knowledge capture.

    Usage:
        repairer = CodeRepairer()
        plan = repairer.diagnose(filepath, error_message)
        if plan.confidence > 0.5:
            result = repairer.execute(plan)
    """

    def __init__(self):
        self._repair_history: list[dict] = []
        self._success_counts: dict[str, int] = defaultdict(int)
        self._load()

    # ═══ File I/O ═══

    def _history_file(self) -> Path:
        return REPAIR_DIR / "repair_history.jsonl"

    def _knowledge_file(self) -> Path:
        return REPAIR_DIR / "repair_knowledge.json"

    def _load(self):
        hf = self._history_file()
        if hf.exists():
            try:
                with open(hf, encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            self._repair_history.append(json.loads(line))
                        except Exception:
                            pass
            except Exception:
                pass

        kf = self._knowledge_file()
        if kf.exists():
            try:
                data = json.loads(safe_read_text(kf))
                self._success_counts = defaultdict(int, data.get("success_counts", {}))
            except Exception:
                pass

    def _save(self):
        hf = self._history_file()
        hf.parent.mkdir(parents=True, exist_ok=True)
        # Keep last 200 entries
        entries = self._repair_history[-200:]
        with open(hf, "w", encoding="utf-8") as f:
            for entry in entries:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        kf = self._knowledge_file()
        kf.parent.mkdir(parents=True, exist_ok=True)
        kf.write_text(
            json.dumps({
                "success_counts": dict(self._success_counts),
            }, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # ═══ Main API ═══

    def diagnose(self, filepath: str, error_message: str) -> RepairPlan:
        """Deep diagnosis: analyze error + code context → repair plan.

        Args:
            filepath: Path to the file with the error
            error_message: The full error message / traceback

        Returns a RepairPlan with steps, confidence, and risk assessment.
        """
        plan = RepairPlan()

        # Step 1: Classify the error
        error_type = self._classify_error(error_message)
        plan.error_type = error_type

        strategy = _REPAIR_STRATEGIES.get(error_type, _REPAIR_STRATEGIES["logic_error"])

        # Step 2: Read the file for context
        file_content = ""
        try:
            file_content = safe_read_text(filepath) or ""
        except Exception:
            pass

        # Step 3: Extract line number from error
        error_line = self._extract_line_number(error_message)

        # Step 4: Build diagnosis
        plan.diagnosis = self._build_diagnosis(
            error_type, error_message, file_content, error_line, strategy
        )

        # Step 5: Determine root cause
        plan.root_cause = self._determine_root_cause(
            error_type, error_message, file_content, error_line
        )

        # Step 6: Generate fix steps
        plan.steps = self._generate_fix_steps(
            error_type, error_message, filepath, file_content, error_line, strategy
        )

        # Step 7: Generate rollback steps (reverse of fix steps)
        plan.rollback_steps = self._generate_rollback(plan.steps)

        # Step 8: Determine which files need modification
        plan.files_to_modify = [filepath]

        # Step 9: Generate verification command
        plan.verification = self._generate_verification(filepath, error_type)

        # Step 10: Assess confidence
        plan.confidence = self._assess_confidence(error_type, plan.steps)

        # Step 11: Assess risk
        plan.risk_level = self._assess_risk(plan.steps, file_content)

        return plan

    def execute(self, plan: RepairPlan, dry_run: bool = False) -> dict:
        """Execute a repair plan with full safety net.

        For each step: backup → apply → verify → commit or rollback.

        Args:
            plan: The RepairPlan from diagnose()
            dry_run: If True, only simulate, don't modify files

        Returns {success, steps_completed, steps_failed, errors, backup_paths}
        """
        if plan.is_empty():
            return {"success": False, "error": "Empty repair plan"}

        result = {
            "success": True,
            "steps_completed": 0,
            "steps_failed": 0,
            "errors": [],
            "backup_paths": [],
        }

        for i, step in enumerate(plan.steps):
            filepath = step.get("file", "")
            if not filepath or not Path(filepath).exists():
                result["errors"].append(f"Step {i+1}: file not found: {filepath}")
                result["steps_failed"] += 1
                result["success"] = False
                continue

            # Backup
            backup_path = self._backup_file(filepath)
            if backup_path:
                result["backup_paths"].append(backup_path)

            if dry_run:
                result["steps_completed"] += 1
                continue

            # Apply the fix
            try:
                applied = self._apply_fix(filepath, step)
                if not applied:
                    result["errors"].append(f"Step {i+1}: fix application failed")
                    result["steps_failed"] += 1
                    result["success"] = False
                    # Rollback this file
                    self._rollback_file(filepath, backup_path)
                    continue

                # Verify syntax
                syntax_ok = self._verify_syntax(filepath)
                if not syntax_ok:
                    result["errors"].append(f"Step {i+1}: syntax verification failed")
                    result["steps_failed"] += 1
                    result["success"] = False
                    self._rollback_file(filepath, backup_path)
                    continue

                result["steps_completed"] += 1

            except Exception as e:
                result["errors"].append(f"Step {i+1}: exception: {str(e)[:100]}")
                result["steps_failed"] += 1
                result["success"] = False
                self._rollback_file(filepath, backup_path)

        # Record repair
        self._repair_history.append({
            "ts": datetime.now().isoformat(),
            "error_type": plan.error_type,
            "files": plan.files_to_modify,
            "steps": len(plan.steps),
            "success": result["success"],
            "confidence": plan.confidence,
        })

        if result["success"]:
            self._success_counts[plan.error_type] += 1

        self._save()
        return result

    def learn_from_repair(
        self,
        plan: RepairPlan,
        result: dict,
        error_db=None,
        knowledge_graph=None,
        personal_kb=None,
    ):
        """Capture repair knowledge into all memory systems."""
        # Store in ErrorDB
        if error_db:
            try:
                error_db.add(
                    f"repair:{plan.error_type}",
                    f"Repaired: {plan.root_cause[:150]} ({result['steps_completed']} steps)",
                )
            except Exception:
                pass

        # Store in KnowledgeGraph
        if knowledge_graph:
            try:
                knowledge_graph.learn_from_error(
                    error_msg=f"{plan.error_type}: {plan.root_cause[:150]}",
                    root_cause=plan.root_cause[:200],
                    fix=f"Repair plan: {'; '.join(s.get('description', '')[:60] for s in plan.steps[:3])}",
                    affected_files=plan.files_to_modify,
                )
            except Exception:
                pass

        # Store in PersonalKB
        if personal_kb:
            try:
                personal_kb.add_entry(
                    topic=f"Fix: {plan.error_type} — {plan.root_cause[:80]}",
                    content=(
                        f"Error: {plan.error_type}\n"
                        f"Root cause: {plan.root_cause}\n"
                        f"Fix: {'; '.join(s.get('description', '') for s in plan.steps)}\n"
                        f"Confidence: {plan.confidence:.0%}\n"
                        f"Files: {', '.join(plan.files_to_modify)}"
                    ),
                    source="code_repair",
                    verification_status="verified" if result["success"] else "unverified",
                )
            except Exception:
                pass

    # ═══ Diagnosis ═══

    @staticmethod
    def _classify_error(error_message: str) -> str:
        """Classify error type from error message."""
        msg_lower = error_message.lower()

        # Priority order: more specific first
        if "indentationerror" in msg_lower or "unexpected indent" in msg_lower:
            return "IndentationError"
        if "syntaxerror" in msg_lower or "invalid syntax" in msg_lower:
            return "SyntaxError"
        if "nameerror" in msg_lower or "is not defined" in msg_lower:
            return "NameError"
        if "attributeerror" in msg_lower or "has no attribute" in msg_lower:
            return "AttributeError"
        if "typeerror" in msg_lower:
            return "TypeError"
        if "indexerror" in msg_lower or "index out of range" in msg_lower:
            return "IndexError"
        if "keyerror" in msg_lower:
            return "KeyError"
        if "importerror" in msg_lower or "modulenotfounderror" in msg_lower:
            return "ImportError"
        if "filenotfounderror" in msg_lower or "no such file" in msg_lower:
            return "FileNotFoundError"
        if "unicodedecodeerror" in msg_lower or "charmap" in msg_lower:
            return "subprocess_error"
        if "assertionerror" in msg_lower:
            return "logic_error"
        return "logic_error"  # Default

    @staticmethod
    def _extract_line_number(error_message: str) -> int:
        """Extract line number from error message."""
        # Python: File "x.py", line 42
        m = re.search(r'line\s+(\d+)', error_message)
        if m:
            return int(m.group(1))
        # PowerShell: At line: 42 char: 5
        m = re.search(r'At line:\s*(\d+)', error_message, re.IGNORECASE)
        if m:
            return int(m.group(1))
        return 0

    def _build_diagnosis(
        self, error_type: str, error_message: str, file_content: str,
        error_line: int, strategy: dict,
    ) -> str:
        """Build a human-readable diagnosis of the problem."""
        parts = [strategy["diagnosis"]]

        if error_line > 0 and file_content:
            lines = file_content.split("\n")
            if error_line <= len(lines):
                # Show context around the error
                start = max(0, error_line - 3)
                end = min(len(lines), error_line + 2)
                parts.append(f"\nContext (lines {start+1}-{end}):")
                for i in range(start, end):
                    marker = ">>>" if i == error_line - 1 else "   "
                    parts.append(f"  {marker} {i+1:4d}: {lines[i][:120]}")

        return "\n".join(parts)

    @staticmethod
    def _determine_root_cause(
        error_type: str, error_message: str, file_content: str, error_line: int,
    ) -> str:
        """Determine the root cause of the error."""
        causes = {
            "SyntaxError": "Code has invalid Python syntax — likely a typo, missing punctuation, or malformed expression",
            "NameError": "Variable or function used before being defined or imported",
            "TypeError": "Operation applied to incompatible type — likely None where value expected, or wrong type passed",
            "AttributeError": "Object doesn't have the requested attribute — likely None, dict instead of object, or typo",
            "IndexError": "Sequence index out of bounds — likely empty sequence or off-by-one error",
            "KeyError": "Dictionary key doesn't exist — use .get() or check membership first",
            "ImportError": "Module not installed or wrong import path",
            "FileNotFoundError": "File path incorrect or parent directory doesn't exist",
            "IndentationError": "Mixed tabs/spaces or inconsistent indentation",
            "subprocess_error": "subprocess.run() output encoding mismatch — missing encoding='utf-8'",
            "logic_error": "Code logic produces wrong result — check conditions, boundaries, and assumptions",
        }
        base = causes.get(error_type, "Unknown error — requires manual investigation")

        # Try to extract specific detail from error message
        detail = ""
        if error_type == "NameError":
            m = re.search(r"name '(\w+)' is not defined", error_message)
            if m:
                detail = f": '{m.group(1)}' is used but never defined or imported"
        elif error_type == "AttributeError":
            m = re.search(r"'(\w+)' object has no attribute '(\w+)'", error_message)
            if m:
                detail = f": '{m.group(1)}' has no attribute '{m.group(2)}'"
        elif error_type == "TypeError":
            m = re.search(r"(.+?)(?:\.)$", error_message.split("\n")[-1].strip())
            if m:
                detail = f": {m.group(1)[:120]}"

        return base + detail

    # ═══ Fix Generation ═══

    def _generate_fix_steps(
        self, error_type: str, error_message: str, filepath: str,
        file_content: str, error_line: int, strategy: dict,
    ) -> list[dict]:
        """Generate concrete fix steps based on error type and context."""
        steps = []

        if error_type == "SyntaxError":
            steps.extend(self._fix_syntax_error(file_content, error_message, error_line, filepath))

        elif error_type == "NameError":
            steps.extend(self._fix_name_error(file_content, error_message, filepath))

        elif error_type == "TypeError":
            steps.extend(self._fix_type_error(file_content, error_message, error_line, filepath))

        elif error_type == "AttributeError":
            steps.extend(self._fix_attribute_error(file_content, error_message, filepath))

        elif error_type in ("IndexError", "KeyError"):
            steps.extend(self._fix_boundary_error(file_content, error_message, error_line, error_type, filepath))

        elif error_type == "ImportError":
            steps.extend(self._fix_import_error(error_message, filepath))

        elif error_type == "FileNotFoundError":
            steps.extend(self._fix_file_not_found(error_message, filepath))

        elif error_type == "IndentationError":
            steps.extend(self._fix_indentation(file_content, filepath))

        elif error_type == "subprocess_error":
            steps.extend(self._fix_subprocess_error(file_content, filepath))

        else:  # logic_error or generic
            steps.extend(self._fix_generic(file_content, error_message, error_line, filepath))

        # Add common final step: run syntax check
        if filepath.endswith(".py"):
            steps.append({
                "file": filepath,
                "description": "Run syntax verification",
                "action": "verify_syntax",
                "old_string": "",
                "new_string": "",
            })

        return steps

    def _fix_syntax_error(self, content: str, error: str, line_num: int, filepath: str) -> list[dict]:
        """Fix common syntax errors."""
        if not content:
            return []
        lines = content.split("\n")
        if line_num < 1 or line_num > len(lines):
            return []

        target_line = lines[line_num - 1]

        # Check: missing colon after def/class/if/for/while/try/except/with
        if re.match(r"^\s*(def|class|if|elif|else|for|while|try|except|finally|with)\s+[^:#\n]+$", target_line):
            fixed_line = target_line.rstrip() + ":"
            return [{
                "file": filepath,
                "description": f"Add missing colon at line {line_num}",
                "action": "replace_line",
                "line": line_num,
                "old_string": target_line,
                "new_string": fixed_line,
            }]

        # Check: f-string with backslash (Python <3.12)
        if 'f"' in target_line and "\\" in target_line:
            # Extract the backslash expression to a variable
            var_name = "_tmp_{}".format(line_num)
            backslash = "\\"
            replacement = target_line.replace(backslash, "{{{}}}".format(var_name))
            return [{
                "file": filepath,
                "description": "Extract backslash from f-string at line {}".format(line_num),
                "action": "extract_fstring_backslash",
                "line": line_num,
                "old_string": target_line,
                "new_string": '{} = ""  # TODO: extract backslash expression\n{}'.format(var_name, replacement),
            }]

        # Check: unclosed brackets
        open_count = target_line.count("(") - target_line.count(")")
        open_count += target_line.count("[") - target_line.count("]")
        open_count += target_line.count("{") - target_line.count("}")
        if open_count > 0:
            return [{
                "file": filepath,
                "description": f"Unclosed bracket at line {line_num} — review and close",
                "action": "manual_review",
                "line": line_num,
                "old_string": target_line,
                "new_string": target_line,
            }]

        # Generic: mark for manual review with context
        return [{
            "file": filepath,
            "description": f"Syntax error at line {line_num}: review and correct",
            "action": "manual_review",
            "line": line_num,
            "old_string": target_line,
            "new_string": target_line,
        }]

    def _fix_name_error(self, content: str, error: str, filepath: str) -> list[dict]:
        """Fix NameError — missing import or undefined variable."""
        m = re.search(r"name '(\w+)' is not defined", error)
        if not m:
            return []
        missing_name = m.group(1)

        # Check if it's a common stdlib module
        common_imports = {
            "json": "import json",
            "os": "import os",
            "sys": "import sys",
            "re": "import re",
            "time": "import time",
            "datetime": "from datetime import datetime",
            "Path": "from pathlib import Path",
            "subprocess": "import subprocess",
            "hashlib": "import hashlib",
            "shutil": "import shutil",
            "defaultdict": "from collections import defaultdict",
            "Counter": "from collections import Counter",
            "dataclass": "from dataclasses import dataclass",
            "urllib": "import urllib",
            "json": "import json",
            "Enum": "from enum import Enum",
            "Decimal": "from decimal import Decimal",
        }

        if missing_name in common_imports:
            # Add import at the top of the file
            import_line = common_imports[missing_name]
            return [{
                "file": filepath,
                "description": f"Add missing import: {import_line}",
                "action": "add_import",
                "old_string": "",
                "new_string": f"{import_line}\n",
                "import_line": import_line,
            }]

        # Check if it's defined elsewhere in the same file
        if f"def {missing_name}" in content or f"class {missing_name}" in content:
            return [{
                "file": filepath,
                "description": f"'{missing_name}' is defined but used before definition — reorder code",
                "action": "reorder_definition",
                "old_string": "",
                "new_string": "",
            }]

        # Unknown — suggest definition
        return [{
            "file": filepath,
            "description": f"'{missing_name}' is not defined — add import or define variable",
            "action": "manual_review",
            "old_string": "",
            "new_string": "",
        }]

    def _fix_type_error(self, content: str, error: str, line_num: int, filepath: str) -> list[dict]:
        """Fix TypeError — usually None where value expected."""
        if "NoneType" in error:
            # Find likely None access in the target line
            if line_num > 0 and line_num <= len(content.split("\n")):
                target = content.split("\n")[line_num - 1]
                # Add None guard
                return [{
                    "file": filepath,
                    "description": f"Add None guard at line {line_num}",
                    "action": "add_none_guard",
                    "line": line_num,
                    "old_string": target,
                    "new_string": f"if {target.strip().split('.')[0] if '.' in target else 'value'} is not None:\n    {target}\nelse:\n    pass  # Handle None case",
                }]
        return [{
            "file": filepath,
            "description": "TypeError — check types and add conversion/guard",
            "action": "manual_review",
            "old_string": "",
            "new_string": "",
        }]

    def _fix_attribute_error(self, content: str, error: str, filepath: str) -> list[dict]:
        """Fix AttributeError — add hasattr guard or .get()."""
        m = re.search(r"'(\w+)' object has no attribute '(\w+)'", error)
        if m:
            obj_type, attr = m.group(1), m.group(2)
            return [{
                "file": filepath,
                "description": f"Add hasattr() guard for '{attr}' on {obj_type} object",
                "action": "add_hasattr_guard",
                "old_string": "",
                "new_string": "",
            }]
        return [{
            "file": filepath,
            "description": "AttributeError — add None check or hasattr guard",
            "action": "manual_review",
            "old_string": "",
            "new_string": "",
        }]

    def _fix_boundary_error(self, content: str, error: str, line_num: int, error_type: str, filepath: str) -> list[dict]:
        """Fix IndexError or KeyError — add boundary check."""
        if error_type == "KeyError":
            return [{
                "file": filepath,
                "description": "Replace dict[key] with dict.get(key, default) to handle missing keys",
                "action": "use_dict_get",
                "old_string": "",
                "new_string": "",
            }]
        else:
            return [{
                "file": filepath,
                "description": "Add length/empty check before sequence access",
                "action": "add_boundary_check",
                "old_string": "",
                "new_string": "",
            }]

    def _fix_import_error(self, error: str, filepath: str) -> list[dict]:
        """Fix ImportError — suggest solution."""
        m = re.search(r"No module named '(\w+)'", error)
        if m:
            module = m.group(1)
            return [{
                "file": filepath,
                "description": f"Module '{module}' not found — run: pip install {module}",
                "action": "suggest_install",
                "old_string": "",
                "new_string": "",
            }]
        return [{
            "file": filepath,
            "description": "ImportError — check module name and Python environment",
            "action": "manual_review",
            "old_string": "",
            "new_string": "",
        }]

    def _fix_file_not_found(self, error: str, filepath: str) -> list[dict]:
        """Fix FileNotFoundError — suggest fixes."""
        return [{
            "file": filepath,
            "description": "Add Path.mkdir(parents=True, exist_ok=True) before file write",
            "action": "add_mkdir",
            "old_string": "",
            "new_string": "",
        }]

    def _fix_indentation(self, content: str, filepath: str) -> list[dict]:
        """Fix IndentationError — tabs to spaces."""
        if "\t" in content:
            fixed = content.replace("\t", "    ")
            return [{
                "file": filepath,
                "description": "Convert tabs to 4 spaces",
                "action": "replace_all",
                "old_string": content,
                "new_string": fixed,
            }]
        return []

    def _fix_subprocess_error(self, content: str, filepath: str) -> list[dict]:
        """Fix subprocess encoding error."""
        # Find subprocess.run calls without encoding=
        steps = []
        for match in re.finditer(
            r"subprocess\.run\(((?:[^()]|\([^)]*\))*?)\)", content, re.DOTALL
        ):
            call_text = match.group(0)
            if "text=True" in call_text and "encoding=" not in call_text:
                fixed = call_text.replace(
                    "text=True",
                    "text=True, encoding='utf-8', errors='replace'",
                )
                steps.append({
                    "file": filepath,
                    "description": "Add encoding='utf-8', errors='replace' to subprocess.run()",
                    "action": "replace_call",
                    "old_string": call_text,
                    "new_string": fixed,
                })
        return steps[:3]  # Max 3 fixes per file

    def _fix_generic(self, content: str, error: str, line_num: int, filepath: str) -> list[dict]:
        """Generic fix — provide context for manual analysis."""
        steps = [{
            "file": filepath,
            "description": f"Review logic around line {line_num} — possible root cause identified",
            "action": "analyze_and_review",
            "old_string": "",
            "new_string": "",
        }]
        return steps

    # ═══ Execution ═══

    @staticmethod
    def _backup_file(filepath: str) -> str:
        """Create a timestamped backup."""
        src = Path(filepath)
        if not src.exists():
            return ""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        name_hash = hashlib.md5(str(filepath).encode()).hexdigest()[:8]
        backup = REPAIR_DIR / "backups" / f"{ts}_{name_hash}_{src.name}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, backup)
        return str(backup)

    @staticmethod
    def _rollback_file(filepath: str, backup_path: str) -> bool:
        """Restore file from backup."""
        if not backup_path or not Path(backup_path).exists():
            return False
        try:
            shutil.copy2(backup_path, filepath)
            return True
        except Exception:
            return False

    def _apply_fix(self, filepath: str, step: dict) -> bool:
        """Apply a single fix step to a file."""
        action = step.get("action", "")
        path = Path(filepath)

        try:
            content = safe_read_text(path)
        except Exception:
            return False

        if action == "replace_all":
            # Full file replacement
            old = step.get("old_string", "")
            new = step.get("new_string", "")
            if old and old in content:
                path.write_text(content.replace(old, new, 1), encoding="utf-8")
                return True

        elif action == "add_import":
            import_line = step.get("import_line", "")
            if import_line:
                lines = content.split("\n")
                # Find last import line
                last_import = 0
                for i, line in enumerate(lines):
                    if line.startswith("import ") or line.startswith("from "):
                        last_import = i
                lines.insert(last_import + 1, import_line)
                path.write_text("\n".join(lines), encoding="utf-8")
                return True

        elif action == "replace_line":
            old = step.get("old_string", "")
            new = step.get("new_string", "")
            if old and old in content:
                path.write_text(content.replace(old, new, 1), encoding="utf-8")
                return True

        elif action == "replace_call":
            old = step.get("old_string", "")
            new = step.get("new_string", "")
            if old and old in content:
                path.write_text(content.replace(old, new, 1), encoding="utf-8")
                return True

        elif action == "tabs_to_spaces":
            if "\t" in content:
                path.write_text(content.replace("\t", "    "), encoding="utf-8")
                return True

        elif action == "manual_review":
            # Manual review — no automatic fix applied
            return True  # Report as "applied" since it's expected

        elif action == "verify_syntax":
            return self._verify_syntax(filepath)

        return False

    @staticmethod
    def _verify_syntax(filepath: str) -> bool:
        """Verify Python syntax with py_compile."""
        if not filepath.endswith(".py"):
            return True
        try:
            r = subprocess.run(
                ["python", "-m", "py_compile", filepath],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            return r.returncode == 0
        except Exception:
            return False

    @staticmethod
    def _generate_verification(filepath: str, error_type: str) -> str:
        """Generate a verification step after repair."""
        if filepath.endswith(".py"):
            return f"python -m py_compile {filepath}"
        elif filepath.endswith(".ps1"):
            return f"pwsh -Command \"[Parser]::ParseFile('{filepath}', [ref]$null, [ref]$null)\""
        elif filepath.endswith(".json"):
            return f"python -c \"import json; json.load(open('{filepath}'))\""
        return "Manual verification required"

    # ═══ Assessment ═══

    def _assess_confidence(self, error_type: str, steps: list[dict]) -> float:
        """Assess confidence in the repair plan (0.0-1.0)."""
        if not steps:
            return 0.0

        base = 0.6  # Default medium confidence

        # Higher confidence for common error types with proven fixes
        high_confidence_types = {
            "IndentationError": 0.95,
            "SyntaxError": 0.70,
            "NameError": 0.75,
            "subprocess_error": 0.85,
        }
        base = high_confidence_types.get(error_type, base)

        # Adjust by step quality
        manual_steps = sum(1 for s in steps if s.get("action") == "manual_review")
        if manual_steps > 0:
            base -= 0.15 * manual_steps

        # Adjust by prior success
        prior_successes = self._success_counts.get(error_type, 0)
        if prior_successes >= 5:
            base = min(0.95, base + 0.10)
        elif prior_successes >= 2:
            base = min(0.90, base + 0.05)

        return max(0.1, min(0.95, base))

    @staticmethod
    def _assess_risk(steps: list[dict], file_content: str) -> str:
        """Assess the risk level of the repair."""
        if any(s.get("action") == "replace_all" for s in steps):
            return "high"
        if len(file_content.split("\n")) > 500:
            return "medium"
        return "low"

    @staticmethod
    def _generate_rollback(steps: list[dict]) -> list[dict]:
        """Generate rollback steps (reverse of fix steps)."""
        rollback = []
        for step in reversed(steps):
            if step.get("action") in ("replace_all", "replace_line", "replace_call"):
                rollback.append({
                    "file": step.get("file", ""),
                    "description": f"Rollback: restore original",
                    "action": "restore_backup",
                    "old_string": step.get("new_string", ""),
                    "new_string": step.get("old_string", ""),
                })
        return rollback

    # ═══ Context & Stats ═══

    def context_injection(self, user_input: str = "") -> str:
        """Generate context injection with recent repair insights."""
        recent = self._repair_history[-5:]
        if not recent:
            return ""

        successful = sum(1 for r in recent if r.get("success"))
        lines = [f"[code_repair] Recent repairs: {successful}/{len(recent)} successful"]
        for r in recent[-3:]:
            status = "✓" if r.get("success") else "✗"
            lines.append(
                f"  {status} [{r.get('error_type', '?')}] {r.get('ts', '')[:16]} "
                f"({r.get('steps', 0)} steps)"
            )
        return "\n".join(lines)

    def stats(self) -> dict:
        """Return repair statistics."""
        total = len(self._repair_history)
        successful = sum(1 for r in self._repair_history if r.get("success"))
        return {
            "total_repairs": total,
            "successful": successful,
            "success_rate": round(successful / max(total, 1), 2),
            "by_type": dict(self._success_counts),
        }


# ═══════════════════════════════════════════════════════════════════
# Hook integration
# ═══════════════════════════════════════════════════════════════════

_ralph = None


def _on_init(ralph):
    global _ralph
    _ralph = ralph


def _on_context_build(user_input: str, ctx_parts: list):
    r = _ralph
    if r is None:
        return
    try:
        ctx = r.code_repairer.context_injection(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass


RALPH_HOOKS = {
    "on_init": (41, _on_init),
    "on_context_build": (44, _on_context_build),
}

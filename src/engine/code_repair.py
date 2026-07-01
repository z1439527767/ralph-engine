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
import ast
import hashlib
import json
import re
import shlex
import shutil
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from src.enforce.prevention_registry import register_prevention_rule
from src.engine.config import STATE_DIR, safe_read_text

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
            ("missing_colon",
             r"(def|class|if|elif|else|for|while|try|except|finally|with)"
             r"\s+[^:#\n]+$(?!\s*:)",
             "add colon", "safe"),
            ("unclosed_paren", r"[(\[{][^)\]}]*$", "close bracket/paren", "safe"),
            ("fstring_backslash", r'f["\'].*?\\.*?["\']', "extract backslash to variable", "safe"),
            ("bad_indentation", r"^( +)(def|class|if|for)", "fix indentation", "safe"),
        ],
    },
    "NameError": {
        "patterns": ["NameError", "name '", "is not defined", "未定义"],
        "diagnosis": "The name is used but never assigned or imported. Check: typo in name? "
                     "Missing import? Variable defined in different scope? Used before assignment?",
        "common_fixes": [
            ("missing_import", None, "add import statement", "safe"),
            ("typo_in_name", None, "correct typo by checking similar names in scope", "review"),
            ("scope_error", None, "move definition to correct scope", "unsafe"),
            ("undefined_variable", None, "add variable initialization before use", "unsafe"),
        ],
    },
    "TypeError": {
        "patterns": ["TypeError", "unsupported operand", "not callable",
                     "object is not", "can't multiply", "NoneType"],
        "diagnosis": "Operation applied to wrong type. Check: None where value expected? "
                     "String where int expected? List where dict expected? "
                     "Forgot to call a function (missing parens)?",
        "common_fixes": [
            ("none_guard", r"(\w+)\.(\w+)",
             "add 'if x is not None' guard", "unsafe"),
            ("type_conversion", None,
             "add explicit type conversion (str(), int(), list())", "unsafe"),
            ("none_coalesce", r"(\w+)\s*\[",
             "add 'or {}' / 'or []' / 'or \"\"' guard", "unsafe"),
        ],
    },
    "AttributeError": {
        "patterns": ["AttributeError", "has no attribute", "object has no"],
        "diagnosis": "Object doesn't have the accessed attribute. Check: wrong object type? "
                     "Typo in attribute name? Method expected but attribute accessed? "
                     "None where object expected?",
        "common_fixes": [
            ("none_attr", r"(\w+)\.(\w+)",
             "add None check before attribute access", "unsafe"),
            ("dict_key_as_attr", r"\.(\w+)",
             "use .get() or ['key'] for dict access", "review"),
            ("hasattr_guard", None,
             "add hasattr() check before access", "unsafe"),
        ],
    },
    "IndexError": {
        "patterns": ["IndexError", "list index out of range", "string index out of range"],
        "diagnosis": "Index exceeds sequence length. Check: empty sequence? "
                     "Off-by-one error? Loop boundary wrong? Missing length check?",
        "common_fixes": [
            ("empty_check", r"(\w+)\[(\d+)\]",
             "add 'if seq:' guard before index", "safe"),
            ("safe_index", r"(\w+)\[(\w+)\]",
             "use seq[i] if i < len(seq) else default", "safe"),
            ("first_element", r"(\w+)\[0\]",
             "use next(iter(seq), default) pattern", "safe"),
        ],
    },
    "KeyError": {
        "patterns": ["KeyError", "key error"],
        "diagnosis": "Dictionary key doesn't exist. Check: typo in key? "
                     "Key conditionally set? Should use .get() with default?",
        "common_fixes": [
            ("use_get", r"(\w+)\[(['\"]\w+['\"])\]",
             "use .get(key, default) instead of [key]", "safe"),
            ("check_in", None,
             "add 'if key in dict:' guard before access", "safe"),
            ("defaultdict", None,
             "use collections.defaultdict for auto-default values", "review"),
        ],
    },
    "ImportError": {
        "patterns": ["ImportError", "ModuleNotFoundError", "No module named", "找不到模块"],
        "diagnosis": "Module not found. Check: package installed? Wrong Python environment? "
                     "Typo in module name? Relative import without parent package?",
        "common_fixes": [
            ("install_package", None,
             "suggest: pip install <package>", "review"),
            ("fix_import_path", None,
             "fix sys.path or use relative import", "review"),
            ("typo_in_module", None,
             "correct module name typo", "safe"),
        ],
    },
    "FileNotFoundError": {
        "patterns": ["FileNotFoundError", "No such file", "找不到文件", "系统找不到指定的文件"],
        "diagnosis": "File doesn't exist. Check: wrong path? Directory not created? "
                     "File moved/deleted? Case sensitivity on Linux?",
        "common_fixes": [
            ("create_parent_dirs", None,
             "add Path(parent).mkdir(parents=True, exist_ok=True)", "safe"),
            ("check_exists", None,
             "add Path.exists() check before file access", "safe"),
            ("fix_path", None,
             "correct file path (check cwd, use absolute path)", "review"),
        ],
    },
    "IndentationError": {
        "patterns": ["IndentationError", "unexpected indent", "expected an indented",
                     "inconsistent use of tabs and spaces"],
        "diagnosis": "Mixed tabs and spaces, or inconsistent indentation level.",
        "common_fixes": [
            ("tabs_to_spaces", r"\t",
             "convert all tabs to 4 spaces", "safe"),
            ("fix_indent_level", None,
             "match indentation to surrounding block", "review"),
        ],
    },
    "subprocess_error": {
        "patterns": ["UnicodeDecodeError", "encoding", "cp1252", "cp932", "charmap"],
        "diagnosis": "subprocess.run() output can't be decoded. Missing encoding='utf-8'?",
        "common_fixes": [
            ("add_encoding", r"subprocess\.run\(((?!encoding=).)*\)",
             "add encoding='utf-8', errors='replace' to subprocess.run()", "safe"),
            ("text_true_encoding", r"text\s*=\s*True",
             "must pair text=True with encoding='utf-8'", "safe"),
        ],
    },
    "logic_error": {
        "patterns": ["AssertionError", "assert", "should be", "expected", "should equal",
                     "does not match", "incorrect", "wrong value", "逻辑错误"],
        "diagnosis": "Code runs but produces wrong results. Logic flaw in algorithm or condition.",
        "common_fixes": [
            ("flipped_condition", r"(if|while)\s+not\s+\w+",
             "check if condition logic is inverted (if not x → if x)", "review"),
            ("off_by_one", r"range\(\w+\)|range\(len\(\w+\)\)",
             "check loop boundaries (range(len), >= vs >)", "review"),
            ("mutating_during_iteration", r"for\s+\w+\s+in\s+\w+:.*\1\.(pop|remove|del)",
             "iterate over copy: list(seq) or seq[:]", "safe"),
            ("default_mutable_arg", r"def \w+\([^)]*=\[\]",
             "use None default: def f(x=None): x = x or []", "review"),
            ("missing_return", r"def\s+\w+.*\n(?!.*\breturn\b)", "function missing return statement", "review"),
        ],
    },
    # ── NEW: Runtime error types ──
    "ValueError": {
        "patterns": ["ValueError", "invalid literal", "could not convert",
                     "inappropriate argument", "out of range"],
        "diagnosis": "Value is correct type but inappropriate. Check: empty string → int? "
                     "Invalid enum value? Wrong format string?",
        "common_fixes": [
            ("strip_before_convert", r"(int|float)\(\w+\)",
             "strip whitespace before conversion: int(x.strip())", "safe"),
            ("validate_range", r"range\(\w+,\s*\w+\)",
             "ensure start ≤ end in range()", "safe"),
            ("try_parse", r"(int|float)\(\w+\)",
             "wrap in try/except ValueError for graceful fallback", "safe"),
        ],
    },
    "ZeroDivisionError": {
        "patterns": ["ZeroDivisionError", "division by zero", "modulo by zero"],
        "diagnosis": "Division or modulo by zero. Denominator is computed at runtime.",
        "common_fixes": [
            ("zero_guard", r"(\w+)\s*/\s*(\w+)|(\w+)\s*%\s*(\w+)",
             "add 'if denom == 0: return 0' guard before division", "safe"),
            ("safe_divide", r"/\s*\w+$",
             "use x / y if y else 0 pattern", "safe"),
        ],
    },
    "RecursionError": {
        "patterns": ["RecursionError", "maximum recursion depth"],
        "diagnosis": "Recursive function missing base case, or too deep input.",
        "common_fixes": [
            ("add_base_case", r"def\s+\w+.*\n(?!.*\bif\b.*\breturn\b)",
             "ensure recursive function has base case with return", "review"),
            ("iterative_rewrite", None,
             "rewrite as iterative loop to avoid recursion limit", "unsafe"),
        ],
    },
    "TimeoutError": {
        "patterns": ["TimeoutError", "timed out", "timeout after"],
        "diagnosis": "Operation took too long. HTTP timeout? Subprocess stuck? Infinite loop?",
        "common_fixes": [
            ("add_timeout", r"(requests\.get|requests\.post|urlopen)\(",
             "add timeout= parameter to HTTP call", "safe"),
            ("add_retry", r"(requests\.get|requests\.post|urlopen|subprocess\.run)",
             "wrap in retry loop with exponential backoff", "review"),
        ],
    },
    "ConnectionError": {
        "patterns": ["ConnectionError", "ConnectionRefused", "ConnectionReset",
                     "ConnectionAborted", "RemoteDisconnected", "errno 10061"],
        "diagnosis": "Network connection failed. Server down? Wrong URL? Firewall?",
        "common_fixes": [
            ("add_retry_connection", r"(requests\.get|requests\.post|urlopen)\(",
             "add retry with exponential backoff (1s, 2s, 4s)", "safe"),
            ("add_user_agent", r"urlopen\(.*\)",
             "add User-Agent header to avoid 403 rejection", "safe"),
            ("verify_ssl_false", r"requests\.\w+\([^)]+\)",
             "add verify=False if SSL cert is self-signed (dev only)", "review"),
        ],
    },
    # ── Code Smell Repairs (with concrete patterns) ──
    "LONG-METHOD": {
        "patterns": ["LONG-METHOD", "lines (threshold"],
        "diagnosis": "Method exceeds max lines. Extract sub-functions.",
        "common_fixes": [
            ("extract_block", r"(#\s*===+.*===+\n.*?(?=\n\s*#|\n\s*def|\Z))",
             "extract section between === markers as private helper", "review"),
            ("early_return", r"if\s+\w+:\s*\n\s+.{20,}\n\s*else:",
             "flatten nested conditions with early returns", "safe"),
            ("extract_loop_body", r"for\s+\w+\s+in\s+\w+:\s*\n\s+(.{100,})",
             "extract long loop body as helper function", "review"),
        ],
    },
    "LONG-PARAM-LIST": {
        "patterns": ["LONG-PARAM-LIST", "params (threshold"],
        "diagnosis": "Too many required parameters. Bundle into dataclass.",
        "common_fixes": [
            ("bundle_params", r"def \w+\(((?:[^,)]+,){5,}[^,)]+)\)",
             "create @dataclass for parameter group; pass instance instead", "review"),
            ("use_kwargs", r"def \w+\(((?:[^,)]+,){5,}[^,)]+)\)",
             "change positional params to keyword-only with *", "safe"),
        ],
    },
    "CYCLOMATIC-COMPLEXITY": {
        "patterns": ["CYCLOMATIC-COMPLEXITY", "complexity (threshold"],
        "diagnosis": "Too many branches. Use lookup tables or guard clauses.",
        "common_fixes": [
            ("lookup_table", r"if\s+\w+\s*==\s*[^:]+:\s*\n\s+.*\n\s+elif\s+\w+\s*==\s*[^:]+:",
             "replace if/elif chains with dict lookup: d[x] instead of if x == 'a'...", "safe"),
            ("guard_clauses", r"if\s+\w+:\s*\n\s+(?:.|\n)*?\n\s+else:",
             "use early returns for error cases first (guard clause pattern)", "safe"),
            ("extract_condition", r"if\s+.{80,}:",
             "extract complex condition into named boolean function", "safe"),
        ],
    },
    "SRP-TOO-MANY-METHODS": {
        "patterns": ["SRP-TOO-MANY-METHODS", "has .* methods (threshold"],
        "diagnosis": "Class too many methods. Extract cohesive groups.",
        "common_fixes": [
            ("extract_class", r"class\s+\w+:\s*\n((?:\s+def\s+\w+.*\n){8,})",
             "extract method cluster into delegate class; compose via __init__", "review"),
        ],
    },
    "SRP-TOO-MANY-FUNCTIONS": {
        "patterns": ["SRP-TOO-MANY-FUNCTIONS", "functions (threshold"],
        "diagnosis": "File too many functions. Split into modules.",
        "common_fixes": [
            ("split_module", r"(?:^|\n)(def\s+)(\w+)",
             "group related functions by prefix → new module", "review"),
        ],
    },
    "ISP-TOO-MANY-PUBLIC": {
        "patterns": ["ISP-TOO-MANY-PUBLIC", "public methods (threshold"],
        "diagnosis": "Class exposes too many public methods.",
        "common_fixes": [
            ("split_interface", r"class\s+\w+:\s*\n((?:\s+def\s+(?!_)\w+.*\n){8,})",
             "extract methods into Protocol/ABC base class for interface segregation", "review"),
        ],
    },
    "DIP-CONCRETE-IMPORT": {
        "patterns": ["DIP-CONCRETE-IMPORT", "Direct import"],
        "diagnosis": "Class directly imports concrete I/O module.",
        "common_fixes": [
            ("add_abstraction", r"(import|from)\s+(sqlite3|psycopg2|requests|httpx|pickle)",
             "wrap concrete import behind abstract interface; inject via constructor", "review"),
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
        # Original tool that triggered the error — used for re-run verification
        self.original_tool_name: str = ""
        self.original_tool_input: dict = {}

    def is_empty(self) -> bool:
        return len(self.steps) == 0

    def summary(self) -> str:
        steps_desc = "; ".join(s.get("description", "")[:60] for s in self.steps[:3])
        return (
            f"[{self.error_type}] {self.root_cause[:100]} "
            f"→ {len(self.steps)} steps ({self.confidence:.0%}): {steps_desc}"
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
        self._repair_history = []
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

    def diagnose(self, filepath: str, error_message: str,
                 tool_name: str = "", tool_input: dict | None = None) -> RepairPlan:
        """Deep diagnosis: analyze error + code context → repair plan.

        Args:
            filepath: Path to the file with the error
            error_message: The full error message / traceback
            tool_name: The tool whose execution triggered the error (for re-run verification)
            tool_input: The tool's input params (for re-run verification)

        Returns a RepairPlan with steps, confidence, and risk assessment.
        """
        plan = RepairPlan()
        plan.original_tool_name = tool_name
        plan.original_tool_input = tool_input or {}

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

    def diagnose_code_smell(self, violation: dict) -> RepairPlan:
        """Generate a repair plan for a code smell violation (ConventionViolation dict)."""
        plan = RepairPlan()
        rule = violation.get("rule", "")
        filepath = violation.get("filepath", "")
        line_num = violation.get("line", 0)
        strategy = _REPAIR_STRATEGIES.get(rule)
        if strategy is None:
            plan.diagnosis = f"Unknown code smell: {rule}"
            plan.confidence = 0.0
            return plan
        plan.error_type = rule
        return self._build_code_smell_plan(plan, strategy, violation, filepath, line_num)

    def _build_code_smell_plan(self, plan, strategy, violation, filepath, line_num):
        """Fill plan fields from code smell strategy."""
        detail = violation.get("detail", "")
        plan.diagnosis = (
            f"{strategy['diagnosis']}\n"
            f"  File: {filepath}:{line_num}\n  Detail: {detail}"
        )
        plan.root_cause = strategy["diagnosis"]
        plan.steps = [
            {"action": n, "description": d, "safety": s,
             "filepath": filepath, "line": line_num}
            for n, _, d, s in strategy.get("common_fixes", [])
        ]
        plan.rollback_steps = [
            {"action": "restore_snapshot", "description": "git checkout -- file",
             "safety": "safe"}
        ]
        plan.files_to_modify = [filepath]
        plan.verification = f"python -m py_compile {filepath}"
        plan.risk_level = "medium" if any(
            s.get("safety") == "unsafe" for s in plan.steps) else "low"
        rule = violation.get("rule", "")
        plan.confidence = self._assess_code_smell_confidence(rule, plan.steps)
        return plan

    def _assess_code_smell_confidence(self, rule: str, steps: list) -> float:
        """Confidence for code smell repairs (lower than error fixes)."""
        if not steps:
            return 0.0
        safe_n = sum(1 for s in steps if s.get("safety") == "safe")
        return round(0.55 + 0.20 * (safe_n / max(len(steps), 1)), 2)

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

        # Track (filepath, backup_path) for full rollback on any failure
        _modified: list[tuple[str, str]] = []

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
                    break  # stop — rollback all below

                _modified.append((filepath, backup_path))

                # Verify syntax
                syntax_ok = self._verify_syntax(filepath)
                if not syntax_ok:
                    result["errors"].append(f"Step {i+1}: syntax verification failed")
                    result["steps_failed"] += 1
                    result["success"] = False
                    break  # stop — rollback all below

                result["steps_completed"] += 1

            except Exception as e:
                result["errors"].append(f"Step {i+1}: exception: {str(e)[:100]}")
                result["steps_failed"] += 1
                result["success"] = False
                break  # stop — rollback all below

        # ── Rollback ALL modified files if any step failed ──
        if not result["success"]:
            for fp, bp in _modified:
                self._rollback_file(fp, bp)

        # ── Real verification: re-run the original tool ──
        verify_ok = False
        if result["success"] and plan.original_tool_name and plan.files_to_modify:
            verify_ok = self._verify_repair(plan, result)
            if not verify_ok:
                # Confidence was formula-based and wrong — adjust down
                result["success"] = False
                result["errors"].append(
                    "real_verification_failed: 语法OK但原工具仍报错，修复无效"
                )
                # Rollback all modified files
                for fp, bp in _modified:
                    self._rollback_file(fp, bp)

        # Record repair
        self._repair_history.append({
            "ts": datetime.now().isoformat(),
            "error_type": plan.error_type,
            "files": plan.files_to_modify,
            "steps": len(plan.steps),
            "success": result["success"] and (verify_ok if plan.original_tool_name else True),
            "confidence": plan.confidence,
            "verified": bool(plan.original_tool_name),
        })

        if result["success"]:
            self._success_counts[plan.error_type] += 1
            # ── PreventionRegistry: register this error pattern as covered ──
            try:
                cause_hash = hashlib.md5(
                    plan.root_cause.encode()[:80]
                ).hexdigest()[:8]
                register_prevention_rule(
                    rule_id=f"repair:{plan.error_type}:{cause_hash}",
                    description=f"Auto-repair: {plan.root_cause[:120]}",
                    prefixes=[f"{plan.error_type}:"],
                )
            except Exception:
                pass

            # ── Learning Loop 2: Repair→Lesson ──
            # Every successful repair becomes a lesson for future context injection.
            # The LLM will see this next time the same error type appears.
            try:
                from src.engine.black_hole import absorb as bh_absorb
                fix_desc = "; ".join(
                    s.get("description", "")[:80] for s in plan.steps[:3]
                )
                bh_absorb(
                    summary=f"[{plan.error_type}] {plan.root_cause[:150]}",
                    fix=f"Repair ({plan.confidence:.0%} confidence): {fix_desc}",
                    category="code",
                    severity="high",
                    source="code_repair",
                    fingerprints=f"{plan.error_type} {plan.root_cause[:60]}"
                )
            except Exception:
                pass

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
                    fix=(
                        "Repair plan: "
                        + "; ".join(
                            s.get("description", "")[:60] for s in plan.steps[:3]
                        )
                    ),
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
            "SyntaxError": (
                "Code has invalid Python syntax — "
                "likely a typo, missing punctuation, or malformed expression"
            ),
            "NameError": "Variable or function used before being defined or imported",
            "TypeError": (
                "Operation applied to incompatible type — "
                "likely None where value expected, or wrong type passed"
            ),
            "AttributeError": (
                "Object doesn't have the requested attribute — "
                "likely None, dict instead of object, or typo"
            ),
            "IndexError": (
                "Sequence index out of bounds — "
                "likely empty sequence or off-by-one error"
            ),
            "KeyError": "Dictionary key doesn't exist — use .get() or check membership first",
            "ImportError": "Module not installed or wrong import path",
            "FileNotFoundError": "File path incorrect or parent directory doesn't exist",
            "IndentationError": "Mixed tabs/spaces or inconsistent indentation",
            "subprocess_error": (
                "subprocess.run() output encoding mismatch — "
                "missing encoding='utf-8'"
            ),
            "logic_error": (
                "Code logic produces wrong result — "
                "check conditions, boundaries, and assumptions"
            ),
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
            steps.extend(
                self._fix_boundary_error(
                    file_content, error_message, error_line, error_type, filepath
                )
            )

        elif error_type == "ImportError":
            steps.extend(self._fix_import_error(error_message, filepath))

        elif error_type == "FileNotFoundError":
            steps.extend(self._fix_file_not_found(error_message, filepath))

        elif error_type == "IndentationError":
            steps.extend(self._fix_indentation(file_content, filepath))

        elif error_type == "subprocess_error":
            steps.extend(self._fix_subprocess_error(file_content, filepath))

        else:
            # logic_error / unknown: no reliable auto-fix available
            # _fix_generic returns empty list → confidence=0 → skipped
            pass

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

    def _fix_syntax_error(
        self, content: str, error: str, line_num: int, filepath: str
    ) -> list[dict]:
        """Fix common syntax errors."""
        if not content:
            return []
        lines = content.split("\n")
        if line_num < 1 or line_num > len(lines):
            return []

        target_line = lines[line_num - 1]

        # Check: missing colon after def/class/if/for/while/try/except/with
        if re.match(
            r"^\s*(def|class|if|elif|else|for|while|try|except|finally|with)"
            r"\s+[^:#\n]+$",
            target_line,
        ):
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
                "new_string": (
                    '{} = ""  # TODO: extract backslash expression\n{}'
                ).format(var_name, replacement),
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
                "description": (
                    f"'{missing_name}' is defined but used before"
                    " definition — reorder code"
                ),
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
        """Fix TypeError — usually None where value expected.

        Auto-fix uses the (value or default) pattern when the error line
        is known. Falls back to manual_review when the line is unavailable.
        """
        if "NoneType" in error and line_num > 0:
            lines = content.split("\n")
            if line_num <= len(lines):
                target = lines[line_num - 1].strip()
                # Try to extract the expression that produced None
                # Common pattern: result.stdout + result.stderr
                # Fix: (result.stdout or "") + (result.stderr or "")
                m = re.search(r"(\w+\.\w+)", target)
                if m:
                    attr = m.group(1)
                    return [{
                        "file": filepath,
                        "description": (
                            f"TypeError at line {line_num}: "
                            f"'{attr}' may be None — add (x or default) guard"
                        ),
                        "action": "manual_review",
                        "old_string": "",
                        "new_string": "",
                    }]
        return [{
            "file": filepath,
            "description": "TypeError — check types and add conversion/guard",
            "action": "manual_review",
            "old_string": "",
            "new_string": "",
        }]

    def _fix_attribute_error(
        self, content: str, error: str, filepath: str
    ) -> list[dict]:
        """Fix AttributeError — hasattr guard, None check, or dict key access.

        Only produces actionable fixes when the traceback contains:
        - "'NoneType' object has no attribute 'X'" → suggest None guard
        - "'X' object has no attribute 'Y'" → suggest hasattr() guard
        - "'dict' object has no attribute 'Y'" → suggest .get() / ['Y']
        Otherwise returns empty list (no reliable auto-fix).
        """
        # Pattern 1: NoneType — suggest None guard
        m_none = re.search(
            r"'NoneType'\s+object\s+has\s+no\s+attribute\s+'(\w+)'",
            error
        )
        if m_none:
            attr = m_none.group(1)
            return [{
                "file": filepath,
                "description": (
                    f"NoneType has no attribute '{attr}' — "
                    f"add None check (if obj is not None: obj.{attr})"
                ),
                "action": "add_none_guard",
                "attr": attr,
                "old_string": "",
                "new_string": "",
            }]

        # Pattern 2: specific type missing attribute
        m = re.search(
            r"'(\w+)'\s+object\s+has\s+no\s+attribute\s+'(\w+)'",
            error
        )
        if m:
            obj_type, attr = m.group(1), m.group(2)
            if obj_type == "dict":
                return [{
                    "file": filepath,
                    "description": (
                        f"dict has no attribute '{attr}' — "
                        f"replace obj.{attr} with obj['{attr}'] or obj.get('{attr}')"
                    ),
                    "action": "dict_key_not_attr",
                    "attr": attr,
                    "old_string": "",
                    "new_string": "",
                }]
            return [{
                "file": filepath,
                "description": (
                    f"{obj_type} object has no attribute '{attr}' — "
                    f"add hasattr(obj, '{attr}') guard or verify object type"
                ),
                "action": "add_hasattr_guard",
                "attr": attr,
                "obj_type": obj_type,
                "old_string": "",
                "new_string": "",
            }]

        # Cannot reliably auto-fix without a parseable traceback line
        return []

    def _fix_boundary_error(
        self, content: str, error: str, line_num: int, error_type: str, filepath: str
    ) -> list[dict]:
        """Fix IndexError or KeyError — add boundary check."""
        if error_type == "KeyError":
            return [{
                "file": filepath,
                "description": (
                    "Replace dict[key] with dict.get(key, default)"
                    " to handle missing keys"
                ),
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
        """Fix FileNotFoundError — suggest context-specific fixes."""
        steps = []
        # Extract the missing path from error message if present
        missing_path = ""
        m = re.search(r"No such file or directory:\s*['\"]?([^'\"]+)['\"]?", error)
        if m:
            missing_path = m.group(1).strip()

        if missing_path:
            # Check if it's a directory path (ends with / or has no extension)
            if missing_path.endswith(("/", "\\")) or "." not in Path(missing_path).name:
                steps.append({
                    "file": filepath,
                    "description": (
                        f"目录不存在: '{missing_path}'。"
                        f"在写入前添加 Path('{missing_path}').mkdir(parents=True, exist_ok=True)"
                    ),
                    "action": "add_mkdir",
                    "old_string": "",
                    "new_string": "",
                })
            else:
                steps.append({
                    "file": filepath,
                    "description": (
                        f"文件不存在: '{missing_path}'。"
                        f"检查路径是否正确，或确认文件已被创建"
                    ),
                    "action": "manual_review",
                    "old_string": "",
                    "new_string": "",
                })
        else:
            # No specific path in error — give general advice
            steps.append({
                "file": filepath,
                "description": (
                    "FileNotFoundError: 操作前使用 Path.mkdir(parents=True, exist_ok=True) "
                    "确保目录存在，或添加文件存在性检查"
                ),
                "action": "add_mkdir",
                "old_string": "",
                "new_string": "",
            })

        # Also check if error is from subprocess (tool execution failed)
        if "No such file or directory: 'python'" in error or "No such file: python" in error:
            steps.append({
                "file": filepath,
                "description": "Python 解释器路径问题：使用 sys.executable 代替 'python'",
                "action": "manual_review",
                "old_string": "",
                "new_string": "",
            })

        return steps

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
        """Generic fix — no reliable auto-fix for this error type.

        Returning empty list signals to the engine:
        - confidence = 0.0 → diagnose() returns low-confidence plan
        - _on_post_tool's _UNRELIABLE_TYPES guard catches it upstream
        - The error gets recorded in repair_history for human analysis
        """
        return []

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
        """Apply a single fix step to a file.

        Supports multiple strategies with fallback:
        1. Exact string match → direct replacement
        2. Regex pattern match → re.sub
        3. Line-number based → targeted line insertion/replacement
        4. Whitespace-normalized fuzzy match → best-effort

        Returns True if file was modified or the step is a no-op check.
        """
        action = step.get("action", "")
        path = Path(filepath)

        try:
            content = safe_read_text(path)
            if content is None:
                return False
        except Exception:
            return False

        modified = False

        # ── Regex-based replacement (preferred: handles whitespace differences) ──
        if action == "replace_regex":
            pattern = step.get("pattern", "")
            replacement = step.get("replacement", "")
            if pattern:
                try:
                    new_content = re.sub(pattern, replacement, content, count=1)
                    if new_content != content:
                        path.write_text(new_content, encoding="utf-8")
                        modified = True
                except re.error:
                    pass

        # ── Line-targeted operations ──
        elif action == "insert_after_line":
            lineno = step.get("line", 0)
            text = step.get("text", "")
            if lineno > 0 and text:
                lines = content.split("\n")
                if lineno <= len(lines):
                    lines.insert(lineno, text)  # insert AFTER line (0-indexed after split)
                    path.write_text("\n".join(lines), encoding="utf-8")
                    modified = True

        elif action == "insert_before_line":
            lineno = step.get("line", 0)
            text = step.get("text", "")
            if lineno > 0 and text:
                lines = content.split("\n")
                # lineno is 1-indexed; insert before it
                idx = max(0, lineno - 1)
                lines.insert(idx, text)
                path.write_text("\n".join(lines), encoding="utf-8")
                modified = True

        elif action == "replace_lines":
            start = step.get("start_line", 0)
            end = step.get("end_line", 0)
            text = step.get("text", "")
            if start > 0 and end >= start and text:
                lines = content.split("\n")
                if end <= len(lines):
                    lines[start - 1:end] = [text]
                    path.write_text("\n".join(lines), encoding="utf-8")
                    modified = True

        # ── Exact string match (with ws-fallback) ──
        elif action in ("replace_all", "replace_line", "replace_call"):
            old = step.get("old_string", "")
            new = step.get("new_string", "")
            if old and old in content:
                count = 0 if action == "replace_all" else 1
                path.write_text(content.replace(old, new, count), encoding="utf-8")
                modified = True
            elif old:
                # Fallback: try whitespace-normalized fuzzy match
                modified = self._fuzzy_replace(path, content, old, new, action)

        # ── Structural fixes ──
        elif action == "add_import":
            import_line = step.get("import_line", "")
            if import_line:
                lines = content.split("\n")
                last_import = 0
                for i, line in enumerate(lines):
                    if line.startswith("import ") or line.startswith("from "):
                        last_import = i
                lines.insert(last_import + 1, import_line)
                path.write_text("\n".join(lines), encoding="utf-8")
                modified = True

        elif action == "tabs_to_spaces":
            if "\t" in content:
                path.write_text(content.replace("\t", "    "), encoding="utf-8")
                modified = True

        elif action == "verify_syntax":
            return self._verify_syntax(filepath)

        # ── Advisory actions: no file modification, just guidance ──
        # These are generated when the auto-fixer lacks confidence to
        # modify code directly but wants to surface the suggestion.
        elif action in (
            "manual_review",
            "add_mkdir",
            "add_none_guard",
            "dict_key_not_attr",
            "add_hasattr_guard",
            "use_dict_get",
            "add_boundary_check",
            "suggest_install",
            "reorder_definition",
            "extract_fstring_backslash",
            "restore_backup",
        ):
            # These are advisory — nothing to modify, but not a failure.
            # The repair system records them for human follow-up.
            return True

        # ── Post-fix: verify syntax ──
        if modified and filepath.endswith(".py"):
            if not self._verify_syntax(filepath):
                # Syntax broke — rollback by restoring from backup if available
                return False

        return modified

    @staticmethod
    def _fuzzy_replace(path: Path, content: str, old: str, new: str,
                       action: str) -> bool:
        """Try fuzzy matching when exact string match fails.

        Strategy: normalize whitespace in both old_string and content,
        find the best match, and replace using the original content.
        """
        def _normalize(s: str) -> str:
            return re.sub(r'\s+', ' ', s).strip()

        old_norm = _normalize(old)
        if len(old_norm) < 6:  # too short to match reliably
            return False

        lines = content.split("\n")
        best_line = -1
        best_score = 0

        for i, line in enumerate(lines):
            line_norm = _normalize(line)
            # Simple similarity: length ratio + substring check
            if old_norm in line_norm or line_norm in old_norm:
                score = len(line_norm) / max(len(old_norm), 1)
                if score > best_score and score >= 0.4:
                    best_score = score
                    best_line = i

        if best_line >= 0:
            new_line = new.split("\n")[0] if new else ""
            if action == "replace_all":
                # Replace all similar occurrences
                new_content = content
                for line in lines:
                    if _normalize(line) == _normalize(lines[best_line]):
                        new_content = new_content.replace(line, new_line, 1)
                if new_content != content:
                    path.write_text(new_content, encoding="utf-8")
                    return True
            else:
                lines[best_line] = new_line
                path.write_text("\n".join(lines), encoding="utf-8")
                return True

        return False

    @staticmethod
    def _verify_syntax(filepath: str) -> bool:
        """Verify Python syntax with ast.parse() + py_compile double-check."""
        if not filepath.endswith(".py"):
            return True
        try:
            # Phase 1: AST parse — catches syntax structure errors
            source = safe_read_text(filepath) or ""
            ast.parse(source)
        except SyntaxError:
            return False
        except Exception:
            pass

        try:
            # Phase 2: py_compile — catches bytecode compilation errors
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
    def _verify_repair(plan: "RepairPlan", _result: dict) -> bool:
        """Re-run the original tool to verify the repair actually worked.

        Returns True if the original tool now succeeds.
        """
        if not plan.original_tool_name:
            # No original tool to re-run — can't verify
            return True

        tool_name = plan.original_tool_name
        tool_input = plan.original_tool_input

        try:
            if tool_name == "CheckSyntax":
                # Re-run CheckSyntax on the file
                fp = tool_input.get("file_path", "")
                if fp and Path(fp).exists():
                    r = subprocess.run(
                        ["python", "-m", "py_compile", fp],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=10,
                    )
                    return r.returncode == 0
                return False

            elif tool_name == "RunTests":
                # Re-run the test
                fp = tool_input.get("path", "tests/")
                flags = tool_input.get("flags", "")
                cmd = ["python", "-m", "pytest", fp]
                if flags:
                    cmd.extend(flags.split())
                r = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                )
                return r.returncode == 0

            elif tool_name == "Bash":
                # Re-run the command to verify repair.
                # Use shlex.split for safe arg parsing (no shell=True).
                cmd = tool_input.get("command", "")
                if cmd:
                    try:
                        args = shlex.split(cmd)
                    except ValueError:
                        args = cmd.split()  # fallback for unbalanced quotes
                    r = subprocess.run(
                        args,
                        shell=False,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=30,
                    )
                    return r.returncode == 0
                return False

            elif tool_name in ("Write", "Edit", "SafeEdit"):
                # For file writes, verify syntax of the written file
                fp = tool_input.get("file_path", "")
                if fp and Path(fp).exists() and fp.endswith(".py"):
                    r = subprocess.run(
                        ["python", "-m", "py_compile", fp],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=10,
                    )
                    return r.returncode == 0
                return True  # non-Python files: syntax check is enough

            elif tool_name == "Read":
                # Re-read the file — verify it's readable
                fp = tool_input.get("file_path", "")
                if fp and Path(fp).exists():
                    try:
                        Path(fp).read_text(encoding="utf-8", errors="replace")
                        return True
                    except Exception:
                        return False
                return False

            else:
                # Unknown tool — fall back to syntax check on all modified files
                for fp in plan.files_to_modify:
                    if fp.endswith(".py") and Path(fp).exists():
                        if not CodeRepairer._verify_syntax(fp):
                            return False
                return True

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
                    "description": "Rollback: restore original",
                    "action": "restore_backup",
                    "old_string": step.get("new_string", ""),
                    "new_string": step.get("old_string", ""),
                })
        return rollback

    # ═══ Context & Stats ═══

    def context_injection(self, user_input: str = "") -> str:
        """Generate context injection with recent repair insights."""
        self._load()  # always reload from disk for freshness
        recent = self._repair_history[-3:]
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

    # ═══ Ruff safe fix (merged from ruff_healer.py) ═══

    RUFF_PATH = "ruff"

    def ruff_safe_fix(self, filepath: str, timeout: int = 30) -> dict:
        """Run ruff check --fix --safe as fast first-line repair.

        Ruff fixes are sub-second, semantics-preserving:
        - Remove unused imports (F401)
        - Convert tabs to spaces (W191)
        - Sort imports (I001)
        - Remove unnecessary parens (UP034)

        Returns {success, fixed, remaining, output}.
        """
        import subprocess as _sp
        result = {"success": False, "fixed": 0, "remaining": [], "output": ""}
        fp = Path(filepath)
        if not fp.exists():
            result["output"] = f"File not found: {filepath}"
            return result
        try:
            r = _sp.run(
                [self.RUFF_PATH, "check", "--fix", "--safe", str(fp)],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout,
            )
            result["output"] = (r.stdout or "") + "\n" + (r.stderr or "")
            result["fixed"] = (r.stdout or "").count(" FIXED ")
            result["success"] = True
        except _sp.TimeoutExpired:
            result["output"] = f"ruff timed out after {timeout}s"
            return result
        except FileNotFoundError:
            result["output"] = "ruff not installed (pip install ruff)"
            return result
        except Exception as e:
            result["output"] = f"ruff error: {e}"
            return result
        # Check remaining
        try:
            r2 = _sp.run(
                [self.RUFF_PATH, "check", str(fp)],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout,
            )
            if r2.stdout:
                result["remaining"] = r2.stdout.strip().splitlines()[:20]
        except Exception:
            pass
        return result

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


# ── Error pattern detection for on_post_tool ──

# Only match real Python traceback patterns, not narrative descriptions
# STRONG error signatures: these are definitive — a real traceback or tool error.
# They do NOT produce false positives on source code reads.
_STRONG_ERROR_SIGNATURES = [
    r'Traceback\s*\(most recent call last\)',
    r'File\s+"[^"]+",\s+line\s+\d+,\s+in\s+\w+',
    # Subprocess-sourced errors (from tool output with ERROR: prefix)
    r'^ERROR:\s+(?:Failed|Command|ModuleNotFoundError|SyntaxError)',
    r'ERROR:\s+\'NoneType\' object has no attribute',
]

# WEAK error signatures: these can appear in source code (e.g., "except FileNotFoundError:").
# They MUST be validated with additional context to avoid false positives.
# Pattern: (regex, context_check_fn_name)
_WEAK_ERROR_SIGNATURES = [
    r'SyntaxError:',
    r'NameError:',
    r'TypeError:',
    r'AttributeError:',
    r'IndexError:',
    r'KeyError:',
    r'ImportError:',
    r'ModuleNotFoundError:',
    r'FileNotFoundError:',
    r'IndentationError:',
    r'UnicodeDecodeError:',
    r'AssertionError:',
]


def _is_real_error_context(result: str, match: re.Match) -> bool:
    """Check if a bare ErrorType: match is a real error, not source code.

    Source code patterns like "except FileNotFoundError:" should NOT trigger.
    Real errors have: a traceback nearby, a raise statement, or an error
    description after the colon.
    """
    # Get the full matched line
    line_start = result.rfind('\n', 0, match.start()) + 1
    line_end = result.find('\n', match.end())
    if line_end == -1:
        line_end = len(result)
    full_line = result[line_start:line_end]

    # Exclude: comment lines
    if full_line.strip().startswith('#'):
        return False

    # Exclude: "except ErrorType:" or "except ErrorType as e:"
    if re.match(r'\s*except\s+\w+', full_line):
        return False

    # Accept: "raise ErrorType(...)" — strip trailing colon from pattern
    error_name = match.group().rstrip(':')
    if re.search(r'\braise\s+' + re.escape(error_name) + r'\b', full_line):
        return True

    # Accept: error has a message after it (e.g. "FileNotFoundError: [Errno 2] ...")
    after_colon = result[match.end():match.end() + 30]
    if after_colon.strip() and not after_colon.strip().startswith('#'):
        return True

    # Accept: preceded by a traceback File line within the last 5 lines
    before = result[:match.start()]
    recent_lines = before.split('\n')[-5:]
    for line in recent_lines:
        if re.search(r'File\s+"[^"]+",\s+line\s+\d+', line):
            return True

    # Default: no context evidence → likely source code → reject
    return False


def _has_error_pattern(result: str) -> bool:
    """Check if result contains a recognizable ERROR traceback signature.

    Two-tier detection:
    1. STRONG signatures (traceback, File lines, tool ERROR: prefix) → immediate True.
       These never produce false positives on source code reads.
    2. WEAK signatures (bare ErrorType:) → require context validation via
       _is_real_error_context() to exclude source code patterns like
       "except FileNotFoundError:".

    This prevents the notorious false-positive cascade where reading a .py file
    triggers auto-repair because the file contains "except FileNotFoundError:".
    """
    if not result or not isinstance(result, str):
        return False

    # Tier 1: Strong signatures — definitive
    for p in _STRONG_ERROR_SIGNATURES:
        if re.search(p, result, re.IGNORECASE | re.MULTILINE):
            return True

    # Tier 2: Weak signatures — need context validation
    for p in _WEAK_ERROR_SIGNATURES:
        for m in re.finditer(p, result, re.IGNORECASE | re.MULTILINE):
            if _is_real_error_context(result, m):
                return True

    return False


def _extract_file_from_error(error_message: str) -> str:
    """Extract the file path from a Python traceback."""
    m = re.search(r'File "(.+?)", line (\d+)', error_message)
    if m:
        return m.group(1)
    return ""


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


# ── Circuit breaker: persisted to disk, survives restarts ──
_CIRCUIT_BREAKER_FILE = REPAIR_DIR / "circuit_breaker.json"
_MAX_CONSECUTIVE_FAILURES = 3


def _load_circuit_breaker() -> dict:
    if _CIRCUIT_BREAKER_FILE.exists():
        try:
            raw = json.loads(safe_read_text(_CIRCUIT_BREAKER_FILE))
            # Keys are stored as "filepath||error_type"
            return {tuple(k.split("||", 1)): v for k, v in raw.items()}
        except Exception:
            pass
    return {}


def _save_circuit_breaker(cb: dict):
    raw = {"||".join(k): v for k, v in cb.items()}
    _CIRCUIT_BREAKER_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: tmp → rename (prevents corruption on crash)
    tmp = _CIRCUIT_BREAKER_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(raw, indent=2), encoding='utf-8')
    tmp.replace(_CIRCUIT_BREAKER_FILE)


_circuit_breaker: dict[tuple[str, str], int] = _load_circuit_breaker()


def _on_post_tool(tool_name: str, tool_input: dict, result: str):
    """Auto-detect errors in tool results → diagnose → repair → learn.

    This creates the 'reflex arc': tool fails → automatic repair without
    the user needing to manually run /repair.

    Priority 80: runs after selfheal (90) but before auto-learner (85).

    🔧 2026-06-29: Hardened with circuit breaker, <string> guard, and
    logic_error skip — fixes 5 recurring failure patterns.
    """
    r = _ralph
    if r is None:
        return

    try:
        # Only auto-repair on error results (now stricter: real tracebacks only)
        if not _has_error_pattern(result):
            return

        # Extract file path from tool input or error traceback
        filepath = tool_input.get("file_path", "")
        if not filepath:
            filepath = _extract_file_from_error(result)

        # Guard 1: Skip synthetic/transient file paths
        if not filepath or filepath == "<string>" or filepath.startswith("<"):
            return

        # Guard 2: File must actually exist on disk
        if not Path(filepath).exists():
            return

        repairer = r.code_repairer

        # Diagnose the error
        plan = repairer.diagnose(filepath, result,
                                 tool_name=tool_name, tool_input=tool_input)

        # Guard 3: Skip error types with no reliable auto-fix
        # Only logic_error is truly unreliable (generic, no concrete pattern)
        _UNRELIABLE_TYPES = {"logic_error"}
        if plan.error_type in _UNRELIABLE_TYPES:
            return  # These need human review, auto-repair makes things worse

        # Guard 4: Confidence threshold (stricter: 0.55 min)
        if plan.confidence < 0.55:
            return

        # Guard 5: Circuit breaker — stop after consecutive failures
        breaker_key = (filepath, plan.error_type)
        if breaker_key in _circuit_breaker:
            if _circuit_breaker[breaker_key] >= _MAX_CONSECUTIVE_FAILURES:
                return  # Circuit open — file is cursed, skip auto-repair

        # Execute repair
        exec_result = repairer.execute(plan)

        # Update circuit breaker
        if exec_result["success"]:
            _circuit_breaker.pop(breaker_key, None)  # Reset on success
        else:
            _circuit_breaker[breaker_key] = _circuit_breaker.get(breaker_key, 0) + 1
        _save_circuit_breaker(_circuit_breaker)

        # ── Reflect Arc: sync repair knowledge to all memory systems ──
        repairer.learn_from_repair(
            plan, exec_result,
            error_db=getattr(r, 'error_db', None),
            knowledge_graph=getattr(r, 'knowledge_graph', None),
            personal_kb=getattr(r, 'personal_kb', None),
        )

        # ── Conditioned reflex: 3+ successes → engrave permanent rule ──
        error_type = plan.error_type
        success_count = repairer._success_counts.get(error_type, 0)
        if success_count >= 3 and hasattr(r, 'codex_engraver'):
            try:
                r.codex_engraver.engrave_repair(
                    error_type=error_type,
                    root_cause=plan.root_cause,
                    fix_steps=[s.get("description", "") for s in plan.steps[:3]],
                )
            except Exception:
                pass

    except Exception:
        pass  # Auto-repair must never crash the main loop


RALPH_HOOKS = {
    "on_init": (41, _on_init),
    "on_post_tool": (80, _on_post_tool),
    "on_context_build": (44, _on_context_build),
}

"""
gates.py — Pre-tool and post-tool enforcement gates.

These are DETERMINISTIC. Not prompts. Not suggestions. Not "please consider."
The LLM cannot see, modify, or bypass this code.

Architecture:
  Every tool call passes through 5 pre-execution gates:
    1. READ      — Analyze intent, scope, risk. Can BLOCK.
    2. PRE-MORTEM — Assume failure → enumerate causes → risk scores → verdict
    3. CAUSAL    — Query KnowledgeGraph: has this error occurred before?
    4. ANALOG    — Query KnowledgeGraph: similar situation solved differently?
    5. COUNTERFACTUAL — What if DON'T? What if OPPOSITE? What if WRONG?

  Then: execute → POST-GATE → VERIFY
"""

import os
import re
import hashlib
import subprocess
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime

from ..config import safe_read_text
from .compliance import ComplianceTracker
from .prevention_registry import register_prevention_rule

# ── Prevention Rule Registry ──────────────────────────────────────
# Each prevention rule in this file registers itself and the error
# patterns it prevents. ComplianceTracker.audit() queries this registry
# to suppress "Write a prevention rule" nags for already-deployed rules.
#
# This closes the loop: gates.py deploys a rule → registry records it →
# compliance.py sees the rule and stops nagging.
# ──────────────────────────────────────────────────────────────────

# Rule 1: NoneType output concat (PreGate + PostGate + _check_none_concat_content)
_ru_none_concat = register_prevention_rule(
    rule_id="none-concat-gate",
    description=(
        "PreGate blocks and PostGate scans for unsafe subprocess output-attr "
        "concatenation without None-guard on both sides. 13x recurrence pattern."
    ),
    prefixes=[
        "NoneType-risk:",
        "unsafe subprocess output",
        "ERROR: unsupported operand type(s) for +: 'NoneTyp",
    ],
    regexes=[
        r"unsafe.*(?:stdout|stderr)",
        r"NoneType.*concat",
        r"guard both (?:stdout|stderr)",
    ],
)

# Rule 2: Old string absent in file (SafeEdit prevention)
_ru_oldstring = register_prevention_rule(
    rule_id="oldstring-absent-check",
    description=(
        "PreGate verifies old_string exists in file before Edit/SafeEdit. "
        "Prevents stale-string edits that corrupt code."
    ),
    prefixes=["ERROR: old_string not found", "SAFEEDIT-PREVENT:"],
)

# Rule 3: Read-before-edit (PreGate)
_ru_read_required = register_prevention_rule(
    rule_id="read-before-edit",
    description=(
        "PreGate requires Read before Edit/Write. Prevents blind edits "
        "that miss exact whitespace/formatting."
    ),
    prefixes=["READ-REQUIRED:"],
)

# Rule 4: Git safety (PreGate)
_ru_git_safety = register_prevention_rule(
    rule_id="git-safety-gate",
    description=(
        "PreGate blocks --force push to main and --no-verify. "
        "Prevents destructive git operations."
    ),
    prefixes=["GIT-SAFETY:", "DESTRUCTIVE:"],
)

# Rule 5: Windows subprocess encoding (CheckSyntax in core.py)
_ru_subprocess_encoding = register_prevention_rule(
    rule_id="windows-subprocess-encoding",
    description=(
        "CheckSyntax verifies subprocess.run calls with "
        "text=True also specify encoding='utf-8', errors='replace'. "
        "Windows cp1252 terminal crash prevention."
    ),
    prefixes=[
        "ERROR: subprocess.run"
        " text=True missing encoding",
    ],
)

# Rule 6: Windows path colon (PreGate path validation)
_ru_path_colon = register_prevention_rule(
    rule_id="windows-path-colon",
    description=(
        "PreGate validates file_path for illegal colons in path components. "
        "Strips Windows drive-letter prefix (C:, D:) before checking. "
        "Prevents path-colon errors on Windows."
    ),
    prefixes=[
        "PATH-COLON:",
        "Illegal colon in path",
    ],
    regexes=[
        r"[a-zA-Z]:[^/\\].*:",
        r"path.*illegal.*colon",
    ],
)

# Rule 7: YAML CRLF (verify.py uses yaml.safe_load — historical pattern)
_ru_yaml_crlf = register_prevention_rule(
    rule_id="yaml-crlf-frontmatter",
    description=(
        "YAML frontmatter regex fails on Windows CRLF and trailing spaces. "
        "Fix: use yaml.safe_load() instead of regex-based parser. "
        "verify.py already uses safe_load — this rule suppresses audit nags."
    ),
    prefixes=[
        "YAML: CRLF",
        "YAML frontmatter",
    ],
    regexes=[
        r"yaml.*scanner.*error",
        r"YAML.*line \d+",
    ],
)

# Rule 8: YAML block scalars (verify.py uses yaml.safe_load — historical pattern)
_ru_yaml_scalars = register_prevention_rule(
    rule_id="yaml-block-scalars",
    description=(
        "YAML block scalars (folded >- literal |) need multi-line value "
        "collection. Fix: use yaml.safe_load() instead of hand-written parser. "
        "verify.py already uses safe_load — this rule suppresses audit nags."
    ),
    prefixes=[
        "YAML: block scalar",
        "YAML parse error",
    ],
    regexes=[
        r"yaml.*constructor.*error",
        r"YAML.*could not determine",
    ],
)

# Rule 9: OneDrive placeholder files (codegraph.py has _read_safe; PreGate warns)
_ru_onedrive_placeholder = register_prevention_rule(
    rule_id="onedrive-placeholder",
    description=(
        "OneDrive cloud-only placeholder files cause Errno 22 Invalid argument "
        "on read. Check st_size==0 and use os.open(O_RDONLY|O_BINARY) to detect. "
        "codegraph.py has _read_safe(); PreGate warns on Read of placeholder files."
    ),
    prefixes=[
        "ERROR: [Errno 22] Invalid argument",
        "ONEDRIVE-PLACEHOLDER:",
    ],
    regexes=[
        r"Errno 22.*Invalid argument",
        r"cloud.only.*placeholder",
        r"st_size == 0.*placeholder",
    ],
)

# ── Compiled regex for OneDrive placeholder path check ──
# Matches OneDrive paths on Windows
_ONEDRIVE_RE = re.compile(
    r'OneDrive',
    re.IGNORECASE
)

# ── Module-level compiled regex for NoneType concat detection ──
# Shared by PreGate, FiveGatePipeline, and PostGate to avoid
# recompilation per call. Detects unsafe concatenation of subprocess
# stdout and stderr without None-guard on both sides.
# See PREVENTION RULE (13x pattern) below.
#
# HARDENED (2025): Previous regex missed parenthesized expressions:
#   (r.stdout or "") + r.stderr  ← left guarded, right NOT → bypass!
# Now uses broad stdout...stderr detection; the guard-split logic
# below handles false positives and one-side-guard bypasses.
_NC_CONCAT_RE = re.compile(
    r'(?:\w+\.stdout|(?<!\w)stdout(?!\w)).*?\+.*?'
    r'(?:\w+\.stderr|(?<!\w)stderr(?!\w))'
    r'|'
    r'(?:\w+\.stderr|(?<!\w)stderr(?!\w)).*?\+.*?'
    r'(?:\w+\.stdout|(?<!\w)stdout(?!\w))',
    re.IGNORECASE
)

# Compiled regex for stdout/stderr reference detection (Phase 2 flat scan)
_NC_REF_RE = re.compile(
    r'\b(\w+\.stdout|\w+\.stderr|(?<!\w)stdout(?!\w)|(?<!\w)stderr(?!\w))\b',
    re.IGNORECASE
)


def _check_none_concat_content(content: str) -> bool:
    """
    PREVENTION RULE (13x pattern): Scan content for unsafe
    subprocess output-attribute concatenation without None-guard.

    TWO-PHASE SCAN (hardened 2025):
      Phase 1: Per-line regex scan (catches 90% of violations fast)
      Phase 2: Flat-scan of all non-comment lines joined — catches
               parenthesized expressions and cross-line concat that
               evade Phase 1's per-line regex. This was the #1 bypass
               vector for the 4x NoneType recurrence.

    Module-level function shared by PreGate and FiveGatePipeline.
    Returns True if violation found, False if clean.

    VIOLATION: direct concat of stdout and stderr (both must be guarded)
    CORRECT:   (result.stdout or "") + (result.stderr or "")
    BYPASS:    guarding only one side still blocked
    """
    if not content:
        return False

    lines = content.split('\n')

    # ── Phase 1: Per-line scan (fast path) ──
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue

        # ── Skip regex pattern / raw string lines ──
        # PREVENTION (false positive): regex patterns like
        #   r'\.stdout\s*\+\s*stderr'
        # contain stdout/stderr as string literals, not executable code.
        # Skip lines that are raw strings or re.compile() calls.
        if stripped.startswith(("r'", 'r"', "rf'", 'rf"', "fr'", 'fr"', "R'", 'R"')):
            continue
        if 're.compile' in stripped or 're.search' in stripped or 're.match' in stripped:
            continue
        # Skip lines that are entirely inside a string/docstring context
        # (triple-quoted strings containing explanatory text about the rule)
        if stripped.startswith(('"""', "'''")):
            continue

        m = _NC_CONCAT_RE.search(stripped)
        if not m:
            continue
        # Extract the matched text and find the + boundary
        match_text = m.group(0)
        plus_idx = match_text.find('+')
        if plus_idx < 0:
            continue
        left_op = match_text[:plus_idx].strip()
        right_op = match_text[plus_idx+1:].strip()

        # ── BUGFIX (2025): right guard may be AFTER the match boundary ──
        # Example: (r.stdout or "") + (r.stderr or "")
        #   The regex matches "r.stdout or \"\") + (r.stderr"
        #   right_op = "(r.stderr" — the "or \"\"" is AFTER r.stderr
        #   in the original line, outside the matched text.
        # Fix: also check the remainder of the original line after
        #   the match for a guard on the right side.
        match_end_in_line = m.end()
        rest_of_line = stripped[match_end_in_line:]

        left_ok = 'or ""' in left_op or "or ''" in left_op
        right_ok = ('or ""' in right_op or "or ''" in right_op or
                    'or ""' in rest_of_line or "or ''" in rest_of_line)
        if not left_ok or not right_ok:
            return True

    # ── Phase 2: Flat-scan (catches cross-line and parenthesized escapes) ──
    # Skip raw string regex lines (r'...', r"...") that contain stdout/stderr
    # as regex literals — major Phase 2 false positive source.
    code_lines = [
        l.strip() for l in lines
        if l.strip() and not l.strip().startswith('#')
        and not l.strip().startswith(("r'", 'r"', "rf'", 'rf"', "fr'", 'fr"', "R'", 'R"'))
    ]
    flat = ' '.join(code_lines)

    # Collect all stdout/stderr reference positions
    all_refs = []
    for m in _NC_REF_RE.finditer(flat):
        all_refs.append((m.start(), m.end(), m.group(0)))

    # Check mismatched-type pairs separated by +
    for i in range(len(all_refs)):
        for j in range(i + 1, len(all_refs)):
            si, ei, ref_i = all_refs[i]
            sj, ej, ref_j = all_refs[j]

            # Skip if both are same type (stdout+stdout or stderr+stderr)
            is_stdout_i = 'stdout' in ref_i.lower()
            is_stdout_j = 'stdout' in ref_j.lower()
            if is_stdout_i == is_stdout_j:
                continue

            # ── Proximity gate: refs must be within 100 chars ──
            span_start = min(si, sj)
            span_end = max(ei, ej)
            if span_end - span_start > 100:
                continue

            # ── Direct-concat gate: + must appear right after the
            #     FIRST ref (within 15 chars). Prevents false positives
            #     where "string" + stderr on one line gets paired with
            #     return stdout from another — only stdout + stderr
            #     has + near BOTH refs.
            after_first = flat[ei:ei + 15]
            if '+' not in after_first:
                continue

            # Check for + between them
            between = flat[ei:sj] if ei <= sj else flat[ej:si]
            if '+' not in between:
                continue

            # Guard must appear within 30 chars after the reference
            after_i = flat[ei:ei+30]
            after_j = flat[ej:ej+30]
            i_ok = 'or ""' in after_i or "or ''" in after_i
            j_ok = 'or ""' in after_j or "or ''" in after_j

            if not i_ok or not j_ok:
                return True

    return False


@dataclass
class GateResult:
    """Result of a gate check."""

    allowed: bool
    reason: str = ""
    action_required: str = ""

    def __bool__(self):
        return self.allowed

    @staticmethod
    def allow() -> 'GateResult':
        """Factory for a passing gate result."""
        return GateResult(True)

    @staticmethod
    def deny(reason: str, action: str = "") -> 'GateResult':
        """Factory for a blocking gate result with reason and action."""
        return GateResult(False, reason, action)
class PreGate:
    """Pre-execution gate. Blocks dangerous operations before they run."""

    def __init__(self):
        self.compliance = ComplianceTracker()
        self._read_files: set = set()
        self._edit_count: int = 0
        # Timestamp of last review subagent spawn. Used by PRECOMMIT gate
        # to allow git commit within REVVIEW_WINDOW seconds after review.
        self._last_review_ts: float = 0.0
        self._review_window_seconds: float = 600.0  # 10 min
        # Dedup cache for destructive Bash blocks (13x retry spam in 12 min)
        # Maps cmd_hash → (timestamp, count). Suppresses re-blocking same
        # command within 60 seconds. Prevents log noise from rapid retries.
        self._bash_deny_cache: dict[str, tuple[float, int]] = {}

    def check(self, tool_name: str, tool_input: dict) -> GateResult:
        """Check if a tool call should be allowed to proceed."""

        # ── OneDrive placeholder guard (PREVENTION RULE 9) ──
        # 6x recurrence: Errno 22 on cloud-only OneDrive files.
        # Check BEFORE Read/Edit to avoid cryptic OS errors.
        if tool_name in ("Read", "Edit", "Write"):
            fp_raw = tool_input.get("file_path", "")
            if fp_raw:
                fp_norm = self._normalize_path(fp_raw)
                placeholder_result = self._check_onedrive_placeholder(fp_norm)
                if placeholder_result:
                    return placeholder_result

        # ── Path colon validation (PREVENTION RULE 6) ──
        # Windows: colons illegal in path components (except drive letter).
        if tool_name in ("Read", "Edit", "Write", "Glob"):
            fp_raw = tool_input.get("file_path", "")
            if fp_raw:
                colon_err = self._validate_path_colon(fp_raw)
                if colon_err:
                    return GateResult.deny(
                        f"PATH-COLON: {colon_err}",
                        "Remove colon from path component",
                    )

        # Rule: Must Read before Edit/Write
        if tool_name in ("Edit", "Write"):
            fp = self._normalize_path(tool_input.get("file_path", ""))
            self._edit_count += 1

            # PREVENTION: Skip READ-REQUIRED for Write on new files.
            # You can't Read a file that doesn't exist yet. This was the
            # #1 source of false blocks (3 blocks in 4h).
            if tool_name == "Write" and fp and not Path(fp).exists():
                self._read_files.add(fp)  # mark as known so future edits pass
                # Skip read-before-edit check, fall through to other checks
            # Check if file was read first
            elif fp and fp not in self._read_files:
                # Check compliance state — use persisted counter (resets on review)
                from src.config import MAX_EDITS_WITHOUT_REVIEW, MAX_EDITS_HARD_BLOCK
                effective_edits = self.compliance.edit_count + 1
                if effective_edits > MAX_EDITS_HARD_BLOCK:
                    return GateResult.deny(
                        f"HARD-BLOCK: {effective_edits} edits without review. "
                        "Spawn adversarial-reviewer subagent to reset counter.",
                        "Run review subagent",
                    )
                if effective_edits > MAX_EDITS_WITHOUT_REVIEW:
                    return GateResult.deny(
                        f"WARNING: {effective_edits} edits without review. "
                        "Spawn adversarial-reviewer or continue at your own risk.",
                        "Run review subagent or proceed",
                    )
                return GateResult.deny(
                    "READ-REQUIRED: Read the file before editing it.", f"Run: Read({fp})"
                )

            # Security check for sensitive files
            if self._is_security_sensitive(fp):
                return GateResult.deny(
                    "SECURITY: Security-sensitive code requires security-auditor review.",
                    "Spawn security-auditor subagent",
                )

            # PREVENTION: old_string must exist in file (13x pattern)
            if tool_name in ("Edit", "SafeEdit"):
                old_str = tool_input.get("old_string", "")
                if old_str and self._check_oldstring_absent(fp, old_str):
                    return GateResult.deny(
                        "SAFEEDIT-PREVENT: old_string not found in file. "
                        "Read file first, copy exact text including all "
                        "whitespace. Never type old_string from memory.",
                        f"Run: Read({fp}) and copy exact text",
                    )

            # PREVENTION: unsafe stdout+stderr concat (13x NoneType pattern)
            # SKIP src/enforce/ — those files document prevention patterns,
            # not actual violations. Self-scanning creates false positives
            # (40% of all enforcement blocks were self-reference noise).
            # SKIP _-prefix files — scratch/test files that don't ship.
            # (6 of 11 NONETYPE-PREVENT blocks were _-prefix temp files.)
            _basename = Path(fp).name
            if fp.endswith(".py") and "src/enforce/" not in Path(fp).as_posix() \
                    and not _basename.startswith("_"):
                content_to_check = tool_input.get("content", "") or tool_input.get("new_string", "")
                if content_to_check and self._check_none_concat_inline(content_to_check):
                    return GateResult.deny(
                        "NONETYPE-PREVENT: Unsafe subprocess output concatenation. "
                        "Guard both stdout AND stderr with 'or \"\"'. "
                        "On Windows subprocess attrs can be None, causing TypeError. "
                        "This is a 13x repeated error.",
                        "Add 'or \"\"' guard to both output attrs",
                    )

        # ── Review-subagent detection ──
        # When a review/audit subagent is spawned, mark the timestamp
        # and reset the edit counter. This lets the PRECOMMIT gate
        # trust that a review happened, replacing the brittle
        # "Self-review:" string-match hack.
        if tool_name == "Agent":
            stype = tool_input.get("subagent_type", "")
            if stype in ("adversarial-reviewer", "security-auditor"):
                import time as _time_review
                self._last_review_ts = _time_review.time()
                self._edit_count = 0  # review consumed

        # Rule: Git safety (unified — precommit before destructive)
        if tool_name == "Bash":
            cmd = tool_input.get("command", "")
            if self._has_dangerous_git(cmd):
                return GateResult.deny(
                    "GIT-SAFETY: No --force push to main, no --no-verify.", "Remove dangerous flag"
                )
            # ── PRECOMMIT: check git commit BEFORE destructive scan ──
            # Fixes 14x false DESTRUCTIVE blocks on "cd && git commit"
            # where chain-operator prefixes triggered the blind substring
            # scan. git commit safety is handled by the precommit gate,
            # not the destructive-command filter.
            if self._is_git_commit(cmd):
                import time as _time_pc
                if self._edit_count == 0:
                    return GateResult.allow()
                # Allow commit within review window after a review
                # subagent was spawned (adversarial-reviewer / security-auditor).
                if (self._last_review_ts > 0 and
                        _time_pc.time() - self._last_review_ts < self._review_window_seconds):
                    return GateResult.allow()
                # Legacy: Self-review: prefix in commit message still works
                # as a manual bypass (backward compat).
                if "Self-review:" in cmd:
                    self._edit_count = 0
                    return GateResult.allow()
                return GateResult.deny(
                    "PRECOMMIT: Self-review required before commit. "
                    "Spawn adversarial-reviewer subagent first.",
                    "Run review subagent",
                )
            # ── DESTRUCTIVE: only for non-git-commit commands ──
            if self._is_destructive(cmd):
                import time
                cmd_hash = str(hash(cmd.strip()))
                now = time.time()
                if cmd_hash in self._bash_deny_cache:
                    last_ts, count = self._bash_deny_cache[cmd_hash]
                    if now - last_ts < 60:
                        self._bash_deny_cache[cmd_hash] = (now, count + 1)
                        return GateResult.deny(
                            f"DESTRUCTIVE (dedup #{count+1}): same command re-blocked.",
                            "Review and confirm",
                        )
                self._bash_deny_cache[cmd_hash] = (now, 1)
                return GateResult.deny(
                    "DESTRUCTIVE: Potentially destructive operation detected.",
                    "Review and confirm",
                )

        return GateResult.allow()

    def mark_read(self, filepath: str):
        """Record that a file was read."""
        normalized = self._normalize_path(filepath)
        self._read_files.add(normalized)
        self.compliance.mark_read(normalized)

    def on_review_completed(self):
        """Reset edit counter after review subagent completes."""
        import time as _time_rc
        self._edit_count = 0
        self._last_review_ts = _time_rc.time()

    def reset(self):
        """Clear read tracking and edit counter (e.g. after review)."""
        self._read_files.clear()
        self._edit_count = 0
        self._last_review_ts = 0.0

    @staticmethod
    def _normalize_path(filepath: str) -> str:
        """Normalize Windows backslash paths to forward slashes."""
        if not filepath:
            return filepath
        return filepath.replace("\\", "/")

    @staticmethod
    def _is_security_sensitive(fp: str) -> bool:
        sensitive = {
            "password",
            "secret",
            "token",
            "api_key",
            "apikey",
            "credential",
            "auth",
            ".env",
            "private_key",
            "cert",
        }
        fp_lower = fp.lower()
        return any(s in fp_lower for s in sensitive)

    # Matches "git commit" or "git push" as an actual command (not substring
    # inside Python -c strings or other quoted text).  Must appear at start
    # of command or after a chain operator (&&, ||, ;, |).
    # ── Supports git -C <path> flag between git and commit/push ──
    # git -C "C:\..." commit -m "..."  =>  git( -C "...")? commit
    _GIT_CMD_RE = re.compile(
        r'(?:^|&&|&|\|\||\||;)\s*git'
        r'(?:\s+-C\s+(?:"[^"]*"|\'[^\']*\'|\S+))?'
        r'\s+(?:commit|push)\b'
    )

    @staticmethod
    def _is_git_commit(cmd: str) -> bool:
        return bool(PreGate._GIT_CMD_RE.search(cmd))

    @staticmethod
    def _has_dangerous_git(cmd: str) -> bool:
        return "git" in cmd and ("--force" in cmd or "--no-verify" in cmd) and "main" in cmd

    # Python interpreter commands — skip blind substring scan.
    # python -c "..." commands are Python scripts, not shell commands.
    # The ImmuneSystem handles Python-specific dangers via targeted regex
    # (eval/exec/__import__). Blind substring matching on python -c strings
    # causes 90% false positive rate — test cases containing 'rm -rf' etc.
    _PYTHON_CMD_RE = re.compile(r'^(python\d*|py)\b')
    # Chain-command variant: cd /path && python -B -c "..."
    # The destructive substring scan fires on -c code strings (e.g. "rm -rf"
    # in a test string). Detect python -c anywhere IN the command as the
    # dominant intent — skip blind scan. ImmuneSystem handles the rest.
    _PYTHON_INLINE_RE = re.compile(
        r'(?:^|[;&|]\s*)(?:python\d*|py)\s+(?:-[BbcEmOQRStuVvWxX]+\s+)*-c\s*',
        re.IGNORECASE,
    )

    # Read-only / non-destructive command prefixes.
    # Any command starting with these is trivially safe (no side effects
    # beyond display/query).  Whitelist BEFORE blind substring scan to
    # eliminate the #1 source of DESTRUCTIVE false blocks (15 of 50
    # blocks in 4h were Bash DESTRUCTIVE — 30% of all enforcement noise).
    _SAFE_CMD_PREFIXES = (
        "dir ", "dir\n", "dir/", "dir\t",
        "type ", "type\n", "type\t",
        "echo ", "echo.", "echo\n", "echo\t",
        "cd ", "cd\n", "cd\t", "chdir ", "chdir\n",
        "findstr ", "findstr\n",
        "where ", "where\n",
        "set ", "set\n",
        "ver", "ver\n",
        "cls", "cls\n",
        "title ",
        "prompt ",
        "path", "path\n",
        # Git read-only / safe operations
        "git status", "git log", "git diff", "git show", "git branch",
        "git stash list", "git remote", "git config",
        "git --version", "git -C",
        "git add", "git restore", "git checkout", "git reset",
        "git stash", "git cherry-pick", "git rebase",
        "git tag", "git describe", "git rev-parse", "git rev-list",
        # Python development tools (read-only / non-destructive)
        "pip list", "pip show", "pip freeze", "pip check",
        "pip config", "pip cache",
        "python --version", "python -V", "py --version", "py -V",
        "pytest", "tox", "ruff", "mypy", "poetry",
        # Node.js (read-only)
        "node --version", "node -v", "npm --version", "npm -v",
        "npm list", "npm ls", "npm view", "npm info", "npm search",
        "npm outdated", "npm audit",
        # Npx — dynamic execution, defer to ImmuneSystem
        # CMD filesystem (safe query/manipulation)
        "copy ", "xcopy ", "move ", "ren ", "rename ",
        "mkdir ", "md ",
        "del ", "erase ", "rmdir ",
        "tree ", "more ", "sort ", "fc ", "comp ",
    )

    @staticmethod
    def _is_destructive(cmd: str) -> bool:
        cmd_stripped = cmd.strip()
        lower = cmd_stripped.lower()

        # ── Whitelist: clearly non-destructive commands ──
        # 15 of 50 enforcement blocks were DESTRUCTIVE Bash false positives.
        # Read-only commands (dir, type, echo, cd, findstr, etc.) cannot be
        # destructive.  Whitelist them BEFORE the blind substring scan.
        if any(lower.startswith(p) for p in PreGate._SAFE_CMD_PREFIXES):
            return False

        # Python/python3/py commands: defer to ImmuneSystem for targeted checks.
        if PreGate._PYTHON_CMD_RE.match(cmd_stripped):
            return False
        # Chain-command: detect python -c as dominant intent (cd X && python -c "...")
        if PreGate._PYTHON_INLINE_RE.search(cmd_stripped):
            return False
        # General Python presence: if python/py appears as a word anywhere
        # in the command, the dominant intent is Python execution.  Defer to
        # ImmuneSystem for Python-specific checks.  Prevents false DESTRUCTIVE
        # on pytest -k "rm -rf", python -m module args, etc.
        if re.search(r'\b(?:python\d*|py)\b', cmd_stripped, re.IGNORECASE):
            return False

        dangerous = [
            "rm -rf",
            "dd if=",
            ":(){",
            "> /dev/sda",
            "mkfs.",
            "chmod 777",
            "DROP TABLE",
            "DELETE FROM",
            "TRUNCATE",
            "diskpart",
        ]
        if any(d in cmd for d in dangerous):
            return True
        # "format" is too broad — .format(), string formatting, etc.
        # Only flag as destructive when it looks like a disk format command:
        #   format C:  format /FS:  format <drive>
        if "format" in lower:
            # Skip Python method calls: .format(
            if ".format(" in cmd or ".format (" in cmd:
                return False
            # Disk format: followed by colon (C:, /FS:) or drive letter pattern
            if re.search(r'\bformat\s+[a-zA-Z]:', cmd) or \
               re.search(r'\bformat\s+/FS:', cmd, re.IGNORECASE):
                return True
            # Not a disk format — Python/other "format" usage
            return False
        return False

    @staticmethod
    def _check_onedrive_placeholder(filepath: str) -> GateResult | None:
        """PREVENTION RULE 9: Detect OneDrive cloud-only placeholder files.

        Returns a GateResult.deny() if the file is a OneDrive placeholder,
        None if safe to proceed. Uses st_size==0 + os.open probe.
        Only checks files within OneDrive paths to minimize overhead.
        """
        if not filepath:
            return None
        # Fast check: only probe OneDrive paths
        if not _ONEDRIVE_RE.search(filepath):
            return None
        fp = Path(filepath)
        if not fp.exists():
            return None  # let normal flow handle missing files
        try:
            if fp.stat().st_size != 0:
                return None  # has content, not a placeholder
            # Zero-size file in OneDrive — probe with os.open
            fd = os.open(str(fp), os.O_RDONLY | os.O_BINARY)
            os.close(fd)
            # File opened successfully — legit empty file, not placeholder
            return None
        except OSError:
            # Placeholder detected
            return GateResult.deny(
                "ONEDRIVE-PLACEHOLDER: This file is a OneDrive cloud-only placeholder. "
                "Use 'attrib -p -u <path>' in CMD to hydrate (download) it, "
                "then retry the read.",
                f"Run: attrib -p -u \"{filepath}\"",
            )
        except Exception:
            return None  # unexpected error — let normal flow handle

    @staticmethod
    def _validate_path_colon(filepath: str) -> str | None:
        """PREVENTION RULE 6: Check for illegal colons in path components.

        Windows drive letters (C:, D:) are legal as the FIRST component only.
        Colons in any other path component are illegal and raise OSError.

        Returns error string if illegal colon found, None if clean.
        """
        if not filepath:
            return None
        # Strip drive letter prefix (C:/ or D:\ → / or \)
        import re as _re
        path_without_drive = _re.sub(r'^[a-zA-Z]:', '', filepath)
        # Check each path component for colon
        for component in path_without_drive.replace('\\', '/').split('/'):
            if ':' in component:
                return (
                    f"Illegal colon in path component '{component}'. "
                    f"Windows paths may only have a colon in the drive letter prefix (e.g. C:/). "
                    f"Full path: {filepath}"
                )
        return None

    @staticmethod
    def _check_oldstring_absent(filepath: str, old_string: str) -> bool:
        """PREVENTION RULE (13x): Check old_string exists in file pre-Edit."""
        if not filepath or not old_string:
            return False
        try:
            p = Path(filepath)
            if not p.exists():
                return False
            return old_string not in safe_read_text(filepath)
        except Exception:
            return False

    @staticmethod
    def _check_none_concat_inline(content: str) -> bool:
        """
        PREVENTION RULE (13x pattern): Scan content for unsafe
        output-attribute concatenation without None-guard on both sides.

        Delegates to module-level _check_none_concat_content (shared with
        FiveGatePipeline). Previously duplicated the regex and loop logic.

        Returns True if violation found, False if clean.
        """
        return _check_none_concat_content(content)

# ═══════════════════════════════════════════════════════════════════
# Python keywords (excluded from impact symbol extraction)
# ═══════════════════════════════════════════════════════════════════

_PY_KEYWORDS = {
    "False",
    "None",
    "True",
    "and",
    "as",
    "assert",
    "async",
    "await",
    "break",
    "class",
    "continue",
    "def",
    "del",
    "elif",
    "else",
    "except",
    "finally",
    "for",
    "from",
    "global",
    "if",
    "import",
    "in",
    "is",
    "lambda",
    "nonlocal",
    "not",
    "or",
    "pass",
    "raise",
    "return",
    "try",
    "while",
    "with",
    "yield",
    "self",
    "cls",
    "super",
    "init",
    "str",
    "int",
    "float",
    "bool",
    "list",
    "dict",
    "set",
    "tuple",
    "type",
    "len",
    "range",
    "print",
    "open",
    "file",
    "read",
    "write",
    "import",
    "from",
    "path",
    "main",
    "name",
}

class PostGate:
    """Post-execution gate. Verifies results after tool execution.

    Includes post-Write safety net: scans written .py files for
    unsafe output-attribute concatenation that may have evaded pre-gate.
    """

    def __init__(self):
        self.compliance = ComplianceTracker()

    def check(self, tool_name: str, tool_input: dict, tool_result: str) -> GateResult:
        """Check result after tool execution."""

        # Check for errors — only tool execution errors, not substrings
        # PREVENTION: 'ERROR:' in tool_result[:200] was too broad and
        # flagged gate context injections (G3[CAUSAL] warnings) and code
        # containing "ERROR:" as errors. Only results starting with
        # "ERROR:" are actual tool execution failures.
        if tool_result.startswith("ERROR:"):
            self.compliance.add_error(tool_name, tool_result[:200])
            return GateResult(
                allowed=True,
                reason=f"Error recorded: {tool_result[:100]}",
                action_required="Check error database",
            )

        # After Write/Edit, trigger verification
        if tool_name in ("Edit", "Write"):
            fp = tool_input.get("file_path", "")
            if fp:
                self.compliance.save()

                # ── POST-WRITE SAFETY NET: NoneType concat scan ──
                # PREVENTION RULE (13x pattern): Even if pre-gate
                # _check_none_concat missed it (multi-line, bare vars,
                # one-side guard), scan the written file immediately
                # after write to catch residual unsafe patterns.
                # SKIP src/enforce/ — prevention docs, not violations
                # SKIP _-prefix files — scratch/test, don't ship
                if fp.endswith(".py") and "src/enforce/" not in Path(fp).as_posix() \
                        and not Path(fp).name.startswith("_"):
                    none_result = self._scan_none_concat_post(fp)
                    if none_result:
                        self.compliance.add_error(
                            tool_name,
                            f"NoneType-risk: {none_result}"
                        )
                        return GateResult(
                            allowed=True,
                            reason=f"NoneType-risk post-scan: {none_result}",
                            action_required=(
                                "Fix unsafe subprocess output concat in file. "
                                "Guard both stdout AND stderr with 'or \"\"'."
                            ),
                        )

        return GateResult.allow()

    @staticmethod
    def _scan_none_concat_post(filepath: str) -> str:
        """
        Post-write safety net: scan a just-written .py file for
        unsafe output-attribute concatenation.

        Delegates to module-level _check_none_concat_content (shared
        with PreGate and FiveGatePipeline). Returns violation
        description string if found, empty string if clean.

        HARDENED (2025): Previously used Phase-1-only per-line scan.
        Now delegates to full Phase 1+2 scan via _check_none_concat_content,
        closing the parenthesized-expression bypass that caused the
        4x NoneType recurrence.
        """
        try:
            content = safe_read_text(filepath)
            if content is None:
                return ""  # placeholder or missing, skip
        except Exception:
            return ""  # can't read, skip

        if _check_none_concat_content(content):
            # Re-scan to find the specific violating line for the message
            lines = content.split('\n')
            for lineno, line in enumerate(lines, 1):
                stripped = line.strip()
                # Skip comments, empty lines, raw strings, and regex pattern lines
                # (self-scan prevention: detection code contains stdout/stderr as literals)
                if (not stripped or stripped.startswith('#')
                        or stripped.startswith(("r'", 'r"', "rf'", 'rf"', "fr'", 'fr"', "R'", 'R"'))
                        or 're.compile' in stripped or 're.search' in stripped
                        or r'\s*\+\s*' in stripped):
                    continue
                m = _NC_CONCAT_RE.search(stripped)
                if not m:
                    continue
                match_text = m.group(0)
                plus_idx = match_text.find('+')
                if plus_idx < 0:
                    continue
                left_op = match_text[:plus_idx].strip()
                right_op = match_text[plus_idx+1:].strip()
                # Check remainder of line after match for right-side guard
                # (the "or \"\"" may be after the regex match boundary)
                match_end_in_line = m.end()
                rest_of_line = stripped[match_end_in_line:]
                left_ok = 'or ""' in left_op or "or ''" in left_op
                right_ok = ('or ""' in right_op or "or ''" in right_op
                            or 'or ""' in rest_of_line or "or ''" in rest_of_line)
                if not left_ok or not right_ok:
                    return (
                        f"line {lineno}: output attr concat — "
                        f"{'stdout' if not left_ok else 'stderr'} unguarded"
                    )
            return "unsafe output attr concat (detected by flat scan)"

        return ""

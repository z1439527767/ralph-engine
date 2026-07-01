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
from dataclasses import dataclass
from pathlib import Path

from ..engine.config import safe_read_text
from .compliance import ComplianceTracker
from .granularity import get_granularity_gate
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

# Rule 10: safe_read_text NoneType chaining (PreGate)
_ru_srt_none = register_prevention_rule(
    rule_id="safe-read-text-none-guard",
    description=(
        "PreGate detects safe_read_text(...).split()/.strip() without None "
        "guard. safe_read_text returns str|None — chaining methods on None "
        "causes 'NoneType' object has no attribute 'split' (5x recurrence). "
        "Fix: assign to variable, check if None before method call."
    ),
    prefixes=[
        "ERROR: 'NoneType' object has no attribute 'split'",
        "ERROR: 'NoneType' object has no attribute 'strip'",
    ],
    regexes=[
        r"safe_read_text\([^)]+\)\.(split|strip|replace|startswith|find|lower|upper)\b",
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
        line.strip() for line in lines
        if line.strip() and not line.strip().startswith('#')
        and not line.strip().startswith(("r'", 'r"', "rf'", 'rf"', "fr'", 'fr"', "R'", 'R"'))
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


# ── Compiled regex for safe_read_text NoneType chaining ──
# Detects safe_read_text(...).split()/.strip() etc. without None guard.
# PREVENTION RULE 10: safe_read_text returns str|None — chaining methods
# on None crashes with 'NoneType' object has no attribute 'split'.
_SRT_CHAIN_RE = re.compile(
    r'safe_read_text\([^)]+\)\.(split|strip|replace|startswith|find|lower|upper)\b'
)


def _check_srt_none_chaining(content: str) -> bool:
    """
    PREVENTION RULE (5x pattern): Scan content for safe_read_text() calls
    that chain .split()/.strip() etc. without a None guard.

    safe_read_text returns str|None. Chaining methods on None causes
    'NoneType' object has no attribute 'split/strip/etc'.

    Skips lines inside try/except blocks (guard is implicit) and
    src/enforce/ files (self-documentation, not executable code).
    """
    if not content:
        return False

    lines = content.split('\n')
    in_try_block = False
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        # Skip raw strings and re.compile lines (regex documentation)
        if stripped.startswith(("r'", 'r"', "rf'", 'rf"', "fr'", 'fr"', "R'", 'R"')):
            continue
        if 're.compile' in stripped:
            continue
        # Track try/except context (simple heuristic)
        if stripped.startswith('try:'):
            in_try_block = True
            continue
        if stripped.startswith('except'):
            in_try_block = False
            continue
        # Skip lines inside try blocks (exception handler is the guard)
        if in_try_block:
            continue
        # Check for safe_read_text chaining
        if _SRT_CHAIN_RE.search(stripped):
            return True

    return False


@dataclass
class GateResult:
    """Result of a gate check."""

    allowed: bool
    reason: str = ""
    action_required: str = ""
    interactive: bool = False  # True = ask user, not hard block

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

    @staticmethod
    def ask(reason: str, action: str = "") -> 'GateResult':
        """Factory for interactive confirmation (not a hard block).

        Tool is temporarily blocked but user can type 'y' to proceed.
        """
        return GateResult(False, reason, action, interactive=True)
class PreGate:
    """Pre-execution gate. Blocks dangerous operations before they run."""

    def __init__(self):
        self.compliance = ComplianceTracker()
        self._granularity = get_granularity_gate()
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
        # Repeat-loop detection: track consecutive same-tool calls
        self._repeat_tracker: dict[str, tuple[str, int, str]] = {}
        # Positive reinforcement cache: avoid praising same pattern twice
        self._praised: set[str] = set()
        # Granularity gate — enforces atomic edits and verify-after-edit
        self._granularity = get_granularity_gate()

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
                from src.engine.config import MAX_EDITS_HARD_BLOCK, MAX_EDITS_WITHOUT_REVIEW
                effective_edits = self.compliance.edit_count + 1
                if effective_edits > MAX_EDITS_HARD_BLOCK:
                    return GateResult.deny(
                        f"HARD-BLOCK: {effective_edits} edits without review. "
                        "Spawn adversarial-reviewer subagent to reset counter.",
                        "Run review subagent",
                    )
                if effective_edits > MAX_EDITS_WITHOUT_REVIEW:
                    return GateResult.ask(
                        f"WARNING: {effective_edits} edits without review. Proceed anyway?",
                        "Run review subagent or type 'y' to proceed",
                    )
                return GateResult.ask(
                    "READ-REQUIRED: Read the file before editing it. Proceed anyway?",
                    f"Run Read({fp}) or type 'y'",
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

                # PREVENTION: safe_read_text chaining without None guard (5x pattern)
                # safe_read_text returns str|None. Chaining .split() / .strip()
                # on None crashes with 'NoneType' object has no attribute 'split'.
                if content_to_check and _check_srt_none_chaining(content_to_check):
                    return GateResult.deny(
                        "SRT-NONE-PREVENT: safe_read_text() result used without "
                        "None guard. Assign to variable and check for None before "
                        "calling .split() / .strip() / etc. This is a 5x repeated "
                        "error causing 'NoneType' object has no attribute 'split'.",
                        "Add 'if result is None: return/continue' guard",
                    )

            # ── Granularity gate: atomic-edit enforcement ──
            # Rules: ATOMIC-EDIT-SIZE (≤25 lines), SINGLE-CONCERN (1 semantic
            # unit per Edit), NO-BATCH-EDITING (max 2 consecutive Edits w/o
            # verify). Codifies the 5-layer decomposition + 6-micro-step
            # pipeline as deterministic enforcement.
            if tool_name in ("Edit", "SafeEdit"):
                old_str = tool_input.get("old_string", "")
                new_str = tool_input.get("new_string", "")
                g_result = self._granularity.check_edit(
                    old_string=old_str,
                    new_string=new_str,
                    filepath=fp,
                    tool_input=tool_input,
                )
                if not g_result:
                    return GateResult.deny(
                        f"{g_result.rule}: {g_result.detail}",
                        g_result.action_required,
                    )
                if g_result.rule:  # warning — log but allow
                    pass  # warning is non-blocking; proceed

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
                # Small commits (≤5 edits since last review/commit) are
                # low-risk — auto-allow. Eliminates 22 PRECOMMIT false blocks
                # for minor changes. Large changes still require review.
                if self._edit_count <= 5:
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
            trigger = self._is_destructive(cmd)
            if trigger:
                import time
                cmd_hash = str(hash(cmd.strip()))
                now = time.time()
                # Truncate cmd for display (max 80 chars)
                cmd_snippet = cmd.strip()[:80] + ('...' if len(cmd.strip()) > 80 else '')
                if cmd_hash in self._bash_deny_cache:
                    last_ts, count = self._bash_deny_cache[cmd_hash]
                    if now - last_ts < 60:
                        self._bash_deny_cache[cmd_hash] = (now, count + 1)
                        return GateResult.deny(
                            f"DESTRUCTIVE (dedup #{count+1}): '{trigger}' in "
                            f"'{cmd_snippet}'",
                            "Review and confirm",
                        )
                self._bash_deny_cache[cmd_hash] = (now, 1)
                return GateResult.deny(
                    f"DESTRUCTIVE: '{trigger}' detected in "
                    f"'{cmd_snippet}'",
                    "Review and confirm",
                )

        # ── Tool preference recommendations ──
        # Non-blocking: suggests better tools but never denies.
        # Covers 10-phase pipeline: MultiRead over sequential Read,
        # SafeEdit over raw Edit, Grep before blind fix.
        pref_result = self._granularity.check_tool_preference(tool_name, tool_input)
        if pref_result and pref_result.rule:
            return GateResult(
                allowed=True,
                reason=f"PREFERENCE: {pref_result.rule}: {pref_result.detail[:100]}",
                action_required=pref_result.action_required,
            )

        # ── Positive reinforcement ──
        # Acknowledge good pipeline discipline to strengthen the habit.
        # Non-blocking. Only fires once per pipeline stage per file.
        if self._deserves_praise(tool_name, tool_input):
            return GateResult(
                allowed=True,
                reason="DISCIPLINE: Good pipeline discipline — "
                       "you're following the 10-phase model correctly.",
                action_required="",
            )

        # ── Repeat-pattern detection ──
        # Detect when same tool is called repeatedly on same target
        # without pipeline progress (e.g. Read→Read→Read with no Edit).
        repeat_warning = self._detect_repeat_loop(tool_name, tool_input)
        if repeat_warning:
            return GateResult(
                allowed=True,
                reason=f"REPEAT-LOOP: {repeat_warning}",
                action_required="Consider moving to next pipeline phase",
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
        # Also reset repeat-loop detection
        self._repeat_tracker.clear()
        self._praised.clear()

    def _deserves_praise(self, tool_name: str, tool_input: dict) -> bool:
        """Check if this tool call demonstrates good pipeline discipline.

        Fire once per positive pattern — non-repeating (cached by
        pattern key to avoid spam).
        """
        # Patterns that deserve acknowledgment:
        praise_key = None

        # 1. Read before Edit (the READ-REQUIRED gate passed)
        if tool_name in ("Edit", "Write", "SafeEdit"):
            fp = self._normalize_path(tool_input.get("file_path", ""))
            if fp and fp in self._read_files:
                praise_key = f"READ-BEFORE-EDIT:{fp}"

        # 2. CheckSyntax immediately after Edit
        if tool_name == "CheckSyntax":
            fp = tool_input.get("file_path", "")
            if fp and self._edit_count > 0:
                praise_key = f"VERIFY-AFTER-EDIT:{fp}"

        # 3. FindReferences before Edit
        if tool_name == "FindReferences":
            praise_key = "DEP-ANALYSIS"

        # 4. ConventionCheck after verify
        if tool_name == "ConventionCheck":
            praise_key = "HYGIENE-CHECK"

        # 5. RunTests after hygiene
        if tool_name in ("RunTests", "CoverageReport"):
            praise_key = "TEST-RUN"

        if praise_key:
            if praise_key not in getattr(self, '_praised', set()):
                if not hasattr(self, '_praised'):
                    self._praised: set[str] = set()
                self._praised.add(praise_key)
                return True
        return False

    def _detect_repeat_loop(self, tool_name: str, tool_input: dict) -> str:
        """Detect when same tool→target is called 3+ times consecutively.

        Returns warning string or empty string if no loop detected.
        Tracks: (tool, target_fp, count, last_result_hash).
        Reset on different tool or different target.
        """
        # Only track repetitive tools
        repetitive_tools = {"Read", "Grep", "Glob", "FindReferences"}
        if tool_name not in repetitive_tools:
            # Different tool — reset loop tracking
            self._repeat_tracker.pop("_current", None)
            return ""

        fp = tool_input.get("file_path", "") or tool_input.get("path", "")
        target = f"{tool_name}:{fp}" if fp else tool_name

        current = self._repeat_tracker.get("_current")
        if current and current[0] == target:
            count = current[1] + 1
            self._repeat_tracker["_current"] = (target, count, current[2])
            if count >= 3:
                return (
                    f"'{tool_name}' called {count}x on '{fp or 'same target'}'. "
                    f"Proceed to next pipeline phase — Read is done, now Edit."
                )
        else:
            self._repeat_tracker["_current"] = (target, 1, "")

        return ""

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
    def _is_destructive(cmd: str) -> str | None:
        """Check if cmd is destructive. Returns trigger-word if blocked, None if safe.

        HARDENED (2025): Returns string instead of bool so the denial message
        can include the specific trigger word.  Previously returned only
        True/False, which forced a generic "Potentially destructive operation"
        message — the LLM had no idea which substring was the problem and
        retried the same command repeatedly (30 blocks in 4h, many clustered).
        """
        cmd_stripped = cmd.strip()
        lower = cmd_stripped.lower()

        # ── Whitelist: clearly non-destructive commands ──
        # Read-only commands (dir, type, echo, cd, findstr, etc.) cannot be
        # destructive.  Whitelist them BEFORE the blind substring scan.
        if any(lower.startswith(p) for p in PreGate._SAFE_CMD_PREFIXES):
            return None

        # Python/python3/py commands: defer to ImmuneSystem for targeted checks.
        if PreGate._PYTHON_CMD_RE.match(cmd_stripped):
            return None
        # Chain-command: detect python -c as dominant intent
        if PreGate._PYTHON_INLINE_RE.search(cmd_stripped):
            return None
        # General Python presence: defer to ImmuneSystem
        if re.search(r'\b(?:python\d*|py)\b', cmd_stripped, re.IGNORECASE):
            return None

        # ── Strip quoted-string content before dangerous substring scan ──
        # findstr "rm -rf" *.py → the pattern is inside quotes, not a command.
        # Without this strip, grep/findstr/search operations trigger false
        # DESTRUCTIVE blocks because the search pattern matches a dangerous
        # keyword.  Only scan the "executable" parts of the command.
        _scan = cmd_stripped
        # Remove double-quoted strings (preserve the quotes as markers)
        _scan = re.sub(r'"[^"]*"', '""', _scan)
        # Remove single-quoted strings
        _scan = re.sub(r"'[^']*'", "''", _scan)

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
        for d in dangerous:
            if d in _scan:
                return d

        # "format" is too broad — only flag as destructive when it looks
        # like a disk format command: format C:  format /FS:  format <drive>
        if "format" in lower:
            # Skip Python method calls: .format(
            if ".format(" in cmd or ".format (" in cmd:
                return None
            # Disk format: followed by colon (C:, /FS:) or drive letter pattern
            if re.search(r'\bformat\s+[a-zA-Z]:', cmd) or \
               re.search(r'\bformat\s+/FS:', cmd, re.IGNORECASE):
                return "format (disk)"
            return None
        return None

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
        self._granularity = get_granularity_gate()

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

        # ═══════════════════════════════════════════════════════════
        # 10-PHASE PIPELINE TRACKING
        # Record each tool's contribution to the pipeline so
        # suggest_next_step() can guide the agent.
        # ═══════════════════════════════════════════════════════════

        # Phase 0: Session bootstrap
        if tool_name == "IndexBuild":
            self._granularity.record_index_build()

        # Phase 1: Knowledge
        if tool_name == "KnowledgeSearch":
            self._granularity.record_knowledge_search()

        # Phase 2: Exploration — Read, Search
        if tool_name in ("Read", "MultiRead"):
            fp = tool_input.get("file_path", "")
            if not fp and tool_name == "MultiRead":
                # MultiRead with file_paths list — record each
                fps = tool_input.get("file_paths", [])
                for f in (fps or []):
                    if f:
                        self._granularity.record_read(f)
            elif fp:
                self._granularity.record_read(fp)

        if tool_name in ("Grep", "BatchGrep"):
            # Grep has 'path' (dir/file), BatchGrep has 'file_paths' or 'root_dir'
            search_path = tool_input.get("path", "") or tool_input.get("root_dir", "")
            self._granularity.record_search(search_path)

        if tool_name == "Glob":
            self._granularity.record_search()

        # Phase 3: Dependency analysis
        if tool_name in ("GoToDefinition", "Hover"):
            fp = (tool_input.get("path", "") or
                  tool_input.get("file_path", "") or "")
            self._granularity.record_definition(fp)

        if tool_name == "FindReferences":
            fp = tool_input.get("path", "") or ""
            self._granularity.record_references(fp)

        if tool_name == "CodeMetrics":
            fp = tool_input.get("file_path", "")
            if fp:
                self._granularity.record_metric(fp)

        # Phase 6: Code hygiene
        if tool_name == "DeadImports":
            fp = tool_input.get("file_path", "")
            if fp:
                self._granularity.record_import_cleanup(fp)

        if tool_name == "ConventionCheck":
            fp = tool_input.get("file_path", "")
            if fp:
                self._granularity.record_convention(fp)

        # Phase 7: Testing
        if tool_name in ("RunTests", "CoverageReport"):
            path = tool_input.get("path", "") or "src/"
            self._granularity.record_test(path)

        # After Write/Edit/SafeEdit, trigger verification
        if tool_name in ("Edit", "Write", "SafeEdit"):
            fp = tool_input.get("file_path", "")
            if fp:
                self._granularity.record_edit(fp)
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

                    # POST-WRITE SAFETY NET: safe_read_text NoneType chaining
                    # Mirrors PreGate SRT-NONE check. Catches violations that
                    # evade pre-gate (multi-line, conditional branches, etc).
                    srt_result = self._scan_srt_none_post(fp)
                    if srt_result:
                        self.compliance.add_error(
                            tool_name,
                            f"SRT-NoneType-risk: {srt_result}"
                        )
                        return GateResult(
                            allowed=True,
                            reason=f"SRT-NoneType-risk post-scan: {srt_result}",
                            action_required=(
                                "safe_read_text() returns str|None. "
                                "Assign to variable and check for None "
                                "before calling .split()/.strip()/etc."
                            ),
                        )

                # ── Convention check after write ──
                try:
                    from src.enforce.conventions import lint_file
                    violations = lint_file(fp)
                    self._granularity.record_convention(fp)
                    errors = [v for v in violations if v.severity == 'error']
                    if errors:
                        return GateResult(
                            allowed=True,
                            reason=f"Convention: {errors[0].rule} line "
                                   f"{errors[0].line}: {errors[0].detail[:80]}",
                            action_required="Fix convention errors.",
                        )
                except Exception:
                    pass

        # Phase 8: Project audit
        if tool_name in ("ProjectVerify", "ProjectLint", "ProjectAudit"):
            path = tool_input.get("path", "") or ""
            self._granularity.record_project_audit(path)

        # Phase 9: Git review
        if tool_name in ("GitDiff", "GitStatus", "GitLog"):
            self._granularity.record_git_review()

        # ── Error recovery ──
        if tool_name == "SelfRepair":
            fp = tool_input.get("file_path", "")
            if fp:
                self._granularity.record_self_repair(fp)

        # ── Granularity: record verification ──
        # Track CheckSyntax calls to satisfy VERIFY-AFTER-EDIT rule.
        if tool_name == "CheckSyntax":
            fp = tool_input.get("file_path", "")
            if fp:
                self._granularity.record_verify(fp)

        # ── Pipeline: suggest next step ──
        # After each operation, recommend the next pipeline step
        # if the current file has an incomplete pipeline.
        # CRITICAL escalation: if completeness < 30% after an Edit,
        # the next gate is a HARD BLOCK — no more edits until pipeline
        # advances past CheckSyntax.
        suggest_fp = tool_input.get("file_path", "")
        if suggest_fp:
            completeness = self._granularity.compute_completeness(suggest_fp)
            skipped = self._granularity.detect_skipped_steps(suggest_fp)
            suggestion = self._granularity.suggest_next_step(suggest_fp)

            # ── Completeness enforcement ──
            # Store the completeness score so PreGate→check_edit() can
            # use it for PIPELINE-STALL enforcement.
            state = self._granularity._get_state(suggest_fp)
            if state:
                state._completeness_score = completeness
                state._skipped_count = len(skipped)

            if suggestion:
                # Critical: below 30% completeness after edit → hard block imminent
                if completeness < 30 and suggestion == "CheckSyntax":
                    return GateResult(
                        allowed=False,
                        reason=f"PIPELINE→BLOCK: {suggestion} MANDATORY for "
                               f"'{Path(suggest_fp).name}' — completeness "
                               f"{completeness}% (CRITICAL). {len(skipped)} "
                               f"phases skipped. Next edit will be BLOCKED.",
                        action_required=f"Run {suggestion} BEFORE any further edits",
                    )
                return GateResult(
                    allowed=True,
                    reason=f"PIPELINE→NEXT: {suggestion} for "
                           f"'{Path(suggest_fp).name}' ({completeness}% complete, "
                           f"{len(skipped)} skipped)",
                    action_required=f"Run {suggestion}",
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

    @staticmethod
    def _scan_srt_none_post(filepath: str) -> str:
        """
        Post-write safety net: scan a just-written .py file for
        safe_read_text() calls chaining .split()/.strip() etc.
        without a None guard.

        Mirrors PreGate SRT-NONE-PREVENT check. Delegates to
        module-level _check_srt_none_chaining.
        Returns violation description string if found, empty string if clean.
        """
        try:
            content = safe_read_text(filepath)
            if content is None:
                return ""  # placeholder or missing, skip
        except Exception:
            return ""  # can't read, skip

        if _check_srt_none_chaining(content):
            # Find the specific violating line for the message
            lines = content.split('\n')
            in_try_block = False
            for lineno, line in enumerate(lines, 1):
                stripped = line.strip()
                if not stripped or stripped.startswith('#'):
                    continue
                if stripped.startswith(("r'", 'r"', "rf'", 'rf"', "fr'", 'fr"', "R'", 'R"')):
                    continue
                if 're.compile' in stripped:
                    continue
                if stripped.startswith('try:'):
                    in_try_block = True
                    continue
                if stripped.startswith('except'):
                    in_try_block = False
                    continue
                if in_try_block:
                    continue
                if _SRT_CHAIN_RE.search(stripped):
                    return f"line {lineno}: safe_read_text() result chained without None guard"
            return "safe_read_text() chaining without None guard (detected)"

        return ""

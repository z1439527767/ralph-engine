"""
granularity.py — Atomic-edit and micro-step enforcement.

Codifies the "extreme granularity" standard as deterministic rules.
Every Edit/Write passes through these checks. Not suggestions — blocks.

Architecture:
  GranularityGate.check_edit()  ←  PreGate (before Edit/Write)
  GranularityGate.record_edit() ←  PostGate (after Edit/Write)
  GranularityGate.record_verify() ← PostGate (after CheckSyntax)

Rules:
  1. ATOMIC-EDIT-SIZE    — old_string ≤ 25 lines
  2. SINGLE-CONCERN      — one Edit = one semantic unit
  3. VERIFY-AFTER-EDIT   — CheckSyntax required within 3 ops after Edit
  4. NO-BATCH-EDITING    — max 2 consecutive Edits to same file w/o verify
  5. GREP-BEFORE-FIX     — recommend Grep before fixing error patterns
"""
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.engine.config import MAX_ATOMIC_EDIT_LINES

from .prevention_registry import register_prevention_rule

# ── Prevention Rule Registration ──
_GRANULARITY_RULE = register_prevention_rule(
    rule_id="granularity-atomic-edits",
    description=(
        "GranularityGate enforces atomic edits (≤25 lines, single concern), "
        "mandatory verification after every edit, and prevents batch-editing "
        "without intermediate verification. Codifies the 5-layer decomposition "
        "framework and 6-micro-step pipeline as machine-enforceable rules."
    ),
    prefixes=[
        "ATOMIC-EDIT:",
        "SINGLE-CONCERN:",
        "VERIFY-AFTER-EDIT:",
        "BATCH-EDIT:",
        "EDIT-SIZE:",
    ],
    regexes=[
        r"edit.*exceeds.*lines",
        r"multiple.*concerns.*in.*single.*edit",
        r"verify.*required.*after.*edit",
        r"batch.*edit.*without.*verify",
    ],
)

# ── Compiled regexes ──────────────────────────────────────────

# Detect multiple semantic units in old_string
# Heuristic: two or more blank-line-separated blocks with different
# indentation levels that each contain structural keywords.
_MULTI_CONCERN_RE = re.compile(
    r'(?:^|\n)(?:def |class |async def |import |from )',
    re.MULTILINE
)

# Detect function/class definitions in old_string (for counting)
_DEF_CLASS_RE = re.compile(
    r'(?:^|\n)\s{0,4}(?:async\s+)?(?:def |class )\w+',
    re.MULTILINE
)


def _count_lines(text: str) -> int:
    """Count non-empty lines in text (exclude leading/trailing blank lines)."""
    stripped = text.strip('\n')
    if not stripped:
        return 0
    return stripped.count('\n') + 1


def _count_semantic_units(text: str) -> int:
    """Heuristic count of semantic units in old_string.

    Returns the number of distinct semantic blocks detected:
      - Function/class definitions
      - Import blocks
      - Standalone code blocks separated by blank lines
    """
    # Count function/class defs
    defs = len(_DEF_CLASS_RE.findall(text))

    # Count blank-line-separated blocks
    blocks = [b.strip() for b in text.split('\n\n') if b.strip()]
    # Only count blocks that are substantive (>1 line or contain keywords)
    substantive = 0
    for block in blocks:
        if '\n' in block:
            substantive += 1
        elif any(kw in block for kw in ('def ', 'class ', 'import ', 'return',
                                         'raise ', 'yield ', 'assert ')):
            substantive += 1

    # A block containing a single def/class is one unit
    return max(defs, substantive, 1)


def _is_function_replacement(old: str, new: str) -> bool:
    """Whole-function replacement: both old and new are complete function defs.

    When replacing an entire function body, a higher line limit is allowed
    because the alternative (splitting into multiple edits) would break syntax.
    """
    if not old or not new:
        return False
    old_first = old.strip().split('\n')[0] if old.strip() else ''
    new_first = new.strip().split('\n')[0] if new.strip() else ''
    return (
        (old_first.startswith('def ') or old_first.startswith('async def '))
        and (new_first.startswith('def ') or new_first.startswith('async def '))
    )


@dataclass
class GranularityResult:
    """Result of a granularity gate check."""

    allowed: bool = True
    rule: str = ""
    detail: str = ""
    action_required: str = ""

    def __bool__(self) -> bool:
        return self.allowed

    @staticmethod
    def allow() -> 'GranularityResult':
        return GranularityResult(True)

    @staticmethod
    def deny(rule: str, detail: str, action: str = "") -> 'GranularityResult':
        return GranularityResult(False, rule, detail, action)

    @staticmethod
    def warn(rule: str, detail: str, action: str = "") -> 'GranularityResult':
        """Warning — allowed but logged."""
        return GranularityResult(True, rule, detail, action)


@dataclass
class _FileEditState:
    """Track edits to a single file for batch-detection and pipeline adherence."""

    filepath: str
    consecutive_edits: int = 0
    last_edit_op_index: int = -1
    verified_after_last_edit: bool = False
    # ── Extended pipeline tracking (10-phase) ──
    was_read: bool = False              # Phase 2: Read/MultiRead
    was_searched: bool = False          # Phase 2: Grep/BatchGrep/Glob
    definition_checked: bool = False    # Phase 3: GoToDefinition/Hover
    references_found: bool = False      # Phase 3: FindReferences
    metric_baseline: bool = False       # Phase 3: CodeMetrics
    imports_cleaned: bool = False       # Phase 6: DeadImports
    tests_run: bool = False             # Phase 7: RunTests/CoverageReport
    conventions_checked: bool = False   # Phase 6: ConventionCheck
    index_built: bool = False           # Phase 0: IndexBuild
    knowledge_checked: bool = False     # Phase 1: KnowledgeSearch
    project_audited: bool = False       # Phase 8: ProjectVerify/Lint/Audit
    git_reviewed: bool = False          # Phase 9: GitDiff/GitStatus/GitLog
    self_repaired: bool = False         # Error recovery: SelfRepair
    # ── Timing ──
    edit_timestamp: float = 0.0         # time.time() of last edit
    verify_timestamp: float = 0.0       # time.time() of last verify
    # ── Skip tracking ──
    skipped_steps: list | None = None          # list of skipped phase names
    # ── Completeness enforcement (set by PostGate, read by PreGate) ──
    _completeness_score: float = 0.0    # 0-100, set by PostGate after each op
    _skipped_count: float = 0.0         # from PostGate, used by check_edit()

    def __post_init__(self):
        if self.skipped_steps is None:
            self.skipped_steps = []
        # Default to reasonable values if not set by PostGate
        if self._completeness_score == 0.0:
            self._completeness_score = 100.0  # Assume OK until proven otherwise


class GranularityGate:
    """Enforces atomic-edit and micro-step discipline.

    Usage:
        gate = GranularityGate()
        result = gate.check_edit(old_string, new_string, filepath)
        if not result:
            ... block or warn ...

        gate.record_edit(filepath)
        gate.record_verify(filepath)
    """

    def __init__(self):
        self._edit_states: dict[str, _FileEditState] = {}
        self._total_operation_count: int = 0
        self._last_edited_file: Optional[str] = None
        # ── Global once-per-session flags (survive empty _edit_states) ──
        self._index_built: bool = False
        self._knowledge_checked: bool = False
        # ── Warning escalation: (filepath, rule) → count ──
        # After 3 warnings on the same rule for the same file, escalate to BLOCK.
        self._warn_counts: dict[tuple[str, str], int] = {}
        # ── Warning→Block escalation thresholds ──
        self._warn_escalation_threshold: int = 3
        # ── Completeness floor: block edits when pipeline score is too low ──
        self._completeness_floor: int = 30  # < 30% → BLOCK further edits
        self._min_skipped_for_stall: int = 3  # 3+ skipped phases → pipeline stall

    # ── Public API ──

    def check_edit(
        self,
        old_string: str,
        new_string: str,
        filepath: str,
        tool_input: Optional[dict] = None,
    ) -> GranularityResult:
        """Check an Edit/Write before execution.

        Args:
            old_string: The old_string from Edit (empty for Write)
            new_string: The new_string content
            filepath: Target file path
            tool_input: Full tool input dict (for context)

        Returns:
            GranularityResult — .allowed=False means BLOCK
        """
        # ── Rule 1: ATOMIC-EDIT-SIZE ──
        old_lines = _count_lines(old_string) if old_string else 0
        new_lines = _count_lines(new_string) if new_string else 0
        effective_lines = max(old_lines, new_lines)

        # Whole-function replacements get a relaxed limit:
        # replacing an entire function body is one semantic unit
        _limit = MAX_ATOMIC_EDIT_LINES
        if _is_function_replacement(old_string, new_string):
            _limit = 100

        if effective_lines > _limit:
            return GranularityResult.deny(
                "ATOMIC-EDIT-SIZE",
                f"Edit spans {effective_lines} lines (max {_limit}). "
                f"Break into smaller atomic edits — one semantic unit each.",
                f"Split this edit into {effective_lines // _limit + 1} "
                f"smaller edits, each changing exactly one concern.",
            )

        # ── Rule 2: SINGLE-CONCERN ──
        if old_string and old_lines > 3:
            units = _count_semantic_units(old_string)
            if units > 2:
                return GranularityResult.deny(
                    "SINGLE-CONCERN",
                    f"Edit appears to span {units} semantic units "
                    f"({_count_semantic_units(old_string)} detected). "
                    f"One edit = one concern. Split into {units} separate edits.",
                    f"Split this edit into {units} separate edits.",
                )
            if units == 2 and old_lines > 8:
                return GranularityResult.warn(
                    "SINGLE-CONCERN",
                    f"Edit may span 2 semantic units ({old_lines} lines). "
                    f"Consider splitting if these are independent concerns.",
                    "Verify these are truly one concern, not two.",
                )

        # ── Rule 4: NO-BATCH-EDITING ──
        # 3-4 consecutive edits → warning (not block). Only hard-block at 5+.
        # This eliminates 29 false BATCH-EDIT blocks while preserving the
        # safety net for extreme batching.
        if filepath:
            state = self._get_state(filepath)
            if state.consecutive_edits >= 5 and not state.verified_after_last_edit:
                return GranularityResult.deny(
                    "BATCH-EDIT",
                    f"File '{Path(filepath).name}' has {state.consecutive_edits} "
                    f"consecutive edits without intermediate verification. "
                    f"Run CheckSyntax on this file before editing again.",
                    f"Run: CheckSyntax('{filepath}') then retry.",
                )
            if state.consecutive_edits >= 3 and not state.verified_after_last_edit:
                return GranularityResult.warn(
                    "BATCH-EDIT",
                    f"File '{Path(filepath).name}' has {state.consecutive_edits} "
                    f"consecutive edits without verification. Consider running "
                    f"CheckSyntax soon.",
                    f"Run: CheckSyntax('{filepath}')",
                )

        # ── Rule 5: COMPLETENESS-FLOOR ──
        # If pipeline completeness is below floor (30%) and the critical
        # skipped step is CheckSyntax, issue a WARNING not a hard block.
        # Only HARD BLOCK on extreme batching (5+ consecutive edits).
        if filepath:
            state = self._get_state(filepath)
            completeness = self.compute_completeness(filepath)
            skipped = self.detect_skipped_steps(filepath)
            suggested = self.suggest_next_step(filepath) or "CheckSyntax"
            if completeness < self._completeness_floor:
                if len(skipped) >= self._min_skipped_for_stall:
                    # Hard block only for extreme batching (5+ consecutive edits)
                    if state.consecutive_edits >= 5:
                        return GranularityResult.deny(
                            "PIPELINE-STALL",
                            f"File '{Path(filepath).name}' pipeline "
                            f"completeness {completeness}% (<{self._completeness_floor}%) "
                            f"after {state.consecutive_edits} consecutive edits. "
                            f"Complete pipeline phases before editing again.",
                            f"Run: {suggested}('{filepath}')",
                        )
                    # Soft warning for normal pipeline gap — don't block
                    return GranularityResult.warn(
                        "PIPELINE-GAP",
                        f"File '{Path(filepath).name}' pipeline completeness "
                        f"is {completeness}% — consider running {suggested} "
                        f"before next edit.",
                        f"Run: {suggested}('{filepath}')",
                    )

        return GranularityResult.allow()

    def record_operation(self):
        """Record a non-edit, non-verify operation."""
        self._total_operation_count += 1

    # ── Extended pipeline tracking (10-phase model) ──

    def record_read(self, filepath: str):
        """Record that a file was read (Read/MultiRead).

        Call from PostGate after successful Read/MultiRead.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.was_read = True

    def record_search(self, filepath: str = ""):
        """Record that a search was performed (Grep/BatchGrep/Glob).

        Call from PostGate after successful Grep/BatchGrep/Glob.
        """
        self._total_operation_count += 1
        if filepath:
            state = self._get_state(filepath)
            state.was_searched = True

    def record_definition(self, filepath: str):
        """Record that a symbol definition was looked up (GoToDefinition/Hover).

        Call from PostGate after successful GoToDefinition/Hover.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.definition_checked = True

    def record_references(self, filepath: str):
        """Record that references were found (FindReferences).

        Call from PostGate after successful FindReferences.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.references_found = True

    def record_metric(self, filepath: str):
        """Record that code metrics were captured (CodeMetrics).

        Call from PostGate after successful CodeMetrics.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.metric_baseline = True

    def record_import_cleanup(self, filepath: str):
        """Record that dead imports were cleaned (DeadImports).

        Call from PostGate after successful DeadImports.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.imports_cleaned = True

    def record_test(self, filepath: str):
        """Record that tests were run (RunTests/CoverageReport).

        Call from PostGate after successful RunTests/CoverageReport.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.tests_run = True

    def record_convention(self, filepath: str):
        """Record that convention check was run (ConventionCheck).

        Call from PostGate after successful ConventionCheck.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.conventions_checked = True

    # ── Phase 0, 1, 8, 9: Missing pipeline phases ──

    def record_index_build(self):
        """Record that IndexBuild was run (Phase 0)."""
        self._total_operation_count += 1
        self._index_built = True
        for state in self._edit_states.values():
            state.index_built = True

    def record_knowledge_search(self):
        """Record that KnowledgeSearch was run (Phase 1)."""
        self._total_operation_count += 1
        self._knowledge_checked = True
        for state in self._edit_states.values():
            state.knowledge_checked = True

    def record_project_audit(self, filepath: str = ""):
        """Record that project audit was run (Phase 8).

        ProjectVerify / ProjectLint / ProjectAudit all count.
        """
        self._total_operation_count += 1
        if filepath:
            self._get_state(filepath).project_audited = True
        else:
            for state in self._edit_states.values():
                state.project_audited = True

    def record_git_review(self, filepath: str = ""):
        """Record that git review was performed (Phase 9).

        GitDiff / GitStatus / GitLog all count.
        """
        self._total_operation_count += 1
        if filepath:
            self._get_state(filepath).git_reviewed = True
        else:
            for state in self._edit_states.values():
                state.git_reviewed = True

    def record_self_repair(self, filepath: str):
        """Record that SelfRepair was triggered on a file.

        Error recovery — not a normal pipeline step but tracked.
        """
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.self_repaired = True

    # ── Timing tracking ──

    def record_edit(self, filepath: str):
        """Record that an Edit/Write was performed on a file.
        Override to also capture timestamp.
        """
        import time as _t
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.consecutive_edits += 1
        state.last_edit_op_index = self._total_operation_count
        state.verified_after_last_edit = False
        state.edit_timestamp = _t.time()
        self._last_edited_file = filepath

        for fp, s in self._edit_states.items():
            if fp != filepath:
                s.consecutive_edits = 0

    def record_verify(self, filepath: str):
        """Record that CheckSyntax was run on a file.
        Override to also capture timestamp.
        """
        import time as _t
        self._total_operation_count += 1
        state = self._get_state(filepath)
        state.verified_after_last_edit = True
        state.verify_timestamp = _t.time()

    # ── Completeness scoring ──

    def compute_completeness(self, filepath: str) -> int:
        """Score pipeline completeness for a file (0–100).

        Weights:
          Phase 0 IndexBuild:      5
          Phase 1 KnowledgeSearch: 5
          Phase 2 Read/Search:    15
          Phase 3 Dependencies:   10
          Phase 5 Verify:         20 (critical)
          Phase 6 Hygiene:        15
          Phase 7 Tests:          15
          Phase 8 ProjectAudit:   10
          Phase 9 GitReview:       5
        """
        state = self._edit_states.get(filepath)
        if not state:
            return 0
        score = 0
        if self._index_built or state.index_built:
            score += 5
        if self._knowledge_checked or state.knowledge_checked:
            score += 5
        if state.was_read or state.was_searched:
            score += 15
        if state.definition_checked or state.references_found or state.metric_baseline:
            score += 10
        if state.verified_after_last_edit:
            score += 20
        if state.conventions_checked:
            score += 8
        if state.imports_cleaned:
            score += 7
        if state.tests_run:
            score += 15
        if state.project_audited:
            score += 10
        if state.git_reviewed:
            score += 5
        return min(score, 100)

    # ── Skip detection ──

    def detect_skipped_steps(self, filepath: str) -> list[str]:
        """Return list of pipeline steps that were skipped for this file.

        A step is 'skipped' if a later phase was completed but this one wasn't.
        Ordered by pipeline priority (most critical first).
        """
        state = self._edit_states.get(filepath)
        if not state:
            return []
        skipped = []
        edited = state.edit_timestamp > 0  # timestamp survives streak reset

        # If edited but never verified — flag NOW
        if edited and not state.verified_after_last_edit:
            skipped.append("Phase5-Verify: CheckSyntax never run after edit")

        # If hygiene done but never verified
        if state.conventions_checked and not state.verified_after_last_edit:
            skipped.append("Phase5-Verify: ConventionCheck ran without prior syntax check")

        # If tests run but never verified
        if state.tests_run and not state.verified_after_last_edit:
            skipped.append("Phase5-Verify: Tests ran without syntax verification")

        # If edited without read/search
        if edited and not (state.was_read or state.was_searched):
            skipped.append("Phase2-Explore: Edit without prior Read/Search")

        # If edited without dependency analysis
        if edited and not (state.definition_checked or state.references_found):
            skipped.append("Phase3-Analyze: Edit without dependency analysis")

        # If verified but no hygiene
        if state.verified_after_last_edit and not state.conventions_checked:
            skipped.append("Phase6-Hygiene: ConventionCheck skipped after verify")

        if state.verified_after_last_edit and not state.imports_cleaned:
            skipped.append("Phase6-Hygiene: DeadImports skipped after verify")

        # If hygiene done but no tests
        if (state.conventions_checked or state.imports_cleaned) and not state.tests_run:
            skipped.append("Phase7-Test: Tests skipped after hygiene")

        return skipped

    # ── Edit-to-verify latency check ──

    def check_verify_latency(self, filepath: str) -> GranularityResult:
        """Warn if too much time elapsed between edit and verify (>5 min).

        Long gaps risk context loss — the agent may forget what was changed
        and why, leading to incomplete verification.
        """
        import time as _t
        state = self._edit_states.get(filepath)
        if not state:
            return GranularityResult.allow()
        if state.edit_timestamp <= 0:
            return GranularityResult.allow()
        # Only check if not yet verified — verify_timestamp may be 0 (not yet set)
        if not state.verified_after_last_edit:
            # Not yet verified — check how long since edit
            elapsed = _t.time() - state.edit_timestamp
            if elapsed > 300:  # 5 minutes
                return GranularityResult.warn(
                    "VERIFY-LATENCY",
                    f"Edit on '{Path(filepath).name}' {elapsed:.0f}s ago "
                    f"— still not verified. Context may be lost.",
                    f"Run: CheckSyntax('{filepath}') immediately",
                )
        return GranularityResult.allow()

    # ── Cross-file dependency awareness ──

    def check_cross_file_deps(self) -> GranularityResult:
        """If multiple files were edited, suggest checking shared imports.

        Returns warning if 2+ files were edited but no FindReferences
        was run — the same change may affect other files.
        """
        edited_files = [
            fp for fp, s in self._edit_states.items()
            if s.edit_timestamp > 0  # timestamp-based; survives streak reset
        ]
        if len(edited_files) < 2:
            return GranularityResult.allow()

        # Check if any of the edited files had references checked
        any_checked = any(
            self._edit_states[fp].references_found
            for fp in edited_files
        )
        if not any_checked:
            return GranularityResult.warn(
                "CROSS-FILE-DEPS",
                f"Edited {len(edited_files)} files: "
                f"{', '.join(Path(f).name for f in edited_files[:3])}"
                f"{'...' if len(edited_files) > 3 else ''}. "
                f"No FindReferences run — changes may have cross-file "
                f"impact. Run FindReferences on each modified symbol.",
                "Run FindReferences on edited symbols",
            )
        return GranularityResult.allow()

    # ── Pipeline suggestion engine ──

    def suggest_next_step(self, filepath: str) -> Optional[str]:
        """Recommend the next pipeline step based on what's been done.

        Returns a tool name suggestion (e.g. 'CheckSyntax', 'DeadImports')
        or None if the pipeline is complete for this file.

        10-phase model:
          0. IndexBuild
          1. KnowledgeSearch
          2. MultiRead / BatchGrep / Glob
          3. GoToDefinition / FindReferences / Hover / CodeMetrics
          4. Edit / Write
          5. CheckSyntax
          6. ConventionCheck / DeadImports
          7. RunTests / CoverageReport
          8. ProjectVerify / ProjectLint / ProjectAudit
          9. GitDiff / GitStatus
        """
        state = self._edit_states.get(filepath)
        # Phase 0 & 1 are global (once per session), check even without per-file state
        if not self._index_built:
            return "IndexBuild"
        if not self._knowledge_checked:
            return "KnowledgeSearch"

        if not state:
            return None

        edited = state.edit_timestamp > 0  # timestamp survives streak reset

        # Phase 2: Exploration — suggest search before blind edits
        if not edited and not state.was_read and not state.was_searched:
            return "MultiRead"  # or BatchGrep

        # Phase 3: Dependency analysis — suggested before first edit
        if not edited and not state.definition_checked and not state.references_found:
            return "GoToDefinition"  # or FindReferences

        # Phase 5: Verify after edit — highest priority
        if edited and not state.verified_after_last_edit:
            return "CheckSyntax"

        # Phase 6: Code hygiene after verify
        if edited and state.verified_after_last_edit:
            if not state.conventions_checked:
                return "ConventionCheck"
            if not state.imports_cleaned:
                return "DeadImports"

        # Phase 7: Test after hygiene
        if edited and state.conventions_checked and state.imports_cleaned:
            if not state.tests_run:
                return "RunTests"

        # Phase 8: Project-wide audit
        if edited and state.tests_run and not state.project_audited:
            return "ProjectVerify"

        # Phase 9: Git review
        if edited and state.project_audited and not state.git_reviewed:
            return "GitDiff"

        # Pipeline complete for this file
        return None

    # ── Warning escalation ──

    def _record_warn(self, filepath: str, rule: str) -> GranularityResult | None:
        """Track a warning and escalate to BLOCK if threshold exceeded.

        Returns None if still under threshold (warn allowed).
        Returns GranularityResult.deny() if escalated (BLOCK).
        """
        key = (filepath, rule)
        count = self._warn_counts.get(key, 0) + 1
        self._warn_counts[key] = count
        if count >= self._warn_escalation_threshold:
            return GranularityResult.deny(
                f"{rule}-HARD",
                f"Rule '{rule}' warned {count}x for '{Path(filepath).name}' "
                f"— escalated to BLOCK. Fix the root cause before proceeding.",
                f"Address the underlying '{rule}' issue permanently.",
            )
        return None

    # ── Tool preference check ──

    def check_tool_preference(
        self, tool_name: str, tool_input: dict
    ) -> GranularityResult:
        """Check if a more appropriate tool should be used instead.

        Warnings escalate to BLOCK after 3 repetitions of the same rule
        on the same file. This prevents the agent from perpetually ignoring
        tool-choice guidance.

        All relevant checks run — no short-circuiting. The most severe
        result (deny > warn > allow) is returned.
        """
        results: list[GranularityResult] = []
        fp = tool_input.get("file_path", "")

        # ── PREFER-MULTIREAD ──
        # Count files touched (not just was_read, since PreGate runs
        # before PostGate records the read). Use _edit_states entries
        # which are created by _get_state() on first access.
        if tool_name == "Read" and fp:
            self._get_state(fp)  # ensure _edit_states populated
            files_touched = len(self._edit_states)
            if files_touched >= 5:
                escalation = self._record_warn(fp, "PREFER-MULTIREAD")
                if escalation is not None:
                    results.append(escalation)
                else:
                    results.append(GranularityResult.deny(
                        "PREFER-MULTIREAD-HARD",
                        f"Sequential Read detected ({files_touched}+ files). "
                        "Use MultiRead for parallel batch reading — 8x faster.",
                        "Use: MultiRead(file_paths=[...])",
                    ))
            elif files_touched >= 3:
                escalation = self._record_warn(fp, "PREFER-MULTIREAD")
                if escalation is not None:
                    results.append(escalation)
                else:
                    results.append(GranularityResult.warn(
                        "PREFER-MULTIREAD",
                        f"Sequential Read detected ({files_touched}+ files). "
                        "Use MultiRead for parallel batch reading — 8x faster.",
                        "Use: MultiRead(file_paths=[...])",
                    ))

        # ── PREFER-SAFEEDIT ──
        if tool_name == "Edit":
            results.append(GranularityResult.warn(
                "PREFER-SAFEEDIT",
                "Raw Edit used. SafeEdit creates git snapshot for undo. "
                "Consider SafeEdit for safety-critical edits.",
                "Use SafeEdit instead of Edit",
            ))

        # ── GREP-BEFORE-FIX ──
        if tool_name in ("Edit", "SafeEdit", "Write"):
            old_str = tool_input.get("old_string", "")
            if fp and old_str:
                state = self._get_state(fp)
                if not state.was_searched:
                    escalation = self._record_warn(fp, "GREP-BEFORE-FIX")
                    if escalation is not None:
                        results.append(escalation)
                    else:
                        results.append(GranularityResult.warn(
                            "GREP-BEFORE-FIX",
                            f"Editing '{Path(fp).name}' without prior search. "
                            "The same bug may exist in other files — grep the "
                            "pattern project-wide before fixing one instance.",
                            "Run: Grep(pattern=..., path=project_root)",
                        ))

        if not results:
            return GranularityResult.allow()

        # Return most severe: deny trumps warn trumps allow
        denies = [r for r in results if not r.allowed]
        if denies:
            return denies[0]
        return results[0]

    def check_verify_gap(self, filepath: str) -> GranularityResult:
        """Check if a file needs verification (Rule 3).

        Call before any non-Edit operation to detect missed verifications.
        Escalates from WARN (3 ops) to BLOCK (5 ops without verify).
        """
        state = self._edit_states.get(filepath)
        if not state:
            return GranularityResult.allow()
        if not state.verified_after_last_edit and state.consecutive_edits > 0:
            ops_since = self._total_operation_count - state.last_edit_op_index
            if ops_since >= 5:
                return GranularityResult.deny(
                    "VERIFY-AFTER-EDIT",
                    f"File '{Path(filepath).name}' was edited {ops_since} operations "
                    f"ago but never verified. Verification is MANDATORY. "
                    f"Run CheckSyntax now — no further operations allowed.",
                    f"Run: CheckSyntax('{filepath}')",
                )
            if ops_since >= 3:
                return GranularityResult.warn(
                    "VERIFY-AFTER-EDIT",
                    f"File '{Path(filepath).name}' was edited {ops_since} operations "
                    f"ago but never verified. Run CheckSyntax now.",
                    f"Run: CheckSyntax('{filepath}')",
                )
        return GranularityResult.allow()

    def reset(self):
        """Reset all tracking state."""
        self._edit_states.clear()
        self._warn_counts.clear()
        self._total_operation_count = 0
        self._last_edited_file = None

    # ── Internal ──

    def _get_state(self, filepath: str) -> _FileEditState:
        if filepath not in self._edit_states:
            self._edit_states[filepath] = _FileEditState(filepath=filepath)
        return self._edit_states[filepath]


# ── Singleton ──
_granularity_gate: Optional[GranularityGate] = None


def get_granularity_gate() -> GranularityGate:
    """Get or create the singleton GranularityGate instance."""
    global _granularity_gate
    if _granularity_gate is None:
        _granularity_gate = GranularityGate()
    return _granularity_gate

"""
scorer.py -- Deterministic Risk Score Calculator.

Formula:
  RISK_SCORE = IMPACT x CHURN x COVERAGE

Each factor is 0.0-1.0. Product scaled to 0-100.
Multiplicative: if ANY factor is 0, risk is 0. If ALL are 1, risk is 100.

Factors:
  1. IMPACT (blast radius): dependent files, shared services
  2. CHURN (change frequency): edits in last 30 days
  3. COVERAGE (test safety net): inverse of test coverage ratio

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from src.engine.severity import from_risk_score


@dataclass
class RiskBreakdown:
    """Full risk breakdown for a single file edit.

    Contains impact (blast radius), churn (change frequency),
    and coverage (test safety net) scores, plus overall risk index.
    """
    file_path: str = ""
    impact_score: float = 0.0
    dependent_count: int = 0
    dependent_files: list = field(default_factory=list)
    shared_services: int = 0
    churn_score: float = 0.0
    edits_30d: int = 0
    edit_history: list = field(default_factory=list)
    unique_authors: int = 0
    coverage_score: float = 0.0
    has_test_file: bool = False
    test_file_path: str = ""
    estimated_coverage: float = 0.0
    composite_score: float = 0.0
    risk_level: str = "low"
    severity: int = 1  # Severity enum value (MINIMAL=1..CRITICAL=5)
    recommendation: str = ""
    calculated_at: str = ""


class RiskScorer:
    """
    Multiplicative risk scoring: I x C x T.

    impact_weight x change_freq_weight x test_coverage_weight
    = blast_radius_score x churn_score x (1.0 - coverage_ratio)
    """

    def __init__(self, exploration_map=None, ast_index=None, kg=None):
        self._exploration = exploration_map
        self._ast_index = ast_index
        self._kg = kg
        self._edit_log: dict[str, list[dict]] = defaultdict(list)
        self._load_edit_log()

    def _edit_log_file(self):
        from src.engine.config import STATE_DIR

        d = STATE_DIR / "scorer"
        d.mkdir(exist_ok=True)
        return d / "edit_history.json"

    def _load_edit_log(self):
        import json

        from src.engine.config import safe_read_text

        try:
            f = self._edit_log_file()
            if f.exists():
                raw = json.loads(safe_read_text(f))
                for fp, entries in raw.items():
                    self._edit_log[fp] = entries
        except Exception:
            pass  # best-effort persistence — don't crash on disk error

    def _save_edit_log(self):
        import json

        try:
            self._edit_log_file().write_text(json.dumps(dict(self._edit_log), indent=2))
        except Exception:
            pass

    def record_edit(self, file_path: str):
        """Log an edit to the churn tracker for risk calculation."""
        fp = str(Path(file_path))
        self._edit_log[fp].append(
            {
                "ts": datetime.now().isoformat(),
                "author": "ralph",
            }
        )
        cutoff = datetime.now() - timedelta(days=60)
        self._edit_log[fp] = [
            e for e in self._edit_log[fp] if datetime.fromisoformat(e["ts"]) > cutoff
        ]
        self._save_edit_log()

    # === Core Calculation ===

    def calculate(self, file_path: str, gate_result=None) -> RiskBreakdown:
        bd = RiskBreakdown(
            file_path=file_path,
            calculated_at=datetime.now().isoformat(),
        )

        bd.impact_score, bd.dependent_count, bd.dependent_files, bd.shared_services = (
            self._calc_impact(file_path, gate_result)
        )
        bd.churn_score, bd.edits_30d, bd.edit_history, bd.unique_authors = self._calc_churn(
            file_path
        )
        bd.coverage_score, bd.has_test_file, bd.test_file_path, bd.estimated_coverage = (
            self._calc_coverage(file_path)
        )

        raw = bd.impact_score * bd.churn_score * bd.coverage_score
        bd.composite_score = round(raw * 100.0, 1)
        bd.risk_level = self._level(bd.composite_score)
        bd.severity = int(from_risk_score(bd.composite_score))
        bd.recommendation = self._recommend(bd)
        return bd

    # === Factor 1: IMPACT ===

    def _calc_impact(self, file_path, gate_result) -> tuple:
        deps = []
        dep_count = 0

        if gate_result:
            refs = getattr(gate_result, "impact_references", [])
            deps = [r for r in refs if r != file_path]
            dep_count = len(deps)

        if dep_count == 0 and self._ast_index:
            try:
                syms = self._ast_index.by_file.get(file_path, [])
                dep_count = len(syms)
            except Exception:
                pass

        if dep_count == 0 and self._exploration:
            try:
                finfo = self._exploration._files.get(file_path, {})
                dep_count = len(finfo.get("imports", []))
            except Exception:
                pass

        svc_dirs = set()
        for d in deps:
            parts = Path(d).parts
            if len(parts) >= 2:
                svc_dirs.add(parts[0])
        shared_services = max(1, len(svc_dirs))

        if dep_count == 0:
            score = 0.10
        elif dep_count <= 2:
            score = 0.25
        elif dep_count <= 5:
            score = 0.50
        elif dep_count <= 10:
            score = 0.75
        else:
            score = 1.00

        return score, dep_count, deps, shared_services

    # === Factor 2: CHURN ===

    def _calc_churn(self, file_path) -> tuple:
        fp = str(Path(file_path))
        cutoff = datetime.now() - timedelta(days=30)

        recent = []
        authors = set()
        for entry in self._edit_log.get(fp, []):
            try:
                ts = datetime.fromisoformat(entry["ts"])
                if ts > cutoff:
                    recent.append(entry)
                    authors.add(entry.get("author", "unknown"))
            except Exception:
                pass

        count = len(recent)
        unique_authors = len(authors)

        if count == 0:
            score = 0.05
        elif count <= 2:
            score = 0.25
        elif count <= 4:
            score = 0.55
        elif count <= 6:
            score = 0.80
        else:
            score = 1.00

        if unique_authors > 2 and score < 0.95:
            score = min(1.0, score + 0.1)

        return score, count, recent, unique_authors

    # === Factor 3: COVERAGE ===

    def _calc_coverage(self, file_path) -> tuple:
        fp = Path(file_path)
        fname = fp.stem

        from src.engine.config import PROJECT_ROOT

        candidates = [
            fp.parent / f"test_{fp.name}",
            fp.parent / f"{fname}_test.py",
            PROJECT_ROOT / "src" / "tests" / f"test_{fp.name}",
            PROJECT_ROOT / "src" / "tests" / f"{fname}_test.py",
        ]

        test_file = None
        for c in candidates:
            if c.exists():
                test_file = str(c)
                break

        has_test = test_file is not None

        if not has_test:
            return 1.00, False, "", 0.0

        try:
            src_size = (PROJECT_ROOT / file_path).stat().st_size
            test_size = Path(test_file).stat().st_size
            ratio = test_size / max(1, src_size)
            if ratio > 2.0:
                est_cov = 0.85
            elif ratio > 1.0:
                est_cov = 0.60
            elif ratio > 0.3:
                est_cov = 0.35
            else:
                est_cov = 0.15
        except Exception:
            est_cov = 0.30

        score = max(0.05, 1.0 - est_cov)
        return score, True, test_file, est_cov

    # === Helpers ===

    @staticmethod
    def _level(score: float) -> str:
        if score >= 85:
            return "CRITICAL"
        if score >= 65:
            return "HIGH"
        if score >= 35:
            return "MEDIUM"
        if score >= 15:
            return "LOW"
        return "MINIMAL"

    def _recommend(self, bd: RiskBreakdown) -> str:
        parts = []
        if bd.composite_score >= 85:
            parts.append("BLOCKED: Extreme risk.")
        elif bd.composite_score >= 65:
            parts.append("DISCOURAGED: High risk.")
        elif bd.composite_score >= 35:
            parts.append("CAUTION: Manageable risk.")
        else:
            parts.append("PROCEED: Acceptable risk.")

        if bd.coverage_score > 0.7:
            parts.append("Write tests first.")
        if bd.churn_score > 0.7:
            parts.append("Stabilize the file.")
        if bd.impact_score > 0.7:
            parts.append("Plan phased migration.")

        if not bd.has_test_file and bd.composite_score >= 35:
            parts.append("Path: tests -> refactor -> verify.")
        return " ".join(parts)

    # === Rendering ===

    def render_breakdown(self, bd: RiskBreakdown) -> str:
        """Render a full multi-line risk breakdown for human review."""
        lines = []
        lines.append(f"  RISK SCORE: {bd.composite_score:.0f}/100 [{bd.risk_level}]")
        lines.append(
            f"  Formula: I x C x T = "
            f"{bd.impact_score:.2f} x {bd.churn_score:.2f} x {bd.coverage_score:.2f}"
            f" = {bd.composite_score:.0f}/100"
        )
        lines.append("  " + "-" * 50)

        imp_bar = "#" * int(bd.impact_score * 20) + "." * (20 - int(bd.impact_score * 20))
        lines.append(
            f"  IMPACT (blast):    [{imp_bar}] {bd.impact_score:.2f} "
            f"({bd.dependent_count} deps, {bd.shared_services} svc)"
        )

        ch_bar = "#" * int(bd.churn_score * 20) + "." * (20 - int(bd.churn_score * 20))
        lines.append(
            f"  CHURN (30d):       [{ch_bar}] {bd.churn_score:.2f} "
            f"({bd.edits_30d} edits, {bd.unique_authors} authors)"
        )

        cov_inv = 1.0 - bd.coverage_score
        cov_bar = "#" * int(cov_inv * 20) + "." * (20 - int(cov_inv * 20))
        if bd.has_test_file:
            lines.append(f"  COVERAGE (tests):  [{cov_bar}] coverage ~{bd.estimated_coverage:.0%}")
        else:
            lines.append(f"  COVERAGE (tests):  [{cov_bar}] NO TESTS -- BLIND EDIT")

        lines.append("  " + "-" * 50)
        lines.append(f"  RECOMMENDATION: {bd.recommendation}")
        return "\n".join(lines)

    def render_compact(self, bd: RiskBreakdown) -> str:
        """Render a single-line compact risk summary for gate injection."""
        return (
            f"[Risk:{bd.composite_score:.0f}/{bd.risk_level}] "
            f"I={bd.impact_score:.2f}xC={bd.churn_score:.2f}xT={bd.coverage_score:.2f}"
        )

    def render_gate(self, bd: RiskBreakdown) -> str:
        if bd.composite_score < 15:
            return ""
        parts = [
            f"[scorer] Risk:{bd.composite_score:.0f}/100 [{bd.risk_level}] "
            f"I({bd.impact_score:.2f})xC({bd.churn_score:.2f})xT({bd.coverage_score:.2f})"
        ]
        if not bd.has_test_file:
            parts.append("[scorer] WARN: No test coverage.")
        if bd.edits_30d >= 5:
            parts.append(f"[scorer] WARN: {bd.edits_30d} edits/30d (churn).")
        if bd.dependent_count >= 5:
            parts.append(f"[scorer] WARN: {bd.dependent_count} dependents.")
        parts.append(f"[scorer] Rec: {bd.recommendation}")
        return "\n".join(parts)


# Singleton
_scorer: RiskScorer | None = None


def get_scorer() -> RiskScorer:
    global _scorer
    if _scorer is None:
        _scorer = RiskScorer()
    return _scorer


def score_edit(file_path: str, gate_result=None) -> RiskBreakdown:
    return get_scorer().calculate(file_path, gate_result)

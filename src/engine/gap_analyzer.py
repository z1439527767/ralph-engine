"""
gap_analyzer.py -- Capability Gap Analysis.

Answers: "What have I been bad at recently?" and "Where should I improve?"

Feeds into EvolutionPlanner to bias pivot selection toward the most
urgent capability gaps. Turns raw domain history into structured
gap reports with severity, trend, and concrete recommendations.

Analysis dimensions:
  1. Recent Failure Rate    -- last N attempts per domain
  2. Score Trajectory       -- improving, declining, or plateauing
  3. Gap Severity           -- how far below target threshold
  4. Attempt Volume         -- enough data to be confident?
  5. Trend Acceleration     -- is the gap getting worse faster?

Output:
  GapReport with ranked gaps, each containing severity, evidence,
  and recommended pivot actions.

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.engine.config import STATE_DIR
from src.engine.severity import from_gap_score

GAP_DIR = STATE_DIR / "gap_analysis"
GAP_DIR.mkdir(exist_ok=True)

# Domain → what kind of improvement helps
DOMAIN_FIXES = {
    "python_syntax": {
        "fixes": ["Run syntax checks before every edit", "Study common SyntaxError patterns"],
        "pivot": "safety_first",
    },
    "refactoring": {
        "fixes": ["Use smaller, incremental edits", "Test after each refactor step"],
        "pivot": "consolidate",
    },
    "debugging": {
        "fixes": ["Check ErrorDB before debugging", "Use causal chain analysis"],
        "pivot": "safety_first",
    },
    "testing": {
        "fixes": ["Write tests before editing", "Run test suite after every change"],
        "pivot": "safety_first",
    },
    "code_search": {
        "fixes": ["Use BatchGrep for multi-file search", "Build exploration map first"],
        "pivot": "explore_new",
    },
    "git_operations": {
        "fixes": ["Use SafeEdit for rollback safety", "Snapshot before risky operations"],
        "pivot": "safety_first",
    },
    "code_generation": {
        "fixes": ["Follow project conventions strictly", "Read similar files before writing"],
        "pivot": "broaden_skills",
    },
    "architecture": {
        "fixes": ["Study existing architecture patterns", "Use Matrix decomposition"],
        "pivot": "deepen_understanding",
    },
    "documentation": {
        "fixes": ["Read docstrings before editing", "Check design intent consistency"],
        "pivot": "deepen_understanding",
    },
    "polyglot": {
        "fixes": ["Practice unfamiliar language patterns", "Study polyglot.py registry"],
        "pivot": "broaden_skills",
    },
    "security": {
        "fixes": ["Spawn security-auditor for sensitive files", "Add input validation"],
        "pivot": "safety_first",
    },
    "performance": {
        "fixes": ["Profile before optimizing", "Cache repeated operations"],
        "pivot": "speed_up",
    },
    "error_recovery": {
        "fixes": ["Add typed except blocks", "Log errors with context"],
        "pivot": "safety_first",
    },
    "knowledge_graph": {
        "fixes": ["Build KG nodes for new files", "Cross-reference connected modules"],
        "pivot": "deepen_understanding",
    },
}

# Thresholds for gap severity
SEVERITY_CRITICAL = 0.25  # score below this
SEVERITY_HIGH = 0.40  # score below this
SEVERITY_MODERATE = 0.55  # score below this


@dataclass
class DomainGap:
    """A single capability gap."""

    domain: str
    current_score: float
    recent_attempts: int
    recent_failures: int
    recent_failure_rate: float

    # Trend
    trend: str  # "improving", "declining", "plateau", "insufficient_data"
    velocity: float  # score change per 10 attempts
    trajectory_7d: float  # score change in last 7 days
    trajectory_30d: float  # score change in last 30 days

    # Severity
    severity: str = ""  # "critical", "high", "moderate", "low" (legacy label)
    severity_level: int = 1  # Severity enum value (MINIMAL=1..CRITICAL=5)
    gap_size: float = 0.0  # how far from target (0.0 = at target)

    # Evidence
    recent_errors: list[str] = field(default_factory=list)  # last 3 error descriptions
    pattern_detected: str = ""  # detected failure pattern (if any)

    # Recommendation
    recommended_pivot: str = ""
    recommended_fixes: list[str] = field(default_factory=list)
    urgency_score: float = 0.0  # 0.0-1.0, composite of severity + trend


@dataclass
class GapReport:
    """Full capability gap analysis report."""

    generated: str = ""
    gaps: list = field(default_factory=list)

    # Summary
    critical_count: int = 0
    high_count: int = 0
    moderate_count: int = 0
    overall_health: str = ""  # "healthy", "concerning", "critical"

    # Top recommendation
    most_urgent_gap: str = ""
    most_urgent_pivot: str = ""
    most_urgent_action: str = ""


# ═══════════════════════════════════════════════════════════════════
# Gap Analyzer
# ═══════════════════════════════════════════════════════════════════


class GapAnalyzer:
    """
    Analyzes domain competence history to find capability gaps.

    Queries CompetenceMastery for per-domain attempt history,
    then computes failure rates, trajectories, and severity scores
    to produce a ranked gap report.

    Usage:
        analyzer = GapAnalyzer(motivation)
        report = analyzer.analyze()
        print(analyzer.render(report))
    """

    def __init__(self, motivation=None):
        self._motivation = motivation

    # ═══ Main Entry Point ═══

    def analyze(
        self,
        lookback_days: int = 30,
        recent_window: int = 20,
    ) -> GapReport:
        """
        Analyze all domains and produce a gap report.

        Args:
            lookback_days: how far back to look for trends
            recent_window: how many recent attempts for failure rate
        """
        report = GapReport(generated=datetime.now().isoformat())

        if not self._motivation:
            return report

        gaps = []
        for domain in self._get_domains():
            gap = self._analyze_domain(domain, lookback_days, recent_window)
            if gap:
                gaps.append(gap)

        # Sort by urgency (most urgent first)
        gaps.sort(key=lambda g: -g.urgency_score)

        report.gaps = gaps
        report.critical_count = sum(1 for g in gaps if g.severity == "critical")
        report.high_count = sum(1 for g in gaps if g.severity == "high")
        report.moderate_count = sum(1 for g in gaps if g.severity == "moderate")

        # Overall health
        if report.critical_count >= 2:
            report.overall_health = "critical"
        elif report.critical_count >= 1 or report.high_count >= 3:
            report.overall_health = "concerning"
        else:
            report.overall_health = "healthy"

        # Most urgent
        if gaps:
            top = gaps[0]
            report.most_urgent_gap = top.domain
            fixes = DOMAIN_FIXES.get(top.domain, {}).get("fixes", [])
            report.most_urgent_pivot = top.recommended_pivot
            report.most_urgent_action = fixes[0] if fixes else "Practice deliberately"

        return report

    def _get_domains(self) -> list[str]:
        """Get all tracked domains from motivation."""
        if not self._motivation:
            return []
        try:
            return list(self._motivation._domain_competence.keys())
        except Exception:
            return []

    def _analyze_domain(
        self, domain: str, lookback_days: int, recent_window: int
    ) -> DomainGap | None:
        """Analyze a single domain for gaps."""
        if self._motivation is None:
            return None
        score = self._motivation.domain_competence(domain)
        history = self._get_domain_history(domain)

        if not history:
            return None

        now = datetime.now()
        cutoff = now - timedelta(days=lookback_days)

        # Recent attempts
        recent = [h for h in history if self._parse_ts(h) > cutoff]
        if len(recent) < 3:
            # Not enough data — still report if score is very low
            if score >= SEVERITY_MODERATE:
                return None

        recent = recent[-recent_window:]
        total = len(recent)
        failures = sum(1 for h in recent if not h.get("success", False))
        failure_rate = failures / max(1, total)

        # Trend
        trend, velocity = self._compute_trend(history)
        traj_7d = self._trajectory(history, 7)
        traj_30d = self._trajectory(history, 30)

        # Severity
        severity, gap_size = self._compute_severity(score)
        severity_level = from_gap_score(1.0 - score).value

        # Recent errors
        recent_errors = [
            h.get("detail", h.get("error", "failure"))
            for h in recent[-10:]
            if not h.get("success", False)
        ][-3:]

        # Pattern detection
        pattern = self._detect_pattern(domain, recent)

        # Recommendation
        fix_info = DOMAIN_FIXES.get(
            domain,
            {"fixes": ["Deliberate practice"], "pivot": "broaden_skills"},
        )

        # Urgency score: composite
        urgency = (
            gap_size * 0.40
            + failure_rate * 0.30
            + (1.0 - score) * 0.20
            + (1.0 if trend == "declining" else 0.0) * 0.10
        )

        return DomainGap(
            domain=domain,
            current_score=score,
            recent_attempts=total,
            recent_failures=failures,
            recent_failure_rate=failure_rate,
            trend=trend,
            velocity=velocity,
            trajectory_7d=traj_7d,
            trajectory_30d=traj_30d,
            severity=severity,
            severity_level=severity_level,
            gap_size=gap_size,
            recent_errors=recent_errors,
            pattern_detected=pattern,
            recommended_pivot=str(fix_info["pivot"]),
            recommended_fixes=list(fix_info["fixes"]),
            urgency_score=round(urgency, 3),
        )

    # ═══ History Access ═══

    def _get_domain_history(self, domain: str) -> list[dict]:
        """Get attempt history for a domain from CompetenceMastery."""
        try:
            if self._motivation is not None and hasattr(self._motivation, "mastery"):
                mastery = self._motivation.mastery
                return mastery._history.get(domain, [])
        except Exception:
            pass
        return []

    @staticmethod
    def _parse_ts(entry: dict) -> datetime:
        """Parse timestamp from history entry."""
        try:
            return datetime.fromisoformat(entry.get("ts", ""))
        except Exception:
            return datetime(2000, 1, 1)

    # ═══ Trend Analysis ═══

    def _compute_trend(self, history: list[dict]) -> tuple[str, float]:
        """Determine trend direction and velocity."""
        if len(history) < 10:
            return "insufficient_data", 0.0

        scores = [h.get("score", 0.5) for h in history]
        recent_half = scores[-len(scores) // 2 :]
        older_half = scores[: len(scores) // 2]

        if not older_half or not recent_half:
            return "insufficient_data", 0.0

        avg_old = sum(older_half) / len(older_half)
        avg_new = sum(recent_half) / len(recent_half)

        velocity = avg_new - avg_old

        if velocity > 0.03:
            return "improving", velocity
        elif velocity < -0.03:
            return "declining", velocity
        else:
            return "plateau", velocity

    def _trajectory(self, history: list[dict], days: int) -> float:
        """Score change over the last N days."""
        now = datetime.now()
        cutoff = now - timedelta(days=days)

        in_window = [h for h in history if self._parse_ts(h) > cutoff and "score" in h]
        if len(in_window) < 3:
            return 0.0

        first = in_window[0]["score"]
        last = in_window[-1]["score"]
        return last - first

    # ═══ Severity ═══

    @staticmethod
    def _compute_severity(score: float) -> tuple[str, float]:
        """Compute severity level and gap size."""
        if score < SEVERITY_CRITICAL:
            return "critical", SEVERITY_CRITICAL - score
        elif score < SEVERITY_HIGH:
            return "high", SEVERITY_HIGH - score
        elif score < SEVERITY_MODERATE:
            return "moderate", SEVERITY_MODERATE - score
        else:
            return "low", max(0.0, 0.6 - score)

    # ═══ Pattern Detection ═══

    def _detect_pattern(self, domain: str, recent: list[dict]) -> str:
        """Detect common failure patterns in recent history."""
        if not recent:
            return ""

        failures = [h for h in recent if not h.get("success", False)]
        if len(failures) < 2:
            return ""

        # Pattern 1: Consecutive failures
        consecutive = 0
        for h in reversed(recent):
            if not h.get("success", False):
                consecutive += 1
            else:
                break
        if consecutive >= 3:
            return f"Consecutive failures ({consecutive}x) — stuck pattern"

        # Pattern 2: High failure rate
        total = len(recent)
        fail_count = len(failures)
        if total >= 8 and fail_count / total > 0.5:
            return f"High failure rate ({fail_count}/{total}) — may need different approach"

        # Pattern 3: Declining after improvement
        scores = [h.get("score", 0.5) for h in recent]
        if len(scores) >= 6:
            mid = len(scores) // 2
            if (sum(scores[:mid]) / mid) > (sum(scores[mid:]) / (len(scores) - mid) + 0.05):
                return "Declining after initial improvement — losing gains"

        return ""

    # ═══ Rendering ═══

    def render(self, report: GapReport) -> str:
        """Render gap report as formatted text."""
        lines = []
        lines.append(f"  OVERALL HEALTH: {report.overall_health.upper()}")
        lines.append(
            f"  Gaps: {report.critical_count} critical, "
            f"{report.high_count} high, {report.moderate_count} moderate"
        )
        lines.append("  " + "-" * 55)

        if report.most_urgent_gap:
            lines.append(f"  MOST URGENT: {report.most_urgent_gap} -> {report.most_urgent_action}")

        lines.append("")

        for i, gap in enumerate(report.gaps):
            if i >= 8:
                break

            sev_icons = {
                "critical": "[!!]",
                "high": "[! ]",
                "moderate": "[~ ]",
                "low": "[  ]",
            }
            icon = sev_icons.get(gap.severity, "[?]")

            trend_icons = {
                "improving": "+",
                "declining": "-",
                "plateau": "=",
                "insufficient_data": "?",
            }
            t_icon = trend_icons.get(gap.trend, "?")

            bar = "#" * int(gap.current_score * 10) + "." * (10 - int(gap.current_score * 10))

            lines.append(
                f"  {icon} {gap.domain:<20} [{bar}] {gap.current_score:.0%} {t_icon} {gap.trend}"
            )
            lines.append(
                f"     {gap.recent_attempts} attempts, "
                f"{gap.recent_failures} failures "
                f"({gap.recent_failure_rate:.0%}) "
                f"| urgency={gap.urgency_score:.2f}"
            )

            if gap.pattern_detected:
                lines.append(f"     PATTERN: {gap.pattern_detected}")

            if gap.recent_errors:
                for e in gap.recent_errors[:1]:
                    lines.append(f"     Last error: {str(e)[:80]}")

            fixes_str = "; ".join(gap.recommended_fixes[:2])
            lines.append(f"     Fix: {fixes_str}")

        return "\n".join(lines)

    def render_compact(self, report: GapReport) -> str:
        """Single-line gap summary."""
        if not report.gaps:
            return "[Gap: none]"

        top = report.gaps[0]
        return (
            f"[Gap:{report.overall_health}] "
            f"top={top.domain}({top.current_score:.0%},"
            f"{top.severity}) "
            f"critical={report.critical_count} "
            f"high={report.high_count}"
        )

    def render_context(self, report: GapReport) -> str:
        """Context injection for LLM / evolution planner."""
        if not report.gaps:
            return ""

        parts = [
            f"[gap:health] {report.overall_health.upper()} "
            f"({report.critical_count}c/{report.high_count}h/"
            f"{report.moderate_count}m)"
        ]

        for gap in report.gaps[:3]:
            parts.append(
                f"[gap:{gap.severity}] {gap.domain}: "
                f"{gap.current_score:.0%} "
                f"(trend={gap.trend}, "
                f"fail={gap.recent_failure_rate:.0%})"
            )

        if report.most_urgent_gap:
            parts.append(
                f"[gap:action] Focus on {report.most_urgent_gap}: {report.most_urgent_action}"
            )

        return "\n".join(parts)

    def summary(self) -> str:
        """Quick summary for /gap command."""
        report = self.analyze()
        return self.render(report)


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════


def analyze_gaps(motivation=None) -> GapReport:
    """Quick one-shot gap analysis."""
    analyzer = GapAnalyzer(motivation)
    return analyzer.analyze()

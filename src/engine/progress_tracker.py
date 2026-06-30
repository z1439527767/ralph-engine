"""
progress_tracker.py -- Evolution Progress Tracker.

Answers: "Am I actually progressing toward my evolution goals?"

Snapshots domain competence over time, compares against roadmap
targets, computes velocity, projects completion dates, and flags
domains that are stalled or declining.

Architecture:
  Every N turns → snapshot all domain scores
  Every snapshot → compare against roadmap targets
  Every comparison → compute velocity + projection + status
  Status: on_track | ahead | behind | stalled | declining

The tracker produces a progress dashboard that tells Ralph
whether the directed mutations are actually working.

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.engine.config import STATE_DIR, safe_read_text

TRACKER_DIR = STATE_DIR / "progress_tracker"
TRACKER_DIR.mkdir(exist_ok=True)

# Status labels
STATUS_ON_TRACK = "on_track"
STATUS_AHEAD = "ahead"
STATUS_BEHIND = "behind"
STATUS_STALLED = "stalled"
STATUS_DECLINING = "declining"


@dataclass
class DomainSnapshot:
    """A single point-in-time measurement of a domain."""

    domain: str
    score: float
    ts: str
    turn: int = 0


@dataclass
class DomainProgress:
    """Progress analysis for a single domain."""

    domain: str
    current_score: float
    target_score: float
    start_score: float  # score when roadmap was set

    # Velocity
    velocity: float  # score change per 10 tasks
    tasks_tracked: int
    snapshots: int

    # Projection
    tasks_to_target: int  # estimated tasks remaining
    tasks_elapsed: int  # tasks since roadmap start
    projected_completion: str  # ISO timestamp estimate or "N/A"

    # Status
    status: str  # on_track | ahead | behind | stalled | declining
    progress_pct: float  # 0.0-1.0 toward target

    # Trend
    trend_direction: str  # up | flat | down
    recent_velocity: float  # velocity over last 10 tasks


@dataclass
class ProgressReport:
    """Full progress analysis for all tracked domains."""

    generated: str = ""
    domains: list = field(default_factory=list)
    overall_pct: float = 0.0
    on_track_count: int = 0
    ahead_count: int = 0
    behind_count: int = 0
    stalled_count: int = 0
    declining_count: int = 0
    tasks_since_roadmap: int = 0
    snapshots_taken: int = 0


# ═══════════════════════════════════════════════════════════════════
# Progress Tracker
# ═══════════════════════════════════════════════════════════════════


class ProgressTracker:
    """
    Tracks evolution progress over time.

    Usage:
        tracker = ProgressTracker(motivation)

        # Snapshot current scores
        tracker.snapshot(turn=42)

        # Generate progress report
        report = tracker.report(roadmap)

        # Check specific domain
        prog = tracker.domain_progress("error_recovery", roadmap)
    """

    def __init__(self, motivation=None):
        self._motivation = motivation
        self._state_file = TRACKER_DIR / "snapshots.json"
        self._log_file = TRACKER_DIR / "progress_log.jsonl"

        # Snapshots: list of {ts, turn, scores: {domain: score}}
        self._snapshots: list[dict] = []

        # Roadmap baseline: scores at roadmap creation time
        self._baseline: dict[str, float] = {}
        self._roadmap_created: datetime | None = None
        self._tasks_since_roadmap: int = 0

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._snapshots = d.get("snapshots", [])
                self._baseline = d.get("baseline", {})
                ts = d.get("roadmap_created", "")
                self._roadmap_created = datetime.fromisoformat(ts) if ts else None
                self._tasks_since_roadmap = d.get("tasks_since_roadmap", 0)
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "snapshots": self._snapshots[-50:],
                    "baseline": self._baseline,
                    "roadmap_created": (
                        self._roadmap_created.isoformat() if self._roadmap_created else ""
                    ),
                    "tasks_since_roadmap": self._tasks_since_roadmap,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    # ═══ Snapshot ═══

    def set_baseline(self, roadmap=None):
        """Record baseline scores when a new roadmap is created."""
        if not self._motivation:
            return

        now = datetime.now()
        self._roadmap_created = now
        self._tasks_since_roadmap = 0
        self._baseline = {}

        scores = self._get_all_scores()
        self._baseline = dict(scores)

        # Take first snapshot
        self._snapshots.append(
            {
                "ts": now.isoformat(),
                "turn": 0,
                "scores": dict(scores),
            }
        )

        self.save()

    def snapshot(self, turn: int = 0):
        """Take a snapshot of all domain scores."""
        if not self._motivation:
            return

        scores = self._get_all_scores()
        self._snapshots.append(
            {
                "ts": datetime.now().isoformat(),
                "turn": turn,
                "scores": dict(scores),
            }
        )

        self._tasks_since_roadmap += 1
        self.save()

    def _get_all_scores(self) -> dict[str, float]:
        """Get current scores for all domains."""
        if not self._motivation:
            return {}
        return {
            d: self._motivation.domain_competence(d) for d in self._motivation._domain_competence
        }

    # ═══ Progress Analysis ═══

    def domain_progress(self, domain: str, roadmap=None) -> DomainProgress | None:
        """
        Analyze progress for a single domain.
        """
        if not self._motivation or len(self._snapshots) < 2:
            return None

        current = self._motivation.domain_competence(domain)
        start = self._baseline.get(domain, current)

        # Target from roadmap or next milestone
        target = self._find_target(domain, current, roadmap)

        # Velocity: score change per 10 tasks
        velocity = self._compute_velocity(domain)
        recent_vel = self._compute_recent_velocity(domain)

        # Projection
        gap = target - current
        if gap <= 0:
            tasks_to_target = 0
        elif velocity > 0.001:
            tasks_to_target = int(gap / (velocity / 10.0))
        else:
            tasks_to_target = 999  # effectively infinite

        # Progress percentage
        total_gap = target - start
        if total_gap <= 0:
            progress_pct = 1.0
        else:
            progress_pct = max(0.0, min(1.0, (current - start) / total_gap))

        # Status
        status = self._determine_status(
            current, start, target, velocity, progress_pct, self._tasks_since_roadmap
        )

        # Trend
        trend = "up" if recent_vel > 0.005 else ("down" if recent_vel < -0.005 else "flat")

        # Projected completion
        now = datetime.now()
        if tasks_to_target == 0:
            projected = "now"
        elif velocity > 0.001:
            tasks_per_hour = max(1, self._tasks_since_roadmap) / max(
                0.01, (now - (self._roadmap_created or now)).total_seconds() / 3600
            )
            hours = tasks_to_target / max(0.1, tasks_per_hour)
            projected = (now + timedelta(hours=hours)).isoformat()
        else:
            projected = "N/A (no positive velocity)"

        return DomainProgress(
            domain=domain,
            current_score=current,
            target_score=target,
            start_score=start,
            velocity=velocity,
            tasks_tracked=self._tasks_since_roadmap,
            snapshots=len(self._snapshots),
            tasks_to_target=tasks_to_target,
            tasks_elapsed=self._tasks_since_roadmap,
            projected_completion=projected,
            status=status,
            progress_pct=progress_pct,
            trend_direction=trend,
            recent_velocity=recent_vel,
        )

    def report(self, roadmap=None) -> ProgressReport:
        """Generate a full progress report for all domains."""
        report = ProgressReport(
            generated=datetime.now().isoformat(),
            tasks_since_roadmap=self._tasks_since_roadmap,
            snapshots_taken=len(self._snapshots),
        )

        if not self._motivation:
            return report

        # Filter to roadmap domains if available
        domains = list(self._motivation._domain_competence.keys())
        if roadmap and roadmap.goals:
            domains = [g.domain for g in roadmap.goals]

        for domain in domains:
            prog = self.domain_progress(domain, roadmap)
            if prog:
                report.domains.append(prog)

        # Sort by urgency: stalled/declining first
        status_order = {
            STATUS_DECLINING: 0,
            STATUS_STALLED: 1,
            STATUS_BEHIND: 2,
            STATUS_ON_TRACK: 3,
            STATUS_AHEAD: 4,
        }
        report.domains.sort(key=lambda d: status_order.get(d.status, 5))

        # Counts
        for d in report.domains:
            if d.status == STATUS_ON_TRACK:
                report.on_track_count += 1
            elif d.status == STATUS_AHEAD:
                report.ahead_count += 1
            elif d.status == STATUS_BEHIND:
                report.behind_count += 1
            elif d.status == STATUS_STALLED:
                report.stalled_count += 1
            elif d.status == STATUS_DECLINING:
                report.declining_count += 1

        # Overall
        if report.domains:
            report.overall_pct = sum(d.progress_pct for d in report.domains) / len(report.domains)

        return report

    # ═══ Helpers ═══

    def _find_target(self, domain: str, current: float, roadmap) -> float:
        """Find the target score for a domain."""
        # From roadmap goals
        if roadmap and roadmap.goals:
            for g in roadmap.goals:
                if g.domain == domain:
                    return g.target_score

        # From baseline — goal_planner archived, using fixed thresholds
        MILESTONES = [(0.3, "basic"), (0.6, "solid"), (0.8, "excellent"), (1.0, "complete")]

        for threshold, _ in MILESTONES:
            if current < threshold - 0.01:
                return threshold

        return min(1.0, current + 0.10)

    def _compute_velocity(self, domain: str) -> float:
        """Score change per 10 tasks since baseline."""
        if len(self._snapshots) < 2:
            return 0.0

        first = self._snapshots[0].get("scores", {}).get(domain, 0.5)
        last = self._snapshots[-1].get("scores", {}).get(domain, 0.5)

        # Tasks elapsed
        tasks = max(1, len(self._snapshots) - 1)

        # Per 10 tasks
        return (last - first) / tasks * 10.0

    def _compute_recent_velocity(self, domain: str) -> float:
        """Velocity over the last 5 snapshots."""
        recent = self._snapshots[-5:]
        if len(recent) < 2:
            return self._compute_velocity(domain)

        first = recent[0].get("scores", {}).get(domain, 0.5)
        last = recent[-1].get("scores", {}).get(domain, 0.5)
        n = max(1, len(recent) - 1)

        return (last - first) / n * 10.0

    def _determine_status(
        self,
        current: float,
        start: float,
        target: float,
        velocity: float,
        pct: float,
        tasks_elapsed: int,
    ) -> str:
        """Determine progress status."""
        # Already at target?
        if current >= target:
            return STATUS_AHEAD

        # Declining?
        if velocity < -0.02:
            return STATUS_DECLINING

        # Stalled?
        if abs(velocity) < 0.003 and tasks_elapsed > 20:
            return STATUS_STALLED

        # Behind?
        # Expected progress: tasks_elapsed should move us proportionally
        total_gap = target - start
        if total_gap > 0 and tasks_elapsed > 10:
            expected_pct = min(1.0, tasks_elapsed / 100.0)  # rough
            if pct < expected_pct * 0.5:
                return STATUS_BEHIND
            if pct > expected_pct * 1.5:
                return STATUS_AHEAD

        return STATUS_ON_TRACK

    # ═══ Rendering ═══

    def render(self, report: ProgressReport) -> str:
        """Render progress report as formatted text."""
        lines = []
        lines.append(
            f"  EVOLUTION PROGRESS — "
            f"{report.tasks_since_roadmap} tasks tracked, "
            f"{report.snapshots_taken} snapshots"
        )
        lines.append(f"  Overall: {report.overall_pct:.0%} complete")
        lines.append("  " + "=" * 55)

        status_icons = {
            STATUS_AHEAD: "++",
            STATUS_ON_TRACK: ">>",
            STATUS_BEHIND: "!!",
            STATUS_STALLED: "==",
            STATUS_DECLINING: "--",
        }

        for d in report.domains:
            icon = status_icons.get(d.status, "??")
            prog_bar = "#" * int(d.progress_pct * 15) + "." * (15 - int(d.progress_pct * 15))
            vel_str = f"+{d.velocity:+.2f}" if d.velocity > 0 else f"{d.velocity:+.2f}"

            lines.append(
                f"  {icon} {d.domain:<20} [{prog_bar}] {d.progress_pct:.0%} "
                f"({d.current_score:.0%}->{d.target_score:.0%})"
            )
            lines.append(
                f"     vel={vel_str}/10tasks | {d.tasks_to_target} tasks left | {d.status.upper()}"
            )

        lines.append("  " + "=" * 55)

        # Summary counts
        parts = []
        if report.ahead_count:
            parts.append(f"++ {report.ahead_count} ahead")
        if report.on_track_count:
            parts.append(f">> {report.on_track_count} on track")
        if report.behind_count:
            parts.append(f"!! {report.behind_count} behind")
        if report.stalled_count:
            parts.append(f"== {report.stalled_count} stalled")
        if report.declining_count:
            parts.append(f"-- {report.declining_count} declining")
        lines.append(f"  {' | '.join(parts)}")

        return "\n".join(lines)

    def render_compact(self, report: ProgressReport) -> str:
        """Single-line progress summary."""
        if not report.domains:
            return "[Progress: no data]"

        worst = report.domains[0]
        return (
            f"[Progress:{report.overall_pct:.0%}] "
            f"{report.on_track_count}OK/{report.behind_count}!!/"
            f"{report.stalled_count}==/{report.declining_count}-- "
            f"worst={worst.domain}({worst.status})"
        )

    def render_context(self, report: ProgressReport) -> str:
        """Context for LLM injection."""
        if not report.domains:
            return ""

        parts = [
            f"[progress] {report.overall_pct:.0%} complete, "
            f"{report.tasks_since_roadmap} tasks tracked"
        ]

        for d in report.domains[:5]:
            parts.append(
                f"[progress:{d.status}] {d.domain}: "
                f"{d.current_score:.0%}->{d.target_score:.0%} "
                f"(vel={d.velocity:+.3f}/10t, {d.tasks_to_target}t left)"
            )

        return "\n".join(parts)

    def render_velocity_chart(self, report: ProgressReport) -> str:
        """Render a velocity comparison chart."""
        lines = ["  VELOCITY CHART (score change per 10 tasks):"]

        max_vel = max((abs(d.velocity) for d in report.domains), default=0.1)

        for d in sorted(report.domains, key=lambda d: d.velocity, reverse=True):
            bar_len = int(abs(d.velocity) / max(max_vel, 0.001) * 15)
            bar = ("+" if d.velocity >= 0 else "-") * max(1, bar_len)
            lines.append(f"  {d.domain:<20} [{bar:<16}] {d.velocity:+.3f}")

        return "\n".join(lines)

    def summary(self) -> str:
        """Quick summary for /progress command."""
        report = self.report()
        return self.render(report)


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════

_tracker_instance: ProgressTracker | None = None


def get_tracker(motivation=None) -> ProgressTracker:
    global _tracker_instance
    if _tracker_instance is None:
        _tracker_instance = ProgressTracker(motivation)
    return _tracker_instance


def track_progress(motivation=None, roadmap=None) -> ProgressReport:
    """Quick one-shot progress report."""
    tracker = get_tracker(motivation)
    return tracker.report(roadmap)

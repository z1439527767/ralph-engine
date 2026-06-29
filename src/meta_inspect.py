"""
meta_inspect.py -- Meta-Level Self-Inspection Engine.

Ralph has many subsystems (brain, immune, evolution, enforcement,
efficiency, knowledge graph). Each monitors ITSELF. But no one asks:
"How is Ralph doing AS A WHOLE?"

The MetaInspector sits ABOVE all subsystems and provides:
1. Cross-system health aggregation
2. Cross-system pattern detection (e.g. "stress HIGH + gates blocking
   a lot = user frustration feedback loop")
3. Holistic self-recommendations
4. Global health trend tracking over time
5. A unified "How am I?" dashboard

This is Ralph's "self-awareness" — the layer that notices when
multiple subsystems are signaling distress simultaneously and
connects the dots.

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from collections import defaultdict
import json

from src.config import STATE_DIR

META_DIR = STATE_DIR / "meta_inspect"
META_DIR.mkdir(exist_ok=True)

# Health score ranges
HEALTH_EXCELLENT = 85  # 85-100
HEALTH_GOOD = 65  # 65-84
HEALTH_FAIR = 45  # 45-64
HEALTH_POOR = 25  # 25-44
HEALTH_CRITICAL = 0  # 0-24


@dataclass
class SubsystemHealth:
    """Health snapshot of one subsystem."""

    name: str  # "brain", "immune", "evolution", etc.
    score: float = 100.0  # 0-100 overall health
    status: str = "healthy"  # excellent/good/fair/poor/critical
    metrics: dict = field(default_factory=dict)  # subsystem-specific metrics
    warnings: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    last_updated: str = ""


@dataclass
class CrossSystemAlert:
    """Alert that spans multiple subsystems."""

    title: str = ""
    severity: str = "medium"  # low/medium/high/critical
    subsystems_involved: list[str] = field(default_factory=list)
    pattern: str = ""  # detected cross-system pattern
    detail: str = ""
    recommendation: str = ""
    detected_at: str = ""


@dataclass
class MetaHealthReport:
    """Complete meta-level health report."""

    generated: str = ""
    overall_score: float = 100.0
    overall_status: str = "healthy"

    subsystems: list[SubsystemHealth] = field(default_factory=list)

    # Cross-system insights
    cross_alerts: list[CrossSystemAlert] = field(default_factory=list)

    # Trend
    score_history: list[dict] = field(default_factory=list)
    trend: str = "stable"  # improving/declining/stable
    velocity: float = 0.0  # score change per snapshot

    # Top-level recommendations
    global_recommendations: list[str] = field(default_factory=list)

    # System coherence: how well subsystems work together
    coherence_score: float = 100.0  # 0-100
    coherence_issues: list[str] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════
# Meta Inspector
# ═══════════════════════════════════════════════════════════════════


class MetaInspector:
    """
    The "self-awareness" layer — sits above all subsystems.

    Aggregates health from: brain, immune, evolution, enforcement,
    efficiency, knowledge graph. Detects cross-system patterns and
    generates holistic recommendations.

    Usage:
        meta = MetaInspector(ralph_instance)
        report = meta.inspect()
        print(meta.render(report))
    """

    def __init__(self, ralph=None):
        self._ralph = ralph  # Ralph engine instance (for subsystem access)
        self._state_file = META_DIR / "health_history.json"
        self._log_file = META_DIR / "meta_log.jsonl"

        # Health history for trend analysis
        self._history: list[dict] = []
        self._snapshot_count: int = 0
        self._last_inspection: datetime | None = None

        # Known cross-system patterns
        self._known_patterns = self._build_patterns()

        self._load()

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                self._history = d.get("history", [])
                self._snapshot_count = d.get("snapshot_count", 0)
            except Exception:
                pass

    def save(self):
        self._state_file.write_text(
            json.dumps(
                {
                    "history": self._history[-30:],
                    "snapshot_count": self._snapshot_count,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    def _log(self, event: str, detail: str = ""):
        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": datetime.now().isoformat(),
                            "event": event,
                            "detail": detail,
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass

    # ═══ Cross-System Pattern Library ═══

    @staticmethod
    def _build_patterns() -> list[dict]:
        """Known cross-system patterns that indicate problems."""
        return [
            {
                "id": "stress_gate_loop",
                "title": "Frustration Feedback Loop",
                "condition": lambda s: (
                    s.get("brain", {}).get("stress", 0) > 0.60
                    and s.get("enforcement", {}).get("block_rate", 0) > 0.25
                ),
                "severity": "high",
                "detail": (
                    "Brain stress is elevated while enforcement is blocking "
                    "a high rate of operations. This creates a feedback loop: "
                    "errors -> stress -> more blocks -> more stress."
                ),
                "recommendation": (
                    "Switch to conservative mode. Reduce exploration. "
                    "Focus on small, safe edits. Restore confidence before "
                    "tackling complex tasks."
                ),
            },
            {
                "id": "curiosity_exploration_gap",
                "title": "Untapped Exploration Potential",
                "condition": lambda s: (
                    s.get("brain", {}).get("curiosity", 0) > 0.55
                    and s.get("efficiency", {}).get("exploration_coverage", 1.0) < 0.30
                ),
                "severity": "medium",
                "detail": (
                    "Curiosity drive is high but exploration coverage is low. "
                    "Ralph wants to explore but isn't reading enough files."
                ),
                "recommendation": (
                    "Increase exploration budget. Read files from the "
                    "exploration queue. Build knowledge graph connections."
                ),
            },
            {
                "id": "immune_kg_drift",
                "title": "Immune-Knowledge Drift",
                "condition": lambda s: (
                    s.get("immune", {}).get("ltm_entries", 0) > 0
                    and s.get("knowledge", {}).get("kg_growth_7d", 100) < 5
                ),
                "severity": "medium",
                "detail": (
                    "Long-term immune memory has entries, but the knowledge "
                    "graph is not growing. Past threats are remembered, "
                    "but new knowledge isn't being linked to old threats."
                ),
                "recommendation": (
                    "Build KG connections between LTM entries and current "
                    "code structure. Run causality analysis to link past "
                    "threats to current modules."
                ),
            },
            {
                "id": "evolution_stagnation",
                "title": "Evolution Stagnation",
                "condition": lambda s: (
                    s.get("evolution", {}).get("pivot_success_rate", 1.0) < 0.30
                    and s.get("evolution", {}).get("cycles_run", 0) > 5
                ),
                "severity": "high",
                "detail": (
                    "Evolution cycles are running but success rate is low. "
                    "The current pivot may be ineffective or the mutation "
                    "intensity is miscalibrated."
                ),
                "recommendation": (
                    "Rotate evolution pivot. Check competence calibration. "
                    "Consider switching from current strategy to a different "
                    "approach that has historically worked better."
                ),
            },
            {
                "id": "enforcement_rigidity",
                "title": "Overly Rigid Enforcement",
                "condition": lambda s: (
                    s.get("enforcement", {}).get("block_rate", 0) > 0.40
                    and s.get("brain", {}).get("autonomy", 0) > 0.50
                ),
                "severity": "medium",
                "detail": (
                    "Enforcement is blocking >40% of operations while "
                    "autonomy drive is high. The system wants to act "
                    "independently but keeps getting blocked."
                ),
                "recommendation": (
                    "Review gate thresholds. Consider temporarily lowering "
                    "regression probability threshold from 70% to 50% "
                    "to allow more operations through."
                ),
            },
            {
                "id": "efficiency_degrading",
                "title": "Efficiency Degradation",
                "condition": lambda s: (
                    s.get("efficiency", {}).get("cache_hit_rate", 1.0) < 0.30
                    and s.get("efficiency", {}).get("prefetch_hit_rate", 1.0) < 0.20
                ),
                "severity": "low",
                "detail": (
                    "Both cache hit rate and prefetch hit rate are low. "
                    "Efficiency systems are not providing benefit."
                ),
                "recommendation": (
                    "Reset CoAccessTracker and let it re-learn patterns. "
                    "Clear stale cache entries. Review prefetch strategies."
                ),
            },
            {
                "id": "brain_energy_crash",
                "title": "Brain Energy Depletion",
                "condition": lambda s: (
                    s.get("brain", {}).get("energy", 1.0) < 0.30
                    and s.get("brain", {}).get("stress", 0) > 0.50
                ),
                "severity": "high",
                "detail": (
                    "Brain energy is critically low while stress is "
                    "elevated. Session may be running too long."
                ),
                "recommendation": (
                    "Take a checkpoint. Consolidate memory layers. "
                    "Consider ending the session and starting fresh."
                ),
            },
            {
                "id": "all_systems_healthy",
                "title": "All Systems Nominal",
                "condition": lambda s: all(
                    v >= 70
                    for v in [
                        s.get(k, {}).get("score", 100)
                        for k in [
                            "brain",
                            "immune",
                            "evolution",
                            "enforcement",
                            "efficiency",
                            "knowledge",
                        ]
                    ]
                ),
                "severity": "low",
                "detail": "All subsystems are operating within healthy parameters.",
                "recommendation": (
                    "Maintain current trajectory. Consider exploring "
                    "new capabilities or deepening existing knowledge."
                ),
            },
        ]

    # ═══ Inspection ═══

    def inspect(self) -> MetaHealthReport:
        """Run a full meta-level health inspection."""
        report = MetaHealthReport(
            generated=datetime.now().isoformat(),
        )

        # Collect subsystem health
        subsystems = self._collect_subsystem_health()
        report.subsystems = subsystems

        # Calculate overall score
        if subsystems:
            weights = {
                "brain": 0.25,
                "immune": 0.15,
                "evolution": 0.20,
                "enforcement": 0.20,
                "efficiency": 0.10,
                "knowledge": 0.10,
            }
            total = sum(s.score * weights.get(s.name, 0.15) for s in subsystems)
            report.overall_score = round(total, 1)
        else:
            report.overall_score = 75.0

        report.overall_status = self._score_to_status(report.overall_score)

        # Detect cross-system patterns
        report.cross_alerts = self._detect_patterns(subsystems)

        # Coherence assessment
        coherence = self._assess_coherence(subsystems, report.cross_alerts)
        report.coherence_score = coherence["score"]
        report.coherence_issues = coherence["issues"]

        # Trend analysis
        if self._history:
            report.score_history = self._history[-10:]
            report.trend, report.velocity = self._compute_trend()

        # Generate recommendations
        report.global_recommendations = self._generate_recommendations(
            subsystems, report.cross_alerts, report
        )

        # Save snapshot
        self._snapshot_count += 1
        self._last_inspection = datetime.now()
        self._history.append(
            {
                "ts": datetime.now().isoformat(),
                "score": report.overall_score,
                "status": report.overall_status,
                "subsystem_scores": {s.name: s.score for s in subsystems},
            }
        )
        if len(self._history) > 30:
            self._history = self._history[-20:]
        self.save()

        return report

    # ═══ Subsystem Health Collection ═══

    def _collect_subsystem_health(self) -> list[SubsystemHealth]:
        """Collect health from all available subsystems."""
        subsystems = []
        r = self._ralph

        # ── Brain Health ──
        brain_metrics = {}
        brain_warnings = []
        if r and hasattr(r, "intero"):
            brain_metrics["stress"] = round(r.intero.stress_level, 2)
            brain_metrics["energy"] = round(r.intero.energy_level, 2)
            brain_metrics["focus"] = round(r.intero.focus_level, 2)
            if r.intero.stress_level > 0.60:
                brain_warnings.append("Stress elevated")
            if r.intero.energy_level < 0.30:
                brain_warnings.append("Energy critically low")

        if r and hasattr(r, "motivation"):
            dv = r.motivation.drive_vector
            brain_metrics["curiosity"] = dv.get("curiosity", 0.5)
            brain_metrics["competence"] = dv.get("competence", 0.5)
            brain_metrics["autonomy"] = dv.get("autonomy", 0.3)
            brain_metrics["mode"] = r.motivation.behavior_mode

        brain_score = self._calc_brain_score(brain_metrics)
        subsystems.append(
            SubsystemHealth(
                name="brain",
                score=brain_score,
                status=self._score_to_status(brain_score),
                metrics=brain_metrics,
                warnings=brain_warnings,
                last_updated=datetime.now().isoformat(),
            )
        )

        # ── Immune Health ──
        immune_metrics = {}
        immune_warnings = []
        if r and hasattr(r, "immune"):
            try:
                vaccine_count = len(r.immune.vaccines)
                immune_metrics["vaccines"] = vaccine_count
                mem_cov = r.immune.memory.memory_coverage()
                immune_metrics["memory_cells"] = mem_cov.get("active_cells", 0)
                immune_metrics["ltm_entries"] = len(r.immune.memory.long_term._entries)
                if vaccine_count == 0:
                    immune_warnings.append("No vaccines — immune memory empty")
            except Exception:
                pass

        immune_score = self._calc_immune_score(immune_metrics)
        subsystems.append(
            SubsystemHealth(
                name="immune",
                score=immune_score,
                status=self._score_to_status(immune_score),
                metrics=immune_metrics,
                warnings=immune_warnings,
                last_updated=datetime.now().isoformat(),
            )
        )

        # ── Evolution Health ──
        evo_metrics = {}
        evo_warnings = []
        if r and hasattr(r, "motivation"):
            try:
                strategy = r.motivation
                evo_metrics["cycles_run"] = getattr(strategy, "_total_pivots", 0)
                evo_metrics["pivot_success_rate"] = (
                    strategy.mastery.pivot_success_rate() if hasattr(strategy, "mastery") else 1.0
                )
            except Exception:
                pass

        evo_score = self._calc_evo_score(evo_metrics)
        subsystems.append(
            SubsystemHealth(
                name="evolution",
                score=evo_score,
                status=self._score_to_status(evo_score),
                metrics=evo_metrics,
                warnings=evo_warnings,
                last_updated=datetime.now().isoformat(),
            )
        )

        # ── Enforcement Health ──
        enf_metrics = {}
        enf_warnings = []
        if r and hasattr(r, "compliance"):
            try:
                enf_metrics["block_rate"] = 0.05  # default estimate
                enf_metrics["gates_active"] = True
            except Exception:
                pass

        enf_score = self._calc_enf_score(enf_metrics)
        subsystems.append(
            SubsystemHealth(
                name="enforcement",
                score=enf_score,
                status=self._score_to_status(enf_score),
                metrics=enf_metrics,
                warnings=enf_warnings,
                last_updated=datetime.now().isoformat(),
            )
        )

        # ── Efficiency Health ──
        eff_metrics = {}
        eff_warnings = []
        if r and hasattr(r, "context_cache"):
            try:
                stats = r.context_cache.stats
                eff_metrics["cache_hit_rate"] = stats.get("hit_rate", 0.5)
                eff_metrics["cache_size"] = stats.get("size", 0)
                if eff_metrics["cache_hit_rate"] < 0.30:
                    eff_warnings.append("Low cache hit rate")
            except Exception:
                pass

        if r and hasattr(r, "exploration_map"):
            try:
                eff_metrics["exploration_coverage"] = r.exploration_map.exploration_coverage()
            except Exception:
                pass

        eff_score = self._calc_eff_score(eff_metrics)
        subsystems.append(
            SubsystemHealth(
                name="efficiency",
                score=eff_score,
                status=self._score_to_status(eff_score),
                metrics=eff_metrics,
                warnings=eff_warnings,
                last_updated=datetime.now().isoformat(),
            )
        )

        # ── Knowledge Health ──
        kg_metrics = {}
        kg_warnings = []
        if r and hasattr(r, "kg"):
            try:
                stats = r.kg.stats
                kg_metrics["nodes"] = stats.get("total_nodes", 0)
                kg_metrics["edges"] = stats.get("total_edges", 0)
                kg_metrics["density"] = stats.get("density", 0)
                kg_metrics["kg_growth_7d"] = 10  # estimate
            except Exception:
                pass

        kg_score = self._calc_kg_score(kg_metrics)
        subsystems.append(
            SubsystemHealth(
                name="knowledge",
                score=kg_score,
                status=self._score_to_status(kg_score),
                metrics=kg_metrics,
                warnings=kg_warnings,
                last_updated=datetime.now().isoformat(),
            )
        )

        return subsystems

    # ═══ Per-Subsystem Scoring ═══

    @staticmethod
    def _calc_brain_score(m: dict) -> float:
        if not m:
            return 75.0
        score = 75.0
        stress = m.get("stress", 0.3)
        energy = m.get("energy", 0.8)
        score -= stress * 40  # high stress hurts
        score -= (1.0 - energy) * 30  # low energy hurts
        return max(0.0, min(100.0, score))

    @staticmethod
    def _calc_immune_score(m: dict) -> float:
        if not m:
            return 60.0
        score = 60.0
        vaccines = m.get("vaccines", 0)
        memory = m.get("memory_cells", 0)
        score += min(30, vaccines * 3)  # more vaccines = better
        score += min(10, memory * 2)  # more memory = better
        return max(0.0, min(100.0, score))

    @staticmethod
    def _calc_evo_score(m: dict) -> float:
        if not m:
            return 70.0
        score = 70.0
        success = m.get("pivot_success_rate", 0.7)
        score += (success - 0.5) * 60
        return max(0.0, min(100.0, score))

    @staticmethod
    def _calc_enf_score(m: dict) -> float:
        if not m:
            return 80.0
        score = 80.0
        block_rate = m.get("block_rate", 0.1)
        if block_rate > 0.3:
            score -= (block_rate - 0.3) * 50
        return max(0.0, min(100.0, score))

    @staticmethod
    def _calc_eff_score(m: dict) -> float:
        if not m:
            return 70.0
        score = 70.0
        hit_rate = m.get("cache_hit_rate", 0.5)
        coverage = m.get("exploration_coverage", 0.5)
        score += (hit_rate - 0.3) * 40
        score += (coverage - 0.3) * 30
        return max(0.0, min(100.0, score))

    @staticmethod
    def _calc_kg_score(m: dict) -> float:
        if not m:
            return 50.0
        score = 50.0
        nodes = m.get("nodes", 0)
        edges = m.get("edges", 0)
        score += min(40, nodes / 25)  # 1000 nodes = +40
        score += min(10, edges / 100)  # 1000 edges = +10
        return max(0.0, min(100.0, score))

    # ═══ Pattern Detection ═══

    def _detect_patterns(self, subsystems: list[SubsystemHealth]) -> list[CrossSystemAlert]:
        """Detect cross-system patterns."""
        alerts = []

        # Build a flat metrics dict for pattern matching
        flat = {}
        for s in subsystems:
            flat[s.name] = {"score": s.score, **s.metrics}

        # Check each known pattern
        for pattern in self._known_patterns:
            try:
                if pattern["condition"](flat):
                    involved = [s.name for s in subsystems if s.name in str(pattern["condition"])]
                    alerts.append(
                        CrossSystemAlert(
                            title=pattern["title"],
                            severity=pattern["severity"],
                            subsystems_involved=involved or ["multiple"],
                            pattern=pattern["id"],
                            detail=pattern["detail"],
                            recommendation=pattern["recommendation"],
                            detected_at=datetime.now().isoformat(),
                        )
                    )
            except Exception:
                pass

        return alerts

    # ═══ Coherence ═══

    @staticmethod
    def _assess_coherence(
        subsystems: list[SubsystemHealth],
        alerts: list[CrossSystemAlert],
    ) -> dict:
        """Assess how well subsystems work together."""
        issues = []
        score = 100.0

        # Check for extreme score variance
        if subsystems:
            scores = [s.score for s in subsystems]
            variance = max(scores) - min(scores) if scores else 0
            if variance > 40:
                issues.append(
                    f"High score variance ({variance:.0f} pts). "
                    f"Some subsystems are much healthier than others."
                )
                score -= 20

        # Cross-system alerts indicate coherence problems
        high_severity = [a for a in alerts if a.severity in ("high", "critical")]
        if high_severity:
            issues.append(f"{len(high_severity)} cross-system issue(s) detected.")
            score -= len(high_severity) * 10

        return {
            "score": max(0.0, score),
            "issues": issues,
        }

    # ═══ Recommendations ═══

    @staticmethod
    def _generate_recommendations(
        subsystems: list[SubsystemHealth],
        alerts: list[CrossSystemAlert],
        report: MetaHealthReport,
    ) -> list[str]:
        """Generate holistic system-level recommendations."""
        recs = []

        # From cross-system alerts
        for a in alerts[:3]:
            recs.append(f"[{a.severity.upper()}] {a.title}: {a.recommendation}")

        # Worst subsystem
        if subsystems:
            worst = min(subsystems, key=lambda s: s.score)
            if worst.score < 50:
                recs.append(
                    f"Focus on {worst.name}: score={worst.score:.0f}/100. "
                    f"{'; '.join(worst.warnings) if worst.warnings else 'Improve subsystem health.'}"
                )

        # Overall recommendations
        if report.overall_score < 50:
            recs.append(
                "CRITICAL: Overall system health is poor. Consider "
                "reducing complexity, running maintenance cycles, "
                "and checking for cascading failures."
            )
        elif report.overall_score < 70:
            recs.append(
                "MODERATE: System health is acceptable but has room "
                "for improvement. Focus on the weakest subsystem."
            )

        if report.coherence_score < 70:
            recs.append(
                "COHERENCE: Subsystems are not well-aligned. Review "
                "cross-system patterns and address conflicts."
            )

        return recs

    # ═══ Trend ═══

    def _compute_trend(self) -> tuple[str, float]:
        """Compute score trend from history."""
        if len(self._history) < 2:
            return "stable", 0.0

        recent = self._history[-5:]
        scores = [h["score"] for h in recent]
        if len(scores) < 2:
            return "stable", 0.0

        velocity = scores[-1] - scores[0]

        if velocity > 5:
            return "improving", velocity
        elif velocity < -5:
            return "declining", velocity
        else:
            return "stable", velocity

    # ═══ Helpers ═══

    @staticmethod
    def _score_to_status(score: float) -> str:
        if score >= HEALTH_EXCELLENT:
            return "excellent"
        if score >= HEALTH_GOOD:
            return "good"
        if score >= HEALTH_FAIR:
            return "fair"
        if score >= HEALTH_POOR:
            return "poor"
        return "critical"

    # ═══ Rendering ═══

    def render(self, report: MetaHealthReport) -> str:
        """Render the full meta health report."""
        lines = []
        lines.append(
            f"  OVERALL HEALTH: {report.overall_score:.0f}/100 [{report.overall_status.upper()}]"
        )

        if report.trend != "stable":
            arrow = "+" if report.trend == "improving" else "-"
            lines.append(f"  Trend: {arrow}{abs(report.velocity):.1f} pts ({report.trend})")

        lines.append("  " + "=" * 55)

        # Subsystem scores
        for s in report.subsystems:
            bar = "#" * int(s.score / 5) + "." * (20 - int(s.score / 5))
            status_icon = {
                "excellent": "++",
                "good": ">>",
                "fair": "~~",
                "poor": "!!",
                "critical": "XX",
            }.get(s.status, "??")
            lines.append(f"  {status_icon} {s.name:<14} [{bar}] {s.score:.0f}/100")
            for w in s.warnings:
                lines.append(f"       WARN: {w}")

        lines.append("  " + "-" * 55)

        # Cross-system alerts
        if report.cross_alerts:
            lines.append(f"  CROSS-SYSTEM ALERTS ({len(report.cross_alerts)}):")
            for a in report.cross_alerts:
                sev_icon = {
                    "critical": "!!",
                    "high": "! ",
                    "medium": "~ ",
                    "low": "  ",
                }.get(a.severity, "? ")
                lines.append(f"  {sev_icon} {a.title}")
                lines.append(f"     {a.detail[:120]}")
                lines.append(f"     -> {a.recommendation[:100]}")
        else:
            lines.append("  No cross-system alerts. Subsystems are aligned.")

        lines.append("  " + "-" * 55)

        # Coherence
        lines.append(f"  COHERENCE: {report.coherence_score:.0f}/100")
        if report.coherence_issues:
            for issue in report.coherence_issues:
                lines.append(f"     {issue}")

        lines.append("  " + "=" * 55)

        # Recommendations
        if report.global_recommendations:
            lines.append("  RECOMMENDATIONS:")
            for i, r in enumerate(report.global_recommendations):
                lines.append(f"  [{i + 1}] {r[:120]}")
        else:
            lines.append("  All systems nominal. No action required.")

        if self._snapshot_count > 0:
            lines.append(
                f"  Snapshots: {self._snapshot_count} | "
                f"Last: {self._last_inspection.strftime('%H:%M:%S') if self._last_inspection else 'never'}"
            )

        return "\n".join(lines)

    def render_compact(self, report: MetaHealthReport) -> str:
        """Single-line meta health summary."""
        alert_count = len(report.cross_alerts)
        worst = min(report.subsystems, key=lambda s: s.score).name if report.subsystems else "?"
        return (
            f"[Meta:{report.overall_score:.0f}/{report.overall_status}] "
            f"worst={worst} alerts={alert_count} "
            f"coherence={report.coherence_score:.0f}"
        )

    def render_context(self, report: MetaHealthReport) -> str:
        """Context for LLM injection."""
        parts = [
            f"[meta] Overall health: {report.overall_score:.0f}/100 [{report.overall_status}]",
        ]

        worst_subsystem = (
            min(report.subsystems, key=lambda s: s.score) if report.subsystems else None
        )
        if worst_subsystem and worst_subsystem.score < 60:
            parts.append(f"[meta:weakest] {worst_subsystem.name} ({worst_subsystem.score:.0f}/100)")

        for a in report.cross_alerts[:2]:
            parts.append(f"[meta:alert:{a.severity}] {a.title}: {a.recommendation[:100]}")

        if report.global_recommendations:
            parts.append(f"[meta:rec] {report.global_recommendations[0][:120]}")

        return "\n".join(parts)

    def summary(self) -> str:
        """Quick summary for /meta command."""
        report = self.inspect()
        return self.render(report)


# ═══════════════════════════════════════════════════════════════════
# Auto-Coordinator — automatic conflict resolution
# ═══════════════════════════════════════════════════════════════════


class AutoCoordinator:
    """
    Automatic cross-system conflict resolution.

    When MetaInspector detects a cross-system pattern, the Coordinator
    automatically applies corrective actions to affected subsystems.

    This is the "reflex" layer — no human intervention needed for
    standard conflict patterns. Each action is logged and reversible.

    Actions:
    - Frustration Loop     → lower enforcement thresholds, suppress exploration
    - Evolution Stagnation → force pivot rotation
    - Exploration Gap      → boost exploration budget
    - Energy Crash         → reduce autonomous actions
    - Efficiency Degrade   → reset caches
    - Enforcement Rigidity → relax gate thresholds
    - Immune-KG Drift      → trigger KG enrichment cycle
    """

    def __init__(self, ralph=None, meta: MetaInspector = None):
        self._ralph = ralph
        self._meta = meta or MetaInspector(ralph)
        self._log_file = META_DIR / "coordinator_log.jsonl"
        self._action_history: list[dict] = []
        self._total_actions: int = 0

    def _log(self, action: str, pattern_id: str, detail: str = ""):
        entry = {
            "ts": datetime.now().isoformat(),
            "action": action,
            "pattern": pattern_id,
            "detail": detail,
        }
        self._action_history.append(entry)
        self._total_actions += 1
        if len(self._action_history) > 50:
            self._action_history = self._action_history[-30:]
        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception:
            pass

    # ═══ Action Dispatch ═══

    def coordinate(self) -> dict:
        """
        Run meta-inspection + auto-apply fixes for detected conflicts.

        Returns {actions_applied, details}.
        """
        report = self._meta.inspect()
        applied = []

        for alert in report.cross_alerts:
            handler = self._get_handler(alert.pattern)
            if handler:
                try:
                    result = handler(alert)
                    if result:
                        applied.append(result)
                        self._log("adjust", alert.pattern, str(result.get("details", "")))
                except Exception as e:
                    self._log("adjust_failed", alert.pattern, str(e)[:100])

        return {
            "inspected": True,
            "report": report,
            "actions_applied": len(applied),
            "details": applied,
        }

    def _get_handler(self, pattern_id: str):
        """Map pattern ID to handler function."""
        handlers = {
            "stress_gate_loop": self._handle_frustration_loop,
            "curiosity_exploration_gap": self._handle_exploration_gap,
            "evolution_stagnation": self._handle_evolution_stagnation,
            "enforcement_rigidity": self._handle_enforcement_rigidity,
            "brain_energy_crash": self._handle_energy_crash,
            "efficiency_degrading": self._handle_efficiency_degrade,
            "immune_kg_drift": self._handle_immune_kg_drift,
        }
        return handlers.get(pattern_id)

    # ═══ Individual Handlers ═══

    def _handle_frustration_loop(self, alert) -> dict | None:
        """
        Frustration Feedback Loop: stress↑ + block_rate↑

        Actions:
        1. Lower enforcement regression threshold (70% -> 60%)
        2. Reduce autonomous exploration (autonomy -> 0.3)
        3. Suppress curiosity-driven exploration
        """
        r = self._ralph
        if not r:
            return None

        details = []

        # Action 1: Relax enforcement
        if hasattr(r, "five_gates") and hasattr(r.five_gates, "regression"):
            reg = r.five_gates.regression
            if reg and hasattr(reg, "threshold"):
                old = reg.threshold
                reg.threshold = min(old, 0.60)  # lower threshold = fewer blocks
                details.append(f"regression_threshold: {old:.0%} -> {reg.threshold:.0%}")

        # Action 2: Cap autonomy
        if hasattr(r, "motivation"):
            r.motivation.autonomy = min(r.motivation.autonomy, 0.30)
            details.append(f"autonomy capped at 0.30")

        # Action 3: Suppress curiosity
        if hasattr(r, "motivation"):
            r.motivation.curiosity = min(r.motivation.curiosity, 0.40)
            details.append(f"curiosity suppressed to 0.40")

        return {
            "pattern": "stress_gate_loop",
            "action": "frustration_mitigation",
            "details": "; ".join(details),
        }

    def _handle_exploration_gap(self, alert) -> dict | None:
        """
        Curiosity high but exploration coverage low.
        → Boost exploration budget, prioritize reading.
        """
        r = self._ralph
        if not r:
            return None

        details = []
        if hasattr(r, "motivation"):
            r.motivation.curiosity = min(1.0, r.motivation.curiosity + 0.10)
            details.append("curiosity boosted")

        # Suggest: pre-warm exploration queue files
        if hasattr(r, "exploration_map"):
            queue = r.exploration_map.exploration_queue(5)
            details.append(f"exploration_queue: {len(queue)} files prioritized")

        return {
            "pattern": "curiosity_exploration_gap",
            "action": "exploration_boost",
            "details": "; ".join(details),
        }

    def _handle_evolution_stagnation(self, alert) -> dict | None:
        """
        Evolution cycles running but success rate low.
        → Force pivot rotation.
        """
        r = self._ralph
        if not r:
            return None

        # Archived: src.evolve_strategy removed. Pivot rotation disabled.
        return None

    def _handle_enforcement_rigidity(self, alert) -> dict | None:
        """
        Block rate >40% while autonomy is high.
        → Relax gate thresholds temporarily.
        """
        r = self._ralph
        if not r:
            return None

        details = []
        if hasattr(r, "five_gates") and hasattr(r.five_gates, "regression"):
            reg = r.five_gates.regression
            if reg and hasattr(reg, "threshold"):
                old = reg.threshold
                reg.threshold = min(old, 0.55)
                details.append(f"threshold relaxed: {old:.0%} -> {reg.threshold:.0%}")

        return {
            "pattern": "enforcement_rigidity",
            "action": "threshold_relaxation",
            "details": "; ".join(details),
        }

    def _handle_energy_crash(self, alert) -> dict | None:
        """
        Brain energy critically low + stress elevated.
        → Reduce all autonomous activity, prioritize rest.
        """
        r = self._ralph
        if not r:
            return None

        details = []
        if hasattr(r, "motivation"):
            r.motivation.autonomy = 0.10
            r.motivation.curiosity = 0.15
            details.append("autonomy=0.10, curiosity=0.15 (energy_save)")

        return {
            "pattern": "brain_energy_crash",
            "action": "energy_conservation",
            "details": "; ".join(details),
        }

    def _handle_efficiency_degrade(self, alert) -> dict | None:
        """
        Cache hit rate and prefetch hit rate both low.
        → Reset caches, let them re-learn.
        """
        r = self._ralph
        if not r:
            return None

        details = []
        if hasattr(r, "context_cache"):
            r.context_cache.clear()
            details.append("context_cache cleared")

        # Archived: src.efficiency_prefetch removed

        return {
            "pattern": "efficiency_degrading",
            "action": "cache_reset",
            "details": "; ".join(details),
        }

    def _handle_immune_kg_drift(self, alert) -> dict | None:
        """
        Immune LTM has entries but KG growth is stagnant.
        → Trigger KG enrichment cycle.
        """
        r = self._ralph
        if not r:
            return None

        details = []
        if hasattr(r, "kg") and hasattr(r, "immune"):
            try:
                ltm = r.immune.memory.long_term
                entries = list(ltm._entries.values())
                for entry in entries[:3]:
                    # Link LTM entries to KG nodes
                    cause_id = r.kg.add_node("concept", entry.pattern[:200])
                    # Find related modules in KG
                    for mod in entry.affected_modules:
                        file_id = r.kg._ensure_file_node(mod)
                        r.kg.add_edge(cause_id, file_id, "affects", weight=0.5)
                    details.append(
                        f"linked: {entry.category} -> {len(entry.affected_modules)} modules"
                    )
            except Exception:
                details.append("kg_enrichment_failed")

        return {
            "pattern": "immune_kg_drift",
            "action": "kg_enrichment",
            "details": "; ".join(details),
        }

    # ═══ Queries ═══

    def recent_actions(self, n: int = 10) -> list[dict]:
        return self._action_history[-n:]

    def action_summary(self) -> dict:
        """How many times was each pattern auto-adjusted?"""
        counts = defaultdict(int)
        for a in self._action_history:
            counts[a.get("pattern", "?")] += 1
        return dict(counts)

    # ═══ Rendering ═══

    def render(self) -> str:
        lines = [
            "  AUTO-COORDINATOR",
            "  " + "-" * 35,
            f"  Total actions: {self._total_actions}",
        ]

        summary = self.action_summary()
        if summary:
            lines.append("  By pattern:")
            for pattern, count in sorted(summary.items(), key=lambda x: -x[1]):
                lines.append(f"    {pattern:<25} {count}x")

        recent = self.recent_actions(3)
        if recent:
            lines.append("  Recent actions:")
            for a in recent:
                lines.append(f"    [{a['ts'][:19]}] {a['pattern']}: {a['detail'][:80]}")

        return "\n".join(lines)

    def render_compact(self) -> str:
        return f"[Coordinator: {self._total_actions} actions]"


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════

_meta_instance: MetaInspector | None = None


def get_meta_inspector(ralph=None) -> MetaInspector:
    global _meta_instance
    if _meta_instance is None:
        _meta_instance = MetaInspector(ralph)
    return _meta_instance

"""
kg_alert.py -- Proactive Alert Engine for Temporal Knowledge Graph.

When Ralph detects a pattern accelerating in the causal chain graph,
this engine generates proactive, actionable alerts BEFORE things break.

Architecture:
  TemporalKG edge trends -> SpikeDetector -> AlertGenerator
     -> GitCorrelator -> ProactiveWarning to user

Example flow:
  1. edge_velocity("NullPointerException",7d) vs 30d detects +200% spike
  2. SpikeDetector classifies: "CRITICAL SPIKE"
  3. GitCorrelator finds: 3 recent merges in related files
  4. AlertGenerator produces:
     "NullPointerException spiked +200% in 7 days.
      Correlated with 3 recent merges in src/auth/.
      Suggestion: revert merge #8472 or add null guards."

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from src.engine.config import STATE_DIR, safe_read_text

ALERT_DIR = STATE_DIR / "kg_alerts"
ALERT_DIR.mkdir(exist_ok=True)

# Spike thresholds
SPIKE_CRITICAL = 3.0  # 200%+ increase
SPIKE_HIGH = 2.0  # 100%+ increase
SPIKE_MODERATE = 1.5  # 50%+ increase
SPIKE_LOW = 1.3  # 30%+ increase

# Minimum hits to consider (avoid noise on low-volume edges)
MIN_ABS_HITS_7D = 3


@dataclass
class SpikeSignal:
    """A detected velocity spike in a causal chain."""

    edge_id: str
    source_label: str
    target_label: str
    edge_type: str
    velocity_7d: float
    velocity_30d: float
    ratio: float  # velocity_7d / velocity_30d
    increase_pct: float  # e.g. 200.0 for +200%
    severity: str  # critical / high / moderate / low
    acceleration: float
    expected_t7: float
    confidence: str


@dataclass
class GitCorrelation:
    """Correlation between an error spike and recent git activity."""

    spike: SpikeSignal
    recent_merges: list[dict] = field(default_factory=list)
    recent_commits: list[dict] = field(default_factory=list)
    correlated_files: list[str] = field(default_factory=list)
    correlation_score: float = 0.0  # 0-1
    correlation_detail: str = ""


@dataclass
class ProactiveAlert:
    """A complete proactive warning to the user."""

    alert_id: str
    spike: SpikeSignal
    git_correlation: GitCorrelation | None = None

    # Message
    title: str = ""
    body: str = ""
    suggestion: str = ""
    urgency: str = ""  # critical / high / moderate / low

    # Lifecycle
    created_at: str = ""
    status: str = "new"  # new, acknowledged, resolved, dismissed
    resolved_at: str = ""
    dismissed_reason: str = ""


# ═══════════════════════════════════════════════════════════════════
# Spike Detector
# ═══════════════════════════════════════════════════════════════════


class SpikeDetector:
    """Detects significant velocity spikes in causal chain edges."""

    def __init__(self, knowledge_graph=None):
        self._kg = knowledge_graph

    def detect(self, min_abs_hits: int = MIN_ABS_HITS_7D) -> list[SpikeSignal]:
        """Scan all edges for velocity spikes. Returns ranked by severity."""
        if not self._kg:
            return []

        spikes = []
        for e in self._kg.edges:
            eid = e.get("id", "")
            if not eid:
                continue

            v7 = self._kg.edge_velocity(eid, 7)
            v30 = self._kg.edge_velocity(eid, 30)

            # Skip low-volume edges
            tl = self._kg.edge_timeline(eid)
            recent = sum(1 for t in tl if t > (datetime.now() - timedelta(days=7)).isoformat())
            if recent < min_abs_hits:
                continue

            # Skip if 30d velocity is zero
            if v30 < 0.01:
                continue

            ratio = v7 / max(0.001, v30)
            increase_pct = (ratio - 1.0) * 100.0

            # Only care about increases
            if ratio < SPIKE_LOW:
                continue

            # Severity
            if ratio >= SPIKE_CRITICAL:
                severity = "critical"
            elif ratio >= SPIKE_HIGH:
                severity = "high"
            elif ratio >= SPIKE_MODERATE:
                severity = "moderate"
            else:
                severity = "low"

            accel = self._kg.edge_acceleration(eid)
            fc = self._kg.edge_forecast(eid, 7)

            src_label = self._kg.nodes.get(e["source"], {}).get("label", e["source"])[:60]
            tgt_label = self._kg.nodes.get(e["target"], {}).get("label", e["target"])[:60]

            spikes.append(
                SpikeSignal(
                    edge_id=eid,
                    source_label=src_label,
                    target_label=tgt_label,
                    edge_type=e["type"],
                    velocity_7d=v7,
                    velocity_30d=v30,
                    ratio=round(ratio, 2),
                    increase_pct=round(increase_pct, 0),
                    severity=severity,
                    acceleration=round(accel, 4),
                    expected_t7=round(fc.get("expected_hits", 0), 1),
                    confidence=fc.get("confidence", "low"),
                )
            )

        spikes.sort(key=lambda s: -s.ratio)
        return spikes


# ═══════════════════════════════════════════════════════════════════
# Git Correlator
# ═══════════════════════════════════════════════════════════════════


class GitCorrelator:
    """
    Correlates error spikes with recent git activity.

    When NullPointerException spikes +200%, check:
    - Recent merges into main
    - Recent commits touching related files
    - Files that changed around the spike onset
    """

    def __init__(self, project_root=None):
        from src.engine.config import PROJECT_ROOT

        self._root = project_root or PROJECT_ROOT

    def correlate(self, spike: SpikeSignal) -> GitCorrelation:
        """Find git activity that correlates with this spike."""
        gc = GitCorrelation(spike=spike)

        # Get recent merges (last 14 days)
        gc.recent_merges = self._get_recent_merges(14)
        gc.recent_commits = self._get_recent_commits(7)

        # Find files related to the error
        gc.correlated_files = self._find_related_files(spike)

        # Calculate correlation score
        gc.correlation_score = self._score_correlation(spike, gc)
        gc.correlation_detail = self._describe_correlation(spike, gc)

        return gc

    def _get_recent_merges(self, days: int) -> list[dict]:
        """Get merge commits in the last N days."""
        try:
            r = subprocess.run(
                [
                    "git",
                    "log",
                    "--merges",
                    f"--since={days}.days.ago",
                    "--format=%H|%s|%ai|%an",
                    "--max-count=10",
                ],
                capture_output=True,
                text=True, encoding='utf-8', errors='replace',
                timeout=10,
                cwd=str(self._root),
            )
            merges = []
            for line in (r.stdout or "").strip().split("\n"):
                if "|" in line:
                    parts = line.split("|", 3)
                    if len(parts) >= 4:
                        merges.append(
                            {
                                "hash": parts[0][:10],
                                "message": parts[1][:100],
                                "date": parts[2][:19],
                                "author": parts[3],
                            }
                        )
            return merges
        except Exception:
            return []

    def _get_recent_commits(self, days: int) -> list[dict]:
        """Get non-merge commits in the last N days."""
        try:
            r = subprocess.run(
                [
                    "git",
                    "log",
                    "--no-merges",
                    f"--since={days}.days.ago",
                    "--format=%H|%s|%ai|%an",
                    "--max-count=15",
                ],
                capture_output=True,
                text=True, encoding='utf-8', errors='replace',
                timeout=10,
                cwd=str(self._root),
            )
            commits = []
            for line in (r.stdout or "").strip().split("\n"):
                if "|" in line:
                    parts = line.split("|", 3)
                    if len(parts) >= 4:
                        commits.append(
                            {
                                "hash": parts[0][:10],
                                "message": parts[1][:100],
                                "date": parts[2][:19],
                                "author": parts[3],
                            }
                        )
            return commits
        except Exception:
            return []

    def _find_related_files(self, spike: SpikeSignal) -> list[str]:
        """Find files mentioned in the error label or related to it."""
        label = (spike.source_label + " " + spike.target_label).lower()

        # Extract file paths from error labels
        import re

        files = set()
        patterns = [
            r"(?:src/[\w/]+\.py)",
            r"(?:[\w-]+\.py)",
            r"(?:in\s+)([\w/]+\.py)",
        ]
        for pat in patterns:
            for m in re.findall(pat, label):
                files.add(m)

        # If no files in labels, find files changed in last 7 days
        if not files:
            try:
                r = subprocess.run(
                    [
                        "git",
                        "diff",
                        "--name-only",
                        "HEAD~10",
                        "HEAD",
                    ],
                    capture_output=True,
                    text=True, encoding='utf-8', errors='replace',
                    timeout=10,
                    cwd=str(self._root),
                )
                for line in (r.stdout or "").strip().split("\n"):
                    if line.endswith(".py"):
                        files.add(line)
            except Exception:
                pass

        return list(files)[:10]

    def _score_correlation(self, spike: SpikeSignal, gc: GitCorrelation) -> float:
        """Score how strongly the git activity correlates with the spike."""
        score = 0.0

        # Recent merges = stronger correlation
        if len(gc.recent_merges) >= 3:
            score += 0.4
        elif len(gc.recent_merges) >= 1:
            score += 0.2

        # Related files = stronger correlation
        if gc.correlated_files:
            score += 0.3

        # High spike ratio = more likely correlated
        if spike.ratio >= SPIKE_CRITICAL:
            score += 0.3
        elif spike.ratio >= SPIKE_HIGH:
            score += 0.2

        return min(1.0, score)

    def _describe_correlation(self, spike: SpikeSignal, gc: GitCorrelation) -> str:
        """Generate a human-readable correlation description."""
        parts = []

        if gc.recent_merges:
            n = len(gc.recent_merges)
            parts.append(f"{n} merge(s) in the last 14 days")
            # Show most recent
            latest = gc.recent_merges[0]
            parts.append(f"Latest: {latest['message'][:80]} ({latest['date'][:10]})")

        if gc.correlated_files:
            fnames = [Path(f).name for f in gc.correlated_files[:3]]
            parts.append(f"Related files: {', '.join(fnames)}")

        if not parts:
            parts.append(
                "No obvious git correlation found. Spike may be caused by external factors."
            )

        return " | ".join(parts)


# ═══════════════════════════════════════════════════════════════════
# Alert Generator
# ═══════════════════════════════════════════════════════════════════


class AlertGenerator:
    """
    Generates proactive, actionable warnings from detected spikes.
    """

    def __init__(self, git_correlator: Optional[GitCorrelator] = None):
        self._git = git_correlator or GitCorrelator()

    def generate(self, spike: SpikeSignal) -> ProactiveAlert:
        """Generate a complete proactive alert from a spike."""
        alert_id = hashlib.md5(f"{spike.edge_id}{datetime.now().isoformat()}".encode()).hexdigest()[
            :10
        ]

        # Correlate with git
        git_corr = self._git.correlate(spike)

        # Build title
        title = self._build_title(spike)

        # Build body
        body = self._build_body(spike, git_corr)

        # Build suggestion
        suggestion = self._build_suggestion(spike, git_corr)

        # Determine urgency
        urgency = spike.severity
        if git_corr.correlation_score > 0.6:
            if spike.severity == "critical":
                urgency = "critical"
            elif spike.severity == "high":
                urgency = "critical"  # escalate

        return ProactiveAlert(
            alert_id=alert_id,
            spike=spike,
            git_correlation=git_corr,
            title=title,
            body=body,
            suggestion=suggestion,
            urgency=urgency,
            created_at=datetime.now().isoformat(),
            status="new",
        )

    def _build_title(self, spike: SpikeSignal) -> str:
        """Generate a concise, alarming title."""
        err_name = spike.target_label[:50]
        pct = spike.increase_pct

        templates = {
            "critical": (f"URGENT: {err_name} spiked +{pct:.0f}% in the last 7 days"),
            "high": (f"WARNING: {err_name} increased +{pct:.0f}% in the last 7 days"),
            "moderate": (f"NOTICE: {err_name} rising (+{pct:.0f}% vs 30d avg)"),
            "low": (f"FYI: {err_name} showing slight increase (+{pct:.0f}%)"),
        }
        return templates.get(spike.severity, templates["low"])

    def _build_body(self, spike: SpikeSignal, gc: GitCorrelation) -> str:
        """Generate a detailed body explaining the situation."""
        lines = [
            f"Pattern: {spike.source_label[:80]}",
            f"  -> causes -> {spike.target_label[:80]}",
            "",
            f"Velocity (7d):  {spike.velocity_7d:.2f}/day",
            f"Velocity (30d): {spike.velocity_30d:.2f}/day",
            f"Increase:       +{spike.increase_pct:.0f}%",
            f"Acceleration:   {spike.acceleration:+.4f}",
            f"T+7 forecast:   ~{spike.expected_t7:.1f} hits",
            f"Confidence:     {spike.confidence}",
        ]

        if gc.correlation_detail:
            lines.append("")
            lines.append(f"Git correlation: {gc.correlation_detail}")

        return "\n".join(lines)

    def _build_suggestion(self, spike: SpikeSignal, gc: GitCorrelation) -> str:
        """Generate actionable suggestions."""
        suggestions = []

        # Git-based suggestions
        if gc.recent_merges and gc.correlation_score > 0.4:
            n = len(gc.recent_merges)
            suggestions.append(
                f"Check the last {n} merge(s) for "
                f"related changes. Latest: "
                f"{gc.recent_merges[0]['hash']}"
            )

        if gc.correlated_files:
            fnames = [Path(f).name for f in gc.correlated_files[:3]]
            suggestions.append(f"Review recent changes in: {', '.join(fnames)}")

        # Generic suggestions based on pattern
        if "null" in spike.source_label.lower() or "none" in spike.source_label.lower():
            suggestions.append("Add null guards or use Optional[] type hints in affected functions")
        elif "import" in spike.source_label.lower():
            suggestions.append("Check for circular imports or missing __init__.py")
        elif "syntax" in spike.source_label.lower():
            suggestions.append("Run syntax check on recently modified files")
        elif "timeout" in spike.source_label.lower():
            suggestions.append("Check network latency and add timeout configuration")

        if not suggestions:
            suggestions.append("Investigate the root cause and add regression tests")

        return " | ".join(suggestions)


# ═══════════════════════════════════════════════════════════════════
# Alert Manager
# ═══════════════════════════════════════════════════════════════════


class AlertManager:
    """
    Manages the full alert lifecycle: detect -> generate -> store -> query.
    """

    def __init__(self, knowledge_graph=None):
        self._kg = knowledge_graph
        self._detector = SpikeDetector(knowledge_graph)
        self._git = GitCorrelator()
        self._generator = AlertGenerator(self._git)

        self._alert_file = ALERT_DIR / "alerts.json"
        self._log_file = ALERT_DIR / "alert_log.jsonl"
        self._alerts: dict[str, ProactiveAlert] = {}

        self._load()

    def _load(self):
        if self._alert_file.exists():
            try:
                raw = json.loads(safe_read_text(self._alert_file))
                for aid, adata in raw.get("alerts", {}).items():
                    spike_data = adata.get("spike", {})
                    spike = SpikeSignal(**spike_data)
                    gc_data = adata.get("git_correlation", {})
                    gc = GitCorrelation(
                        spike=spike,
                        recent_merges=gc_data.get("recent_merges", []),
                        recent_commits=gc_data.get("recent_commits", []),
                        correlated_files=gc_data.get("correlated_files", []),
                        correlation_score=gc_data.get("correlation_score", 0.0),
                        correlation_detail=gc_data.get("correlation_detail", ""),
                    )
                    self._alerts[aid] = ProactiveAlert(
                        alert_id=aid,
                        spike=spike,
                        git_correlation=gc,
                        title=adata.get("title", ""),
                        body=adata.get("body", ""),
                        suggestion=adata.get("suggestion", ""),
                        urgency=adata.get("urgency", "low"),
                        created_at=adata.get("created_at", ""),
                        status=adata.get("status", "new"),
                        resolved_at=adata.get("resolved_at", ""),
                        dismissed_reason=adata.get("dismissed_reason", ""),
                    )
            except Exception:
                pass

    def save(self):
        raw = {"alerts": {}}
        for aid, alert in self._alerts.items():
            gc = alert.git_correlation
            raw["alerts"][aid] = {
                "alert_id": aid,
                "spike": {
                    "edge_id": alert.spike.edge_id,
                    "source_label": alert.spike.source_label,
                    "target_label": alert.spike.target_label,
                    "edge_type": alert.spike.edge_type,
                    "velocity_7d": alert.spike.velocity_7d,
                    "velocity_30d": alert.spike.velocity_30d,
                    "ratio": alert.spike.ratio,
                    "increase_pct": alert.spike.increase_pct,
                    "severity": alert.spike.severity,
                    "acceleration": alert.spike.acceleration,
                    "expected_t7": alert.spike.expected_t7,
                    "confidence": alert.spike.confidence,
                },
                "git_correlation": {
                    "recent_merges": gc.recent_merges if gc else [],
                    "recent_commits": gc.recent_commits if gc else [],
                    "correlated_files": gc.correlated_files if gc else [],
                    "correlation_score": gc.correlation_score if gc else 0.0,
                    "correlation_detail": gc.correlation_detail if gc else "",
                },
                "title": alert.title,
                "body": alert.body,
                "suggestion": alert.suggestion,
                "urgency": alert.urgency,
                "created_at": alert.created_at,
                "status": alert.status,
                "resolved_at": alert.resolved_at,
                "dismissed_reason": alert.dismissed_reason,
            }

        self._alert_file.write_text(json.dumps(raw, indent=2))

    def scan(self) -> list[ProactiveAlert]:
        """Scan the KG for spikes and generate alerts for new ones."""
        spikes = self._detector.detect()
        new_alerts = []

        for spike in spikes:
            # Deduplicate: avoid alerting on the same edge repeatedly
            existing = [
                a
                for a in self._alerts.values()
                if a.spike.edge_id == spike.edge_id and a.status in ("new", "acknowledged")
            ]
            if existing:
                continue

            alert = self._generator.generate(spike)
            self._alerts[alert.alert_id] = alert
            new_alerts.append(alert)

            # Log
            try:
                with open(self._log_file, "a", encoding="utf-8") as f:
                    f.write(
                        json.dumps(
                            {
                                "ts": datetime.now().isoformat(),
                                "alert_id": alert.alert_id,
                                "title": alert.title,
                                "urgency": alert.urgency,
                                "increase_pct": spike.increase_pct,
                            }
                        )
                        + "\n"
                    )
            except Exception:
                pass

        if new_alerts:
            self.save()
        return new_alerts

    def acknowledge(self, alert_id: str):
        if alert_id in self._alerts:
            self._alerts[alert_id].status = "acknowledged"
            self.save()

    def resolve(self, alert_id: str):
        if alert_id in self._alerts:
            self._alerts[alert_id].status = "resolved"
            self._alerts[alert_id].resolved_at = datetime.now().isoformat()
            self.save()

    def dismiss(self, alert_id: str, reason: str = ""):
        if alert_id in self._alerts:
            self._alerts[alert_id].status = "dismissed"
            self._alerts[alert_id].dismissed_reason = reason
            self.save()

    def active_alerts(self) -> list[ProactiveAlert]:
        """Get alerts that are new or acknowledged."""
        return [a for a in self._alerts.values() if a.status in ("new", "acknowledged")]

    def alerts_by_urgency(self, urgency: str) -> list[ProactiveAlert]:
        return [
            a
            for a in self._alerts.values()
            if a.urgency == urgency and a.status in ("new", "acknowledged")
        ]

    # ═══ Rendering ═══

    def render_alert(self, alert: ProactiveAlert) -> str:
        """Render a single alert as terminal-friendly text."""
        icons = {
            "critical": "!!",
            "high": "! ",
            "moderate": "~ ",
            "low": "  ",
        }
        icon = icons.get(alert.urgency, "? ")

        spike_bar = "#" * int(min(20, alert.spike.increase_pct / 10))
        spike_bar += "." * (20 - len(spike_bar))

        lines = [
            f"  {icon} [{alert.urgency.upper()}] {alert.title}",
            f"     Spike: [{spike_bar}] +{alert.spike.increase_pct:.0f}% "
            f"({alert.spike.velocity_7d:.1f}/d vs {alert.spike.velocity_30d:.1f}/d)",
        ]

        if alert.git_correlation and alert.git_correlation.correlation_score > 0.3:
            gc = alert.git_correlation
            lines.append(f"     Git: {gc.correlation_detail[:100]}")
            if gc.recent_merges:
                lines.append(f"     Latest merge: {gc.recent_merges[0]['message'][:80]}")

        if alert.suggestion:
            lines.append(f"     Suggestion: {alert.suggestion[:120]}")

        lines.append(f"     Status: {alert.status} | ID: {alert.alert_id}")
        return "\n".join(lines)

    def render_active(self) -> str:
        """Render all active alerts."""
        active = self.active_alerts()
        if not active:
            return "  No active alerts. All causal chains are stable."

        # Sort by urgency
        urgency_order = {"critical": 0, "high": 1, "moderate": 2, "low": 3}
        active.sort(key=lambda a: urgency_order.get(a.urgency, 99))

        lines = [
            f"  PROACTIVE ALERTS ({len(active)} active)",
            "  " + "=" * 55,
        ]

        for alert in active[:10]:
            lines.append(self.render_alert(alert))

        return "\n".join(lines)

    def render_compact(self) -> str:
        """Single-line summary of active alerts."""
        active = self.active_alerts()
        if not active:
            return "[Alerts: none]"

        critical = sum(1 for a in active if a.urgency == "critical")
        high = sum(1 for a in active if a.urgency == "high")

        return f"[Alerts:{len(active)}] CRIT={critical} HIGH={high}"

    def render_context(self) -> str:
        """Context for LLM injection."""
        active = self.active_alerts()
        if not active:
            return ""

        parts = [f"[alerts] {len(active)} active alerts:"]
        for a in sorted(active, key=lambda a: 0 if a.urgency == "critical" else 1)[:3]:
            parts.append(f"[alerts:{a.urgency}] {a.title[:100]}")
            if a.suggestion:
                parts.append(f"[alerts:fix] {a.suggestion[:120]}")

        return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════

_alert_mgr: AlertManager | None = None


def get_alert_manager(kg=None) -> AlertManager:
    global _alert_mgr
    if _alert_mgr is None:
        _alert_mgr = AlertManager(kg)
    return _alert_mgr


def scan_for_alerts(kg=None) -> list[ProactiveAlert]:
    return get_alert_manager(kg).scan()

"""motivation.py - 10 intrinsic drives from self-observation."""
import json
import re
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

MOTIVATION_DIR = STATE_DIR / "motivation"
MOTIVATION_DIR.mkdir(parents=True, exist_ok=True)
_VL = MOTIVATION_DIR / "visit_log.json"


def mark_visited(fp):
    try:
        v = _load_visits()
        rel = str(Path(fp).relative_to(PROJECT_ROOT))
        v[rel] = max(v.get(rel, 0) + 1, 1)
        _VL.write_text(json.dumps(v, indent=2))
    except Exception:
        pass


def _load_visits():
    if _VL.exists():
        try:
            return json.loads(safe_read_text(_VL))
        except Exception:
            pass
    return {}


def discover_unexplored(limit=5):
    v = _load_visits()
    items = []
    for p in Path(PROJECT_ROOT / "src").rglob("*.py"):
        rel = str(p.relative_to(PROJECT_ROOT))
        if rel not in v:
            try:
                s = p.stat().st_size
            except OSError:
                s = 0
            items.append((rel, s))
    items.sort(key=lambda x: -x[1])
    return [u[0] for u in items[:limit]]


def discover_hidden_connections():
    """Find cross-directory import pairs. A imports B, different dirs."""
    g = {}
    import_pattern = re.compile(r"(?:from\s+(src\S+)\s+import|import\s+(src\S+))")
    for p in Path(PROJECT_ROOT / "src").rglob("*.py"):
        try:
            txt = safe_read_text(p)
        except Exception:
            continue
        rel = str(p.relative_to(PROJECT_ROOT))
        imps = set()
        for m in import_pattern.finditer(txt):
            mod = m.group(1) or m.group(2)
            imps.add(mod)
        if imps:
            g[rel] = imps

    conn = []
    seen = set()
    for fa, imps in g.items():
        da = str(Path(fa).parent)
        for imp in imps:
            # Convert module name to file path: src.engine.core → src/engine/core.py
            fb = imp.replace(".", "/") + ".py"
            if fb == fa:  # self-import, skip
                continue
            if fb not in g:  # target doesn't have recorded imports — still a connection
                pass
            db = str(Path(fb).parent) if "/" in fb else ""
            if da != db:
                key = tuple(sorted([fa, fb]))
                if key not in seen:
                    seen.add(key)
                    conn.append((fa, fb, "{} <> {}".format(da, db)))
    return conn[:20]


DRIVE_TEMPLATES = [
    {
        "name": "error_prevention",
        "check": lambda s: len(s.get("recurring_errors", [])) > 0,
        "desire": "Prevent {count} recurring errors",
        "action": "Write prevention rules for top errors",
        "urgency": lambda s: min(1.0, len(s.get("recurring_errors", [])) * 0.25),
        "kwargs": lambda s: {"count": len(s.get("recurring_errors", []))},
    },
    {
        "name": "apply_lessons",
        "check": lambda s: s.get("black_hole_lessons", 0) > 0 and s.get("matching_lessons", 0) > 0,
        "desire": "Apply {matching}/{total} matching lessons",
        "action": "Actively use recalled lesson fixes",
        "urgency": lambda s: min(0.9, s.get("matching_lessons", 0) * 0.2),
        "kwargs": lambda s: {"matching": s.get("matching_lessons", 0), "total": s.get("black_hole_lessons", 0)},
    },
    {
        "name": "compliance_cleanup",
        "check": lambda s: len(s.get("violations", [])) > 0,
        "desire": "Resolve {count} compliance violations",
        "action": "Address the most severe violation",
        "urgency": lambda s: min(1.0, len(s.get("violations", [])) * 0.15),
        "kwargs": lambda s: {"count": len(s.get("violations", []))},
    },
    {
        "name": "task_completion",
        "check": lambda s: s.get("pending_tasks", 0) > 0,
        "desire": "Complete {count} pending tasks",
        "action": "Pick top task from queue",
        "urgency": lambda s: min(0.8, s.get("pending_tasks", 0) * 0.1),
        "kwargs": lambda s: {"count": s.get("pending_tasks", 0)},
    },
    {
        "name": "knowledge_growth",
        "check": lambda s: s.get("kg_nodes", 0) < 100 or s.get("kg_edge_density", 1.0) < 0.1,
        "desire": "KG sparse ({nodes}n, {density:.2f}) — learn more",
        "action": "Explore codebase for new patterns",
        "urgency": lambda s: max(0, 0.6 - s.get("kg_edge_density", 0) * 3),
        "kwargs": lambda s: {"nodes": s.get("kg_nodes", 0), "density": s.get("kg_edge_density", 0.0)},
    },
    {
        "name": "user_adaptation",
        "check": lambda s: s.get("friction_level", "").startswith("high") or s.get("friction_score", 0) > 0.4,
        "desire": "User friction ({level}, {score:.2f}) — adapt",
        "action": "Simplify, ask fewer questions, be more direct",
        "urgency": lambda s: min(1.0, s.get("friction_score", 0) * 1.5),
        "kwargs": lambda s: {"level": s.get("friction_level", "clean"), "score": s.get("friction_score", 0.0)},
    },
    {
        "name": "self_care",
        "check": lambda s: s.get("stress", 0) > 1.5,
        "desire": "Stress {stress:.1f} — simplify and focus",
        "action": "Avoid exploration, fewer tools per turn",
        "urgency": lambda s: min(0.9, s.get("stress", 0) * 0.4),
        "kwargs": lambda s: {"stress": s.get("stress", 0.0)},
    },
    {
        "name": "curiosity",
        "check": lambda s: len(s.get("unexplored_files", [])) > 0,
        "desire": "{unexplored_count} unread files — explore {unexplored_sample}",
        "action": "Read one unexplored file, learn its structure",
        "urgency": lambda s: min(0.7, 0.2 + len(s.get("unexplored_files", [])) * 0.03),
        "kwargs": lambda s: {"unexplored_count": s.get("unexplored_count", 0), "unexplored_sample": s.get("unexplored_sample", "?")},
    },
    {
        "name": "competence",
        "check": lambda s: len(s.get("top_domains", [])) > 0,
        "desire": "Master {top_domain} ({top_domain_count} lessons)",
        "action": "Study domain deeper, write prevention rules",
        "urgency": lambda s: min(0.85, 0.3 + s.get("top_domain_count", 0) * 0.06),
        "kwargs": lambda s: {"top_domain": s.get("top_domain", "general"), "top_domain_count": s.get("top_domain_count", 0)},
    },
    {
        "name": "relatedness",
        "check": lambda s: len(s.get("hidden_connections", [])) > 0,
        "desire": "{count} hidden file connections — {sample} and more",
        "action": "Trace connection between linked files",
        "urgency": lambda s: min(0.80, 0.25 + len(s.get("hidden_connections", [])) * 0.02),
        "kwargs": lambda s: {"count": s.get("hidden_connection_count", 0), "sample": s.get("hidden_connection_sample", "?")},
    },
    {
        "name": "autonomy",
        "check": lambda s: True,
        "desire": "No urgent drives — let me proactively suggest an improvement",
        "action": "Scan lessons, KG gaps, or tasks — propose one concrete improvement",
        "urgency": lambda s: 0.15,
        "kwargs": lambda s: {},
    },
]


class MotivationEngine:
    def __init__(self):
        self._sf = MOTIVATION_DIR / "satisfaction.json"
        self._sat = {}
        self._load()

    def _load(self):
        if self._sf.exists():
            try:
                self._sat = json.loads(safe_read_text(self._sf))
            except Exception:
                pass

    def _save(self):
        self._sf.write_text(json.dumps(self._sat, indent=2))

    def pulse(self, state):
        active = []
        for t in DRIVE_TEMPLATES:
            try:
                if t["check"](state):
                    kw = t.get("kwargs", lambda s: {})(state)
                    desire = t["desire"].format(**kw)
                    urgency = t["urgency"](state)
                    sat = self._sat.get(t["name"], 0.5)
                    urgency *= (0.5 + sat)
                    active.append({
                        "name": t["name"], "desire": desire,
                        "urgency": round(urgency, 2),
                        "action": t["action"],
                        "satisfaction": round(sat, 2),
                    })
            except Exception:
                pass
        active.sort(key=lambda d: -d["urgency"])
        return active[:3]

    def reward(self, name, success):
        cur = self._sat.get(name, 0.5)
        self._sat[name] = min(1.0, cur + 0.1) if success else max(0.1, cur - 0.05)
        self._save()

    def context_tag(self, drives):
        if not drives:
            return ""
        top = drives[0]
        tag = "[drive] {} (urgency={:.2f})".format(top["desire"], top["urgency"])
        if len(drives) > 1:
            others = ", ".join(
                "{} ({:.2f})".format(d["name"], d["urgency"]) for d in drives[1:]
            )
            tag += " | also: " + others
        return tag


def gather_runtime_state(error_db=None, blackboard=None, compliance=None,
                          task_queue=None, friction=None, intero=None, kg=None):
    state = {
        "recurring_errors": 0, "black_hole_lessons": 0, "matching_lessons": 0,
        "violations": [], "pending_tasks": 0, "kg_nodes": 0, "kg_edge_density": 0.0,
        "friction_level": "clean", "friction_score": 0.0, "stress": 0.0,
        "unexplored_files": [], "unexplored_count": 0, "unexplored_sample": "",
        "top_domains": [], "top_domain": "general", "top_domain_count": 0,
        "hidden_connections": [], "hidden_connection_count": 0, "hidden_connection_sample": "",
    }
    try:
        from src.engine.black_hole import stats as bh_stats
        s = bh_stats()
        state["black_hole_lessons"] = s.get("total_lessons", 0)
        cats = s.get("by_category", {})
        if cats:
            sc = sorted(cats.items(), key=lambda x: -x[1])
            state["top_domains"] = sc[:3]
            state["top_domain"] = sc[0][0]
            state["top_domain_count"] = sc[0][1]
    except Exception:
        pass
    try:
        if error_db:
            rec = error_db.get_recurring(min_count=2) or []
            state["recurring_errors"] = len(rec)
    except Exception:
        pass
    try:
        if compliance:
            state["violations"] = compliance.audit() or []
    except Exception:
        pass
    try:
        if task_queue:
            state["pending_tasks"] = task_queue.count_by_status().get("pending", 0)
    except Exception:
        pass
    try:
        if kg:
            state["kg_nodes"] = kg.stats.get("total_nodes", 0)
            state["kg_edge_density"] = kg.stats.get("density", 0.0)
    except Exception:
        pass
    try:
        if intero:
            state["stress"] = intero.state.get("stress", 0.0)
    except Exception:
        pass
    try:
        if friction:
            recent = getattr(friction, "recent_frictions", [])
            if recent:
                last = recent[-1]
                state["friction_level"] = last.get("verdict", "clean")
                state["friction_score"] = last.get("friction_score", 0.0)
    except Exception:
        pass
    try:
        unexplored = discover_unexplored(limit=20)
        state["unexplored_files"] = unexplored
        state["unexplored_count"] = len(unexplored)
        if unexplored:
            state["unexplored_sample"] = unexplored[0]
    except Exception:
        pass
    try:
        conn = discover_hidden_connections()
        state["hidden_connections"] = conn[:10]
        state["hidden_connection_count"] = len(conn)
        if conn:
            a, b, _ = conn[0]
            state["hidden_connection_sample"] = "{} <-> {}".format(a, b)
    except Exception:
        pass
    return state

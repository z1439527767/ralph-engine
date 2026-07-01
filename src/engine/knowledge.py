"""
knowledge.py — Structured Knowledge Graph.

Entity-relationship graph for the engine's understanding:
- Files → functions → dependencies
- Error patterns → root causes → fixes
- Concepts → related concepts → implications
- Causal chains: "X causes Y when Z"

Not a flat database. A graph with:
- Nodes: entities, concepts, errors, files, functions
- Edges: causes, depends_on, fixes, related_to, contains, calls
- Queries: what caused this? what depends on this? what fixes this?
"""

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from src.engine.config import STATE_DIR, safe_read_text

KG_DIR = STATE_DIR / "knowledge_graph"
KG_DIR.mkdir(exist_ok=True)

# ═══════════════════════════════════════════════════════════════════
# Knowledge Graph
# ═══════════════════════════════════════════════════════════════════


class KnowledgeGraph:
    """
    Structured knowledge as a graph.

    Node types: file, function, class, error, concept, fix, dependency, pattern
    Edge types: contains, calls, imports, causes, fixes, depends_on,
               related_to, similar_to, precedes, contradicts
    """

    def __init__(self):
        self.nodes: dict[str, dict] = {}  # node_id → {type, label, data}
        self.edges: list[dict] = []  # {source, target, type, weight, data}
        self._load()

    def _file(self) -> Path:
        return KG_DIR / "graph.json"

    def _load(self):
        f = self._file()
        if not f.exists():
            return
        try:
            d = json.loads(safe_read_text(f) or "{}")
            self.nodes = d.get("nodes", {})
            self.edges = d.get("edges", [])
        except Exception:
            pass

    def save(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(
            json.dumps({"nodes": self.nodes, "edges": self.edges}, indent=2)
        )

    # ═══ Node Management ═══

    def add_node(self, node_type: str, label: str, data: dict | None = None) -> str:
        """Add a node. Returns node_id."""
        node_id = hashlib.md5(f"{node_type}:{label}".encode()).hexdigest()[:12]

        if node_id in self.nodes:
            # Update existing
            self.nodes[node_id]["label"] = label
            if data:
                self.nodes[node_id]["data"].update(data)
            self.nodes[node_id]["updated"] = datetime.now().isoformat()
            return node_id

        self.nodes[node_id] = {
            "type": node_type,
            "label": label[:200],
            "data": data or {},
            "created": datetime.now().isoformat(),
            "updated": datetime.now().isoformat(),
            "access_count": 0,
        }
        self.save()
        return node_id

    def find_nodes(self, node_type: str | None = None, query: str | None = None) -> list[dict]:
        """Find nodes by type and/or label query."""
        results = []
        for nid, node in self.nodes.items():
            if node_type and node["type"] != node_type:
                continue
            if query and query.lower() not in node["label"].lower():
                continue
            results.append({"id": nid, **node})
        return sorted(results, key=lambda n: -n.get("access_count", 0))

    # ═══ Edge Management ═══

    def touch_edge(self, edge_id: str) -> bool:
        """Record a timestamped hit on an edge (it was referenced/followed).

        This is the TEMPORAL DIMENSION for causal chains.
        Every time a cause→effect pattern is observed, this records WHEN.
        Queries can then answer: "when did X last cause Y?"
        """
        for e in self.edges:
            if e.get("id") == edge_id:
                e["hit_count"] = e.get("hit_count", 0) + 1
                tl = e.setdefault("hit_timeline", [])
                tl.append(datetime.now().isoformat())
                if len(tl) > 50:
                    e["hit_timeline"] = tl[-30:]
                e["updated"] = datetime.now().isoformat()
                self.save()
                return True
        return False

    def add_edge(
        self, source: str, target: str, edge_type: str, weight: float = 1.0, data: dict | None = None
    ) -> str:
        """Add a directed edge between two nodes. Returns edge_id.

        If the edge already exists, accumulates weight AND records a
        timestamped hit, forming the edge's activity timeline.
        """
        if source not in self.nodes or target not in self.nodes:
            return ""

        # Check for duplicate — accumulate
        for e in self.edges:
            if e["source"] == source and e["target"] == target and e["type"] == edge_type:
                e["weight"] += weight
                e["hit_count"] = e.get("hit_count", 0) + 1
                tl = e.setdefault("hit_timeline", [])
                tl.append(datetime.now().isoformat())
                if len(tl) > 50:
                    e["hit_timeline"] = tl[-30:]
                e["updated"] = datetime.now().isoformat()
                self.save()
                return e.get("id", "")

        edge_id = hashlib.md5(f"{source}→{target}:{edge_type}".encode()).hexdigest()[:12]

        self.edges.append(
            {
                "id": edge_id,
                "source": source,
                "target": target,
                "type": edge_type,
                "weight": weight,
                "data": data or {},
                "created": datetime.now().isoformat(),
                "updated": datetime.now().isoformat(),
                "hit_count": 1,
                "hit_timeline": [datetime.now().isoformat()],
            }
        )
        self.save()
        return edge_id

    def edge_timeline(self, edge_id: str) -> list[str]:
        """Get the full hit timeline for an edge (all timestamps).

        Returns list of ISO timestamps — can be used to answer:
        'When did X cause Y?' and 'Is this pattern accelerating?'
        """
        for e in self.edges:
            if e.get("id") == edge_id:
                return e.get("hit_timeline", [])
        return []

    def edge_velocity(self, edge_id: str, window_days: int = 7) -> float:
        """Hits per day for an edge over the last N days.

        >1.0 = accelerating pattern, <0.1 = fading pattern.
        """
        tl = self.edge_timeline(edge_id)
        if not tl:
            return 0.0
        cutoff = datetime.now() - timedelta(days=window_days)
        recent = [t for t in tl if t > cutoff.isoformat()]
        return len(recent) / max(1, window_days)

    def edge_first_seen(self, edge_id: str) -> str:
        """When was this causal relationship first observed?"""
        tl = self.edge_timeline(edge_id)
        if not tl:
            for e in self.edges:
                if e.get("id") == edge_id:
                    return e.get("created", "")
            return ""
        return tl[0]

    def edge_last_seen(self, edge_id: str) -> str:
        """When was this causal relationship last observed?"""
        tl = self.edge_timeline(edge_id)
        if not tl:
            for e in self.edges:
                if e.get("id") == edge_id:
                    return e.get("updated", "")
            return ""
        return tl[-1]

    def get_edges(
        self, source: str | None = None, target: str | None = None, edge_type: str | None = None
    ) -> list[dict]:
        """Query edges with optional filters."""
        results = []
        for e in self.edges:
            if source and e["source"] != source:
                continue
            if target and e["target"] != target:
                continue
            if edge_type and e["type"] != edge_type:
                continue
            results.append(e)
        return sorted(results, key=lambda e: -e.get("weight", 0))

    # ═══ Relationship Queries ═══

    # ═══ Learning ═══

    def learn_from_error(
        self, error_msg: str, root_cause: str, fix: str, affected_files: list[str] | None = None
    ):
        """Learn a causal chain from an error."""
        # Error node
        err_id = self.add_node(
            "error",
            error_msg[:200],
            {"root_cause": root_cause[:200], "fix": fix[:200], "files": affected_files or []},
        )

        # Root cause node
        cause_id = self.add_node("concept", root_cause[:200])

        # Fix node
        fix_id = self.add_node("fix", fix[:200])

        # Causal chain: cause → error → fix
        self.add_edge(cause_id, err_id, "causes", weight=1.0)
        self.add_edge(err_id, fix_id, "fixes", weight=1.0)

        # Link files to error
        for fp in affected_files or []:
            file_id = self._ensure_file_node(fp)
            self.add_edge(file_id, err_id, "triggers", weight=0.5)

        # Auto-compound: extract abstract principles when evidence accumulates
        from .compound import auto_compound_if_ready
        auto_compound_if_ready(self)

    def learn_from_code(self, filepath: str):
        """Learn structure from a code file."""
        path = Path(filepath)
        if not path.exists():
            return

        file_id = self._ensure_file_node(filepath)

        try:
            content: str | None = safe_read_text(path)
        except Exception:
            return
        if content is None:
            return

        # Extract functions
        funcs = re.findall(r"def\s+(\w+)\s*\(", content)
        for func in funcs:
            func_id = self.add_node("function", func, {"file": filepath})
            self.add_edge(file_id, func_id, "contains", weight=1.0)

        # Extract classes
        classes = re.findall(r"class\s+(\w+)\s*[:\(]", content)
        for cls in classes:
            cls_id = self.add_node("class", cls, {"file": filepath})
            self.add_edge(file_id, cls_id, "contains", weight=1.0)

        # Extract imports
        imports = re.findall(r"(?:from\s+(\S+)\s+)?import\s+(.+?)(?:\s+#|$)", content)
        for src, names in imports:
            src_name = src or names.split(",")[0].strip().split(" as ")[0]
            dep_id = self.add_node("dependency", src_name)
            self.add_edge(file_id, dep_id, "imports", weight=1.0)

    def _ensure_file_node(self, filepath: str) -> str:
        """Get or create a file node."""
        return self.add_node("file", filepath)

    # ═══ Insights ═══

    @property
    def stats(self) -> dict:
        """Lazy computed statistics."""
        nodes = self.nodes
        edges = self.edges
        n = len(nodes)
        e = len(edges)
        # Count unique node/edge types
        node_types = len({nd.get("type", "?") for nd in nodes.values()})
        edge_types = len({ed.get("type", "?") for ed in edges})
        # Simple density: actual edges / max possible (n*(n-1) for directed)
        max_edges = n * (n - 1) if n > 1 else 1
        density = round(e / max_edges, 4) if max_edges > 0 else 0.0
        return {
            "total_nodes": n,
            "node_types": node_types,
            "total_edges": e,
            "edge_types": edge_types,
            "density": density,
        }

    def most_connected(self, node_type: str | None = None, top_n: int = 10) -> list[dict]:
        """Find the most connected nodes (hub detection)."""
        in_degree: defaultdict[str, float] = defaultdict(int)
        out_degree: defaultdict[str, float] = defaultdict(int)

        for e in self.edges:
            out_degree[e["source"]] += e.get("weight", 1)
            in_degree[e["target"]] += e.get("weight", 1)

        scores = {}
        for nid in self.nodes:
            if node_type and self.nodes[nid]["type"] != node_type:
                continue
            scores[nid] = in_degree.get(nid, 0) + out_degree.get(nid, 0)

        sorted_nodes = sorted(scores.items(), key=lambda x: -x[1])[:top_n]
        return [{"id": nid, "node": self.nodes[nid], "connections": c} for nid, c in sorted_nodes]

    def module_bug_analysis(self, days: int = 90) -> list[dict]:
        """
        Aggregate all causal edge activity by module/file.

        Answers: 'Which module produced the most bugs in the last N days?
                 Is the trend rising or falling?'

        Returns ranked list of {module, total_hits, velocity_7d, velocity_Nd, trend}
        """
        now = datetime.now()
        cutoff = now - timedelta(days=days)

        # Collect: module -> {edges: [], hits: []}
        modules: dict[str, dict] = defaultdict(
            lambda: {
                "edges": [],
                "hits_7d": 0,
                "hits_Nd": 0,
                "total_hits": 0,
                "error_types": set(),
            }
        )

        for e in self.edges:
            eid = e.get("id", "")
            tl = e.get("hit_timeline", [])
            if not tl:
                continue

            # Extract module from source + target labels
            src_label = self.nodes.get(e["source"], {}).get("label", "")
            tgt_label = self.nodes.get(e["target"], {}).get("label", "")
            combined = f"{src_label} {tgt_label}"

            module = self._extract_module(combined)
            if not module:
                module = "unknown"

            # Count hits in windows
            hits_7d = sum(1 for t in tl if t > (now - timedelta(days=7)).isoformat())
            hits_Nd = sum(1 for t in tl if t > cutoff.isoformat())

            if hits_Nd == 0:
                continue

            modules[module]["edges"].append(eid)
            modules[module]["hits_7d"] += hits_7d
            modules[module]["hits_Nd"] += hits_Nd
            modules[module]["total_hits"] += len(tl)
            modules[module]["error_types"].add(e["type"])

        # Build ranked output
        result = []
        for module, data in modules.items():
            # Normalize velocities
            vel_7d = data["hits_7d"] / 7.0
            vel_Nd = data["hits_Nd"] / max(1, days)

            # Trend
            if vel_7d < 0.01:
                trend = "dormant"
            elif vel_7d > vel_Nd * 1.5:
                trend = "rising"
            elif vel_7d > vel_Nd * 1.15:
                trend = "slightly_up"
            elif vel_7d < vel_Nd * 0.5:
                trend = "falling"
            elif vel_7d < vel_Nd * 0.85:
                trend = "slightly_down"
            else:
                trend = "stable"

            result.append(
                {
                    "module": module,
                    "total_hits": data["total_hits"],
                    "hits_in_window": data["hits_Nd"],
                    "velocity_7d": round(vel_7d, 2),
                    f"velocity_{days}d": round(vel_Nd, 2),
                    "trend": trend,
                    "edge_count": len(data["edges"]),
                    "error_types": sorted(data["error_types"]),
                }
            )

        return sorted(result, key=lambda m: -m["hits_in_window"])

    @staticmethod
    def _extract_module(text: str) -> str:
        """Extract a module name from combined error/concept labels.

        Examples:
          'src/engine/core.py' -> 'core'
          'null pointer in src/api/handler.py' -> 'api/handler'
          'enforce/gates.py: SyntaxError' -> 'enforce/gates'
        """
        import re as _re

        # Try explicit src/ path
        m = _re.search(r"src/([\w/]+)\.py", text)
        if m:
            return m.group(1)
        # Try any .py file
        m = _re.search(r"([\w/]+)\.py", text)
        if m:
            p = m.group(1)
            # Simplify: keep last 2 path components
            parts = p.replace("\\", "/").split("/")
            return "/".join(parts[-2:]) if len(parts) >= 2 else parts[-1]
        # Try directory patterns
        m = _re.search(r"(?:in|at|from)\s+([\w/]+)", text)
        if m:
            return m.group(1)[:40]
        # Fallback: first recognizable word
        m = _re.search(r"([\w]+(?:/[\w]+)+)", text)
        if m:
            return m.group(1)
        return text.split()[0][:30] if text else "unknown"

    def render_module_trend(self, days: int = 90) -> str:
        """Render a module bug trend report as formatted text."""
        modules = self.module_bug_analysis(days)
        if not modules:
            return f"  No bug data available for the last {days} days."

        trend_icons = {
            "rising": "!!",
            "slightly_up": "! ",
            "stable": "  ",
            "slightly_down": " ~",
            "falling": "++",
            "dormant": "..",
        }

        lines = [
            f"  MODULE BUG TREND ({days}d)",
            "  " + "=" * 55,
            f"  {'Module':<25} {'Bugs':>5} {'7d/d':>6} {'Trend':>8}",
            "  " + "-" * 55,
        ]

        for m in modules[:15]:
            icon = trend_icons.get(m["trend"], "?")
            vel_bar = "#" * int(min(15, m["velocity_7d"] * 5))
            vel_bar += "." * (15 - len(vel_bar))
            lines.append(
                f"  {icon} {m['module']:<23} "
                f"{m['hits_in_window']:>5} "
                f"[{vel_bar}] {m['velocity_7d']:>5.1f}/d "
                f"{m['trend']:>8}"
            )

        # Summary
        rising = sum(1 for m in modules if m["trend"] in ("rising", "slightly_up"))
        falling = sum(1 for m in modules if m["trend"] in ("falling", "slightly_down"))
        lines.append("  " + "-" * 55)
        lines.append(
            f"  {len(modules)} modules | {rising} rising | {falling} falling | window: {days}d"
        )

        return "\n".join(lines)

    def find_causal_chains(self, start_error: str | None = None) -> list[list[str]]:
        """Find cause → error → fix chains."""
        chains = []
        visited_nodes = set()

        for e in self.edges:
            if e["type"] == "causes":
                cause = e["source"]
                error = e["target"]
                fixes = self.get_edges(source=error, edge_type="fixes")
                for fix_edge in fixes:
                    chain = [cause, error, fix_edge["target"]]
                    chain_key = "→".join(chain)
                    if chain_key not in visited_nodes:
                        visited_nodes.add(chain_key)
                        chains.append(chain)

        return chains

    def suggest_fix(self, error_msg: str) -> str:
        """Suggest a fix for an error based on graph knowledge."""
        # Find similar error nodes
        matches = self.find_nodes("error", error_msg[:80])
        if not matches:
            # Try fuzzy: find any error that shares words
            error_words = set(re.findall(r"\w{3,}", error_msg.lower()))
            for nid, node in self.nodes.items():
                if node["type"] != "error":
                    continue
                node_words = set(re.findall(r"\w{3,}", node["label"].lower()))
                overlap = len(error_words & node_words)
                if overlap >= 3:
                    matches.append({"id": nid, **node})

        if matches:
            best = matches[0]
            fix_data = best.get("data", {})
            return fix_data.get("fix", f"Known error. Check: {best['label'][:100]}")
        return ""

    # ═══ Cross-Domain Analogy (8 Structural Templates) ═══

    def find_analogous_cases(self, problem: str) -> list[dict]:
        """Match a problem against 8 structural templates. Returns analogue matches."""
        return ANALOGY_ENGINE.match(problem, self)

    def find_similar_designs(self, problem: str) -> list[dict]:
        """Find design patterns in the KG that match the problem structure."""
        matches = []
        problem_words = set(re.findall(r"\w{3,}", problem.lower()))

        for nid, node in self.nodes.items():
            if node["type"] in ("concept", "fix", "pattern"):
                node_words = set(re.findall(r"\w{3,}", node["label"].lower()))
                overlap = len(problem_words & node_words)
                if overlap >= 2:
                    # Find connected error nodes
                    connected_errors = self.get_edges(source=nid, edge_type="fixes")
                    matches.append(
                        {
                            "pattern_type": node["type"],
                            "template": node["label"][:200],
                            "description": node.get("data", {}).get("description", ""),
                            "evidence_count": len(connected_errors),
                            "overlap": overlap,
                        }
                    )
        return sorted(matches, key=lambda x: -x["overlap"])[:5]

    def generate_context_prompt(self) -> str:
        """Generate knowledge graph context for system prompt."""
        parts = ["## Knowledge Graph Summary"]

        # Top hubs
        hubs = self.most_connected(top_n=5)
        if hubs:
            parts.append("### Key Knowledge Hubs")
            for h in hubs:
                node = h["node"]
                parts.append(
                    f"- **{node['label'][:60]}** ({node['type']}, {h['connections']} connections)"
                )

        # Recent causal chains
        chains = self.find_causal_chains()[-5:]
        if chains:
            parts.append("### Causal Chains (cause → error → fix)")
            for chain in chains:
                labels = []
                for nid in chain:
                    node = self.nodes.get(nid, {})
                    labels.append(node.get("label", nid)[:40])
                parts.append(f"- {' → '.join(labels)}")

        if len(parts) == 1:
            return ""
        return "\n".join(parts)

    def seed_if_empty(self):
        """Seed the knowledge graph with common Python patterns. One-shot."""
        if self.nodes:
            return  # already has knowledge

        seeds = [
            # ── Common error→fix chains ──
            ("error", "subprocess.run without encoding=",
             {"description": "subprocess.run with text=True but no encoding= causes "
              "UnicodeDecodeError on Windows (cp1252 can't decode CJK/emoji)",
              "fix": "Always pass encoding='utf-8', errors='replace' with text=True"}),
            ("error", "mutable default argument",
             {"description": "def f(x=[]) shares the same list across all calls. "
              "Use def f(x=None): x = x or []",
              "fix": "Replace mutable default with None + init pattern"}),
            ("error", "bare except: catches KeyboardInterrupt",
             {"description": "except: catches SystemExit and KeyboardInterrupt.",
              "fix": "Use except Exception as e: instead"}),
            ("error", "Windows path in Python string",
             {"description": "Backslashes in paths are escape sequences: 'C:\\Users' "
              "→ use raw strings r'C:\\Users' or forward slashes",
              "fix": "Use Path('C:/Users/...') or raw strings"}),
            ("error", "json.loads on gzip bytes",
             {"description": "HTTP response with Content-Encoding: gzip must be "
              "decompressed before json.loads. Check for 0x1f 0x8b magic bytes.",
              "fix": "Decompress gzip before JSON parse: gzip.decompress(data)"}),
            ("error", "Python dict key as attribute",
             {"description": "dict has no attribute .key → use ['key'] or .get('key', default)",
              "fix": "Replace obj.key with obj['key'] or obj.get('key', default)"}),
            ("error", "import error: module not found",
             {"description": "Module not on sys.path. Check: pip install? Wrong venv? "
              "Relative import without __init__.py?",
              "fix": "pip install <module> OR add __init__.py OR fix sys.path"}),
            ("error", "FileNotFoundError: directory doesn't exist",
             {"description": "Parent directory not created before writing file.",
              "fix": "Path(parent).mkdir(parents=True, exist_ok=True)"}),
            ("error", "UnicodeEncodeError on Windows console",
             {"description": "print() crashes on CJK/emoji because console uses cp1252.",
              "fix": "Set PYTHONUTF8=1 env var or reconfigure stdout to utf-8"}),
            ("error", "AttributeError: 'NoneType' object has no attribute",
             {"description": "None where object expected — return value may be None.",
              "fix": "Add 'if x is not None:' guard before attribute access"}),
            # ── Concept nodes ──
            ("concept", "Python import system",
             {"description": "sys.path determines import resolution. PYTHONPATH env "
              "adds paths. Relative imports need __init__.py. Use -m to run as module."}),
            ("concept", "subprocess best practices",
             {"description": "Prefer list form over string. Always add encoding='utf-8', "
              "errors='replace' with text=True. Never shell=True unless unavoidable. "
              "Set timeout= to prevent hangs."}),
            ("concept", "Windows vs Unix path handling",
             {"description": "Windows uses \\, Unix uses /. Python's pathlib.Path "
              "handles both. Use Path('a/b/c') for portable code. "
              "Never hardcode C:\\Users\\<name> — use Path.home() or expanduser('~')."}),
            ("concept", "Python encoding handling",
             {"description": "UTF-8 is the standard. Windows console = cp1252 (legacy). "
              "Use encoding='utf-8', errors='replace' for I/O. "
              "Set PYTHONUTF8=1 env var for modern Python on Windows."}),
            ("concept", "atomic file writes",
             {"description": "Write to temp file, then os.replace(tmp, target) for "
              "atomicity. Prevents corruption on crash mid-write. "
              "Path.write_text() is NOT atomic."}),
        ]

        for node_type, label, data in seeds:
            nid = self.add_node(node_type, label, data)
            if node_type == "error":
                concept_label = data.get("fix", "")[:80]
                if concept_label:
                    cid = self.add_node("concept", concept_label, {})
                    self.add_edge(nid, cid, "fixes", 0.6)

        self.save()
        """Graph statistics."""
        node_types = defaultdict(int)
        for node in self.nodes.values():
            node_types[node["type"]] += 1

        edge_types = defaultdict(int)
        for edge in self.edges:
            edge_types[edge["type"]] += 1

        return {
            "total_nodes": len(self.nodes),
            "node_types": dict(node_types),
            "total_edges": len(self.edges),
            "edge_types": dict(edge_types),
            "density": round(len(self.edges) / max(len(self.nodes) * (len(self.nodes) - 1), 1), 4),
        }

    # ═══ Knowledge Compounding: Abstraction Layer ═══
    # When 3+ fix nodes share keywords, auto-generate a "principle" node
    # that abstracts the common pattern. Principles enable cross-domain transfer.
    # This is AGI Stage 1: flat error→fix pairs → hierarchical principle→evidence chains.

    def compound_knowledge(self, min_cluster_size: int = 3) -> list[dict]:
        """Abstract principles from clusters of related fixes. See compound.py."""
        from .compound import compound_knowledge as _ck
        return _ck(self, min_cluster_size)

    def apply_principle(self, problem: str) -> list[dict]:
        """Find relevant principles and derive concrete fix suggestions."""
        from .compound import apply_principle as _ap
        return _ap(self, problem)

    def render_principles(self) -> str:
        """Render all abstract principles as a readable report."""
        from .compound import render_principles as _rp
        return _rp(self)

    # ═══ Time-Aware Queries ═══

    def hot_edges(self, top_n: int = 10, min_hits: int = 3, days: int = 7) -> list[dict]:
        """Edges with the most hits in the last N days.

        Answers: 'Which causal chains are most active right now?'
        """
        cutoff = datetime.now() - timedelta(days=days)
        ranked = []
        for e in self.edges:
            tl = e.get("hit_timeline", [])
            recent = [t for t in tl if t > cutoff.isoformat()]
            if len(recent) >= min_hits:
                src_label = self.nodes.get(e["source"], {}).get("label", e["source"])[:30]
                tgt_label = self.nodes.get(e["target"], {}).get("label", e["target"])[:30]
                ranked.append(
                    {
                        "id": e.get("id", ""),
                        "source": src_label,
                        "target": tgt_label,
                        "type": e["type"],
                        "weight": e["weight"],
                        "recent_hits": len(recent),
                        "total_hits": e.get("hit_count", 0),
                        "velocity": round(len(recent) / max(1, days), 1),
                        "last_seen": tl[-1][:19] if tl else e.get("updated", "")[:19],
                        "first_seen": tl[0][:19] if tl else e.get("created", "")[:19],
                    }
                )
        return sorted(ranked, key=lambda x: -x["recent_hits"])[:top_n]

    def cold_edges(self, top_n: int = 10, days: int = 14) -> list[dict]:
        """Edges that haven't been observed in N days — fading patterns.

        Answers: 'Which relationships are decaying?'
        """
        cutoff = datetime.now() - timedelta(days=days)
        cold = []
        for e in self.edges:
            tl = e.get("hit_timeline", [])
            if tl and all(t <= cutoff.isoformat() for t in tl):
                src_label = self.nodes.get(e["source"], {}).get("label", e["source"])[:30]
                tgt_label = self.nodes.get(e["target"], {}).get("label", e["target"])[:30]
                cold.append(
                    {
                        "id": e.get("id", ""),
                        "source": src_label,
                        "target": tgt_label,
                        "type": e["type"],
                        "total_hits": e.get("hit_count", 0),
                        "last_seen": tl[-1][:19] if tl else "unknown",
                        "days_since": (datetime.now() - datetime.fromisoformat(tl[-1][:19])).days
                        if tl
                        else 999,
                    }
                )
        return sorted(cold, key=lambda x: -x["days_since"])[:top_n]

    def edge_summary(self, edge_id: str) -> dict:
        """Full temporal summary of a single edge."""
        for e in self.edges:
            if e.get("id") == edge_id:
                tl = e.get("hit_timeline", [])
                src_label = self.nodes.get(e["source"], {}).get("label", e["source"])[:40]
                tgt_label = self.nodes.get(e["target"], {}).get("label", e["target"])[:40]
                return {
                    "id": edge_id,
                    "source": src_label,
                    "target": tgt_label,
                    "type": e["type"],
                    "weight": e["weight"],
                    "total_hits": e.get("hit_count", 0),
                    "first_seen": tl[0][:19] if tl else e.get("created", "")[:19],
                    "last_seen": tl[-1][:19] if tl else e.get("updated", "")[:19],
                    "velocity_7d": self.edge_velocity(edge_id, 7),
                    "velocity_30d": self.edge_velocity(edge_id, 30),
                    "timeline_preview": [t[:19] for t in tl[-5:]],
                }
        return {}

    # ═══ Predictive Edges: "If X frequency is rising, Y probability at T+7" ═══

    def edge_acceleration(self, edge_id: str) -> float:
        """
        Is this edge accelerating? Positive = speeding up, negative = slowing.

        Uses linear regression on daily hit bins over last 28 days.
        Returns hits/day/day (second derivative of hit count).
        >0.05 = accelerating, <-0.05 = decelerating, ≈0 = constant.
        """
        tl = self.edge_timeline(edge_id)
        if len(tl) < 5:
            return 0.0

        now = datetime.now()
        # Bin hits by day (last 28 days)
        bins: defaultdict[int, int] = defaultdict(int)
        for t in tl:
            try:
                ts = datetime.fromisoformat(t[:19])
                days_ago = (now - ts).total_seconds() / 86400
                if days_ago <= 28:
                    day_bin = int(days_ago)
                    bins[day_bin] += 1
            except Exception:
                pass

        if len(bins) < 4:
            return 0.0

        # Linear regression: day_bin → hit_count
        # slope = acceleration (negative slope = more hits recently = accelerating)
        days = list(bins.keys())
        counts = [bins[d] for d in days]
        n = len(days)
        if n < 2:
            return 0.0

        mean_x = sum(days) / n
        mean_y = sum(counts) / n
        num = sum((days[i] - mean_x) * (counts[i] - mean_y) for i in range(n))
        den = sum((days[i] - mean_x) ** 2 for i in range(n))

        if den == 0:
            return 0.0

        slope = num / den
        # Negative slope = more hits in recent days = accelerating
        # Invert so positive = accelerating
        return -slope

    def edge_forecast(self, edge_id: str, days_ahead: int = 7) -> dict:
        """
        Forecast expected hits for this edge in the next N days.

        Uses linear regression on daily bins to project forward.
        Returns expected hits, confidence interval, and trend label.
        """
        tl = self.edge_timeline(edge_id)
        now = datetime.now()

        # Bin hits by day (last 30 days)
        bins: defaultdict[int, int] = defaultdict(int)
        for t in tl:
            try:
                ts = datetime.fromisoformat(t[:19])
                days_ago = (now - ts).total_seconds() / 86400
                if days_ago <= 30:
                    bins[int(days_ago)] += 1
            except Exception:
                pass

        n_bins = len(bins)
        if n_bins < 3:
            # Not enough data — use simple velocity
            vel = self.edge_velocity(edge_id, 30)
            return {
                "expected_hits": round(vel * days_ahead, 1),
                "confidence": "low",
                "method": "velocity_only",
                "current_velocity_7d": self.edge_velocity(edge_id, 7),
                "acceleration": 0.0,
                "trend": "insufficient_data",
            }

        # Linear regression on bins
        days_list = list(bins.keys())
        counts = [bins[d] for d in days_list]
        n = len(days_list)

        mean_x = sum(days_list) / n
        mean_y = sum(counts) / n
        num = sum((days_list[i] - mean_x) * (counts[i] - mean_y) for i in range(n))
        den = sum((days_list[i] - mean_x) ** 2 for i in range(n))
        slope = num / den if den else 0.0
        intercept = mean_y - slope * mean_x

        # Acceleration = -slope (because bins use days_ago)
        accel = -slope

        # Current rate: intercept (rate at day 0, i.e., today)
        current_rate = max(0.0, intercept + slope * 0)

        # Forecast: integrate rate over next N days
        # hits = integral of (current_rate + accel * t) from 0 to N
        #      = current_rate * N + 0.5 * accel * N^2
        expected = current_rate * days_ahead + 0.5 * accel * days_ahead**2
        expected = max(0.0, expected)

        # Confidence: based on data points and R^2
        if n >= 8:
            # Compute R^2
            ss_res = sum((counts[i] - (intercept + slope * days_list[i])) ** 2 for i in range(n))
            ss_tot = sum((c - mean_y) ** 2 for c in counts)
            r2 = 1 - ss_res / max(0.001, ss_tot)
            confidence = "high" if r2 > 0.6 else ("medium" if r2 > 0.3 else "low")
        else:
            confidence = "low"

        # Trend classification
        vel7 = self.edge_velocity(edge_id, 7)
        vel30 = self.edge_velocity(edge_id, 30)
        if vel7 < 0.01:
            trend = "dormant"
        elif accel > 0.05:
            trend = "accelerating"
        elif accel < -0.05:
            trend = "decelerating"
        elif vel7 > vel30 * 1.5:
            trend = "increasing"
        elif vel7 < vel30 * 0.5:
            trend = "declining"
        else:
            trend = "stable"

        return {
            "expected_hits": round(expected, 1),
            "current_rate": round(current_rate, 2),
            "acceleration": round(accel, 3),
            "velocity_7d": vel7,
            "velocity_30d": vel30,
            "confidence": confidence,
            "trend": trend,
            "data_points": n,
        }

    def predict_cascade(self, source_node_id: str, days_ahead: int = 7) -> list[dict]:
        """
        If the cause (source_node) is accelerating, predict how all
        its downstream effects (target edges) will be impacted.

        Returns ranked list of predicted cascading effects.

        Example:
          cause='f-string escape failure' is accelerating (+0.08)
          → predict: SyntaxError +2.1 hits, ImportError +0.8 hits in 7 days
        """
        predictions = []
        for e in self.edges:
            if e.get("source") == source_node_id:
                eid = e.get("id", "")
                fc = self.edge_forecast(eid, days_ahead)
                tgt_label = self.nodes.get(e["target"], {}).get("label", e["target"])[:50]

                severity = (
                    "CRITICAL"
                    if fc["expected_hits"] > 10
                    else "HIGH"
                    if fc["expected_hits"] > 5
                    else "MEDIUM"
                    if fc["expected_hits"] > 1
                    else "LOW"
                )

                predictions.append(
                    {
                        "edge_id": eid,
                        "target": tgt_label,
                        "edge_type": e["type"],
                        "expected_hits": fc["expected_hits"],
                        "current_rate": fc["current_rate"],
                        "acceleration": fc["acceleration"],
                        "trend": fc["trend"],
                        "confidence": fc["confidence"],
                        "severity": severity,
                    }
                )

        return sorted(predictions, key=lambda p: -p["expected_hits"])

    def render_forecast(self, days_ahead: int = 7) -> str:
        """Render a forecast for all accelerating causal chains."""
        lines = [
            f"  CAUSAL CHAIN FORECAST (+{days_ahead} days)",
            "  " + "=" * 50,
        ]

        # Find all edges with trend='accelerating' or 'increasing'
        forecasts = []
        for e in self.edges:
            eid = e.get("id", "")
            fc = self.edge_forecast(eid, days_ahead)
            if fc["trend"] in ("accelerating", "increasing") and fc["expected_hits"] > 0.5:
                src_label = self.nodes.get(e["source"], {}).get("label", e["source"])[:35]
                tgt_label = self.nodes.get(e["target"], {}).get("label", e["target"])[:35]
                forecasts.append(
                    {
                        "source": src_label,
                        "target": tgt_label,
                        "type": e["type"],
                        **fc,
                    }
                )

        if not forecasts:
            lines.append("  No accelerating patterns detected.")
            return "\n".join(lines)

        forecasts.sort(key=lambda f: -f["expected_hits"])

        for fc in forecasts[:10]:
            icon = (
                "!!"
                if fc["trend"] == "accelerating"
                else "! "
                if fc["trend"] == "increasing"
                else "  "
            )
            proj_bar = "#" * int(min(20, fc["expected_hits"] * 2))
            proj_bar += "." * (20 - len(proj_bar))
            lines.append(f"  {icon} {fc['type']}: {fc['source']} -> {fc['target']}")
            lines.append(
                f"     Now: {fc['velocity_7d']:.2f}/d | "
                f"Accel: {fc['acceleration']:+.3f} | "
                f"T+{days_ahead}: [{proj_bar}] ~{fc['expected_hits']:.1f} hits "
                f"[{fc['confidence']}]"
            )

        return "\n".join(lines)

    # ═══ Decay Mechanics ═══

    EDGE_HALF_LIFE_DAYS: float = 30.0  # exponential decay half-life

    def edge_decay_factor(self, edge_id: str) -> float:
        """
        How decayed is this edge? 1.0 = fresh, 0.0 = completely decayed.

        exponential decay: factor = 2^(-days_since_last_hit / half_life)
        After half_life days without re-verification, weight drops to 50%.
        After 2 × half_life, weight drops to 25%.
        """
        tl = self.edge_timeline(edge_id)
        if not tl:
            for e in self.edges:
                if e.get("id") == edge_id:
                    ts = e.get("updated", e.get("created", ""))
                    if ts:
                        try:
                            last = datetime.fromisoformat(ts[:19])
                            days = (datetime.now() - last).total_seconds() / 86400
                            return 2.0 ** (-days / max(1, self.EDGE_HALF_LIFE_DAYS))
                        except Exception:
                            pass
                    return 0.5
            return 0.5

        try:
            last = datetime.fromisoformat(tl[-1][:19])
            days = (datetime.now() - last).total_seconds() / 86400
            return 2.0 ** (-days / max(1, self.EDGE_HALF_LIFE_DAYS))
        except Exception:
            return 0.5

    def edge_effective_weight(self, edge_id: str) -> float:
        """
        Current effective weight after decay. Re-verified edges stay strong;
        unverified edges fade toward zero.
        """
        for e in self.edges:
            if e.get("id") == edge_id:
                return e.get("weight", 0.0) * self.edge_decay_factor(edge_id)
        return 0.0

    def decay_all_edges(self):
        """
        Apply decay to all edges. Call periodically (e.g., every hour).
        Edges that have been re-verified recently stay strong.
        Edges with no recent hits lose influence.

        Also removes edges whose effective weight is below a threshold
        AND haven't been hit in >90 days (pruning).
        """
        now = datetime.now()
        removed = 0
        for e in self.edges[:]:  # iterate copy for safe removal
            factor = self.edge_decay_factor(e.get("id", ""))
            if factor < 0.01:  # <1% weight — effectively dead
                tl = e.get("hit_timeline", [])
                if tl:
                    try:
                        last = datetime.fromisoformat(tl[-1][:19])
                        days = (now - last).total_seconds() / 86400
                        if days > 90:
                            self.edges.remove(e)
                            removed += 1
                    except Exception:
                        pass
                elif not tl and factor < 0.001:
                    self.edges.remove(e)
                    removed += 1

        if removed:
            self.save()
        return removed

    def edge_health(self, edge_id: str) -> dict:
        """
        Full health report for a single edge.
        Combines freshness, velocity, total hits, and effective weight.
        """
        factor = self.edge_decay_factor(edge_id)
        eff_weight = self.edge_effective_weight(edge_id)
        vel7 = self.edge_velocity(edge_id, 7)
        summary = self.edge_summary(edge_id)

        # Health: composite score 0-100
        health = (
            factor * 50.0  # freshness (50%)
            + min(1.0, vel7) * 30.0  # recent activity (30%)
            + min(1.0, summary.get("total_hits", 0) / 10.0) * 20.0  # history (20%)
        )

        status = (
            "healthy"
            if health > 60
            else "fading"
            if health > 30
            else "dormant"
            if health > 10
            else "dead"
        )

        return {
            **summary,
            "decay_factor": round(factor, 3),
            "effective_weight": round(eff_weight, 3),
            "health_score": round(health, 1),
            "health_status": status,
            "half_life_days": self.EDGE_HALF_LIFE_DAYS,
            "days_to_zero": round(
                -self.EDGE_HALF_LIFE_DAYS
                * (
                    0.6931  # ln(2) to get days for factor to reach ~0.001
                )
                if factor > 0
                else 0,
                0,
            ),
        }

    def get_edges_with_decay(
        self,
        source: str | None = None,
        target: str | None = None,
        edge_type: str | None = None,
        min_health: float = 0.0,
    ) -> list[dict]:
        """
        Query edges, returning effective weights after decay.
        Optionally filter by minimum health score.
        """
        results = []
        for e in self.edges:
            if source and e["source"] != source:
                continue
            if target and e["target"] != target:
                continue
            if edge_type and e["type"] != edge_type:
                continue

            eid = e.get("id", "")
            factor = self.edge_decay_factor(eid)
            eff_w = e.get("weight", 0.0) * factor

            if eff_w < min_health:
                continue

            results.append(
                {
                    **e,
                    "decay_factor": round(factor, 3),
                    "effective_weight": round(eff_w, 3),
                }
            )

        return sorted(results, key=lambda x: -x["effective_weight"])

    def render_decay(self) -> str:
        """Render a decay overview showing edge health distribution."""
        healthy = 0
        fading = 0
        dormant = 0
        dead = 0

        for e in self.edges:
            eid = e.get("id", "")
            h = self.edge_health(eid)
            if h["health_status"] == "healthy":
                healthy += 1
            elif h["health_status"] == "fading":
                fading += 1
            elif h["health_status"] == "dormant":
                dormant += 1
            else:
                dead += 1

        lines = [
            "  EDGE DECAY OVERVIEW",
            f"  Half-life: {self.EDGE_HALF_LIFE_DAYS} days",
            "  " + "-" * 40,
            f"  Healthy  (>60%): {'#' * min(20, healthy // 2) + '.' * (20 - min(20, healthy // 2))} {healthy}",
            f"  Fading   (>30%): {'#' * min(20, fading // 2) + '.' * (20 - min(20, fading // 2))} {fading}",
            f"  Dormant  (>10%): {'#' * min(20, dormant // 2) + '.' * (20 - min(20, dormant // 2))} {dormant}",
            f"  Dead     (<10%): {'#' * min(20, dead // 2) + '.' * (20 - min(20, dead // 2))} {dead}",
        ]
        return "\n".join(lines)

    def render_temporal(self) -> str:
        """Render a temporal overview of the KG's edge activity."""
        lines = []
        lines.append("  KG TEMPORAL OVERVIEW")
        lines.append("  " + "-" * 45)

        hot = self.hot_edges(5)
        if hot:
            lines.append("  Active causal chains (7d):")
            for h in hot:
                lines.append(
                    f"    {h['type']}: {h['source']} -> {h['target']} "
                    f"({h['recent_hits']} hits, {h['velocity']}/d)"
                )
        else:
            lines.append("  No active causal chains in last 7 days.")

        cold = self.cold_edges(3)
        if cold:
            lines.append("  Fading patterns (>14d inactive):")
            for c in cold:
                lines.append(
                    f"    {c['type']}: {c['source']} -> {c['target']} "
                    f"(last: {c['days_since']}d ago)"
                )

        lines.append(
            f"  Total edges: {len(self.edges)} | "
            f"With timeline data: {sum(1 for e in self.edges if e.get('hit_timeline'))}"
        )

        # Add decay summary
        lines.append("")
        lines.append(self.render_decay())

        return "\n".join(lines)


# are the SAME template (ASSUMPTION_BREAK) — different domains, same structure.

STRUCTURAL_TEMPLATES = [
    {
        "id": "BOUNDARY_MISS",
        "name": "Boundary / Off-by-one / Edge-case gap",
        "structure": "A guard condition exists but has a gap at an unhandled boundary value.",
        "signature": [
            "guard",
            "check",
            "validate",
            "boundary",
            "edge",
            "off-by-one",
            "empty",
            "null",
            "zero",
            "max",
            "min",
            "overflow",
            "underflow",
            "blank",
            "none",
            "nil",
            "NaN",
            "infinity",
        ],
        "cross_domain_examples": [
            'Auth: "user has no role" not handled → crash',
            'File I/O: empty file produces "" not an error → downstream parse fails',
            "Network: zero-length packet silently dropped → timeout",
            "DB: NULL in a NOT NULL context → constraint violation",
            "UI: empty input field passes validation → NaN in calculation",
        ],
        "fix_pattern": "Find the guard condition. Add explicit handlers for boundary/empty/null/zero cases. Test both sides of the boundary.",
        "fix_code": "if not x: return default  # or raise descriptive error",
        "indicators": [
            "empty",
            "null",
            "none",
            "zero",
            "missing",
            "0",
            "nil",
            "blank",
            "edge case",
            "boundary",
            "off by one",
        ],
    },
    {
        "id": "STATE_INCONSISTENCY",
        "name": "Distributed state / Two truths problem",
        "structure": "Two or more pieces of state should agree but can drift apart under concurrent or error conditions.",
        "signature": [
            "state",
            "sync",
            "cache",
            "stale",
            "inconsistent",
            "drift",
            "duplicate",
            "double",
            "disagree",
            "mismatch",
            "out of sync",
            "乐观",
            "锁",
            "过期",
            "不一致",
        ],
        "cross_domain_examples": [
            "Auth: session revoked on server but client still holds valid token",
            "File I/O: inode metadata disagrees with file contents after crash",
            "DB: cache returns old value after a write that should have invalidated it",
            "Network: two nodes disagree on who is the leader",
            "UI: React state and DOM disagree after an async update",
        ],
        "fix_pattern": "Identify the source of truth. Add invalidation at write-time. Consider TTL as a safety net. Check-then-act must be atomic.",
        "fix_code": "write → invalidate cache → commit in one transaction",
        "indicators": [
            "stale",
            "cache",
            "sync",
            "inconsistent",
            "double",
            "duplicate",
            "disagree",
            "乐观锁",
            "脏读",
        ],
    },
    {
        "id": "ORDERING_ERROR",
        "name": "Temporal coupling / Operation-order dependency",
        "structure": "Operations A and B must happen in a specific order, but no enforcement guarantees it.",
        "signature": [
            "before",
            "after",
            "order",
            "sequence",
            "init",
            "setup",
            "must first",
            "depends on",
            "prerequisite",
            "not initialized",
            "not ready",
            "先",
            "必须",
            "顺序",
            "依赖",
        ],
        "cross_domain_examples": [
            "Auth: middleware checks token BEFORE the route that sets the token",
            "File I/O: read() called before open()",
            "DB: query executed before connection pool is initialized",
            "Network: socket bind() before socket()",
            "UI: component renders before data fetch completes (flashes empty)",
        ],
        "fix_pattern": "Enforce ordering: make B require A's output as input (type-level). Add explicit readiness check. Init-on-first-use pattern.",
        "fix_code": "assert resource.is_ready or raise NotInitializedError",
        "indicators": [
            "before",
            "after",
            "not initialized",
            "not ready",
            "first",
            "order",
            "depends on",
            "prerequisite",
        ],
    },
    {
        "id": "RESOURCE_LEAK",
        "name": "Acquire-without-release / Leak pattern",
        "structure": "A resource is acquired (opened, locked, allocated) but not released under all code paths.",
        "signature": [
            "leak",
            "close",
            "release",
            "free",
            "dispose",
            "cleanup",
            "finally",
            "memory",
            "handle",
            "connection",
            "file descriptor",
            "lock",
            "mutex",
            "泄漏",
            "关闭",
            "释放",
            "内存",
        ],
        "cross_domain_examples": [
            "Auth: acquired mutex on token refresh, not released if refresh fails",
            "File I/O: file handle not closed in except: path",
            "DB: connection borrowed from pool but not returned on exception",
            "Network: socket not closed after timeout",
            "UI: event listener added but never removed (memory leak in SPA)",
        ],
        "fix_pattern": "Use context manager / try-finally / RAII. Every acquire must have exactly one release in the same scope. Audit all exception paths.",
        "fix_code": "with acquire() as resource:  # guarantees release",
        "indicators": [
            "leak",
            "close",
            "release",
            "memory",
            "handle",
            "finally",
            "cleanup",
            "dispose",
        ],
    },
    {
        "id": "ASSUMPTION_BREAK",
        "name": "Implicit invariant violation",
        "structure": "Code assumes X is always true/available/valid, but X is not guaranteed by the caller or environment.",
        "signature": [
            "assume",
            "should",
            "must be",
            "always",
            "never",
            "guaranteed",
            "implicit",
            "contract",
            "precondition",
            "postcondition",
            "假设",
            "以为",
            "应该",
            "肯定",
        ],
        "cross_domain_examples": [
            'Auth: "the token is always present" → but it can expire mid-request',
            'File I/O: "the file always exists" → deleted by another process',
            'DB: "the connection is always alive" → network partition kills it',
            'Network: "DNS always resolves" → intermittent failure',
            'UI: "the user will always click within bounds" → mobile viewport shrinks',
        ],
        "fix_pattern": "Identify the implicit assumption. Make it explicit. Add a check. Handle the negative case. Design for failure from the start.",
        "fix_code": "if not X: return handle_missing_X()  # explicit check",
        "indicators": [
            "assume",
            "should always",
            "never null",
            "guaranteed",
            "implicit",
            "precondition",
            "must be",
        ],
    },
    {
        "id": "TIME_DEPENDENCY",
        "name": "Clock-dependent / Race-condition pattern",
        "structure": "Behavior depends on wall-clock time, order of async events, or relative timing of concurrent operations.",
        "signature": [
            "race",
            "timeout",
            "expire",
            "delay",
            "concurrent",
            "thread",
            "async",
            "await",
            "timing",
            "schedule",
            "interval",
            "clock",
            "竞态",
            "超时",
            "过期",
            "并发",
            "延迟",
        ],
        "cross_domain_examples": [
            "Auth: token expires at 12:00:00.000 but the check runs at 12:00:00.001",
            "File I/O: two processes write to the same file → interleaved bytes",
            "DB: transaction A reads row, transaction B updates it, A writes based on stale read",
            "Network: timeout fires before response arrives → retry storm",
            "UI: debounced input fires after component unmount → setState on dead component",
        ],
        "fix_pattern": "Remove wall-clock dependency. Use logical clocks / version vectors. Make operations idempotent. Add grace periods for expiration. Use compare-and-swap.",
        "fix_code": "CAS(current_version, new_version); retry on failure",
        "indicators": [
            "race",
            "timeout",
            "expire",
            "concurrent",
            "async",
            "thread",
            "timing",
            "竞态",
        ],
    },
    {
        "id": "DUPLICATE_ACTION",
        "name": "Non-idempotent operation / Double-submit pattern",
        "structure": "An operation assumed to execute once can be triggered multiple times, producing duplicate side effects.",
        "signature": [
            "idempotent",
            "duplicate",
            "double",
            "retry",
            "replay",
            "exactly once",
            "at most once",
            "幂等",
            "重复",
            "重试",
            "多次",
        ],
        "cross_domain_examples": [
            'Auth: user clicks "login" twice → two sessions created',
            "File I/O: append called in retry loop → duplicated entries",
            "DB: INSERT without unique constraint → duplicate rows on retry",
            "Network: message redelivered after ACK lost → handler runs twice",
            "UI: form submit button not disabled after first click → double charge",
        ],
        "fix_pattern": "Make the operation idempotent. Use unique keys. Check-before-create atomically. Disable the trigger after first activation.",
        "fix_code": "INSERT ... ON CONFLICT DO NOTHING  # or upsert",
        "indicators": [
            "idempotent",
            "duplicate",
            "double",
            "retry",
            "幂等",
            "重复",
            "replay",
            "exactly once",
        ],
    },
    {
        "id": "SILENT_FAILURE",
        "name": "Swallowed error / Degraded-operation pattern",
        "structure": "An error occurs but is caught and either swallowed or converted to a weaker form, hiding the problem from the caller.",
        "signature": [
            "silent",
            "swallow",
            "ignore",
            "pass",
            "except:",
            "catch",
            "discard",
            "discard",
            "suppress",
            "hide",
            "fallback",
            "忽略",
            "静默",
            "吞掉",
            "pass",
            "except Exception",
        ],
        "cross_domain_examples": [
            "Auth: auth check fails → except: pass → unauthenticated access allowed",
            'File I/O: read fails → except: return "" → downstream processes empty data',
            'DB: query error → except: return [] → "no results" indistinguishable from error',
            "Network: request timeout → except: return cached → always serves stale data",
            "UI: API call fails → except: {} → component renders with default empty state",
        ],
        "fix_pattern": "Never use bare except: pass. Differentiate error types. Log the error. Decide explicitly: retry, fallback, or escalate. Make the failure visible.",
        "fix_code": "except SpecificError as e: log.error(...); raise  # or return safe_fallback",
        "indicators": [
            "except:",
            "pass",
            "silent",
            "swallow",
            "ignore",
            "忽略",
            "静默",
            "吞掉",
            "try: ... except Exception: pass",
        ],
    },
]


class AnalogyEngine:
    """
    Cross-domain structural analogy matching.

    Takes a bug description and matches it against 8 structural templates.
    "Auth token dies mid-request" and "DB connection drops mid-query"
    are recognized as the SAME pattern (ASSUMPTION_BREAK) regardless of domain.

    This is what NO other AI agent does: recognize that the structural SHAPE
    of a bug in one domain is identical to a bug in another domain,
    and transfer the fix pattern across.
    """

    def __init__(self):
        self.templates = STRUCTURAL_TEMPLATES
        self.match_log: list[dict] = []

    def match(self, problem: str, kg: Optional["KnowledgeGraph"] = None) -> list[dict]:
        """
        Match a problem against all 8 structural templates.
        Returns ranked analogue matches.
        """
        problem_lower = problem.lower()
        scores = []

        for template in self.templates:
            score = 0
            matched_indicators = []
            matched_signature = []

            # Indicator keyword matching
            for ind in template["indicators"]:
                if ind.lower() in problem_lower:
                    score += 2
                    matched_indicators.append(ind)

            # Signature phrase matching (partial)
            for sig in template["signature"]:
                if sig.lower() in problem_lower:
                    score += 1
                    matched_signature.append(sig)

            if score > 0:
                # Boost if KG has prior examples of this template
                kg_evidence = 0
                if kg:
                    kg_evidence = self._kg_evidence(template["id"], kg)
                score += kg_evidence

                scores.append(
                    {
                        "template_id": template["id"],
                        "template_name": template["name"],
                        "structure": template["structure"],
                        "score": score,
                        "matched_indicators": matched_indicators,
                        "matched_signature": matched_signature[:5],
                        "cross_domain_examples": template["cross_domain_examples"][:2],
                        "fix_pattern": template["fix_pattern"],
                        "fix_code": template["fix_code"],
                        "kg_evidence": kg_evidence,
                    }
                )

        scores.sort(key=lambda x: -x["score"])
        self.match_log.extend(scores[:3])
        self.match_log = self.match_log[-50:]
        return scores[:5]

    def _kg_evidence(self, template_id: str, kg: "KnowledgeGraph") -> int:
        """Check if the KnowledgeGraph has recorded fixes matching this template."""
        count = 0
        try:
            for nid, node in kg.nodes.items():
                if node["type"] in ("error", "fix", "concept"):
                    data = node.get("data", {})
                    if data.get("template_id") == template_id:
                        count += 1
        except Exception:
            pass
        return min(count, 5)  # Cap at 5 to avoid over-weighting

    def transfer_fix(self, problem: str, kg: Optional["KnowledgeGraph"] = None) -> dict:
        """
        Find the best-matching template and return a fix transfer.
        The key capability: "We've seen this structural shape before.
        Here's what fixed it in a completely different domain."
        """
        matches = self.match(problem, kg)
        if not matches:
            return {"found": False, "message": "No structural analogue found."}

        best = matches[0]
        examples = best["cross_domain_examples"]

        return {
            "found": True,
            "template": best["template_name"],
            "structural_match": best["structure"],
            "confidence": "high"
            if best["score"] >= 4
            else "medium"
            if best["score"] >= 2
            else "low",
            "transfer": (
                f"This is a '{best['template_name']}' pattern. "
                f"The same structural shape appears in {len(examples)} different domains. "
                f"Fix approach: {best['fix_pattern']}"
            ),
            "concrete_fix": best["fix_code"],
            "cross_domain_evidence": examples[:2],
            "matched_because": best["matched_indicators"][:4],
        }

    def match_all(self, problem: str, kg: Optional["KnowledgeGraph"] = None) -> dict:
        """Full analogy report: all 8 templates scored."""
        scores = []
        problem_lower = problem.lower()
        for template in self.templates:
            score: float = sum(1 for ind in template["indicators"] if ind.lower() in problem_lower)
            score += sum(0.5 for sig in template["signature"] if sig.lower() in problem_lower)
            scores.append(
                {
                    "template": template["name"],
                    "id": template["id"],
                    "score": score,
                    "fix_code": template["fix_code"],
                }
            )
        scores.sort(key=lambda x: -x["score"])
        return {
            "problem": problem[:200],
            "top_match": scores[0] if scores else None,
            "all_scores": scores,
        }


ANALOGY_ENGINE = AnalogyEngine()

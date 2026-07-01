"""
codegraph.py - Deep code graph for Ralph.

Builds from AST: functions, classes, calls, imports, inheritance.
Analysis: shortest path, hotspots, cycles, impact, dead code, complexity.
"""
import ast
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict, deque
from pathlib import Path

from src.engine.audit import log_error as _audit_log_error
from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

GRAPH_DIR = STATE_DIR / "codegraph"
GRAPH_DIR.mkdir(exist_ok=True)

def _read_safe(fp: Path) -> str | None:
    """Read a file safely, skipping OneDrive cloud-only placeholders."""
    result = safe_read_text(fp)
    if result is None and fp.exists():
        _audit_log_error("codegraph._read_safe", f"{fp}: unreadable (placeholder or error)")
    return result

class GraphNode:
    __slots__ = ("id", "kind", "name", "file", "line")
    def __init__(self, nid, kind, name, file, line=0):
        self.id = nid
        self.kind = kind
        self.name = name
        self.file = file
        self.line = line
    def to_dict(self):
        return {"id":self.id,"kind":self.kind,"name":self.name,"file":self.file,"line":self.line}

class GraphEdge:
    __slots__ = ("source", "target", "kind", "line")
    def __init__(self, src, tgt, kind, line=0):
        self.source = src
        self.target = tgt
        self.kind = kind
        self.line = line
    def to_dict(self):
        return {"source":self.source,"target":self.target,"kind":self.kind,"line":self.line}

class CodeGraph:
    def __init__(self):
        self.nodes = {}
        self.edges = []
        self._built = False
        self._file_hashes = {}
        self._cache_file = GRAPH_DIR / "graph.json"

    def build(self, root=None, force=False, incremental=True):
        if root is None:
            root = PROJECT_ROOT / "src"
        if not force and not incremental and self._load_cache():
            self._built = True
            return
        py_files = sorted(root.rglob("*.py"))
        py_files = [f for f in py_files if "__pycache__" not in str(f)]
        changed = []
        for fp in py_files:
            rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
            content = _read_safe(fp)
            if content is None:
                continue
            h = hashlib.md5(content.encode()).hexdigest()[:8]
            if incremental and rel in self._file_hashes and self._file_hashes[rel] == h:
                continue
            changed.append(fp)
            self._file_hashes[rel] = h
        if not changed and self._built:
            return
        if force or not self._built:
            self.nodes.clear()
            self.edges.clear()
            self._file_hashes.clear()
            for fp in py_files:
                rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
                try:
                    content = _read_safe(fp)
                    if content:
                        self._file_hashes[rel] = hashlib.md5(content.encode()).hexdigest()[:8]
                except Exception:
                    pass
            changed = py_files
        else:
            for fp in changed:
                self._remove_file_nodes(fp)
        for fp in changed:
            self._parse_definitions(fp)
        name_to_ids = defaultdict(list)
        for nid, n in self.nodes.items():
            name_to_ids[n.name].append(nid)
        for fp in changed:
            self._parse_calls(fp, name_to_ids)
        self._built = True
        self._save_cache()

    def _remove_file_nodes(self, fp):
        rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
        fid = f"file:{rel}"
        to_remove = {fid} | {nid for nid, n in self.nodes.items() if n.file == rel}
        for nid in to_remove:
            self.nodes.pop(nid, None)
        self.edges = [e for e in self.edges
                      if e.source not in to_remove and e.target not in to_remove]

    def _parse_definitions(self, fp):
        content = _read_safe(fp)
        if content is None:
            return
        rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
        fid = f"file:{rel}"
        self.nodes[fid] = GraphNode(fid, "file", fp.stem, rel)
        try:
            tree = ast.parse(content, filename=rel)
        except SyntaxError:
            return
        for node in ast.walk(tree):
            if isinstance(node,ast.FunctionDef):
                nid=f"func:{rel}:{node.name}"
                self.nodes[nid]=GraphNode(nid,"function",node.name,rel,node.lineno)
                self.edges.append(GraphEdge(fid,nid,"contains",node.lineno))
            elif isinstance(node,ast.ClassDef):
                cid=f"class:{rel}:{node.name}"
                self.nodes[cid]=GraphNode(cid,"class",node.name,rel,node.lineno)
                self.edges.append(GraphEdge(fid,cid,"contains",node.lineno))
                for base in node.bases:
                    if isinstance(base, ast.Name):
                        self.edges.append(GraphEdge(
                            cid, f"class:?:{base.id}", "inherits", node.lineno))
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        mid = f"func:{rel}:{node.name}.{item.name}"
                        self.nodes[mid] = GraphNode(
                            mid, "function", f"{node.name}.{item.name}",
                            rel, item.lineno)
                        self.edges.append(GraphEdge(cid, mid, "contains", item.lineno))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.edges.append(GraphEdge(
                        fid, f"module:{alias.name.split('.')[0]}",
                        "imports", node.lineno))
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.edges.append(GraphEdge(
                    fid, f"module:{node.module.split('.')[0]}",
                    "imports", node.lineno))

    def _parse_calls(self, fp, name_to_ids):
        content = _read_safe(fp)
        if content is None:
            return
        try:
            tree = ast.parse(content, filename=str(fp))
        except SyntaxError:
            return
        rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                callee = None
                if isinstance(node.func, ast.Name):
                    callee = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    callee = node.func.attr
                if callee:
                    caller = self._find_enclosing(tree, node, rel)
                    for tid in name_to_ids.get(callee, []):
                        self.edges.append(GraphEdge(
                            caller or f"file:{rel}", tid, "calls", node.lineno))

    def _find_enclosing(self, tree, target, rel):
        cur_cls = None
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                cur_cls = node.name
            elif isinstance(node, ast.FunctionDef) and node.lineno <= target.lineno:
                ends = [getattr(n, "end_lineno", getattr(n, "lineno", 0))
                        for n in ast.walk(node) if hasattr(n, "lineno")] or [node.lineno]
                if target.lineno <= max(ends):
                    fname = f"{cur_cls}.{node.name}" if cur_cls else node.name
                    return f"func:{rel}:{fname}"

    def _save_cache(self):
        try:
            self._cache_file.parent.mkdir(exist_ok=True)
            self._cache_file.write_text(json.dumps({
                "nodes": {nid: n.to_dict() for nid, n in self.nodes.items()},
                "edges": [e.to_dict() for e in self.edges],
                "files": self._file_hashes,
            }, indent=2))
        except Exception:
            pass

    def _load_cache(self):
        if not self._cache_file.exists():
            return False
        try:
            d = json.loads(safe_read_text(self._cache_file))
            self.nodes = {nid: GraphNode(**nd)
                          for nid, nd in d.get("nodes", {}).items()}
            self.edges = [GraphEdge(**ed) for ed in d.get("edges", [])]
            self._file_hashes = d.get("files", {})
            return len(self.nodes) > 0
        except Exception:
            return False

    def callers_of(self, name):
        tgts = [nid for nid, n in self.nodes.items()
                if n.name == name or n.name.endswith(f".{name}")]
        r = []
        for e in self.edges:
            if (e.kind == "calls" and e.target in tgts
                    and e.source in self.nodes):
                r.append({
                    "caller": self.nodes[e.source].name,
                    "file": self.nodes[e.source].file,
                    "line": e.line,
                })
        return sorted(r, key=lambda x: x["file"])

    def callees_of(self, name):
        srcs = [nid for nid, n in self.nodes.items()
                if n.name == name or n.name.endswith(f".{name}")]
        r = []
        for e in self.edges:
            if (e.kind == "calls" and e.source in srcs
                    and e.target in self.nodes):
                r.append({
                    "callee": self.nodes[e.target].name,
                    "file": self.nodes[e.target].file,
                    "line": e.line,
                })
        return sorted(r, key=lambda x: x["callee"])

    def dependents_of(self, fname):
        fid = None
        for nid, n in self.nodes.items():
            if n.kind == "file" and fname in n.file:
                fid = nid
                break
        if not fid:
            return []
        provided = {
            self.nodes[e.target].name
            for e in self.edges
            if e.kind == "contains"
            and e.source == fid
            and e.target in self.nodes
        }
        deps = {
            self.nodes[e.source].file
            for e in self.edges
            if e.kind == "imports"
            and e.target.replace("module:", "") in provided
            and e.source in self.nodes
        }
        return sorted(deps)

    def defs_in_file(self, fname):
        result = [{"name": n.name, "kind": n.kind, "line": n.line}
                  for n in self.nodes.values()
                  if n.kind in ("function", "class") and fname in n.file]
        return sorted(result, key=lambda x: x["line"])

    @property
    def stats(self):
        return {
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "files": len(self._file_hashes),
            "functions": sum(1 for n in self.nodes.values()
                             if n.kind == "function"),
            "classes": sum(1 for n in self.nodes.values()
                           if n.kind == "class"),
            "calls": sum(1 for e in self.edges if e.kind == "calls"),
            "imports": sum(1 for e in self.edges if e.kind == "imports"),
        }

    def context_injection(self, task):
        stats_f = self.stats['functions']
        stats_c = self.stats['classes']
        stats_files = self.stats['files']
        stats_calls = self.stats['calls']
        stats_imports = self.stats['imports']
        p = [
            f"[graph: {stats_f}f/{stats_c}c in {stats_files} files, "
            f"{stats_calls} calls, {stats_imports} imports]"
        ]
        for nid, n in self.nodes.items():
            if n.kind == "function" and n.name.lower() in task.lower().split():
                cs = self.callers_of(n.name)
                if cs:
                    names = ", ".join(c['caller'] for c in cs[:5])
                    p.append(f"  callers({n.name}): {names}")
        return "\n".join(p)


# === Analysis layer ===

def shortest_call_path(graph, a, b):
    out = defaultdict(list)
    for e in graph.edges:
        if e.kind == "calls":
            sn = graph.nodes.get(e.source)
            tn = graph.nodes.get(e.target)
            if sn and tn:
                out[sn.name].append((tn.name, tn.file, e.line))
    q = deque()
    q.append((a, [{"function": a, "file": "", "line": 0}]))
    vis = {a}
    while q:
        cur, path = q.popleft()
        if cur == b or cur.endswith(f".{b}"):
            return path
        for nn, nf, nl in out.get(cur, []):
            if nn not in vis:
                vis.add(nn)
                q.append((nn, path + [{"function": nn, "file": nf, "line": nl}]))
    return None


def find_hotspots(graph, n=15):
    ind = defaultdict(int)
    outd = defaultdict(int)
    for e in graph.edges:
        if e.kind == "calls":
            tn = graph.nodes.get(e.target)
            sn = graph.nodes.get(e.source)
            if tn:
                ind[tn.name] += 1
            if sn:
                outd[sn.name] += 1
    return {
        "most_called": [
            {"function": k, "callers": v}
            for k, v in sorted(ind.items(), key=lambda x: -x[1])[:n]
        ],
        "most_calling": [
            {"function": k, "callees": v}
            for k, v in sorted(outd.items(), key=lambda x: -x[1])[:n]
        ],
    }


def find_cycles(graph):
    adj = defaultdict(set)
    fmap = {}
    for e in graph.edges:
        if e.kind == "imports":
            sn = graph.nodes.get(e.source)
            tn = graph.nodes.get(e.target)
            if sn and sn.kind == "file":
                fmap[sn.file] = e.source
                tgt = tn.file if tn else e.target.replace("module:", "")
                adj[sn.file].add(tgt)
    idx = 0
    stk = []
    onst = set()
    indices = {}
    low = {}
    cycles = []

    def sc(v):
        nonlocal idx
        indices[v] = low[v] = idx
        idx += 1
        stk.append(v)
        onst.add(v)
        for w in adj.get(v, set()):
            if w not in fmap:
                continue
            if w not in indices:
                sc(w)
                low[v] = min(low[v], low[w])
            elif w in onst:
                low[v] = min(low[v], indices[w])
        if low[v] == indices[v]:
            scc = []
            while True:
                w = stk.pop()
                onst.discard(w)
                scc.append(w)
                if w == v:
                    break
            if len(scc) > 1:
                cycles.append(scc)

    for v in fmap:
        if v not in indices:
            sc(v)
    return cycles


def impact_analysis(graph, func, depth=3):
    called_by = defaultdict(list)
    for e in graph.edges:
        if e.kind == "calls":
            tn = graph.nodes.get(e.target)
            sn = graph.nodes.get(e.source)
            if tn and sn:
                called_by[tn.name].append((sn.name, sn.file, e.line))
    vis = set()
    layers = []
    cur = [(func, "", 0)]
    for d in range(depth + 1):
        if not cur:
            break
        layers.append([{"function": f, "file": ff, "line": ln}
                       for f, ff, ln in cur])
        nxt = []
        for f, _, _ in cur:
            if f in vis:
                continue
            vis.add(f)
            for c, cf, cl in called_by.get(f, []):
                nxt.append((c, cf, cl))
        cur = nxt
    allf = set()
    for layer in layers[1:]:
        for e in layer:
            allf.add(e["file"])
    tests = {f for f in allf
             if "test" in f.lower() or f.endswith("_test.py")}
    return {
        "function": func,
        "depth": depth,
        "affected_functions": sum(len(lyr) for lyr in layers[1:]),
        "test_files_affected": sorted(tests),
        "direct_callers": layers[1] if len(layers) > 1 else [],
    }

def find_dead_code(path="src/"):
    try:
        r = subprocess.run(
            [sys.executable, "-m", "vulture", path,
             "--min-confidence", "60"],
            capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30)
        out = (r.stdout or "").strip()
        results = []
        for line in out.split("\n"):
            m = re.match(r"(.+):(\d+):\s+(.+)", line)
            if m:
                results.append({
                    "file": m.group(1),
                    "line": int(m.group(2)),
                    "message": m.group(3),
                })
        return results
    except Exception as e:
        _audit_log_error("codegraph.find_dead_code", str(e))
        return []

def analyze_complexity(fp):
    try:
        r = subprocess.run(
            [sys.executable, "-m", "radon", "cc", fp, "-s", "-n", "B"],
            capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=10)
        out = (r.stdout or "")
        results = []
        pat = re.compile(
            r'\s+\w\s+(\d+):(\d+)\s+(\S+)\s+-\s+(\w+)\s+\((\d+)\)')
        for line in out.split("\n"):
            m = pat.match(line)
            if m:
                results.append({
                    "line": int(m.group(1)),
                    "col": int(m.group(2)),
                    "name": m.group(3),
                    "rank": m.group(4),
                    "score": int(m.group(5)),
                })
        return results
    except Exception as e:
        _audit_log_error("codegraph.analyze_complexity", str(e))
        return []

def project_complexity(path="src/"):
    allf = []
    for fp in Path(path).rglob("*.py"):
        if "__pycache__" in str(fp):
            continue
        for r in analyze_complexity(str(fp)):
            r["file"] = str(fp)
            allf.append(r)
    by_rank = defaultdict(list)
    for f in allf:
        by_rank[f["rank"]].append(f)
    high = sorted(
        [f for f in allf if f["rank"] in "CDEF"],
        key=lambda x: -x["score"])
    return {
        "total_functions": len(allf),
        "high_complexity_count": len(high),
        "by_rank": {k: len(v) for k, v in sorted(by_rank.items())},
        "top_10_complex": high[:10],
    }


# === Singleton + Hook ===
_graph = None

def get_graph():
    global _graph
    if _graph is None:
        _graph = CodeGraph()
        _graph.build()
    return _graph

def _on_context_build(user_input, ctx_parts):
    g = get_graph()
    ctx = g.context_injection(user_input)
    if ctx:
        ctx_parts.append(ctx)
    # Impact analysis for mentioned functions
    words = set(re.findall(
        r"[a-zA-Z_][a-zA-Z0-9_]{3,}", user_input.lower()))
    for nid, n in g.nodes.items():
        if n.kind == "function" and n.name.lower() in words:
            impact = impact_analysis(g, n.name, depth=2)
            if impact["test_files_affected"]:
                tests_str = ", ".join(
                    impact["test_files_affected"][:3])
                ctx_parts.append(
                    f"[impact] changing {n.name} may affect "
                    f"tests: {tests_str}")
    # Cycle detection
    cycles = find_cycles(g)
    if cycles:
        mentioned = set()
        for nid, n in g.nodes.items():
            if n.kind == "file":
                for w in words:
                    if w in n.file.lower() or w in n.name.lower():
                        mentioned.add(n.file)
        for cycle in cycles[:3]:
            if any(f for f in cycle
                   if any(m in f for m in mentioned)):
                ctx_parts.append(
                    f"[cycle] import cycle detected: "
                    f"{' -> '.join(cycle[:5])}")

RALPH_HOOKS = {"on_context_build": (51, _on_context_build)}

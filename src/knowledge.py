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
import json, hashlib, re
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict
from src.config import STATE_DIR

KG_DIR = STATE_DIR / 'knowledge_graph'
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
        self.edges: list[dict] = []        # {source, target, type, weight, data}
        self._load()

    def _file(self) -> Path:
        return KG_DIR / 'graph.json'

    def _load(self):
        f = self._file()
        if not f.exists():
            return
        try:
            d = json.loads(f.read_text())
            self.nodes = d.get('nodes', {})
            self.edges = d.get('edges', [])
        except Exception:
            pass

    def save(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text(json.dumps({
            'nodes': self.nodes,
            'edges': self.edges,
            'stats': self.stats
        }, indent=2))

    # ═══ Node Management ═══

    def add_node(self, node_type: str, label: str, data: dict = None) -> str:
        """Add a node. Returns node_id."""
        node_id = hashlib.md5(f"{node_type}:{label}".encode()).hexdigest()[:12]

        if node_id in self.nodes:
            # Update existing
            self.nodes[node_id]['label'] = label
            if data:
                self.nodes[node_id]['data'].update(data)
            self.nodes[node_id]['updated'] = datetime.now().isoformat()
            return node_id

        self.nodes[node_id] = {
            'type': node_type,
            'label': label[:200],
            'data': data or {},
            'created': datetime.now().isoformat(),
            'updated': datetime.now().isoformat(),
            'access_count': 0
        }
        self.save()
        return node_id

    def get_node(self, node_id: str) -> dict:
        """Get a node by ID."""
        node = self.nodes.get(node_id)
        if node:
            node['access_count'] += 1
            self.save()
        return node

    def find_nodes(self, node_type: str = None, query: str = None) -> list[dict]:
        """Find nodes by type and/or label query."""
        results = []
        for nid, node in self.nodes.items():
            if node_type and node['type'] != node_type:
                continue
            if query and query.lower() not in node['label'].lower():
                continue
            results.append({'id': nid, **node})
        return sorted(results, key=lambda n: -n.get('access_count', 0))

    # ═══ Edge Management ═══

    def add_edge(self, source: str, target: str, edge_type: str,
                 weight: float = 1.0, data: dict = None) -> str:
        """Add a directed edge between two nodes. Returns edge_id."""
        # Ensure nodes exist
        if source not in self.nodes or target not in self.nodes:
            return ''

        # Check for duplicate
        for e in self.edges:
            if (e['source'] == source and e['target'] == target
                    and e['type'] == edge_type):
                e['weight'] += weight
                e['updated'] = datetime.now().isoformat()
                self.save()
                return e.get('id', '')

        edge_id = hashlib.md5(
            f"{source}→{target}:{edge_type}".encode()
        ).hexdigest()[:12]

        self.edges.append({
            'id': edge_id,
            'source': source,
            'target': target,
            'type': edge_type,
            'weight': weight,
            'data': data or {},
            'created': datetime.now().isoformat(),
            'updated': datetime.now().isoformat()
        })
        self.save()
        return edge_id

    def get_edges(self, source: str = None, target: str = None,
                  edge_type: str = None) -> list[dict]:
        """Query edges with optional filters."""
        results = []
        for e in self.edges:
            if source and e['source'] != source:
                continue
            if target and e['target'] != target:
                continue
            if edge_type and e['type'] != edge_type:
                continue
            results.append(e)
        return sorted(results, key=lambda e: -e.get('weight', 0))

    # ═══ Relationship Queries ═══

    def what_causes(self, error_node_id: str) -> list[dict]:
        """What causes this error?"""
        return self.get_edges(target=error_node_id, edge_type='causes')

    def what_fixes(self, error_node_id: str) -> list[dict]:
        """What fixes this error?"""
        return self.get_edges(source=error_node_id, edge_type='fixes')

    def what_depends_on(self, node_id: str) -> list[dict]:
        """What depends on this node?"""
        return self.get_edges(target=node_id, edge_type='depends_on')

    def what_contains(self, node_id: str) -> list[dict]:
        """What does this node contain?"""
        return self.get_edges(source=node_id, edge_type='contains')

    def related_concepts(self, node_id: str) -> list[dict]:
        """What concepts are related?"""
        outgoing = self.get_edges(source=node_id, edge_type='related_to')
        incoming = self.get_edges(target=node_id, edge_type='related_to')
        return outgoing + incoming

    def traverse(self, start_id: str, max_depth: int = 3) -> dict:
        """BFS traversal from a starting node."""
        visited = set()
        queue = [(start_id, 0)]
        paths = {start_id: {'depth': 0, 'path': [start_id]}}

        while queue:
            current, depth = queue.pop(0)
            if depth >= max_depth:
                continue

            for edge in self.edges:
                if edge['source'] == current and edge['target'] not in visited:
                    visited.add(edge['target'])
                    queue.append((edge['target'], depth + 1))
                    paths[edge['target']] = {
                        'depth': depth + 1,
                        'path': paths[current]['path'] + [edge['target']],
                        'edge_type': edge['type']
                    }

        return {
            'start': start_id,
            'paths': paths,
            'nodes_reached': len(paths)
        }

    # ═══ Learning ═══

    def learn_from_error(self, error_msg: str, root_cause: str,
                         fix: str, affected_files: list[str] = None):
        """Learn a causal chain from an error."""
        # Error node
        err_id = self.add_node('error', error_msg[:200], {
            'root_cause': root_cause[:200],
            'fix': fix[:200],
            'files': affected_files or []
        })

        # Root cause node
        cause_id = self.add_node('concept', root_cause[:200])

        # Fix node
        fix_id = self.add_node('fix', fix[:200])

        # Causal chain: cause → error → fix
        self.add_edge(cause_id, err_id, 'causes', weight=1.0)
        self.add_edge(err_id, fix_id, 'fixes', weight=1.0)

        # Link files to error
        for fp in (affected_files or []):
            file_id = self._ensure_file_node(fp)
            self.add_edge(file_id, err_id, 'triggers', weight=0.5)

    def learn_from_code(self, filepath: str):
        """Learn structure from a code file."""
        path = Path(filepath)
        if not path.exists():
            return

        file_id = self._ensure_file_node(filepath)

        try:
            content = path.read_text(encoding='utf-8')
        except Exception:
            return

        # Extract functions
        funcs = re.findall(r'def\s+(\w+)\s*\(', content)
        for func in funcs:
            func_id = self.add_node('function', func, {'file': filepath})
            self.add_edge(file_id, func_id, 'contains', weight=1.0)

        # Extract classes
        classes = re.findall(r'class\s+(\w+)\s*[:\(]', content)
        for cls in classes:
            cls_id = self.add_node('class', cls, {'file': filepath})
            self.add_edge(file_id, cls_id, 'contains', weight=1.0)

        # Extract imports
        imports = re.findall(r'(?:from\s+(\S+)\s+)?import\s+(.+?)(?:\s+#|$)', content)
        for src, names in imports:
            src_name = src or names.split(',')[0].strip().split(' as ')[0]
            dep_id = self.add_node('dependency', src_name)
            self.add_edge(file_id, dep_id, 'imports', weight=1.0)

    def learn_concept_relation(self, concept_a: str, concept_b: str,
                              relation: str = 'related_to'):
        """Link two concepts."""
        a_id = self.add_node('concept', concept_a)
        b_id = self.add_node('concept', concept_b)
        self.add_edge(a_id, b_id, relation, weight=1.0)

    def _ensure_file_node(self, filepath: str) -> str:
        """Get or create a file node."""
        return self.add_node('file', filepath)

    # ═══ Insights ═══

    def most_connected(self, node_type: str = None, top_n: int = 10) -> list[dict]:
        """Find the most connected nodes (hub detection)."""
        in_degree = defaultdict(int)
        out_degree = defaultdict(int)

        for e in self.edges:
            out_degree[e['source']] += e.get('weight', 1)
            in_degree[e['target']] += e.get('weight', 1)

        scores = {}
        for nid in self.nodes:
            if node_type and self.nodes[nid]['type'] != node_type:
                continue
            scores[nid] = in_degree.get(nid, 0) + out_degree.get(nid, 0)

        sorted_nodes = sorted(scores.items(), key=lambda x: -x[1])[:top_n]
        return [{'id': nid, 'node': self.nodes[nid], 'connections': c}
                for nid, c in sorted_nodes]

    def find_causal_chains(self, start_error: str = None) -> list[list[str]]:
        """Find cause → error → fix chains."""
        chains = []
        visited_nodes = set()

        for e in self.edges:
            if e['type'] == 'causes':
                cause = e['source']
                error = e['target']
                fixes = self.get_edges(source=error, edge_type='fixes')
                for fix_edge in fixes:
                    chain = [cause, error, fix_edge['target']]
                    chain_key = '→'.join(chain)
                    if chain_key not in visited_nodes:
                        visited_nodes.add(chain_key)
                        chains.append(chain)

        return chains

    def suggest_fix(self, error_msg: str) -> str:
        """Suggest a fix for an error based on graph knowledge."""
        # Find similar error nodes
        matches = self.find_nodes('error', error_msg[:80])
        if not matches:
            # Try fuzzy: find any error that shares words
            error_words = set(re.findall(r'\w{3,}', error_msg.lower()))
            for nid, node in self.nodes.items():
                if node['type'] != 'error':
                    continue
                node_words = set(re.findall(r'\w{3,}', node['label'].lower()))
                overlap = len(error_words & node_words)
                if overlap >= 3:
                    matches.append({'id': nid, **node})

        if matches:
            best = matches[0]
            fix_data = best.get('data', {})
            return fix_data.get('fix', f"Known error. Check: {best['label'][:100]}")
        return ''

    def generate_context_prompt(self) -> str:
        """Generate knowledge graph context for system prompt."""
        parts = ['## Knowledge Graph Summary']

        # Top hubs
        hubs = self.most_connected(top_n=5)
        if hubs:
            parts.append('### Key Knowledge Hubs')
            for h in hubs:
                node = h['node']
                parts.append(f"- **{node['label'][:60]}** ({node['type']}, "
                            f"{h['connections']} connections)")

        # Recent causal chains
        chains = self.find_causal_chains()[-5:]
        if chains:
            parts.append('### Causal Chains (cause → error → fix)')
            for chain in chains:
                labels = []
                for nid in chain:
                    node = self.nodes.get(nid, {})
                    labels.append(node.get('label', nid)[:40])
                parts.append(f"- {' → '.join(labels)}")

        if len(parts) == 1:
            return ''
        return '\n'.join(parts)

    @property
    def stats(self) -> dict:
        """Graph statistics."""
        node_types = defaultdict(int)
        for node in self.nodes.values():
            node_types[node['type']] += 1

        edge_types = defaultdict(int)
        for edge in self.edges:
            edge_types[edge['type']] += 1

        return {
            'total_nodes': len(self.nodes),
            'node_types': dict(node_types),
            'total_edges': len(self.edges),
            'edge_types': dict(edge_types),
            'density': round(len(self.edges) / max(len(self.nodes) * (len(self.nodes) - 1), 1), 4)
        }

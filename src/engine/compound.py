"""
compound.py — Knowledge Compounding: Abstraction Layer for KnowledgeGraph.

AGI Stage 1: When 3+ fix/concept/error nodes share keywords, auto-generate
a "principle" node that abstracts the common pattern. Principles then enable
cross-domain transfer — "I've seen this PATTERN before, not just this bug."

Works as mixin-style functions that operate on a KnowledgeGraph instance.
Imported and wired into KnowledgeGraph in knowledge.py.
"""

import re
from datetime import datetime


def compound_knowledge(kg, min_cluster_size: int = 3) -> list[dict]:
    """
    Scan all fix/concept/error nodes, cluster by keyword similarity (Jaccard ≥30%),
    and generate abstract 'principle' nodes when clusters reach threshold.

    Args:
        kg: KnowledgeGraph instance
        min_cluster_size: minimum nodes in a cluster to trigger principle creation

    Returns:
        list of newly created/updated principles
    """
    newly_created = []

    # ── 1. Collect candidate nodes with keywords ──
    candidates = []
    for nid, node in kg.nodes.items():
        if node["type"] in ("fix", "concept", "error"):
            text = node["label"] + " "
            for v in node.get("data", {}).values():
                if isinstance(v, str):
                    text += v + " "
            keywords = set(re.findall(r"[a-zA-Z_]\w{2,}", text.lower()))
            if len(keywords) >= 3:
                candidates.append((nid, node, keywords))

    if len(candidates) < min_cluster_size:
        return []

    # ── 2. Cluster by Jaccard similarity (>30%) ──
    clusters = _cluster_by_jaccard(candidates, min_cluster_size)

    # ── 3. Generate principle for each cluster ──
    for cluster in clusters:
        result = _create_or_update_principle(kg, cluster)
        if result:
            newly_created.append(result)

    kg.save()
    # Also trigger a compound on save so edge types are registered
    kg.compound_knowledge = lambda mc=3: compound_knowledge(kg, mc)
    return newly_created


def _cluster_by_jaccard(
    candidates: list[tuple], min_size: int
) -> list[list[tuple]]:
    """Cluster candidates by Jaccard similarity ≥ 0.30."""
    clusters = []
    assigned: set[str] = set()

    for i, (nid_i, node_i, kw_i) in enumerate(candidates):
        if nid_i in assigned:
            continue
        cluster = [(nid_i, node_i, kw_i)]
        assigned.add(nid_i)
        for j, (nid_j, node_j, kw_j) in enumerate(candidates):
            if nid_j in assigned or i == j:
                continue
            intersection = len(kw_i & kw_j)
            union = len(kw_i | kw_j)
            similarity = intersection / max(1, union)
            if similarity >= 0.30:
                cluster.append((nid_j, node_j, kw_j))
                assigned.add(nid_j)
        if len(cluster) >= min_size:
            clusters.append(cluster)

    return clusters


def _create_or_update_principle(kg, cluster: list[tuple]) -> dict | None:
    """Create or update a principle from a cluster. Returns info dict or None."""
    # Find common keywords across cluster
    all_kw = [kw for _, _, kw in cluster]
    common_kw = all_kw[0].copy()
    for kw_set in all_kw[1:]:
        common_kw &= kw_set

    labels = [node["label"] for _, node, _ in cluster]
    sorted_kw = sorted(common_kw, key=lambda w: -sum(1 for lb in labels if w in lb.lower()))
    top_words = sorted_kw[:5]

    principle_label = _generate_principle_label(cluster, top_words)

    existing_pid = _find_similar_principle(kg, principle_label)
    if existing_pid:
        pid = existing_pid
        kg.nodes[pid]["data"]["evidence_count"] = (
            kg.nodes[pid]["data"].get("evidence_count", 0) + len(cluster)
        )
        kg.nodes[pid]["data"]["last_compounded"] = datetime.now().isoformat()
        kg.nodes[pid]["updated"] = datetime.now().isoformat()
        return {
            "principle_id": pid,
            "label": principle_label,
            "evidence_count": len(cluster),
            "confidence": round(len(cluster) / (len(cluster) + 2), 2),
            "is_new": False,
        }

    pid = kg.add_node(
        "principle",
        principle_label,
        {
            "evidence_count": len(cluster),
            "source_labels": labels[:10],
            "confidence": round(len(cluster) / (len(cluster) + 2), 2),
            "first_compounded": datetime.now().isoformat(),
            "last_compounded": datetime.now().isoformat(),
            "common_keywords": top_words,
        },
    )

    # Create ABSTRACTS_FROM edges: principle → each evidence node
    for nid, node, _ in cluster:
        if nid != pid:
            kg.add_edge(pid, nid, "ABSTRACTS_FROM", weight=0.5)

    # Link principle to related concepts
    for nid, node, _ in cluster:
        if node["type"] == "concept":
            kg.add_edge(nid, pid, "related_to", weight=0.3)

    return {
        "principle_id": pid,
        "label": principle_label,
        "evidence_count": len(cluster),
        "confidence": round(len(cluster) / (len(cluster) + 2), 2),
        "is_new": True,
    }


def _generate_principle_label(cluster: list[tuple], top_words: list[str]) -> str:
    """Generate a human-readable principle label from a cluster."""
    labels = [node["label"] for _, node, _ in cluster]

    # Pattern-based label generation
    if any("encoding" in w for w in top_words) and any(
        "subprocess" in lb.lower() for lb in labels
    ):
        return "All I/O operations must explicitly specify encoding (UTF-8)"
    if any("except" in w for w in top_words) and any(
        "pass" in lb.lower() for lb in labels
    ):
        return "Never use bare except:pass — always handle errors explicitly"
    if any("none" in w for w in top_words) and any(
        "attribute" in lb.lower() for lb in labels
    ):
        return "Always guard against None before attribute access"
    if any("import" in w for w in top_words) and any(
        "path" in lb.lower() for lb in labels
    ):
        return "Resolve import paths explicitly — don't assume sys.path"
    if any("windows" in w for w in top_words) or (
        any("path" in w for w in top_words)
        and any("colon" in lb.lower() or "\\\\" in lb for lb in labels)
    ):
        return "Use pathlib.Path for cross-platform path handling"
    if any("atomic" in w for w in top_words) or (
        any("write" in w for w in top_words)
        and any("file" in lb.lower() for lb in labels)
    ):
        return "File writes should be atomic (write temp + replace)"

    # Generic fallback
    phrase = " → ".join(top_words[:3])
    domain_hint = (
        "I/O"
        if any("file" in lb.lower() or "io" in lb.lower() for lb in labels)
        else "Code"
        if any("syntax" in lb.lower() or "import" in lb.lower() for lb in labels)
        else "System"
    )
    return f"[{domain_hint}] Always handle: {phrase}"


def _find_similar_principle(kg, label: str) -> str:
    """Find an existing principle node with a similar label. Returns node_id or ''."""
    label_words = set(re.findall(r"\w{3,}", label.lower()))
    for nid, node in kg.nodes.items():
        if node["type"] != "principle":
            continue
        node_words = set(re.findall(r"\w{3,}", node["label"].lower()))
        overlap = len(label_words & node_words)
        if overlap >= 4:
            return nid
    return ""


def apply_principle(kg, problem: str) -> list[dict]:
    """
    Given a new problem, find relevant abstract principles and derive
    concrete fix suggestions from the evidence nodes underneath.

    Returns ranked suggestions: {principle, confidence, concrete_fixes, evidence}.
    """
    problem_words = set(re.findall(r"\w{3,}", problem.lower()))
    if not problem_words:
        return []

    results = []
    for nid, node in kg.nodes.items():
        if node["type"] != "principle":
            continue

        principle_words = set(re.findall(r"\w{3,}", node["label"].lower()))
        data = node.get("data", {})
        for kw in data.get("common_keywords", []):
            principle_words.add(kw.lower())

        overlap = len(problem_words & principle_words)
        if overlap == 0:
            continue

        # Find concrete fix nodes linked by ABSTRACTS_FROM
        evidence_edges = kg.get_edges(source=nid, edge_type="ABSTRACTS_FROM")
        concrete_fixes = []
        for ee in evidence_edges[:5]:
            target_node = kg.nodes.get(ee["target"], {})
            if target_node.get("type") in ("fix", "concept"):
                concrete_fixes.append({
                    "node_id": ee["target"],
                    "label": target_node.get("label", "")[:150],
                    "type": target_node.get("type", ""),
                    "fix": target_node.get("data", {}).get("fix", ""),
                })

        confidence_raw = data.get("confidence", 0.5)
        adjusted_confidence = min(
            0.95,
            confidence_raw * (overlap / max(1, len(principle_words) * 0.5)),
        )

        results.append({
            "principle_id": nid,
            "principle": node["label"][:200],
            "confidence": round(adjusted_confidence, 2),
            "evidence_count": data.get("evidence_count", 0),
            "concrete_fixes": concrete_fixes,
            "matched_keywords": sorted(problem_words & principle_words)[:10],
        })

    return sorted(results, key=lambda r: -r["confidence"])[:5]


def render_principles(kg) -> str:
    """Render all abstract principles as a readable report."""
    principles = []
    for nid, node in kg.nodes.items():
        if node["type"] != "principle":
            continue
        evidence_edges = kg.get_edges(source=nid, edge_type="ABSTRACTS_FROM")
        principles.append({
            "id": nid,
            "label": node["label"],
            "confidence": node.get("data", {}).get("confidence", 0),
            "evidence_count": len(evidence_edges),
            "compounded": node.get("data", {}).get("last_compounded", "")[:19],
        })

    if not principles:
        return "  No principles yet. Need 3+ related fixes to compound."

    principles.sort(key=lambda p: -p["confidence"])

    lines = [
        "  ABSTRACT PRINCIPLES (Knowledge Compounding)",
        "  " + "=" * 55,
    ]
    for i, p in enumerate(principles[:20]):
        conf_bar = "#" * int(p["confidence"] * 15)
        conf_bar += "." * (15 - len(conf_bar))
        lines.append(
            f"  {i+1:>2}. [{conf_bar}] {p['confidence']:.0%} | "
            f"{p['evidence_count']} evidence | {p['label'][:80]}"
        )
    avg_conf = sum(p["confidence"] for p in principles) / max(1, len(principles))
    lines.append(
        f"  ── {len(principles)} principles total | "
        f"Average confidence: {avg_conf:.0%}"
    )
    return "\n".join(lines)


def auto_compound_if_ready(kg) -> list[dict]:
    """
    Lightweight check: should we compound now?
    Compounds if there are >=3 unlinked fix/concept nodes.
    """
    linked_nodes: set[str] = set()
    for e in kg.edges:
        if e["type"] == "ABSTRACTS_FROM":
            linked_nodes.add(e["target"])

    unlinked = 0
    for nid, node in kg.nodes.items():
        if node["type"] in ("fix", "concept") and nid not in linked_nodes:
            unlinked += 1

    if unlinked >= 3:
        return compound_knowledge(kg, min_cluster_size=3)
    return []

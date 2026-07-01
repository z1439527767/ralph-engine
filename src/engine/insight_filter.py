"""Quality gate for EmergentInsight — filters noise before blackboard dispatch.

Noise sources detected in production:
  - Path components in error node labels (e.g., "OneDrive" in file paths)
  - Graph artifacts (file-type nodes appear as "bottlenecks")
  - Generic programming terms that appear everywhere
  - Pattern convergence where edge labels are file paths
"""

import re as _re

# Keywords that should NOT generate cross-module error insights.
# These are path components, generic programming terms, and graph artifacts
# detected by the Knowledge Graph but not actionable as "error patterns."
_NOISE_KEYWORDS: set[str] = {
    # Path components (False positives from file paths in error nodes)
    "onedrive", "desktop", "users", "engine",
    # Generic programming terms (appear everywhere, never actionable)
    "python", "error", "command", "failed", "line", "file",
    "most", "recent", "call", "last", "traceback", "module",
    "attribute", "object", "type", "none", "true", "false",
    "code", "name", "data", "text", "path", "node", "edge",
    "import", "class", "self", "main", "test", "init",
    # v2 — production noise (2026-06-30 batch, 26 false insights)
    "syntax", "invalid", "cannot", "have", "read", "placeholder",
    "recorded", "value", "instance", "result", "index",
    # v3 — project module names extracted from file paths (structural, not errors)
    "knowledge", "brain", "core", "repair", "friction", "gates",
    "compliance", "evolution", "blackboard", "insight", "filter",
    "config", "planner", "graph", "bones", "enforce", "learn",
    "memory", "watch", "review", "guard", "build", "plan",
    "code_repair", "codegraph", "task_planner", "safe_read",
    "emergent_insight", "insight_filter",
}

# Username/identifier patterns that are path components, not error keywords.
# Matches: z1439, user123, cp1252, py311, abc123, 3dfx
_USERNAME_RE: _re.Pattern = _re.compile(
    r"^[a-z]+\d+[a-z]*\d*$"   # z1439, py311, cp1252
    r"|^\d+[a-z]+\d*$"         # 3dfx, 2to3
    r"|^[a-z]{1,3}\d{4,}$"     # py31011, utf8
)


def is_actionable_insight(ins: dict) -> bool:
    """Filter out noise insights before blackboard dispatch.

    Returns False for insights that are graph artifacts, path components,
    or other non-actionable patterns. These crowd the blackboard and
    create decision fatigue without producing useful actions.
    """
    ins_type = ins.get("type", "")
    msg = ins.get("msg", "")

    # 1. Cross-module error: skip if keyword is a noise word
    if ins_type == "cross_module_error":
        keyword = ins.get("keyword", "").lower()
        if keyword in _NOISE_KEYWORDS:
            return False
        # Skip usernames and alphanumeric IDs (z1439, cp1252, py311)
        if keyword and _USERNAME_RE.match(keyword):
            return False
        # Skip if keyword looks like a path component
        # (starts with uppercase, short — e.g., "OneDrive", "Desktop")
        if keyword and keyword[0].isupper() and len(keyword) <= 12:
            return False
        # Skip keywords that are 3 chars or fewer (too generic)
        if len(keyword) <= 3:
            return False

    # 2. Bottleneck: skip if node type is file/directory (naturally connected)
    if ins_type == "bottleneck":
        # Node type is embedded in msg as "(file)" or "(directory)"
        if "(file)" in msg or "(directory)" in msg:
            return False
        # Also skip if connection count is extreme (graph hub, not code issue)
        if ins.get("connections", 0) > 5000:
            return False
        # Skip bottlenecks with >1000 connections unless severity is high
        if ins.get("connections", 0) > 1000 and ins.get("severity") != "high":
            return False

    # 3. Pattern convergence: skip if edge label contains file paths
    if ins_type == "pattern_convergence":
        if "→" in msg:
            parts = msg.split("→")
            if any("\\" in p or "/" in p for p in parts):
                # Edge labels are file paths → graph artifact
                return False

    return True

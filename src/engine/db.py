"""
db.py — SQLite persistence for Ralph.

One shared database at ~/.ralph/ralph.db with tables:
  graph_nodes    — codegraph nodes
  graph_edges    — codegraph edges
  oracle_errors  — ErrorOracle pattern history
  decisions      — DecisionArchive entries
  session_log    — session-level events

Queryable via SQL. Survives sessions. Indexed for speed.
"""
import hashlib
import json
import sqlite3
from datetime import datetime

from src.engine.config import STATE_DIR

DB_PATH = STATE_DIR / "ralph.db"

# ═══ Schema ═══

SCHEMA = """
CREATE TABLE IF NOT EXISTS graph_nodes (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS graph_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    kind TEXT NOT NULL,
    line INTEGER DEFAULT 0,
    FOREIGN KEY (source) REFERENCES graph_nodes(id),
    FOREIGN KEY (target) REFERENCES graph_nodes(id)
);

CREATE INDEX IF NOT EXISTS idx_edges_source ON graph_edges(source);
CREATE INDEX IF NOT EXISTS idx_edges_target ON graph_edges(target);
CREATE INDEX IF NOT EXISTS idx_edges_kind ON graph_edges(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_file ON graph_nodes(file);
CREATE INDEX IF NOT EXISTS idx_nodes_name ON graph_nodes(name);

CREATE TABLE IF NOT EXISTS oracle_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tool TEXT NOT NULL,
    signature TEXT NOT NULL,
    error_msg TEXT,
    fix TEXT,
    count INTEGER DEFAULT 1,
    first_seen TEXT DEFAULT (datetime('now')),
    last_seen TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_oracle_sig ON oracle_errors(signature);
CREATE INDEX IF NOT EXISTS idx_oracle_tool ON oracle_errors(tool);

CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    chosen TEXT,
    alternatives TEXT,
    context TEXT,
    rationale TEXT,
    domain TEXT,
    outcome TEXT,
    confidence REAL DEFAULT 0.5,
    ts TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_decisions_domain ON decisions(domain);

CREATE TABLE IF NOT EXISTS session_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT DEFAULT (datetime('now')),
    event TEXT NOT NULL,
    detail TEXT,
    severity TEXT DEFAULT 'info'
);
CREATE INDEX IF NOT EXISTS idx_session_ts ON session_log(ts);
"""


def get_db() -> sqlite3.Connection:
    """Get a connection to the shared database. Creates schema if needed."""
    db = sqlite3.connect(str(DB_PATH))
    db.executescript(SCHEMA)
    db.commit()
    return db


# ═══ Graph persistence ═══

def save_graph_nodes(nodes: dict):
    """Save codegraph nodes to SQL."""
    db = get_db()
    db.executemany(
        "INSERT OR REPLACE INTO graph_nodes (id, kind, name, file, line) VALUES (?,?,?,?,?)",
        [(n.id, n.kind, n.name, n.file, n.line) for n in nodes.values()]
    )
    db.commit()

def save_graph_edges(edges: list):
    """Save codegraph edges to SQL."""
    db = get_db()
    db.execute("DELETE FROM graph_edges")  # Full refresh
    db.executemany(
        "INSERT INTO graph_edges (source, target, kind, line) VALUES (?,?,?,?)",
        [(e.source, e.target, e.kind, e.line) for e in edges]
    )
    db.commit()

def query_callers(func_name: str) -> list:
    """SQL query: who calls this function?"""
    db = get_db()
    cur = db.execute("""
        SELECT gn_source.name, gn_source.file, ge.line
        FROM graph_edges ge
        JOIN graph_nodes gn_source ON ge.source = gn_source.id
        JOIN graph_nodes gn_target ON ge.target = gn_target.id
        WHERE ge.kind = 'calls'
          AND (gn_target.name = ? OR gn_target.name LIKE ?)
        ORDER BY gn_source.file
    """, (func_name, f"%.{func_name}"))
    return [{"caller": r[0], "file": r[1], "line": r[2]} for r in cur.fetchall()]

def query_hotspots(top_n: int = 10) -> list:
    """SQL query: most-called functions."""
    db = get_db()
    cur = db.execute("""
        SELECT gn.name, gn.file, COUNT(*) as call_count
        FROM graph_edges ge
        JOIN graph_nodes gn ON ge.target = gn.id
        WHERE ge.kind = 'calls'
        GROUP BY ge.target
        ORDER BY call_count DESC
        LIMIT ?
    """, (top_n,))
    return [{"function": r[0], "file": r[1], "callers": r[2]} for r in cur.fetchall()]

def query_files_importing(module_name: str) -> list:
    """SQL query: which files import a given module?"""
    db = get_db()
    cur = db.execute("""
        SELECT DISTINCT gn.file
        FROM graph_edges ge
        JOIN graph_nodes gn ON ge.source = gn.id
        WHERE ge.kind = 'imports'
          AND ge.target LIKE ?
        ORDER BY gn.file
    """, (f"%{module_name}%",))
    return [r[0] for r in cur.fetchall()]

def query_graph_stats() -> dict:
    """SQL: aggregated graph statistics."""
    db = get_db()
    nodes = db.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
    edges = db.execute("SELECT COUNT(*) FROM graph_edges").fetchone()[0]
    functions = db.execute("SELECT COUNT(*) FROM graph_nodes WHERE kind='function'").fetchone()[0]
    classes = db.execute("SELECT COUNT(*) FROM graph_nodes WHERE kind='class'").fetchone()[0]
    calls = db.execute("SELECT COUNT(*) FROM graph_edges WHERE kind='calls'").fetchone()[0]
    imports = db.execute("SELECT COUNT(*) FROM graph_edges WHERE kind='imports'").fetchone()[0]
    return {"nodes": nodes, "edges": edges, "functions": functions,
            "classes": classes, "calls": calls, "imports": imports}


# ═══ Oracle persistence ═══

def save_oracle_error(tool: str, signature: str, error_msg: str, fix: str = ""):
    """Record or update an error pattern."""
    db = get_db()
    cur = db.execute(
        "SELECT id, count FROM oracle_errors WHERE signature = ?",
        (signature,)
    )
    row = cur.fetchone()
    if row:
        db.execute(
            "UPDATE oracle_errors SET count=?, last_seen=datetime('now'), error_msg=? WHERE id=?",
            (row[1] + 1, error_msg[:500], row[0])
        )
    else:
        db.execute(
            "INSERT INTO oracle_errors (tool, signature, error_msg, fix) VALUES (?,?,?,?)",
            (tool, signature, error_msg[:500], fix[:500])
        )
    db.commit()

def query_oracle(tool: str, signature: str) -> dict | None:
    """Check if this pattern failed before."""
    db = get_db()
    cur = db.execute(
        "SELECT tool, error_msg, fix, count FROM oracle_errors WHERE signature = ?",
        (signature,)
    )
    row = cur.fetchone()
    if row:
        return {"tool": row[0], "error": row[1], "fix": row[2], "count": row[3]}
    return None

def query_oracle_recent(limit: int = 10) -> list:
    """Recent errors with count >= 2."""
    db = get_db()
    cur = db.execute(
        "SELECT tool, signature, error_msg, fix, count FROM oracle_errors "
        "WHERE count >= 2 ORDER BY last_seen DESC LIMIT ?",
        (limit,)
    )
    return [{"tool": r[0], "sig": r[1], "error": r[2], "fix": r[3], "count": r[4]}
            for r in cur.fetchall()]


# ═══ Decision persistence ═══

def save_decision(chosen: str, alternatives: list | None = None, context: str = "",
                  rationale: str = "", domain: str = "general", confidence: float = 0.5):
    """Record a non-trivial decision."""
    did = hashlib.md5(f"{chosen}:{datetime.now().isoformat()}".encode()).hexdigest()[:12]
    db = get_db()
    db.execute(
        "INSERT OR REPLACE INTO decisions (id, chosen, alternatives, context, rationale, domain, confidence) "
        "VALUES (?,?,?,?,?,?,?)",
        (did, chosen, json.dumps(alternatives or []), context, rationale, domain, confidence)
    )
    db.commit()
    return did

def update_decision_outcome(did: str, outcome: str):
    """Record the outcome of a past decision."""
    db = get_db()
    db.execute("UPDATE decisions SET outcome = ? WHERE id = ?", (outcome, did))
    db.commit()

def query_decisions(domain: str | None = None, limit: int = 10) -> list:
    """Query past decisions, optionally filtered by domain."""
    db = get_db()
    if domain:
        cur = db.execute(
            "SELECT id, chosen, context, rationale, outcome, domain, ts FROM decisions "
            "WHERE domain = ? ORDER BY ts DESC LIMIT ?",
            (domain, limit)
        )
    else:
        cur = db.execute(
            "SELECT id, chosen, context, rationale, outcome, domain, ts FROM decisions "
            "ORDER BY ts DESC LIMIT ?", (limit,)
        )
    return [{"id": r[0], "chosen": r[1], "context": r[2], "rationale": r[3],
             "outcome": r[4], "domain": r[5], "ts": r[6]} for r in cur.fetchall()]


# ═══ Session log ═══

def log_event(event: str, detail: str = "", severity: str = "info"):
    """Log a session event."""
    db = get_db()
    db.execute(
        "INSERT INTO session_log (event, detail, severity) VALUES (?,?,?)",
        (event, detail[:500], severity)
    )
    db.commit()

def query_recent_events(limit: int = 20) -> list:
    """Most recent session events."""
    db = get_db()
    cur = db.execute(
        "SELECT ts, event, detail, severity FROM session_log ORDER BY ts DESC LIMIT ?",
        (limit,)
    )
    return [{"ts": r[0], "event": r[1], "detail": r[2], "severity": r[3]}
            for r in cur.fetchall()]

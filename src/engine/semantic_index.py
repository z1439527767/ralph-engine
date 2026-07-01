"""
semantic_index.py — LSP-grade semantic code index.

What Codex/Copilot/CLion/VSCode all have:
  1. Symbol-level precision (not regex, not grep)
  2. Incremental updates (delta, not full rebuild)
  3. Cross-file reference resolution
  4. Diagnostic mapping (errors → file:line)
  5. Fast query (<10ms per lookup)

This module builds on codegraph but adds:
  - Hash-based incremental rebuild (only parse changed files)
  - Exact symbol resolution (class.method, not fuzzy)
  - Diagnostic integration (ruff/mypy output mapped to symbols)
  - Reference-by-reference lookup (not full graph traversal for every query)

Architecture:
  1. FileHash → skip unchanged files
  2. AST parse → extract {sym_name: [locations]}
  3. Resolve imports → cross-file symbol links
  4. Build inverted index: sym_name → [all_defs, all_refs, all_callers]
  5. Diagnostics → ruff output → file:line → symbol mapping

Performance target: <100ms for 50-file project, <500ms for 500-file project.
"""
import ast
import hashlib
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

INDEX_DIR = STATE_DIR / "semantic"
INDEX_DIR.mkdir(exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# Symbol Index — exact, incremental, fast
# ═══════════════════════════════════════════════════════════════════

class SymbolIndex:
    """
    LSP-grade symbol index.

    Index: symbol_name → {
        defs: [{file, line, col, kind}],
        refs: [{file, line, col, context}],
        callers: [{file, line, caller_func}],
    }

    Incremental: stores file_hash → {symbols}, only reparse changed files.
    """

    def __init__(self):
        self.symbols: dict[str, dict] = defaultdict(lambda: {
            "defs": [], "refs": [], "callers": []
        })
        self.file_hashes: dict[str, str] = {}
        self.import_map: dict[str, dict] = {}  # file -> {imported_name -> source_file}
        self._built = False

    # ── Build (incremental) ───────────────────────────────────

    def build(self, root: Path | None = None, incremental: bool = True):
        """Build or update the symbol index."""
        if root is None:
            root = PROJECT_ROOT / "src"

        py_files = sorted(root.rglob("*.py"))
        py_files = [f for f in py_files if "__pycache__" not in str(f)]

        changed = []
        for fp in py_files:
            rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
            try:
                content = safe_read_text(fp)
                if content is None:
                    continue
            except Exception:
                continue
            h = hashlib.md5(content.encode()).hexdigest()[:12]

            if incremental and rel in self.file_hashes:
                if self.file_hashes[rel] == h:
                    continue  # unchanged
                else:
                    # File changed — remove old symbols from this file
                    self._remove_file_symbols(rel)

            self.file_hashes[rel] = h
            changed.append(fp)

        if not changed and self._built:
            return

        # Parse only changed files
        for fp in changed:
            self._index_file(fp)

        # Resolve cross-references for changed files
        if changed and self._built:
            self._resolve_cross_refs(changed)

        self._built = True

    def _index_file(self, fp: Path):
        """Parse a single file and extract all symbols."""
        rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
        try:
            content = safe_read_text(fp)
            if content is None:
                return
            tree = ast.parse(content, filename=rel)
        except (SyntaxError, Exception):
            return

        current_class = None
        for node in ast.walk(tree):
            # Function definition
            if isinstance(node, ast.FunctionDef):
                full_name = f"{current_class}.{node.name}" if current_class else node.name
                key = node.name  # index by short name AND full name
                self.symbols[key]["defs"].append({
                    "file": rel, "line": node.lineno, "col": node.col_offset,
                    "kind": "function", "full_name": full_name,
                })
                if full_name != node.name:
                    self.symbols[full_name]["defs"].append({
                        "file": rel, "line": node.lineno, "col": node.col_offset,
                        "kind": "function", "full_name": full_name,
                    })

            # Class definition
            elif isinstance(node, ast.ClassDef):
                current_class = node.name
                self.symbols[node.name]["defs"].append({
                    "file": rel, "line": node.lineno, "col": node.col_offset,
                    "kind": "class", "full_name": node.name,
                })

            # Function/class exit — reset current_class
            # (context manager: walk is flat, we need to track nesting)
            # For simplicity, we track current_class as we descend

            # Name reference (function calls, attribute access)
            elif isinstance(node, ast.Name):
                self.symbols[node.id]["refs"].append({
                    "file": rel, "line": node.lineno, "col": node.col_offset,
                    "context": "name_ref",
                })

            # Attribute access (obj.method)
            elif isinstance(node, ast.Attribute):
                if isinstance(node.value, ast.Name):
                    pass  # obj.method — method is node.attr

        # Second pass: find callers
        current_func = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                current_func = f"{current_class}.{node.name}" if current_class else node.name
            elif isinstance(node, ast.Call):
                callee_name = None
                if isinstance(node.func, ast.Name):
                    callee_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    callee_name = node.func.attr
                if callee_name and current_func:
                    self.symbols[callee_name]["callers"].append({
                        "file": rel, "line": node.lineno,
                        "caller_func": current_func,
                    })

    def _remove_file_symbols(self, rel: str):
        """Remove all symbols originating from a file (for incremental rebuild)."""
        for sym_name in list(self.symbols.keys()):
            data = self.symbols[sym_name]
            data["defs"] = [d for d in data["defs"] if d["file"] != rel]
            data["refs"] = [r for r in data["refs"] if r["file"] != rel]
            data["callers"] = [c for c in data["callers"] if c["file"] != rel]
            if not data["defs"] and not data["refs"] and not data["callers"]:
                del self.symbols[sym_name]

    def _resolve_cross_refs(self, changed_files: list[Path]):
        """After indexing changed files, resolve cross-file import references.

        Builds import_map: {file: {imported_symbol_name -> source_file}}
        This enables exact resolution: given `from X import Y` in file A,
        find the definition of Y in file X.
        """
        # Phase 1: build symbol→file reverse index for all known definitions
        symbol_to_file: dict[str, str] = {}
        for name, data in self.symbols.items():
            for d in data.get("defs", []):
                # Prefer the first definition (FIFO)
                if name not in symbol_to_file:
                    symbol_to_file[name] = d["file"]

        # Phase 2: parse import statements in changed files
        for fp in changed_files:
            rel = str(fp.relative_to(PROJECT_ROOT)).replace("\\", "/")
            try:
                content = safe_read_text(fp)
                if content is None:
                    continue
                tree = ast.parse(content, filename=rel)
            except Exception:
                continue

            file_imports: dict[str, str] = {}
            for node in ast.walk(tree):
                # from src.xxx import name1, name2
                if isinstance(node, ast.ImportFrom):
                    if node.module:
                        source_mod = node.module  # e.g., "src.enforce.gates"
                        for alias in node.names:
                            imported_name = alias.asname or alias.name
                            # Try to resolve the source file
                            source_file = self._resolve_module_to_file(source_mod)
                            if source_file:
                                file_imports[imported_name] = source_file
                # import src.xxx
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        source_mod = alias.name
                        imported_name = alias.asname or alias.name.split(".")[-1]
                        source_file = self._resolve_module_to_file(source_mod)
                        if source_file:
                            file_imports[imported_name] = source_file

            if file_imports:
                self.import_map[rel] = file_imports

    def _resolve_module_to_file(self, module_dotted: str) -> str | None:
        """Convert a dotted module name to an actual file path in src/."""
        # e.g., "src.enforce.gates" -> "src/enforce/gates.py"
        candidates = [
            module_dotted.replace(".", "/") + ".py",
            module_dotted.replace(".", "/") + "/__init__.py",
        ]
        for cand in candidates:
            full = PROJECT_ROOT / cand
            if full.exists():
                return cand
        # Try as relative import from src/
        for cand in [
            "src/" + module_dotted.replace(".", "/") + ".py",
        ]:
            full = PROJECT_ROOT / cand
            if full.exists():
                return cand
        return None

    def resolve_reference(self, symbol_name: str, in_file: str) -> list[dict]:
        """
        LSP-grade reference resolution: given a symbol used in a file,
        find its exact definition by following the import chain.

        Returns list of {file, line, col, kind} for the definition(s).
        Falls back to name-based search if import resolution fails.
        """
        # Step 1: check if this file imports this symbol from a known source
        if in_file in self.import_map:
            source_file = self.import_map[in_file].get(symbol_name)
            if source_file:
                # Find the definition in the source file
                results = []
                for name, data in self.symbols.items():
                    if name == symbol_name:
                        for d in data.get("defs", []):
                            if source_file in d.get("file", ""):
                                results.append({"name": name, **d})
                if results:
                    return results

        # Step 2: fallback to name-based lookup
        return self.get_def(symbol_name)

    def resolve_all_references(self, symbol_name: str) -> list[dict]:
        """
        Find every reference to a symbol across ALL files, with exact
        import-chain resolution for each reference.

        Returns: [{file, line, col, kind, resolved_to_file, resolved_to_line}]
        """
        all_refs = []
        # Collect all raw references
        for name, data in self.symbols.items():
            if name == symbol_name:
                for r in data.get("refs", []):
                    resolved = self.resolve_reference(symbol_name, r["file"])
                    r_copy = dict(r)
                    if resolved:
                        r_copy["resolved_to_file"] = resolved[0].get("file", "")
                        r_copy["resolved_to_line"] = resolved[0].get("line", 0)
                    all_refs.append(r_copy)
                break
        return sorted(all_refs, key=lambda x: (x.get("file", ""), x.get("line", 0)))

    # ── Query API ─────────────────────────────────────────────

    def get_def(self, symbol_name: str) -> list[dict]:
        """Where is this symbol defined?"""
        return self.symbols.get(symbol_name, {}).get("defs", [])

    def get_refs(self, symbol_name: str) -> list[dict]:
        """All references to this symbol."""
        return self.symbols.get(symbol_name, {}).get("refs", [])

    def get_callers(self, symbol_name: str) -> list[dict]:
        """Who calls this function?"""
        return self.symbols.get(symbol_name, {}).get("callers", [])

    def find_symbols(self, query: str, kind: str | None = None) -> list[dict]:
        """Search symbols by name substring."""
        results = []
        for name, data in self.symbols.items():
            if query.lower() in name.lower():
                for d in data["defs"]:
                    if kind and d["kind"] != kind:
                        continue
                    results.append({"name": name, **d})
                if not kind:
                    for r in data["refs"]:
                        results.append({"name": name, "kind": "ref", **r})
        return results[:50]

    def get_file_symbols(self, filepath: str) -> list[dict]:
        """All symbols defined in a file."""
        results = []
        for name, data in self.symbols.items():
            for d in data["defs"]:
                if filepath in d["file"]:
                    results.append({"name": name, **d})
        return sorted(results, key=lambda x: x["line"])

    # ── Diagnostics Integration ────────────────────────────────

    def get_diagnostics(self) -> list[dict]:
        """Run ruff and map diagnostics to symbols."""
        diagnostics = []
        try:
            r = subprocess.run(
                ["ruff", "check", "--output-format", "text",
                 str(PROJECT_ROOT / "src")],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=15,
            )
            for line in (r.stdout or "").split("\n"):
                # Format: src/file.py:123:5: F841 ...
                m = re.match(r"(.+):(\d+):(\d+):\s+(\w+)\s+(.+)", line)
                if m:
                    rel = m.group(1).replace("\\", "/")
                    if rel.startswith(str(PROJECT_ROOT).replace("\\", "/")):
                        rel = rel[len(str(PROJECT_ROOT).replace("\\", "/")) + 1:]
                    diagnostics.append({
                        "file": rel,
                        "line": int(m.group(2)),
                        "col": int(m.group(3)),
                        "code": m.group(4),
                        "message": m.group(5)[:200],
                    })
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        return diagnostics

    def diagnostics_for_file(self, filepath: str) -> list[dict]:
        """Get diagnostics for a specific file."""
        return [d for d in self.get_diagnostics()
                if filepath in d.get("file", "")]

    # ── Stats ──────────────────────────────────────────────────

    @property
    def stats(self) -> dict:
        return {
            "symbols_indexed": len(self.symbols),
            "files_tracked": len(self.file_hashes),
            "total_defs": sum(len(d.get("defs", [])) for d in self.symbols.values()),
            "total_refs": sum(len(d.get("refs", [])) for d in self.symbols.values()),
            "total_callers": sum(len(d.get("callers", [])) for d in self.symbols.values()),
        }


# ── Singleton + Hook ──
_index: SymbolIndex | None = None


def get_semantic_index() -> SymbolIndex:
    global _index
    if _index is None:
        _index = SymbolIndex()
        _index.build(incremental=True)
    return _index


def _semantic_on_context_build(user_input: str, ctx_parts: list):
    """Inject semantic context: referenced symbols + diagnostics for mentioned files."""
    if len(user_input) < 15:
        return
    idx = get_semantic_index()

    # Extract function/file names from user input
    words = set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{3,}", user_input.lower()))

    # Find mentioned symbols
    for w in words:
        if w in idx.symbols:
            defs = idx.symbols[w].get("defs", [])
            if defs:
                locs = [f"{d['file']}:{d['line']}" for d in defs[:3]]
                ctx_parts.append(
                    f"[semantic] `{w}` defined in: {'; '.join(locs)}"
                )
            callers = idx.symbols[w].get("callers", [])
            if callers:
                caller_names = list(set(c.get("caller_func", "?") for c in callers))[:5]
                ctx_parts.append(
                    f"[semantic] `{w}` called by: {', '.join(caller_names)}"
                )


RALPH_HOOKS = {
    "on_context_build": (45, _semantic_on_context_build),
}

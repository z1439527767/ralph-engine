"""
lsp.py — Symbol intelligence layer (LSP-like without the protocol).

Extracts code symbols, builds cross-reference graphs, detects orphans,
tracks symbol changes between sessions. Pure Python, no LSP server needed.

Inspired by: adapter-lsp.ps1 (symbol extraction + cross-reference checking)
"""
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

SYMBOL_DIR = STATE_DIR / 'symbols'
SYMBOL_DIR.mkdir(exist_ok=True)


class Symbol:
    """A code symbol (function, class, variable)."""
    def __init__(self, name: str, kind: str, filepath: str, line: int, parent: str = ''):
        self.name = name
        self.kind = kind       # function, class, method, import, variable
        self.filepath = filepath
        self.line = line
        self.parent = parent   # enclosing class/function
        self.docstring: str = ''

    def __repr__(self):
        return f"{self.kind}:{self.name} @ {Path(self.filepath).name}:{self.line}"

    def to_dict(self) -> dict:
        return {
            'name': self.name, 'kind': self.kind,
            'filepath': self.filepath, 'line': self.line,
            'parent': self.parent, 'docstring': self.docstring[:200] if self.docstring else ''
        }

    @property
    def signature(self) -> str:
        return hashlib.md5(f"{self.kind}:{self.name}:{self.filepath}".encode()).hexdigest()[:12]


class SymbolIndex:
    """Full project symbol index with cross-references."""

    def __init__(self, root_dir: str | None = None):
        self.root = Path(root_dir) if root_dir else PROJECT_ROOT
        self.symbols: dict[str, list[Symbol]] = defaultdict(list)  # name → symbols
        self.by_file: dict[str, list[Symbol]] = defaultdict(list)
        self.cross_refs: dict[str, set[str]] = defaultdict(set)   # symbol → files that reference it
        self.index_file = SYMBOL_DIR / 'index.json'
        self.refs_file = SYMBOL_DIR / 'cross_refs.json'
        self._built: datetime | None = None

    # ═══ Building ═══

    def build(self) -> int:
        """Build full symbol index by parsing all source files. Returns symbol count."""
        self.symbols.clear()
        self.by_file.clear()

        for fp in self.root.glob('**/*.py'):
            if '__pycache__' in str(fp) or '.ralph' in str(fp):
                continue
            self._parse_file(fp)

        for fp in self.root.glob('**/*.ps1'):
            self._parse_ps1(fp)

        self._build_cross_refs()
        self._built = datetime.now()
        self._save()
        return sum(len(v) for v in self.symbols.values())

    def _parse_file(self, fp: Path):
        """Parse a Python file for symbols."""
        try:
            content = safe_read_text(fp)
            if content is None:
                return
            lines = content.split('\n')
        except Exception:
            return

        rel_path = str(fp.relative_to(self.root)) if self.root in fp.parents else str(fp)

        current_class = ''

        for i, line in enumerate(lines):
            # Class definition
            m = re.match(r'class\s+(\w+)\s*[\(:]', line)
            if m:
                name = m.group(1)
                current_class = name
                sym = Symbol(name, 'class', rel_path, i + 1)
                self.symbols[name].append(sym)
                self.by_file[rel_path].append(sym)
                continue

            # Function definition
            m = re.match(r'\s*def\s+(\w+)\s*\(', line)
            if m:
                name = m.group(1)
                kind = 'method' if current_class else 'function'
                parent = current_class if current_class else ''
                sym = Symbol(name, kind, rel_path, i + 1, parent)
                # Extract docstring
                if i + 1 < len(lines) and '"""' in lines[i + 1]:
                    sym.docstring = lines[i + 1].strip().strip('"""')[:200]

                self.symbols[name].append(sym)
                self.by_file[rel_path].append(sym)

            # Reset current class at dedent
            if current_class and re.match(r'^\S', line) and not line.startswith(' '):
                current_class = ''

            # Import
            m = re.match(r'(?:from\s+\S+\s+)?import\s+(.+?)(?:\s+#|$)', line)
            if m:
                names = m.group(1).split(',')
                for name in names:
                    name = name.strip().split(' as ')[-1].strip()
                    if name and not name.startswith('_'):
                        sym = Symbol(name, 'import', rel_path, i + 1)
                        self.symbols[name].append(sym)
                        self.by_file[rel_path].append(sym)

    def _parse_ps1(self, fp: Path):
        """Parse a PowerShell file for function definitions."""
        try:
            content = safe_read_text(fp)
            if content is None:
                return
            lines = content.split('\n')
        except Exception:
            return

        rel_path = str(fp.relative_to(self.root)) if self.root in fp.parents else str(fp)

        for i, line in enumerate(lines):
            m = re.match(r'function\s+([\w-]+)\s*[\{\(]', line)
            if m:
                name = m.group(1)
                sym = Symbol(name, 'function', rel_path, i + 1)
                self.symbols[name].append(sym)
                self.by_file[rel_path].append(sym)

    def _build_cross_refs(self):
        """Find all cross-references: which files reference which symbols."""
        self.cross_refs.clear()
        all_files = list(self.root.glob('**/*.py')) + list(self.root.glob('**/*.ps1'))

        for sym_name in self.symbols:
            ref_files = set()
            for fp in all_files:
                if '__pycache__' in str(fp):
                    continue
                try:
                    content = safe_read_text(fp)
                    if sym_name in content:
                        rel = str(fp.relative_to(self.root)) if self.root in fp.parents else str(fp)
                        ref_files.add(rel)
                except Exception:
                    pass
            if ref_files:
                self.cross_refs[sym_name] = ref_files

    def _save(self):
        """Persist index to disk."""
        data = {
            'built': self._built.isoformat() if self._built else datetime.now().isoformat(),
            'root': str(self.root),
            'total_symbols': sum(len(v) for v in self.symbols.values()),
            'symbols': {k: [s.to_dict() for s in v] for k, v in self.symbols.items()},
            'by_file': {k: [s.to_dict() for s in v] for k, v in self.by_file.items()},
        }
        self.index_file.write_text(json.dumps(data, indent=2))

        refs_data = {
            'built': datetime.now().isoformat(),
            'cross_refs': {k: list(v) for k, v in self.cross_refs.items()},
        }
        self.refs_file.write_text(json.dumps(refs_data, indent=2))

    def load(self) -> bool:
        """Load existing index from disk."""
        if not self.index_file.exists():
            return False
        try:
            raw = safe_read_text(self.index_file)
            if raw is None:
                return False
            data = json.loads(raw)
            self._built = datetime.fromisoformat(data.get('built', '2000-01-01T00:00:00'))
            # Reconstruct symbols
            self.symbols.clear()
            self.by_file.clear()
            for name, syms in data.get('symbols', {}).items():
                for s in syms:
                    sym = Symbol(s['name'], s['kind'], s['filepath'], s['line'], s.get('parent', ''))
                    sym.docstring = s.get('docstring', '')
                    self.symbols[name].append(sym)
                    self.by_file[s['filepath']].append(sym)
            # Load cross refs
            if self.refs_file.exists():
                raw_refs = safe_read_text(self.refs_file)
                if raw_refs is not None:
                    refs_data = json.loads(raw_refs)
                    self.cross_refs = {k: set(v) for k, v in refs_data.get('cross_refs', {}).items()}
            return True
        except Exception:
            return False

    # ═══ Queries ═══

    def find(self, query: str) -> list[Symbol]:
        """Find symbols by name (substring match)."""
        results = []
        for name, syms in self.symbols.items():
            if query.lower() in name.lower():
                results.extend(syms)
        return sorted(results, key=lambda s: s.name)

    def find_exact(self, name: str) -> list[Symbol]:
        """Find exact symbol name."""
        return self.symbols.get(name, [])

    def orphans(self) -> list[Symbol]:
        """Find symbols referenced only in their own file (potentially unused)."""
        orphan_list = []
        for name, syms in self.symbols.items():
            refs = self.cross_refs.get(name, set())
            for sym in syms:
                external_refs = refs - {sym.filepath}
                if not external_refs and sym.kind not in ('import',):
                    orphan_list.append(sym)
        return orphan_list

    def most_referenced(self, top_n: int = 20) -> list[dict]:
        """Find the most cross-referenced symbols (hubs)."""
        scores: list[dict[str, Any]] = []
        for name, refs in self.cross_refs.items():
            scores.append({
                'name': name,
                'ref_count': len(refs),
                'ref_files': list(refs)[:5],
                'defined_in': [s.filepath for s in self.symbols.get(name, [])],
            })
        return sorted(scores, key=lambda x: x['ref_count'], reverse=True)[:top_n]

    def broken_links(self) -> list[dict]:
        """Find symbols that are referenced but not defined (imports of non-existent things)."""
        broken = []
        for name, refs in self.cross_refs.items():
            if name not in self.symbols:
                broken.append({
                    'name': name,
                    'referenced_by': list(refs),
                    'note': 'Referenced but never defined — import error or dead code'
                })
        return broken

    def diff(self, old_index_file: str | None = None) -> dict:
        """Compare current index with previous build."""
        if not old_index_file:
            # Find most recent previous index
            backups = sorted(SYMBOL_DIR.glob('index_*.json'), reverse=True)
            if len(backups) < 2:
                return {'status': 'no previous index to compare'}
            old_index_file = str(backups[1])

        try:
            raw_old = safe_read_text(old_index_file)
            if raw_old is None:
                return {'status': 'failed to load old index'}
            old_data = json.loads(raw_old)
        except Exception:
            return {'status': 'failed to load old index'}

        old_names = set(old_data.get('symbols', {}).keys())
        new_names = set(self.symbols.keys())

        return {
            'added': list(new_names - old_names),
            'removed': list(old_names - new_names),
            'changed': list(new_names & old_names),
            'total_old': len(old_names),
            'total_new': len(new_names),
        }

    def snapshot(self):
        """Save a timestamped snapshot for diff comparison."""
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        snap_file = SYMBOL_DIR / f'index_{ts}.json'
        data = {
            'built': datetime.now().isoformat(),
            'total_symbols': sum(len(v) for v in self.symbols.values()),
            'symbols': {k: [s.to_dict() for s in v] for k, v in self.symbols.items()},
        }
        snap_file.write_text(json.dumps(data, indent=2))
        # Keep last 10 snapshots
        snaps = sorted(SYMBOL_DIR.glob('index_*.json'), reverse=True)
        for old in snaps[10:]:
            old.unlink()

    @property
    def stats(self) -> dict:
        kinds: dict[str, int] = defaultdict(int)
        for syms in self.symbols.values():
            for s in syms:
                kinds[s.kind] += 1
        return {
            'total_symbols': sum(len(v) for v in self.symbols.values()),
            'unique_names': len(self.symbols),
            'files_indexed': len(self.by_file),
            'cross_refs_total': len(self.cross_refs),
            'orphans': len(self.orphans()),
            'broken_links': len(self.broken_links()),
            'by_kind': dict(kinds),
        }

    # ═══ Semantic Search ═══

    def search_similar(self, query: str, top_n: int = 10) -> list[dict]:
        """Find symbols semantically similar to query text.

        Uses token overlap (Jaccard) on symbol names + docstrings.
        Fast, no embeddings needed.
        """
        query_tokens = set(re.findall(r'\w+', query.lower()))
        if not query_tokens:
            return []

        scored: list[dict[str, Any]] = []
        for name, syms in self.symbols.items():
            for s in syms:
                target = f"{s.name} {s.docstring or ''}".lower()
                target_tokens = set(re.findall(r'\w+', target))
                if not target_tokens:
                    continue
                # Jaccard similarity
                intersection = query_tokens & target_tokens
                union = query_tokens | target_tokens
                score = len(intersection) / len(union) if union else 0
                # Boost exact name matches
                if query.lower() in s.name.lower():
                    score = max(score, 0.7)
                if score > 0.1:
                    scored.append({
                        'name': s.name,
                        'kind': s.kind,
                        'filepath': s.filepath,
                        'line': s.line,
                        'doc': (s.docstring or '')[:200],
                        'score': round(score, 3),
                    })

        scored.sort(key=lambda x: x['score'], reverse=True)
        return scored[:top_n]

    def find_related(self, symbol_name: str, top_n: int = 10) -> list[dict]:
        """Find functions/classes related to a given symbol.

        Uses cross-references + co-occurrence in files.
        """
        related: dict[str, int] = defaultdict(int)

        # 1. Files that reference this symbol
        ref_files = self.cross_refs.get(symbol_name, set())

        # 2. Same-file symbols
        sym_entries = self.symbols.get(symbol_name, [])
        sym_files = {s.filepath for s in sym_entries}

        for fp in sym_files | ref_files:
            for name, syms in self.symbols.items():
                if name == symbol_name:
                    continue
                for s in syms:
                    if s.filepath == fp:
                        related[name] += 1

        # 3. Cross-reference depth
        for edge_src, targets in self.cross_refs.items():
            if symbol_name in targets:
                related[edge_src] += 2  # inbound reference = stronger signal

        ranked = sorted(related.items(), key=lambda x: -x[1])
        results = []
        for name, weight in ranked[:top_n]:
            syms_list = self.symbols.get(name, [])
            sym = syms_list[0] if syms_list else None
            results.append({
                'name': name,
                'kind': sym.kind if sym else '?',
                'filepath': sym.filepath if sym else '',
                'weight': weight,
            })
        return results


# ═══════════════════════════════════════════════════════════════════
# Real LSP Diagnostics (pyright subprocess)
# ═══════════════════════════════════════════════════════════════════

def lsp_diagnostics(filepath: str) -> dict:
    """Run pyright for real type-checking diagnostics on a file.

    Returns {'errors': [...], 'warnings': [...], 'total': int}

    Much more accurate than hand-rolled AST checks:
    - Type errors (wrong arg types, missing attrs)
    - Unreachable code
    - Unused variables
    - Import resolution
    """
    import subprocess as _sp
    fp = str(Path(filepath).resolve())

    result: dict[str, Any] = {'errors': [], 'warnings': [], 'total': 0}

    try:
        r = _sp.run(
            ['pyright', '--outputjson', fp],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=30,
        )
        if r.returncode == 0 and not r.stdout.strip():
            return result

        data = json.loads(r.stdout) if r.stdout.strip() else {}
    except FileNotFoundError:
        result['errors'].append({
            'severity': 'error',
            'message': 'pyright not installed. Run: npm install -g pyright',
            'line': 0,
        })
        return result
    except (json.JSONDecodeError, _sp.TimeoutExpired, Exception) as e:
        result['errors'].append({
            'severity': 'error',
            'message': f'pyright failed: {str(e)[:200]}',
            'line': 0,
        })
        return result

    diagnostics = data.get('generalDiagnostics', [])
    for d in diagnostics:
        entry = {
            'severity': d.get('severity', 'warning'),
            'message': d.get('message', '')[:300],
            'line': d.get('range', {}).get('start', {}).get('line', 0) + 1,
            'character': d.get('range', {}).get('start', {}).get('character', 0),
            'rule': d.get('rule', ''),
        }
        if d.get('severity') == 'error':
            result['errors'].append(entry)
        else:
            result['warnings'].append(entry)
        result['total'] += 1

    return result


def lsp_diagnostics_summary(filepath: str) -> str:
    """Human-readable diagnostics summary."""
    d = lsp_diagnostics(filepath)
    if d['total'] == 0:
        return f"OK: {filepath} — no issues"

    lines = [f"## {filepath} — {d['total']} issue(s)", ""]
    for e in d.get('errors', [])[:10]:
        lines.append(f"  🔴 L{e['line']}: {e['message'][:120]}")
    for w in d.get('warnings', [])[:10]:
        lines.append(f"  🟡 L{w['line']}: {w['message'][:120]}")
    if d['total'] > 20:
        lines.append(f"  ... ({d['total'] - 20} more)")
    return '\n'.join(lines)

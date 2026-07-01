"""
consolidator.py — Five-layer memory consolidation engine.

Ralph's native five-layer memory consolidation engine.

L0: 元规则  — core engine config, never compressed, always loaded
L1: 路由索引 — keyword → memory file mapping, 7-day refresh
L2: 全局事实 — knowledge graph relationships, 30-day decay
L3: 技能沉淀 — crystallized skills (same task 3x), permanent
L4: 会话归档 — session summaries, 90-day retention

Consolidation pipeline:
  Session end → distill → index → connect → prune → archive
"""
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from src.engine.config import STATE_DIR, safe_read_text

CONSOLIDATOR_DIR = STATE_DIR / 'consolidator'
CONSOLIDATOR_DIR.mkdir(exist_ok=True)

class MemoryLayer:
    """One layer of the 5-layer memory system."""

    def __init__(self, level: int, name: str, retention_days: int,
                 compressible: bool, file_path: Path | None = None):
        self.level = level
        self.name = name
        self.retention_days = retention_days
        self.compressible = compressible
        self.file_path = file_path or CONSOLIDATOR_DIR / f'L{level}_{name}.json'
        self.entries: list[dict] = []
        self._load()

    def _load(self):
        if self.file_path.exists():
            try:
                self.entries = json.loads(safe_read_text(self.file_path))
            except Exception:
                pass

    def save(self):
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(json.dumps(self.entries, indent=2))

    def add(self, entry: dict):
        entry['_ts'] = datetime.now().isoformat()
        self.entries.append(entry)
        self.save()

    def prune(self):
        """Remove entries older than retention period."""
        cutoff = datetime.now() - timedelta(days=self.retention_days)
        before = len(self.entries)
        self.entries = [
            e for e in self.entries
            if datetime.fromisoformat(e.get('_ts', '2000-01-01T00:00:00')) > cutoff
        ]
        if len(self.entries) < before:
            self.save()

    def compress(self) -> int:
        """Compress/dedup entries. Returns number removed."""
        if not self.compressible:
            return 0
        before = len(self.entries)
        seen = set()
        compressed = []
        for e in reversed(self.entries):  # Keep newest
            key = hashlib.md5(
                json.dumps({k: v for k, v in e.items() if k != '_ts'},
                          sort_keys=True).encode()
            ).hexdigest()
            if key not in seen:
                seen.add(key)
                compressed.append(e)
        self.entries = list(reversed(compressed))
        self.save()
        return before - len(self.entries)

class MemoryConsolidator:
    """
    Five-layer memory system with automated consolidation pipeline.

    L0: Core rules (permanent)
    L1: Keyword index (7 days)
    L2: Knowledge facts (30 days)
    L3: Skills (permanent)
    L4: Session archive (90 days)
    """

    def __init__(self):
        self.layers = {
            0: MemoryLayer(0, 'core_rules', 365 * 10, False),
            1: MemoryLayer(1, 'keyword_index', 7, True),
            2: MemoryLayer(2, 'knowledge_facts', 30, True),
            3: MemoryLayer(3, 'skills', 365 * 10, False),
            4: MemoryLayer(4, 'session_archive', 90, True),
        }
        self.session_log = CONSOLIDATOR_DIR / 'consolidation_log.jsonl'

    # ═══ Ingestion ═══

    def ingest_session(self, session_data: dict):
        """Process a completed session into memory layers."""
        # L4: Archive full session summary
        self.layers[4].add({
            'type': 'session',
            'goal': session_data.get('goal', '')[:200],
            'turns': session_data.get('turns', 0),
            'tools_used': session_data.get('tools_used', []),
            'errors': session_data.get('errors', 0),
            'outcome': session_data.get('outcome', 'unknown')[:200],
        })

        # L2: Extract knowledge facts
        facts = self._extract_facts(session_data)
        for fact in facts:
            self.layers[2].add({
                'type': 'fact',
                'fact': fact['fact'],
                'confidence': fact['confidence'],
                'source': 'session',
            })

        # L1: Build keyword index
        self._rebuild_keyword_index()

    def ingest_error(self, error_msg: str, fix: str, files: list[str] | None = None):
        """Record an error and its fix."""
        self.layers[2].add({
            'type': 'error_pattern',
            'error': error_msg[:300],
            'fix': fix[:300],
            'files': files or [],
            'category': self._categorize_error(error_msg),
        })

        # L1: Index it
        self.layers[1].add({
            'keywords': self._extract_keywords(error_msg),
            'target': 'error_pattern',
        })

    # ═══ Extraction ═══

    @staticmethod
    def _extract_facts(data: dict) -> list[dict]:
        """Extract knowledge facts from session data."""
        facts = []

        # Extract patterns from the session text
        text = json.dumps(data)

        # File-module relationships
        file_matches = re.findall(r'(?:file_path|filepath)[\"\']:\s*[\"\'](.+?\.py)[\"\']', text)
        for f in file_matches[:5]:
            module = Path(f).stem
            facts.append({
                'fact': f"module:{module} exists at {f}",
                'confidence': 0.9,
            })

        # Error patterns
        error_matches = re.findall(r'ERROR:\s*(.+?)(?:\\n|$)', text)
        for err in error_matches[:3]:
            facts.append({
                'fact': f"Error encountered: {err[:150]}",
                'confidence': 0.7,
            })

        return facts

    @staticmethod
    def _extract_keywords(text: str) -> list[tuple]:
        """Extract meaningful keywords from text."""
        words = re.findall(r'\b[a-zA-Z一-鿿]{3,}\b', text.lower())
        stopwords = {
            'the', 'and', 'for', 'that', 'this', 'with', 'from',
            'when', 'what', 'how', 'why', 'where', 'which', 'then',
            'have', 'been', 'were', 'are', 'was', 'will', 'would',
            'could', 'should', 'can', 'may', 'might', 'must', 'shall',
            'not', 'but', 'has', 'had', 'did', 'does', 'doing',
        }
        keywords = [w for w in words if w not in stopwords]
        return Counter(keywords).most_common(10)

    @staticmethod
    def _categorize_error(error_msg: str) -> str:
        """Categorize an error message."""
        msg_lower = error_msg.lower()
        if 'syntax' in msg_lower or 'syntaxerror' in msg_lower:
            return 'syntax'
        if 'import' in msg_lower or 'modulenotfound' in msg_lower:
            return 'import'
        if 'encoding' in msg_lower or 'unicode' in msg_lower:
            return 'encoding'
        if 'json' in msg_lower:
            return 'json'
        if 'timeout' in msg_lower:
            return 'timeout'
        if 'permission' in msg_lower or 'denied' in msg_lower:
            return 'permission'
        if 'not found' in msg_lower or 'filenotfound' in msg_lower:
            return 'not_found'
        return 'other'

    # ═══ Indexing ═══

    def _rebuild_keyword_index(self):
        """Rebuild L1 keyword index from L2 facts and L3 skills."""
        index_entries = []

        for entry in self.layers[2].entries:
            if entry.get('type') == 'error_pattern':
                kws = self._extract_keywords(entry.get('error', ''))
                index_entries.append({
                    'keywords': [k for k, _ in kws],
                    'target': f"error:{entry.get('category', 'other')}",
                    'entry_id': hashlib.md5(entry.get('error', '').encode()).hexdigest()[:8],
                })

        for entry in self.layers[3].entries:
            if entry.get('type') == 'skill':
                kws = self._extract_keywords(entry.get('pattern', ''))
                index_entries.append({
                    'keywords': [k for k, _ in kws],
                    'target': f"skill:{entry.get('name', '')}",
                })

        self.layers[1].entries = index_entries[:500]  # Keep top 500
        self.layers[1].save()

    # ═══ Query ═══

    def query(self, text: str, layer: int | None = None) -> list[dict]:
        """Query memory layers for relevant information."""
        results = []
        layers_to_query = [layer] if layer is not None else [0, 1, 2, 3]

        for lvl in layers_to_query:
            layer_data = self.layers[lvl]

            if lvl == 1:  # Keyword index
                query_kws = set(k for k, _ in self._extract_keywords(text))
                for entry in layer_data.entries:
                    entry_kws = set(entry.get('keywords', []))
                    overlap = query_kws & entry_kws
                    if overlap:
                        results.append({
                            'layer': lvl,
                            'layer_name': layer_data.name,
                            'relevance': len(overlap),
                            'entry': entry,
                        })

            elif lvl in (2, 3):  # Facts, Skills
                text_lower = text.lower()
                for entry in layer_data.entries:
                    entry_text = json.dumps(entry).lower()
                    # Simple overlap scoring
                    words = set(re.findall(r'\b\w{3,}\b', text_lower))
                    entry_words = set(re.findall(r'\b\w{3,}\b', entry_text))
                    overlap = words & entry_words
                    if len(overlap) >= 2:
                        results.append({
                            'layer': lvl,
                            'layer_name': layer_data.name,
                            'relevance': len(overlap),
                            'entry': entry,
                        })

        return sorted(results, key=lambda r: -r['relevance'])[:10]

    # ═══ Consolidation Pipeline ═══

    def consolidate(self, aggressive: bool = False) -> dict:
        """Run full consolidation pipeline across all layers."""
        log = {
            'ts': datetime.now().isoformat(),
            'actions': [],
        }

        for lvl, layer in self.layers.items():
            # Prune stale entries
            before_prune = len(layer.entries)
            layer.prune()
            pruned = before_prune - len(layer.entries)
            if pruned:
                log['actions'].append(f'L{lvl}: pruned {pruned} entries')

            # Compress duplicates
            if aggressive or lvl in (1, 2):
                compressed = layer.compress()
                if compressed:
                    log['actions'].append(f'L{lvl}: compressed {compressed} duplicates')

        # Rebuild keyword index
        self._rebuild_keyword_index()
        log['actions'].append('L1: rebuilt keyword index')

        # Log
        self._log(log)
        return log

    def _log(self, entry: dict):
        with open(self.session_log, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry) + '\n')

    # ═══ Stats ═══

    @property
    def stats(self) -> dict:
        return {
            f'L{lvl}_{layer.name}': {
                'entries': len(layer.entries),
                'retention_days': layer.retention_days,
                'compressible': layer.compressible,
            }
            for lvl, layer in self.layers.items()
        }

    def generate_context(self) -> str:
        """Generate context for system prompt injection. Reads L2+L3+L4."""
        parts = []

        # L0: Always loaded (via config.py, not here)

        # L2: Recent error patterns with fixes — inject as known-gotchas
        error_entries = [e for e in self.layers[2].entries
                         if e.get('type') == 'error_pattern']
        if error_entries:
            # Deduplicate by error message prefix
            seen_errors = set()
            unique_errors = []
            for e in reversed(error_entries):  # newest first
                err_key = e.get('error', '')[:60]
                if err_key not in seen_errors:
                    seen_errors.add(err_key)
                    unique_errors.append(e)
            if unique_errors:
                parts.append('## Memory: Known Error Patterns (L2)')
                for e in unique_errors[-8:]:  # last 8 unique errors
                    err = e.get('error', '')[:100]
                    fix = e.get('fix', '')[:100]
                    cat = e.get('category', 'other')
                    if fix:
                        parts.append(f"- [{cat}] {err} → FIX: {fix}")
                    else:
                        parts.append(f"- [{cat}] {err}")

        # L3: Crystallized skills (permanent)
        if self.layers[3].entries:
            skills = [e for e in self.layers[3].entries if e.get('type') == 'skill']
            if skills:
                parts.append('## Memory: Crystallized Skills (L3)')
                for s in skills[-5:]:
                    parts.append(f"- {s['name']}: {s.get('solution', '')[:100]}")

        # L4: Recent session summaries
        sessions = [e for e in self.layers[4].entries
                    if e.get('type') == 'session']
        if sessions:
            parts.append('## Memory: Recent Sessions (L4)')
            for s in sessions[-3:]:
                outcome = s.get('outcome', '')[:80]
                goal = s.get('goal', '')[:80]
                errors = s.get('errors', 0)
                parts.append(f"- Outcome: {outcome} | Errors: {errors} | Goal: {goal}")

        return '\n'.join(parts) if parts else ''

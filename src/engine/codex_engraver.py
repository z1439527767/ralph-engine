"""
codex_engraver.py — Source Code Pattern Engraver.

Scans the engine's own source code to extract coding patterns, error
handling logic, and conventions, then auto-generates prevention rules
that are written into the SelfEvolution system.

Scan types:
  T1: Error handling — bare except, broad except, missing finally
  T2: Encoding fixes — utf-8 encoding=, errors=replace, BOM handling
  T3: Validation checks — None guards, boundary checks, type assertions
  T4: Conventions — docstrings, import style, naming patterns

Output: Prevention rules written to SelfEvolution.patterns.
Next-session system prompt automatically includes these rules.

Integration: RALPH_HOOKS → on_session_end (55)
Command: /engrave
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

ENGRAVE_DIR = STATE_DIR / "codex_engraver"
ENGRAVE_DIR.mkdir(exist_ok=True)

# ── Pattern detectors ──
_PATTERN_SCANNERS = [
    # T1: Error handling patterns
    {
        "type": "error_handling",
        "severity": "P0",
        "name": "bare_except",
        "pattern": re.compile(r"except\s*:"),
        "suggestion": "Never use bare except:. Specify exception type (e.g., except Exception:)",
        "fix": "except Exception:",
    },
    {
        "type": "error_handling",
        "severity": "P1",
        "name": "broad_except_pass",
        "pattern": re.compile(r"except\s+Exception\s*:\s*pass"),
        "suggestion": "Bare 'except Exception: pass' swallows all errors silently. At minimum, log the error.",
        "fix": "except Exception as e:\n    log.error(f'... {e}')",
    },
    {
        "type": "error_handling",
        "severity": "P2",
        "name": "empty_except_block",
        "pattern": re.compile(r"except[^:]*:\s*\n\s*(?:pass|$)(?!\s*\w)"),
        "suggestion": "Empty except block should at minimum log or record the error for later analysis.",
        "fix": "Add logging or error recording in the except block",
    },
    # T2: Encoding patterns
    {
        "type": "encoding",
        "severity": "P0",
        "name": "missing_encoding_in_subprocess",
        "pattern": re.compile(r"subprocess\.run\([^)]*text\s*=\s*True[^)]*\)(?!.*encoding\s*=)"),
        "suggestion": "subprocess.run() with text=True must include encoding='utf-8', errors='replace' to avoid Windows crashes.",
        "fix": "Add encoding='utf-8', errors='replace' to subprocess.run() calls",
    },
    {
        "type": "encoding",
        "severity": "P1",
        "name": "set_content_without_encoding",
        "pattern": re.compile(r"Set-Content\s+(?!.*-Encoding)"),
        "suggestion": "Set-Content without -Encoding parameter may add BOM or use wrong encoding on Windows.",
        "fix": "Use [IO.File]::WriteAllText() with UTF8Encoding instead of Set-Content",
    },
    {
        "type": "encoding",
        "severity": "P1",
        "name": "hardcoded_utf8_check",
        "pattern": re.compile(r"encoding\s*=\s*['\"]utf-?8['\"]"),
        "suggestion": "Always pair encoding='utf-8' with errors='replace' for robustness.",
        "fix": "encoding='utf-8', errors='replace'",
    },
    # T3: Validation checks
    {
        "type": "validation",
        "severity": "P1",
        "name": "none_guard_stdout_stderr",
        "pattern": re.compile(r"(?:r\d*\.)?stdout\s*\+\s*(?:r\d*\.)?stderr"),
        "suggestion": "subprocess stdout+stderr concatenation must guard BOTH sides with 'or \"\"' to prevent NoneType + str error.",
        "fix": "(r.stdout or '') + (r.stderr or '')",
    },
    {
        "type": "validation",
        "severity": "P2",
        "name": "missing_path_exists_check",
        "pattern": re.compile(r"Path\([^)]+\)\.write_text\(|Path\([^)]+\)\.read_text\("),
        "suggestion": "Ensure parent directories exist before writing: Path(fp).parent.mkdir(parents=True, exist_ok=True)",
        "fix": "Path(fp).parent.mkdir(parents=True, exist_ok=True) before write",
    },
    # T4: Conventions
    {
        "type": "convention",
        "severity": "P2",
        "name": "no_module_docstring",
        "pattern": None,  # Special handling: check first 3 lines
        "suggestion": "Every module should start with a docstring explaining its purpose.",
        "fix": 'Add """module docstring""" at the top of the file',
    },
    {
        "type": "convention",
        "severity": "P2",
        "name": "todo_without_ticket",
        "pattern": re.compile(r"#\s*(?:TODO|FIXME|HACK)(?!\(\w+-\d+\))"),
        "suggestion": "TODO/FIXME/HACK comments should reference a ticket or issue ID.",
        "fix": "Add issue/ticket reference: # TODO(ISSUE-123): description",
    },
]


class CodexEngraver:
    """Scans engine source code and generates prevention rules.

    Rules are written into SelfEvolution.patterns and automatically
    injected into the system prompt in the next session.
    """

    def __init__(self):
        self._file_hashes: dict[str, str] = {}
        self._engravings: list[dict] = []
        self._generated: list[dict] = []
        self._last_engrave: str = ""
        self._load()

    # ═══ File I/O ═══

    def _hashes_file(self) -> Path:
        return ENGRAVE_DIR / "file_hashes.json"

    def _engravings_file(self) -> Path:
        return ENGRAVE_DIR / "engravings.json"

    def _generated_file(self) -> Path:
        return ENGRAVE_DIR / "generated_rules.json"

    def _load(self):
        hf = self._hashes_file()
        if hf.exists():
            try:
                self._file_hashes = json.loads(safe_read_text(hf))
            except Exception:
                pass

        ef = self._engravings_file()
        if ef.exists():
            try:
                self._engravings = json.loads(safe_read_text(ef))
            except Exception:
                pass

        gf = self._generated_file()
        if gf.exists():
            try:
                self._generated = json.loads(safe_read_text(gf))
            except Exception:
                pass

    def _save(self):
        hf = self._hashes_file()
        hf.parent.mkdir(parents=True, exist_ok=True)
        hf.write_text(json.dumps(self._file_hashes, indent=2), encoding="utf-8")

        ef = self._engravings_file()
        ef.parent.mkdir(parents=True, exist_ok=True)
        ef.write_text(json.dumps(self._engravings[-200:], indent=2, ensure_ascii=False), encoding="utf-8")

        gf = self._generated_file()
        gf.parent.mkdir(parents=True, exist_ok=True)
        gf.write_text(json.dumps(self._generated[-100:], indent=2, ensure_ascii=False), encoding="utf-8")

    # ═══ Main API ═══

    def engrave(self, evolution=None) -> list[dict]:
        """Run full engraving cycle.

        Scans changed files in src/, extracts patterns, generates rules,
        and writes them into the evolution system.

        Args:
            evolution: SelfEvolution instance. If provided, rules are
                       written directly via add_external_rule().

        Returns list of newly generated rules.
        """
        src_dir = PROJECT_ROOT / "src"
        if not src_dir.exists():
            return []

        new_rules = []
        files_scanned = 0

        for py_file in sorted(src_dir.rglob("*.py")):
            # Skip __pycache__
            if "__pycache__" in str(py_file):
                continue

            fp = str(py_file)
            file_hash = self._compute_hash(fp)
            if file_hash == self._file_hashes.get(fp):
                continue  # Unchanged

            files_scanned += 1
            self._file_hashes[fp] = file_hash

            # Scan for patterns
            patterns = self._scan_file(fp)
            self._engravings.extend(patterns)

            # Generate rules
            for pat in patterns:
                rule = self._generate_rule(pat)
                # Deduplicate
                if not self._is_duplicate_rule(rule):
                    self._generated.append(rule)
                    new_rules.append(rule)

                    # Write to evolution system
                    if evolution:
                        try:
                            evolution.add_external_rule(rule)
                        except Exception:
                            pass

        # Enforce max 20 new rules per engrave cycle
        if len(new_rules) > 20:
            new_rules = new_rules[:20]

        # Trim engravings
        if len(self._engravings) > 500:
            self._engravings = self._engravings[-300:]

        self._last_engrave = datetime.now().isoformat()
        self._save()

        return new_rules

    def _scan_file(self, filepath: str) -> list[dict]:
        """Scan a single Python file for known patterns."""
        try:
            content = safe_read_text(filepath)
        except Exception:
            return []

        if content is None:
            return []

        lines = content.split("\n")
        patterns = []

        for scanner in _PATTERN_SCANNERS:
            if scanner["name"] == "no_module_docstring":
                # Special check: first 3 non-empty, non-comment lines
                first_lines = []
                for line in lines[:5]:
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#"):
                        first_lines.append(stripped)
                if first_lines and not any(
                    '"""' in line or "'''" in line for line in first_lines[:1]
                ):
                    patterns.append({
                        "type": scanner["type"],
                        "file": str(Path(filepath).name),
                        "line": 1,
                        "pattern": scanner["name"],
                        "context": first_lines[0][:100] if first_lines else "",
                        "severity": scanner["severity"],
                        "suggestion": scanner["suggestion"],
                    })
                continue

            # Regex-based scanners
            pat = scanner["pattern"]
            if pat is None:
                continue

            for i, line in enumerate(lines):
                # Skip comment-only lines for some scanners
                stripped = line.strip()
                if stripped.startswith("#") and scanner["type"] != "convention":
                    continue
                # Skip docstrings (the pattern strings themselves)
                if 're.compile(' in stripped or 'pattern = re.compile' in stripped:
                    continue

                if pat.search(line):
                    patterns.append({
                        "type": scanner["type"],
                        "file": str(Path(filepath).name),
                        "line": i + 1,
                        "pattern": scanner["name"],
                        "context": stripped[:150],
                        "severity": scanner["severity"],
                        "suggestion": scanner["suggestion"],
                    })

        return patterns

    def _generate_rule(self, pattern: dict) -> dict:
        """Convert an extracted pattern into a prevention rule."""
        return {
            "type": "auto-rule",
            "trigger": f"{pattern['pattern']}: {pattern['file']}:{pattern['line']}",
            "occurrences": 1,
            "created": datetime.now().isoformat(),
            "action": pattern.get("suggestion", "Review this pattern"),
            "source": "codex_engraver",
            "severity": pattern.get("severity", "P2"),
        }

    def _is_duplicate_rule(self, rule: dict) -> bool:
        """Check if a rule already exists in generated rules."""
        trigger = rule.get("trigger", "")
        for existing in self._generated:
            if existing.get("trigger") == trigger:
                return True
        return False

    @staticmethod
    def _compute_hash(filepath: str) -> str:
        """Compute MD5 hash of file contents."""
        try:
            content = safe_read_text(filepath)
            if content is None:
                return ""
            return hashlib.md5(content.encode("utf-8", errors="replace")).hexdigest()
        except Exception:
            return ""

    def stats(self) -> dict:
        """Return summary statistics."""
        return {
            "files_tracked": len(self._file_hashes),
            "patterns_found": len(self._engravings),
            "rules_generated": len(self._generated),
            "last_engrave": self._last_engrave[:19] if self._last_engrave else "never",
        }

    def engrave_repair(
        self, error_type: str, root_cause: str, fix_steps: list[str],
        evolution=None,
    ) -> dict | None:
        """Engrave a frequently-repaired error as a permanent prevention rule.

        Called when code_repair succeeds 3+ times on the same error type.
        This upgrades a 'conditioned reflex' into permanent muscle memory.

        Returns the generated rule dict, or None if duplicate.
        """
        trigger = (
            f"{error_type}: {root_cause[:200]}"
        )
        rule = {
            "type": "auto-rule",
            "trigger": trigger,
            "occurrences": 1,
            "created": datetime.now().isoformat(),
            "action": (
                f"Auto-repair: {error_type}. "
                f"Fix: {'; '.join(fix_steps[:3])}"
            )[:300],
            "source": "repair_reflex",
            "severity": "P1",
            "repair_error_type": error_type,
            "repair_root_cause": root_cause[:300],
            "repair_steps": fix_steps[:5],
        }

        # Deduplicate
        if self._is_duplicate_rule(rule):
            return None

        self._generated.append(rule)

        # Write to evolution system
        if evolution:
            try:
                evolution.add_external_rule(rule)
            except Exception:
                pass

        self._save()
        return rule


# ═══════════════════════════════════════════════════════════════════
# Layered Embedding — 玄圭法典分层嵌入 (P0)
# ═══════════════════════════════════════════════════════════════════
#
# Three tiers of engraved knowledge:
#   L1 HOT  — always loaded into context (≤50 rules, high-signal)
#   L2 WARM — loaded on demand via KG query (≤200 rules)
#   L3 COLD — archival, only retrieved when error matches exactly
#
# Stash mechanism: rules promoted/demoted based on hit frequency.
# KG integration: every engraved rule becomes a Knowledge Graph node
# with edges to its source file, error type, and fix pattern.

LAYERED_EMBED_DIR = ENGRAVE_DIR / "layered"
LAYERED_EMBED_DIR.mkdir(exist_ok=True)

# Tier sizes
L1_MAX = 50   # Hot — always in context
L2_MAX = 200  # Warm — on-demand via KG
# L3 is unlimited (cold storage)


class LayeredEmbedding:
    """Manages tiered rule storage with promotion/demotion.

    Each rule has: embedding_id, tier (1/2/3), hits, last_hit, rule_data.
    Rules auto-promote on frequent hits, demote on inactivity.
    """

    def __init__(self, kg=None):
        self.kg = kg
        self._tiers: dict[int, dict[str, dict]] = {1: {}, 2: {}, 3: {}}
        self._load()

    def _tier_file(self, tier: int) -> Path:
        return LAYERED_EMBED_DIR / f"L{tier}.json"

    def _load(self):
        for tier in (1, 2, 3):
            tf = self._tier_file(tier)
            if tf.exists():
                try:
                    data = json.loads(safe_read_text(tf))
                    self._tiers[tier] = data
                except Exception:
                    self._tiers[tier] = {}

    def _save(self):
        for tier in (1, 2, 3):
            tf = self._tier_file(tier)
            tf.parent.mkdir(parents=True, exist_ok=True)
            tf.write_text(
                json.dumps(self._tiers[tier], indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    def embed(self, rule: dict, kg_node_id: str = "") -> str:
        """Embed a rule into the appropriate tier. Returns embedding_id."""
        eid = hashlib.md5(
            (rule.get("trigger", "") + rule.get("action", "")).encode()
        ).hexdigest()[:12]

        # Check if already embedded
        for tier in (1, 2, 3):
            if eid in self._tiers[tier]:
                self._tiers[tier][eid]["hits"] += 1
                self._tiers[tier][eid]["last_hit"] = datetime.now().isoformat()
                self._promote_if_hot(tier, eid)
                self._save()
                return eid

        # New rule → start in L2 (warm)
        entry = {
            "eid": eid,
            "rule": rule,
            "kg_node_id": kg_node_id,
            "tier": 2,
            "hits": 1,
            "last_hit": datetime.now().isoformat(),
            "created": datetime.now().isoformat(),
        }
        self._tiers[2][eid] = entry
        self._save()
        return eid

    def hit(self, eid: str) -> dict | None:
        """Record a hit on an embedded rule. Returns rule data or None."""
        for tier in (1, 2, 3):
            if eid in self._tiers[tier]:
                self._tiers[tier][eid]["hits"] += 1
                self._tiers[tier][eid]["last_hit"] = datetime.now().isoformat()
                self._promote_if_hot(tier, eid)
                self._save()
                return self._tiers[tier][eid]["rule"]
        return None

    def _promote_if_hot(self, from_tier: int, eid: str):
        """Promote rule if its hit count justifies a higher tier."""
        if from_tier <= 1:
            return
        entry = self._tiers[from_tier].get(eid)
        if not entry:
            return

        target_tier = None
        if entry["hits"] >= 8 and from_tier > 1:
            target_tier = 1  # L2→L1 after 8 hits
        elif entry["hits"] >= 3 and from_tier > 2:
            target_tier = 2  # L3→L2 after 3 hits

        if target_tier is not None:
            # Enforce tier size limits
            if len(self._tiers[target_tier]) >= (L1_MAX if target_tier == 1 else L2_MAX):
                self._demote_lru(target_tier)

            del self._tiers[from_tier][eid]
            entry["tier"] = target_tier
            self._tiers[target_tier][eid] = entry

    def _demote_lru(self, tier: int):
        """Demote least-recently-used entry from tier to tier+1."""
        if not self._tiers[tier]:
            return
        lru_eid = min(
            self._tiers[tier],
            key=lambda e: self._tiers[tier][e].get("last_hit", ""),
        )
        entry = self._tiers[tier].pop(lru_eid)
        next_tier = min(tier + 1, 3)
        entry["tier"] = next_tier
        self._tiers[next_tier][lru_eid] = entry

    def get_hot_context(self, max_items: int = 15) -> str:
        """Get L1 hot rules as context string for system prompt."""
        hot = list(self._tiers[1].values())
        if not hot:
            return ""
        hot.sort(key=lambda e: -e.get("hits", 0))
        lines = ["## Codex: Engraved Prevention Rules (玄圭法则)\n"]
        for entry in hot[:max_items]:
            rule = entry.get("rule", {})
            action = rule.get("action", "")[:120]
            trigger = rule.get("trigger", "")[:80]
            lines.append(f"- [H{entry.get('hits',0)}] {action} ({trigger})")
        return "\n".join(lines)

    def query(self, error_type: str | None = None, keyword: str | None = None, max_n: int = 10) -> list[dict]:
        """Search all tiers for matching rules. L1 first, then L2, then L3."""
        results = []
        for tier in (1, 2, 3):
            for eid, entry in self._tiers[tier].items():
                rule = entry.get("rule", {})
                text = json.dumps(rule).lower()
                if error_type and error_type.lower() not in text:
                    continue
                if keyword and keyword.lower() not in text:
                    continue
                results.append({**entry, "eid": eid})
        results.sort(key=lambda e: -e.get("hits", 0))
        return results[:max_n]

    def sync_to_kg(self):
        """Sync L1+L2 rules to Knowledge Graph nodes for cross-module queries."""
        if self.kg is None:
            return
        for tier in (1, 2):
            for eid, entry in self._tiers[tier].items():
                rule = entry.get("rule", {})
                trigger = rule.get("trigger", "unknown")[:200]
                action = rule.get("action", "")[:200]
                # Create KG node
                node_id = self.kg.add_node(
                    "pattern",
                    f"codex:{trigger}",
                    {"action": action, "tier": tier, "hits": entry.get("hits", 0)},
                )
                # Link to source file if present
                for tag in ("file", "trigger"):
                    if trigger:
                        file_node = self.kg.add_node("file", trigger.split(":")[0])
                        self.kg.add_edge(node_id, file_node, "found_in", weight=0.5)

    @property
    def stats(self) -> dict:
        return {
            "L1_hot": len(self._tiers[1]),
            "L2_warm": len(self._tiers[2]),
            "L3_cold": len(self._tiers[3]),
            "total": sum(len(v) for v in self._tiers.values()),
        }


# ═══════════════════════════════════════════════════════════════════
# Hook integration
# ═══════════════════════════════════════════════════════════════════

_ralph = None


def _on_init(ralph):
    global _ralph
    _ralph = ralph
    # Wire LayeredEmbedding to Knowledge Graph
    try:
        kg = getattr(ralph, "kg", None) or getattr(ralph, "knowledge_graph", None)
        ralph.codex_layered = LayeredEmbedding(kg=kg)
    except Exception:
        ralph.codex_layered = LayeredEmbedding()


def _on_session_end():
    r = _ralph
    if r is None:
        return
    try:
        # 1. Run standard engraving
        evo = getattr(r, "evolution", None)
        new_rules = r.codex_engraver.engrave(evolution=evo)

        # 2. Embed new rules into layered tiers
        layered = getattr(r, "codex_layered", None)
        if layered and new_rules:
            for rule in new_rules:
                layered.embed(rule)

        # 3. Sync to Knowledge Graph
        if layered:
            layered.sync_to_kg()

    except Exception:
        pass


def _codex_context_hook(user_input: str, ctx_parts: list):
    """Inject L1 hot rules into context."""
    r = _ralph
    if r is None:
        return
    try:
        layered = getattr(r, "codex_layered", None)
        if layered:
            hot_ctx = layered.get_hot_context()
            if hot_ctx:
                ctx_parts.append(hot_ctx)
    except Exception:
        pass


RALPH_HOOKS = {
    "on_init": (41, _on_init),
    "on_session_end": (55, _on_session_end),
    "on_context_build": (50, _codex_context_hook),
}

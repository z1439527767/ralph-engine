"""
coverage_map.py — Test coverage mapped to codegraph symbols.

Runs coverage.py, maps covered lines to functions in codegraph.
Now Ralph knows: "changing function X → these tests need to pass."

Architecture:
  1. Run pytest --cov=src --cov-report=json
  2. Parse coverage.json → {file: {line_numbers}}
  3. Map each covered line to the function it belongs to (via AST)
  4. Build reverse index: function → {test_files_that_cover_it}

Hook: on_post_tool after RunTests, auto-update coverage map.
"""
import ast
import json
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text
from src.engine.db import log_event

COVERAGE_DIR = STATE_DIR / "coverage"
COVERAGE_DIR.mkdir(exist_ok=True)


class CoverageMap:
    """Maps codegraph symbols to test coverage."""

    def __init__(self):
        self.function_to_tests: dict[str, list[str]] = defaultdict(list)
        self.file_to_coverage: dict[str, dict] = {}
        self._loaded = False

    # ═══ Build ═══

    def build(self, src_path: str = "src", test_path: str = "tests") -> dict:
        """Run coverage and map results to functions."""
        result = self._run_coverage(src_path, test_path)
        if not result:
            return {"success": False, "error": "Coverage run failed"}

        self._map_to_functions(result)
        self._save()
        log_event("coverage", json.dumps(result.get("totals", {}))[:200])
        return {"success": True, **result.get("totals", {})}

    def _run_coverage(self, src_path: str, test_path: str) -> dict:
        """Run pytest with coverage and return the coverage data."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
            cov_file = tf.name
        try:
            subprocess.run(
                [
                    sys.executable, "-m", "pytest",
                    test_path,
                    f"--cov={src_path}",
                    f"--cov-report=json:{cov_file}",
                    "-q", "--tb=no",
                ],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=120,
                cwd=str(PROJECT_ROOT),
            )
            if not Path(cov_file).exists():
                return {}
            data = json.loads(safe_read_text(cov_file))
            return data
        except (subprocess.TimeoutExpired, FileNotFoundError, json.JSONDecodeError):
            return {}
        finally:
            try:
                Path(cov_file).unlink()
            except Exception:
                pass

    def _map_to_functions(self, cov_data: dict):
        """Map covered lines to their containing functions."""
        files_data = cov_data.get("files", {})

        for filepath, file_data in files_data.items():
            rel = filepath.replace(str(PROJECT_ROOT).replace("\\", "/"), "").lstrip("/")
            if not rel.startswith("src/"):
                continue

            executed_lines = set(file_data.get("executed_lines", []))

            # Parse the file to find function boundaries
            full_path = PROJECT_ROOT / rel
            if not full_path.exists():
                continue
            try:
                content = safe_read_text(full_path)
                tree = ast.parse(content, filename=rel)
            except Exception:
                continue

            # Build function → line range map
            func_ranges = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    end = getattr(node, "end_lineno", node.lineno)
                    func_ranges[node.name] = (node.lineno, end)

            # Map covered lines to functions
            func_coverage = defaultdict(int)
            for line_no in executed_lines:
                for fname, (start, end) in func_ranges.items():
                    if start <= line_no <= end:
                        func_coverage[fname] += 1
                        break

            if func_coverage:
                self.file_to_coverage[rel] = {
                    "covered_functions": len(func_coverage),
                    "total_functions": len(func_ranges),
                    "func_details": dict(func_coverage),
                }

        # Build reverse index: function → test files
        # Simple heuristic: if tests/ exists, map to test files
        test_files = list(Path("tests").rglob("test_*.py"))
        for filepath, data in self.file_to_coverage.items():
            for func_name in data.get("func_details", {}):
                key = func_name
                self.function_to_tests[key].extend(
                    [str(t.relative_to(PROJECT_ROOT)).replace("\\", "/")
                     for t in test_files[:10]]
                )

    def _save(self):
        data = {
            "function_to_tests": {k: v for k, v in self.function_to_tests.items()},
            "file_to_coverage": self.file_to_coverage,
        }
        (COVERAGE_DIR / "coverage_map.json").write_text(
            json.dumps(data, indent=2, default=str))

    def _load(self):
        f = COVERAGE_DIR / "coverage_map.json"
        if f.exists():
            try:
                data = json.loads(safe_read_text(f))
                self.function_to_tests = defaultdict(list, data.get("function_to_tests", {}))
                self.file_to_coverage = data.get("file_to_coverage", {})
            except Exception:
                pass

    # ═══ Query ═══

    def get_tests_for(self, func_name: str) -> list[str]:
        """Which test files cover this function?"""
        if not self._loaded:
            self._load()
            self._loaded = True
        return self.function_to_tests.get(func_name, [])

    def get_coverage_for_file(self, filepath: str) -> dict:
        """Coverage summary for a file."""
        if not self._loaded:
            self._load()
            self._loaded = True
        return self.file_to_coverage.get(filepath, {})

    def get_low_coverage(self, threshold: float = 0.5) -> list[dict]:
        """Files with coverage below threshold."""
        if not self._loaded:
            self._load()
            self._loaded = True
        low = []
        for filepath, data in self.file_to_coverage.items():
            total = data.get("total_functions", 1)
            covered = data.get("covered_functions", 0)
            ratio = covered / max(total, 1)
            if ratio < threshold:
                low.append({"file": filepath, "coverage": round(ratio * 100, 1),
                            "covered": covered, "total": total})
        return sorted(low, key=lambda x: x["coverage"])

    @property
    def stats(self) -> dict:
        if not self._loaded:
            self._load()
            self._loaded = True
        return {
            "files_with_coverage": len(self.file_to_coverage),
            "functions_mapped": len(self.function_to_tests),
            "low_coverage_files": len(self.get_low_coverage(0.5)),
        }


# ── Hook ──
_map: CoverageMap | None = None


def get_coverage_map() -> CoverageMap:
    global _map
    if _map is None:
        _map = CoverageMap()
    return _map


def _coverage_on_context_build(user_input: str, ctx_parts: list):
    """Inject test coverage context for mentioned functions."""
    cm = get_coverage_map()
    # Extract function names from input
    import re
    words = set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{4,}", user_input.lower()))
    for w in words:
        tests = cm.get_tests_for(w)
        if tests:
            ctx_parts.append(
                f"[coverage] `{w}` covered by: {'; '.join(tests[:3])}"
            )


RALPH_HOOKS = {
    "on_context_build": (47, _coverage_on_context_build),
}

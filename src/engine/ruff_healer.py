"""
ruff_healer.py — Fast, safe first-line repair using ruff --fix --safe.

Runs BEFORE CodeRepairer's complex strategies. Ruff is:
  - Sub-second for most files
  - Safe (only fixes that never change semantics)
  - Deterministic (same input → same output)

Safety level: SAFE — ruff --fix --safe only applies:
  - Remove unused imports (F401)
  - Convert tabs to spaces (W191)
  - Fix trailing commas (COM812)
  - Sort imports (I001)
  - Remove unnecessary parens (UP034)
  ...and other purely cosmetic/semantics-preserving fixes.

Does NOT run --fix-unsafe (would risk behavior changes).
"""

import subprocess
from pathlib import Path


class RuffHealer:
    """First-line healer: ruff check --fix --safe.

    Call safe_fix(filepath) when any tool reports an error on a Python file.
    It's the fastest, safest fix. If ruff fixes the issue, skip CodeRepairer.
    """

    RUFF_PATH = "ruff"

    def __init__(self):
        self._total_fixes: int = 0
        self._failed_attempts: int = 0

    def safe_fix(self, filepath: str, timeout: int = 30) -> dict:
        """Run ruff check --fix --safe on a single file.

        Returns:
            dict with:
                success: bool — did ruff run without crashing?
                fixed: int — number of fixes applied
                remaining: list[str] — remaining issues (not auto-fixable safely)
                output: str — ruff's stdout/stderr
        """
        result = {"success": False, "fixed": 0, "remaining": [], "output": ""}

        fp = Path(filepath)
        if not fp.exists():
            result["output"] = f"File not found: {filepath}"
            return result

        # ── Step 1: Apply safe fixes ──
        try:
            r = subprocess.run(
                [self.RUFF_PATH, "check", "--fix", "--safe", str(fp)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            result["output"] = (r.stdout or "") + "\n" + (r.stderr or "")
            fixed = (r.stdout or "").count(" FIXED ") + (r.stderr or "").count(" FIXED ")
            result["fixed"] = fixed
            result["success"] = True
            self._total_fixes += fixed
        except subprocess.TimeoutExpired:
            result["output"] = f"ruff timed out after {timeout}s on {filepath}"
            self._failed_attempts += 1
            return result
        except FileNotFoundError:
            result["output"] = "ruff not found in PATH — install with: pip install ruff"
            self._failed_attempts += 1
            return result
        except Exception as e:
            result["output"] = f"ruff error: {e}"
            self._failed_attempts += 1
            return result

        # ── Step 2: Check remaining issues ──
        try:
            r2 = subprocess.run(
                [self.RUFF_PATH, "check", str(fp)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            remaining_output = (r2.stdout or "").strip()
            if remaining_output:
                result["remaining"] = [
                    line.strip() for line in remaining_output.splitlines()
                    if line.strip()
                ][:20]
        except Exception:
            pass

        return result

    def safe_fix_all(self, filepaths: list[str], timeout: int = 60) -> dict:
        """Run ruff check --fix --safe across multiple files.

        Returns aggregate result dict.
        """
        aggregate = {
            "success": True,
            "total_fixed": 0,
            "files_fixed": 0,
            "errors": [],
        }

        for fp in filepaths:
            r = self.safe_fix(fp, timeout=timeout)
            if not r["success"]:
                aggregate["success"] = False
                aggregate["errors"].append(f"{fp}: {r['output'][:120]}")
            if r["fixed"] > 0:
                aggregate["files_fixed"] += 1
                aggregate["total_fixed"] += r["fixed"]

        return aggregate

    @property
    def stats(self) -> dict:
        return {"total_fixes": self._total_fixes, "failed": self._failed_attempts}

    def render(self) -> str:
        return (
            f"  RUFF HEALER: {self._total_fixes} fixes, "
            f"{self._failed_attempts} failures"
        )

    def render_compact(self) -> str:
        return f"[Ruff:{self._total_fixes}f/{self._failed_attempts}F]"

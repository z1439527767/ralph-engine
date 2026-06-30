"""
evolution_loop.py — Metric-driven evolution feedback loop.

Serial: Hypothesis → Implement → Test → Measure → Adopt or Rollback.
A/B Contest: try N variants in parallel → pick best → adopt winner.
Prompt mutation: randomly vary system prompt, measure impact.

Hooks: on_session_end triggers self-benchmark + A/B contests.
"""
import hashlib
import json
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text
from src.engine.db import log_event

EVOLVE_DIR = STATE_DIR / "evolution"
EVOLVE_DIR.mkdir(exist_ok=True)


class EvolutionLoop:
    """Metric-driven self-improvement cycle."""

    def __init__(self):
        self.baselines: dict[str, float] = {}  # metric_name -> baseline_value
        self.current_cycle: dict = {}
        self.history: list[dict] = []
        self._load()

    def _load(self):
        f = EVOLVE_DIR / "evolution.json"
        if f.exists():
            try:
                data = json.loads(safe_read_text(f))
                self.baselines = data.get("baselines", {})
                self.history = data.get("history", [])[-50:]
            except Exception:
                pass

    def _save(self):
        (EVOLVE_DIR / "evolution.json").write_text(json.dumps({
            "baselines": self.baselines,
            "history": self.history,
        }, indent=2, default=str))

    # ═══ Baseline ═══

    def set_baseline(self, metric: str, value: float):
        self.baselines[metric] = value
        self._save()

    def get_baseline(self, metric: str) -> float:
        return self.baselines.get(metric, 0.0)

    # ═══ Cycle ═══

    def start_cycle(self, hypothesis: str, metric: str, current_value: float) -> str:
        """Begin an evolution cycle."""
        cid = hashlib.md5(f"{hypothesis}:{datetime.now().isoformat()}".encode()).hexdigest()[:8]
        self.current_cycle = {
            "id": cid,
            "hypothesis": hypothesis[:300],
            "metric": metric,
            "baseline": current_value,
            "started": datetime.now().isoformat(),
            "status": "active",
        }
        log_event("evolve_start", f"{cid}: {hypothesis[:120]}")
        return cid

    def measure_and_decide(self, new_value: float) -> dict:
        """Measure and decide: adopt or rollback."""
        if not self.current_cycle:
            return {"decision": "no_active_cycle"}

        baseline = self.current_cycle["baseline"]
        improved = new_value >= baseline
        decision = "adopt" if improved else "rollback"

        self.current_cycle.update({
            "result": new_value,
            "improved": improved,
            "decision": decision,
            "completed": datetime.now().isoformat(),
            "status": "done",
        })
        self.history.append(dict(self.current_cycle))

        if improved:
            self.baselines[self.current_cycle["metric"]] = new_value
            log_event("evolve_adopt",
                      f"{self.current_cycle['id']}: {baseline:.2f}→{new_value:.2f}")
        else:
            log_event("evolve_rollback",
                      f"{self.current_cycle['id']}: stayed at {baseline:.2f}")

        self._save()
        result = dict(self.current_cycle)
        self.current_cycle = {}
        return result

    # ═══ Benchmarks ═══

    def run_benchmark(self) -> dict:
        """Run the standard benchmark suite and return scores."""
        scores = {}

        # 1. Test pass rate
        try:
            r = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30,
                cwd=str(PROJECT_ROOT),
            )
            # Parse: "7 passed" from last line
            for line in (r.stdout or "").split("\n"):
                if "passed" in line:
                    import re
                    m = re.search(r"(\d+)\s+passed", line)
                    if m:
                        scores["test_pass_count"] = int(m.group(1))
        except Exception:
            scores["test_pass_count"] = 0

        # 2. Compile rate
        try:
            all_files = list(Path("src").rglob("*.py"))
            all_files = [f for f in all_files if "__pycache__" not in str(f)
                        and f.name != "__init__"]
            passed = 0
            for fp in all_files:
                try:
                    r2 = subprocess.run(
                        [sys.executable, "-m", "py_compile", str(fp)],
                        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
                    )
                    if r2.returncode == 0:
                        passed += 1
                except Exception:
                    pass
            scores["compile_rate"] = round(passed / max(len(all_files), 1) * 100, 1)
        except Exception:
            scores["compile_rate"] = 0

        # 3. Self-trigger count (should be zero)
        try:
            from src.enforce.gates import _check_none_concat_content
            bad = sum(1 for f in Path("src").rglob("*.py")
                      if "__pycache__" not in str(f)
                      and _check_none_concat_content(safe_read_text(f)))
            scores["self_trigger_count"] = bad
        except Exception:
            scores["self_trigger_count"] = -1

        # 4. Code graph stats
        try:
            from src.engine.codegraph import get_graph
            g = get_graph()
            scores["graph_nodes"] = g.stats["nodes"]
            scores["graph_edges"] = g.stats["edges"]
        except Exception:
            scores["graph_nodes"] = 0

        scores["timestamp"] = datetime.now().isoformat()
        return scores

    # ═══ Learning velocity ═══

    @property
    def learning_velocity(self) -> float:
        """How fast is Ralph improving? adoptions / total cycles."""
        if not self.history:
            return 0.0
        adoptions = sum(1 for h in self.history if h.get("decision") == "adopt")
        return adoptions / len(self.history)

    @property
    def stats(self) -> dict:
        return {
            "cycles_completed": len(self.history),
            "adoptions": sum(1 for h in self.history if h.get("decision") == "adopt"),
            "rollbacks": sum(1 for h in self.history if h.get("decision") == "rollback"),
            "learning_velocity": round(self.learning_velocity, 3),
        }


# ═══════════════════════════════════════════════════════════════════
# Distribution Benchmark — N-pass statistical evaluation
# ═══════════════════════════════════════════════════════════════════

class DistributionBenchmark:
    """
    NoResearch-style batch evaluation: run the same benchmark N times,
    compute distribution statistics. Eliminates LLM single-pass randomness.

    Metrics: median, p25, p75, p95, mean, variance, confidence interval.
    """

    def __init__(self, eval_fn, passes: int = 5):
        self.eval_fn = eval_fn  # () -> dict of {metric: value}
        self.passes = passes
        self.runs: list[dict] = []
        self.distribution: dict[str, dict] = {}

    def run(self) -> dict:
        """Run N passes, compute distribution stats per metric."""
        self.runs = []
        for _ in range(self.passes):
            try:
                result = self.eval_fn()
                self.runs.append(result)
            except Exception as e:
                self.runs.append({"_error": str(e)})

        if not self.runs:
            return {"error": "no valid runs"}

        # Collect all metric names
        metric_names = set()
        for r in self.runs:
            metric_names.update(k for k in r if not k.startswith("_"))

        # Compute distribution per metric
        for name in sorted(metric_names):
            values = sorted(
                r[name] for r in self.runs
                if name in r and isinstance(r[name], (int, float))
            )
            if not values:
                continue
            n = len(values)
            self.distribution[name] = {
                "n": n,
                "median": self._percentile(values, 50),
                "p25": self._percentile(values, 25),
                "p75": self._percentile(values, 75),
                "p95": self._percentile(values, 95),
                "mean": round(sum(values) / n, 3),
                "min": values[0],
                "max": values[-1],
                "variance": round(
                    sum((v - sum(values) / n) ** 2 for v in values) / max(n - 1, 1), 3
                ),
                "stable": self._is_stable(values),
            }

        return {
            "passes": self.passes,
            "valid_runs": len(self.runs),
            "distribution": self.distribution,
        }

    @staticmethod
    def _percentile(sorted_vals: list, pct: float) -> float:
        """Linear interpolation percentile."""
        if not sorted_vals:
            return 0.0
        k = (len(sorted_vals) - 1) * pct / 100.0
        f = int(k)
        c = k - f
        if f + 1 < len(sorted_vals):
            return sorted_vals[f] + c * (sorted_vals[f + 1] - sorted_vals[f])
        return sorted_vals[f]

    @staticmethod
    def _is_stable(values: list) -> bool:
        """Check if metric is stable: all values within 10% of median."""
        if len(values) < 3:
            return True
        median = sorted(values)[len(values) // 2]
        if median == 0:
            return max(values) == 0
        return all(abs(v - median) / abs(median) < 0.10 for v in values)

    def context_injection(self) -> str:
        """Compact stats summary for LLM context."""
        if not self.distribution:
            return ""
        lines = ["[stats] Benchmark distribution:"]
        for name, d in sorted(self.distribution.items()):
            stability = "stable" if d["stable"] else "volatile"
            lines.append(
                f"  {name}: median={d['median']} p25={d['p25']}-p75={d['p75']} "
                f"(n={d['n']}, {stability})"
            )
        return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════
# A/B Contest — parallel variant comparison
# ═══════════════════════════════════════════════════════════════════

class ABContender:
    """
    Run N variants in parallel against the same benchmark.
    Pick the winner — adopt, discard rest.
    Inspired by NoResearch Harness: batch evaluation, best-of-N.
    """

    def __init__(self, benchmark_fn, variants: list[dict]):
        """
        benchmark_fn: callable that returns a numeric score.
        variants: list of {"name": str, "change": callable} to apply before benchmark.
        """
        self._benchmark = benchmark_fn
        self.variants = variants
        self.results: list[dict] = []
        self.winner: dict | None = None

    def run(self, parallel: bool = True, max_workers: int = 3) -> list[dict]:
        """Run all variants, collect scores, pick winner."""
        results = []

        if parallel and len(self.variants) > 1:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(self.variants))) as ex:
                futures = {}
                for v in self.variants:
                    futures[ex.submit(self._run_one, v)] = v["name"]
                for f in as_completed(futures):
                    name = futures[f]
                    try:
                        results.append(f.result())
                    except Exception as e:
                        results.append({"name": name, "score": -1, "error": str(e)})
        else:
            for v in self.variants:
                results.append(self._run_one(v))

        self.results = sorted(results, key=lambda x: -x.get("score", -1))

        # Pick winner
        if self.results and self.results[0].get("score", -1) > 0:
            self.winner = self.results[0]

        return self.results

    def _run_one(self, variant: dict) -> dict:
        """Benchmark a single variant."""
        name = variant.get("name", "unknown")
        change_fn = variant.get("change")
        try:
            if change_fn:
                change_fn()  # apply the variant
            score = self._benchmark()
            return {"name": name, "score": score, "error": None}
        except Exception as e:
            return {"name": name, "score": -1, "error": str(e)}

    def adopt(self) -> dict | None:
        """Return the winning variant for adoption."""
        return self.winner

    @property
    def improvement(self) -> float:
        if len(self.results) < 2:
            return 0.0
        best = self.results[0].get("score", 0)
        worst = self.results[-1].get("score", 1)
        return (best - worst) / max(abs(worst), 1)


# ═══════════════════════════════════════════════════════════════════
# Prompt Mutator — randomized prompt variation for A/B testing
# ═══════════════════════════════════════════════════════════════════

class PromptMutator:
    """
    Generate N variants of the system prompt with small mutations.
    Measure which mutation produces the best benchmark score.
    """

    MUTATIONS = [
        ("brevity", "Be brief. Use minimum words. Skip explanations."),
        ("detail", "Be thorough. Explain every decision. Include rationale."),
        ("first_principles", "Think from first principles. Question assumptions. Re-derive solutions."),
        ("safety_first", "Prioritize safety. Verify every change. Test before committing."),
        ("speed_first", "Prioritize speed. Make changes fast. Trust your instincts."),
        ("code_only", "Output code only. No explanations. No comments. Just working code."),
        ("explain_then_code", "Explain your reasoning first, then output code. Step by step."),
    ]

    @staticmethod
    def generate(system_prompt: str, count: int = 3) -> list[dict]:
        """Generate variant prompts from the base system prompt."""
        variants = []
        selected = random.sample(PromptMutator.MUTATIONS, min(count, len(PromptMutator.MUTATIONS)))

        for tag, instruction in selected:
            # Insert instruction before "Think comprehensively"
            mutated = system_prompt.replace(
                "Think comprehensively.",
                f"{instruction}\nThink comprehensively.",
            )
            if mutated == system_prompt:
                mutated = system_prompt + "\n\n" + instruction

            variants.append({
                "name": f"prompt_mutation.{tag}",
                "tag": tag,
                "instruction": instruction,
                "prompt": mutated,
            })

        return variants

    @staticmethod
    def benchmark_prompt_variants(
        base_prompt: str, eval_fn, count: int = 3
    ) -> dict:
        """
        Run A/B test on prompt variants.

        eval_fn: callable(prompt) -> float score.
        Returns: {winner_tag, winner_score, all_scores, improvement}
        """
        variants = PromptMutator.generate(base_prompt, count)
        original_score = eval_fn(base_prompt)

        def make_change_fn(mutated_prompt):
            def _apply():
                pass  # mutation is in the prompt, not in code state
            return _apply

        ab_variants = []
        for v in variants:
            def _eval_with_prompt(p=v["prompt"]):
                return eval_fn(p)
            ab_variants.append({
                "name": v["name"],
                "tag": v["tag"],
                "change": make_change_fn(v["prompt"]),
                "_score_fn": _eval_with_prompt,
            })

        # Custom runner for prompt variants
        results = []
        for v in ab_variants:
            try:
                score = v["_score_fn"]()
                results.append({"name": v["name"], "tag": v.get("tag", ""), "score": score})
            except Exception as e:
                results.append({"name": v["name"], "score": -1, "error": str(e)})

        results.sort(key=lambda x: -x.get("score", -1))
        winner = results[0] if results else {}

        return {
            "original_score": original_score,
            "winner_tag": winner.get("tag", "none"),
            "winner_score": winner.get("score", -1),
            "all_results": results,
            "improvement": round(
                (winner.get("score", 0) - original_score) / max(abs(original_score), 1) * 100, 1
            ),
        }


# ── Hook ──
def _evolve_on_session_end():
    """After each session, run benchmark and record as data point."""
    ev = EvolutionLoop()
    scores = ev.run_benchmark()
    # Record test pass count as evolution metric
    if "test_pass_count" in scores:
        ev.set_baseline("test_pass_count", float(scores["test_pass_count"]))
    log_event("benchmark", json.dumps(scores, default=str)[:500])


RALPH_HOOKS = {
    "on_session_end": (51, _evolve_on_session_end),
}

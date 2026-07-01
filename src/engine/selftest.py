"""
selftest.py — Self-testing framework for engine integrity.

Before any self-modification, the engine must verify:
1. Core tool execution works (Read, Write, Edit, Bash, Glob, Grep)
2. All modules import correctly
3. Enforcement gates function properly
4. State persistence works
5. No performance regression

Tests are deterministic CODE — the LLM cannot skip them.
Every self-mutation triggers at minimum the smoke test suite.
"""

import json
import sys
import time
from datetime import datetime

from src.engine.config import PROJECT_ROOT, STATE_DIR, safe_read_text

TEST_DIR = STATE_DIR / "selftest"
TEST_DIR.mkdir(exist_ok=True)


class TestResult:
    """A single test result."""

    def __init__(self, name: str):
        self.name = name
        self.passed: bool = False
        self.duration_ms: float = 0
        self.error: str = ""
        self.output: str = ""

    def __repr__(self):
        status = "PASS" if self.passed else "FAIL"
        return f"[{status}] {self.name} ({self.duration_ms:.0f}ms)"


class TestSuite:
    """Collection of tests with reporting."""

    def __init__(self, name: str):
        self.name = name
        self.tests: list[TestResult] = []
        self.start_time: float = 0
        self.end_time: float = 0

    def run(self) -> bool:
        """Run all tests. Returns True if all passed."""
        self.start_time = time.time()
        self._execute_tests()
        self.end_time = time.time()
        return all(t.passed for t in self.tests)

    def _execute_tests(self):
        """Override in subclasses."""
        pass

    @property
    def summary(self) -> str:
        passed = sum(1 for t in self.tests if t.passed)
        total = len(self.tests)
        duration = (self.end_time - self.start_time) * 1000
        status = "ALL PASSED" if passed == total else f"{total - passed} FAILED"
        return f"{self.name}: {passed}/{total} passed ({duration:.0f}ms) — {status}"

    def report(self) -> str:
        lines = [self.summary, "-" * 50]
        for t in self.tests:
            lines.append(str(t))
            if t.error:
                lines.append(f"   Error: {t.error[:200]}")
        return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════
# Smoke Tests — Must pass before any self-modification
# ═══════════════════════════════════════════════════════════════════


class SmokeTests(TestSuite):
    """Fast smoke tests. Must run before every self-mutation."""

    def __init__(self):
        super().__init__("Smoke Tests")

    def _execute_tests(self):
        self.test_tool_read()
        self.test_tool_write()
        self.test_tool_glob()
        self.test_tool_grep()
        self.test_tool_edit()
        self.test_module_imports()
        self.test_state_persistence()

    def test_tool_read(self):
        t = TestResult("Tool: Read")
        start = time.time()
        try:
            from src.engine.core import execute_tool

            r = execute_tool("Read", {"file_path": str(PROJECT_ROOT / "src" / "ralph.py")})
            t.passed = r.startswith("#!/usr/bin/env python3")
            t.output = f"Read {len(r)} chars"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_tool_write(self):
        t = TestResult("Tool: Write")
        start = time.time()
        test_file = TEST_DIR / "_smoke_test.txt"
        try:
            from src.engine.core import execute_tool

            execute_tool("Write", {"file_path": str(test_file), "content": "smoke test"})
            t.passed = test_file.exists() and safe_read_text(test_file) == "smoke test"
            test_file.unlink(missing_ok=True)
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_tool_glob(self):
        t = TestResult("Tool: Glob")
        start = time.time()
        try:
            from src.engine.core import execute_tool

            r = execute_tool("Glob", {"pattern": "src/**/*.py"})
            t.passed = "core.py" in r and len(r.split("\n")) > 10
            t.output = f"Found {len(r.split(chr(10)))} files"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_tool_grep(self):
        t = TestResult("Tool: Grep")
        start = time.time()
        try:
            from src.engine.core import execute_tool

            r = execute_tool("Grep", {"pattern": "class Ralph", "path": "src/engine/core.py"})
            t.passed = "class Ralph" in r
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_tool_edit(self):
        t = TestResult("Tool: Edit")
        start = time.time()
        test_file = TEST_DIR / "_smoke_edit.txt"
        try:
            from src.engine.core import execute_tool

            execute_tool("Write", {"file_path": str(test_file), "content": "hello world"})
            execute_tool(
                "Edit", {"file_path": str(test_file), "old_string": "hello", "new_string": "hi"}
            )
            content = safe_read_text(test_file)
            t.passed = content == "hi world"
            test_file.unlink(missing_ok=True)
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_module_imports(self):
        t = TestResult("Module: All imports")
        start = time.time()
        modules = [
            "src.engine.core",
            "src.engine.config",
            "src.engine.brain",
            "src.engine.evolve",
            "src.engine.audit",
            "src.engine.memory",
            "src.engine.lang",
            "src.engine.cost",
            "src.engine.matrix",
            "src.engine.storm",
            "src.engine.heartbeat",
            "src.engine.knowledge",
            "src.engine.selftest",
            "src.engine.friction",
            "src.engine.consolidator",
            "src.engine.autonomy",
            "src.engine.efficiency",
            "src.engine.lsp",
            "src.engine.think",
            "src.engine.introspect",
            "src.enforce.gates",
            "src.enforce.verify",
            "src.enforce.compliance",
            "src.enforce.conventions",
            "src.tools.registry",
            "src.tools.web",
            "src.tools.parallel",
            "src.tools.git",
            "src.tools.exec",
        ]
        failed = []
        for mod in modules:
            try:
                __import__(mod)
            except ImportError as e:
                failed.append(f"{mod}: {e}")
        t.passed = len(failed) == 0
        t.output = f"Imported {len(modules) - len(failed)}/{len(modules)}"
        if failed:
            t.error = "; ".join(failed[:3])
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_state_persistence(self):
        t = TestResult("State: Persistence")
        start = time.time()
        try:
            test_file = TEST_DIR / "_smoke_state.json"
            data = {"test": True, "ts": datetime.now().isoformat()}
            test_file.write_text(json.dumps(data))
            loaded = json.loads(safe_read_text(test_file))
            t.passed = bool(loaded.get("test"))
            test_file.unlink(missing_ok=True)
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)


# ═══════════════════════════════════════════════════════════════════
# Integrity Tests — Verify enforcement and brain subsystems
# ═══════════════════════════════════════════════════════════════════


class IntegrityTests(TestSuite):
    """Verify enforcement and brain subsystems work correctly."""

    def __init__(self):
        super().__init__("Integrity Tests")

    def _execute_tests(self):
        self.test_gates_pre()
        self.test_gates_post()
        self.test_verify_syntax()
        self.test_compliance()
        self.test_brain_emotion()
        self.test_brain_intuition()
        self.test_self_heal()
        self.test_self_modify_safety()
        self.test_knowledge_graph()
        self.test_heartbeat()

    def test_gates_pre(self):
        t = TestResult("Gates: PreGate blocks edit without read")
        start = time.time()
        try:
            from src.enforce.gates import PreGate

            gate = PreGate()
            # Mark a file as read first
            gate.mark_read("/test/known.py")
            # Edit with known file should be allowed (read recorded)
            r1 = gate.check("Edit", {"file_path": "/test/known.py"})
            # Edit without read on new file should be denied
            r2 = gate.check("Edit", {"file_path": "/test/unknown.py"})
            t.passed = r1.allowed and not r2.allowed
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_gates_post(self):
        t = TestResult("Gates: PostGate records errors")
        start = time.time()
        try:
            from src.enforce.gates import PostGate

            gate = PostGate()
            r = gate.check("Bash", {"command": "test"}, "ERROR: something failed")
            t.passed = r.allowed  # PostGate allows but records
            # Clean up test artifacts from production compliance
            gate.compliance.clear_errors()
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_verify_syntax(self):
        t = TestResult("Verify: AutoVerify syntax check")
        start = time.time()
        try:
            import os
            import tempfile

            from src.enforce.verify import AutoVerify

            # Write a clean Python file to temp
            fp = os.path.join(tempfile.gettempdir(), "_ralph_verify_test.py")
            with open(fp, "w", encoding="utf-8") as f:
                f.write("def hello():\n    return 42\n")
            r = AutoVerify.check("Write", {"file_path": fp})
            t.passed = r is None  # None means all good
            os.unlink(fp)
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_compliance(self):
        t = TestResult("State: ComplianceTracker")
        start = time.time()
        try:
            from src.enforce.compliance import ComplianceTracker

            ct = ComplianceTracker()
            ct.mark_read("/test/file.py")
            ct.add_error("Test", "test error")
            summary = ct.summary
            t.passed = "/test/file.py" in ct.read_files and len(ct.errors) >= 1
            t.output = summary[:100]
            # Clean up test artifacts from production compliance
            ct.clear_errors()
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_brain_emotion(self):
        t = TestResult("Brain: Emotion detection")
        start = time.time()
        try:
            from src.engine.brain import detect_emotion

            r1 = detect_emotion("this is urgent fix it asap")
            r2 = detect_emotion("just a normal question")
            t.passed = r1 == "URGENT" and r2 == "FLOW"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_brain_intuition(self):
        t = TestResult("Brain: Intuition engine")
        start = time.time()
        try:
            from src.engine.brain import Intuition

            i = Intuition()
            unique_trigger = f"intuition-test-{int(time.time())}"
            i.learn(unique_trigger, "expected-outcome")
            i.learn(unique_trigger, "expected-outcome")
            i.learn(unique_trigger, "expected-outcome")
            prediction = i.predict(unique_trigger)
            t.passed = "expected-outcome" in prediction
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_self_heal(self):
        t = TestResult("Evolve: SelfHealer")
        start = time.time()
        try:
            from src.engine.evolve import SelfHealer

            # Test JSON trailing comma fix
            test_file = TEST_DIR / "_heal_test.json"
            test_file.write_text('{"key": "value",}')
            result = SelfHealer.heal(str(test_file), "trailing comma in json")
            test_file.unlink(missing_ok=True)
            t.passed = result.get("fixed", False) or result.get("action", "") != ""
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_self_modify_safety(self):
        t = TestResult("Evolve: SelfModify safety net")
        start = time.time()
        try:
            from src.engine.evolve import SelfModify

            sm = SelfModify()
            # Test that modifying non-existent content fails
            test_file = TEST_DIR / "_modify_test.txt"
            test_file.write_text("original content")
            r = sm.mutate(str(test_file), "nonexistent text", "new text")
            t.passed = not r["success"] and "not found" in r.get("error", "")
            test_file.unlink(missing_ok=True)
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_knowledge_graph(self):
        t = TestResult("Knowledge: Graph operations")
        start = time.time()
        try:
            from src.engine.knowledge import KnowledgeGraph

            kg = KnowledgeGraph()
            kg.learn_from_error("test error", "root cause", "apply fix", ["test.py"])
            chains = kg.find_causal_chains()
            t.passed = len(chains) > 0
            t.output = f"Chains: {len(chains)}, Nodes: {kg.stats['total_nodes']}"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_heartbeat(self):
        t = TestResult("Heartbeat: Health check runs")
        start = time.time()
        try:
            from src.engine.heartbeat import HealthMonitor

            hm = HealthMonitor()
            findings = hm.run_all()
            t.passed = isinstance(findings, list)
            t.output = f"Health findings: {len(findings)}"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)


# ═══════════════════════════════════════════════════════════════════
# Regression Tests — Before/after comparison
# ═══════════════════════════════════════════════════════════════════


class RegressionTests(TestSuite):
    """Compare current performance vs baseline."""

    def __init__(self):
        super().__init__("Regression Tests")
        self.baseline_file = TEST_DIR / "baseline.json"

    def _execute_tests(self):
        self.test_import_speed()
        self.test_tool_read_speed()
        self.test_compare_baseline()

    def test_import_speed(self):
        t = TestResult("Perf: Import speed")
        start = time.time()
        try:
            # Fresh import (not cached by __pycache__ if possible)
            import importlib

            for mod in ["src.engine.core", "src.engine.brain", "src.engine.evolve"]:
                mod_obj = sys.modules.get(mod)
                if mod_obj is not None:
                    importlib.reload(mod_obj)
            t.passed = True
            t.output = f"Imported in {(time.time() - start) * 1000:.0f}ms"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_tool_read_speed(self):
        t = TestResult("Perf: Read 100 files")
        start = time.time()
        try:
            from src.engine.core import execute_tool

            # Read the same file multiple times to avoid caching variance
            for _ in range(100):
                execute_tool("Read", {"file_path": str(PROJECT_ROOT / "src" / "ralph.py"), "limit": 5})
            t.passed = True
            t.output = f"100 reads in {(time.time() - start) * 1000:.0f}ms"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = (time.time() - start) * 1000
        self.tests.append(t)

    def test_compare_baseline(self):
        t = TestResult("Perf: Baseline comparison")
        try:
            current = {
                "import": next(
                    (x.duration_ms for x in self.tests if x.name == "Perf: Import speed"), 0
                ),
                "read": next(
                    (x.duration_ms for x in self.tests if x.name == "Perf: Read 100 files"), 0
                ),
            }

            if self.baseline_file.exists():
                baseline = json.loads(safe_read_text(self.baseline_file))
                import_regression = current["import"] > baseline["import"] * 1.5
                read_regression = current["read"] > baseline["read"] * 1.5
                t.passed = not (import_regression or read_regression)
                t.output = (
                    f"Import: {current['import']:.0f}ms "
                    f"(baseline: {baseline['import']:.0f}ms) | "
                    f"Read: {current['read']:.0f}ms "
                    f"(baseline: {baseline['read']:.0f}ms)"
                )
                if not t.passed:
                    t.error = "Performance regression detected!"
            else:
                # First run — save baseline
                self.baseline_file.write_text(json.dumps(current, indent=2))
                t.passed = True
                t.output = "Baseline established"
        except Exception as e:
            t.error = str(e)
        t.duration_ms = 0
        self.tests.append(t)


# ═══════════════════════════════════════════════════════════════════
# Test Runner
# ═══════════════════════════════════════════════════════════════════


class TestRunner:
    """Run all test suites and report."""

    def __init__(self):
        self.suites = [SmokeTests(), IntegrityTests(), RegressionTests()]
        self.results_file = TEST_DIR / "results.jsonl"

    def run_smoke(self) -> bool:
        """Run only smoke tests (fast, before every mutation)."""
        suite = self.suites[0]
        passed = suite.run()
        self._log(suite)
        return passed

    def run_all(self) -> dict:
        """Run all test suites."""
        results = {}
        all_passed = True

        for suite in self.suites:
            passed = suite.run()
            results[suite.name] = {
                "passed": passed,
                "total": len(suite.tests),
                "passed_count": sum(1 for t in suite.tests if t.passed),
                "report": suite.report(),
            }
            self._log(suite)
            if not passed:
                all_passed = False

        return {
            "all_passed": all_passed,
            "suites": results,
            "summary": "\n\n".join(r["report"] for r in results.values()),
        }

    def _log(self, suite: TestSuite):
        entry = json.dumps(
            {
                "ts": datetime.now().isoformat(),
                "suite": suite.name,
                "passed": all(t.passed for t in suite.tests),
                "total": len(suite.tests),
                "passed_count": sum(1 for t in suite.tests if t.passed),
                "duration_ms": (suite.end_time - suite.start_time) * 1000,
            }
        )
        with open(self.results_file, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    def get_last_results(self) -> dict:
        """Get most recent test results."""
        if not self.results_file.exists():
            return {"runs": 0}
        entries = []
        with open(self.results_file, encoding='utf-8') as fh:
            for line in fh:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
        return {
            "runs": len(entries),
            "last": entries[-1] if entries else None,
            "recent_failures": [e for e in entries[-10:] if not e["passed"]],
        }

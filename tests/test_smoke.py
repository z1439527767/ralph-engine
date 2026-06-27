"""Smoke tests — must pass before any self-modification."""
import pytest
from src.selftest import SmokeTests


def test_all_smoke():
    """Run all 7 smoke tests."""
    suite = SmokeTests()
    passed = suite.run()
    assert passed, f"Smoke tests failed:\n{suite.report()}"


def test_tool_read():
    from src.core import execute_tool
    from pathlib import Path
    r = execute_tool("Read", {"file_path": str(Path("ralph.py").resolve())})
    assert r.startswith("#!/usr/bin/env python3")


def test_tool_write():
    import tempfile, os
    from src.core import execute_tool
    fp = os.path.join(tempfile.gettempdir(), "_ralph_smoke_test.txt")
    execute_tool("Write", {"file_path": fp, "content": "test"})
    assert os.path.exists(fp)
    with open(fp) as f:
        assert f.read() == "test"
    os.unlink(fp)


def test_tool_glob():
    from src.core import execute_tool
    r = execute_tool("Glob", {"pattern": "src/**/*.py"})
    assert "core.py" in r


def test_tool_edit():
    import tempfile, os
    from src.core import execute_tool
    fp = os.path.join(tempfile.gettempdir(), "_ralph_edit_test.txt")
    execute_tool("Write", {"file_path": fp, "content": "hello world"})
    execute_tool("Edit", {"file_path": fp, "old_string": "hello", "new_string": "hi"})
    with open(fp) as f:
        assert f.read() == "hi world"
    os.unlink(fp)


def test_all_imports():
    modules = [
        "src.core", "src.config", "src.brain", "src.evolve",
        "src.heartbeat", "src.knowledge", "src.selftest",
        "src.audit", "src.memory", "src.lang", "src.cost",
        "src.diagnose", "src.plan", "src.diverge", "src.rules", "src.matrix",
        "src.enforce.gates", "src.enforce.verify", "src.enforce.compliance",
        "src.tools.registry", "src.tools.web",
        "src.tools.diffview", "src.tools.parallel",
    ]
    for mod in modules:
        __import__(mod)

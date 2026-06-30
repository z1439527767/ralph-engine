"""Smoke tests — must pass before any self-modification."""

from src.engine.selftest import SmokeTests


def test_all_smoke():
    """Run all 7 smoke tests."""
    suite = SmokeTests()
    passed = suite.run()
    assert passed, f"Smoke tests failed:\n{suite.report()}"


def test_tool_read():
    from pathlib import Path

    from src.engine.core import execute_tool

    r = execute_tool("Read", {"file_path": str(Path("src/ralph.py").resolve())})
    assert r.startswith("#!/usr/bin/env python3")


def test_tool_write():
    import os
    import tempfile

    from src.engine.core import execute_tool

    fp = os.path.join(tempfile.gettempdir(), "_ralph_smoke_test.txt")
    execute_tool("Write", {"file_path": fp, "content": "test"})
    assert os.path.exists(fp)
    with open(fp) as f:
        assert f.read() == "test"
    os.unlink(fp)


def test_tool_glob():
    from src.engine.core import execute_tool

    r = execute_tool("Glob", {"pattern": "src/**/*.py"})
    assert "ralph.py" in r


def test_tool_edit():
    import os
    import tempfile

    from src.engine.core import execute_tool

    fp = os.path.join(tempfile.gettempdir(), "_ralph_edit_test.txt")
    execute_tool("Write", {"file_path": fp, "content": "hello world"})
    execute_tool("Edit", {"file_path": fp, "old_string": "hello", "new_string": "hi"})
    with open(fp) as f:
        assert f.read() == "hi world"
    os.unlink(fp)


def test_all_imports():
    modules = [
        "src.engine.core",
        "src.engine.config",
        "src.engine.brain",
        "src.engine.evolve",
        "src.engine.heartbeat",
        "src.engine.knowledge",
        "src.engine.selftest",
        "src.engine.audit",
        "src.engine.memory",
        "src.engine.lang",
        "src.engine.cost",
        "src.engine.matrix",
        "src.engine.storm",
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
    for mod in modules:
        __import__(mod)

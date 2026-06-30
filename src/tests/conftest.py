"""Pytest fixtures for Ralph Engine tests."""
import sys
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))


def pytest_configure(config):
    config.addinivalue_line("markers", "smoke: fast smoke tests")
    config.addinivalue_line("markers", "integrity: subsystem integrity tests")
    config.addinivalue_line("markers", "slow: slower regression/perf tests")

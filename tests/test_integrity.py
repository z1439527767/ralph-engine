"""Integrity tests — verify enforcement, brain, and evolution subsystems."""
import pytest
from src.selftest import IntegrityTests


def test_all_integrity():
    """Run all 10 integrity tests."""
    suite = IntegrityTests()
    passed = suite.run()
    assert passed, f"Integrity tests failed:\n{suite.report()}"

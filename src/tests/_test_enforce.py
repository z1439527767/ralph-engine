"""Verification suite for enforcement hardening."""
import sys
from src.enforce.granularity import GranularityGate

def test_warn_escalation():
    """PREFER-MULTIREAD escalates to BLOCK after 5+ files accessed."""
    g = GranularityGate()
    # Touch 6 different files (each creates an _edit_states entry)
    results = []
    for i, fname in enumerate(['a.py','b.py','c.py','d.py','e.py','f.py']):
        r = g.check_tool_preference('Read', {'file_path': fname})
        results.append(r)
    # 1-4: allow or warn, 5-6: deny
    last = results[-1]
    assert not last.allowed, f"Expected BLOCK, got allowed=True rule={last.rule}"
    print(f"  [OK] Read#6: rule={last.rule} allowed={last.allowed}")

def test_grep_before_fix_escalation():
    """GREP-BEFORE-FIX escalates to BLOCK after 3 unsearched edits."""
    g = GranularityGate()
    results = []
    for i in range(3):
        r = g.check_tool_preference('Edit', {'file_path': 'b.py', 'old_string': 'x'})
        results.append(r)
    last = results[-1]
    assert not last.allowed, f"Expected BLOCK, got allowed=True rule={last.rule}"
    print(f"  [OK] Edit#3 no search: rule={last.rule} allowed={last.allowed}")

def test_verify_gap_escalation():
    """VERIFY-AFTER-EDIT escalates to BLOCK at 5 ops without verify."""
    g = GranularityGate()
    g.record_edit('c.py')
    for _ in range(6):
        g.record_operation()
    r = g.check_verify_gap('c.py')
    assert not r.allowed, f"Expected BLOCK, got allowed=True rule={r.rule}"
    print(f"  [OK] VERIFY-GAP 6 ops: rule={r.rule} allowed={r.allowed}")

def test_pipeline_stall():
    """PIPELINE-STALL: warn at 2 edits, block at 5+ edits with completeness < 30%."""
    g = GranularityGate()
    g._index_built = True
    g._knowledge_checked = True
    # 2 consecutive edits with low completeness → WARNING only
    g.record_edit('d.py')
    g.record_edit('d.py')
    r = g.check_edit('old', 'new', 'd.py')
    assert r.allowed, \
        f"2 edits should WARN not block (rule={r.rule} allowed={r.allowed})"
    assert r.rule == "PIPELINE-GAP", f"Expected PIPELINE-GAP, got {r.rule}"
    # 5+ consecutive edits with low completeness → HARD BLOCK
    for _ in range(3):
        g.record_edit('d.py')
    r2 = g.check_edit('old2', 'new2', 'd.py')
    assert not r2.allowed, \
        f"5+ edits should BLOCK (rule={r2.rule} allowed={r2.allowed})"
    print("  [OK] PIPELINE-STALL: warn at 2 edits, block at 5+")

def test_completeness_full():
    """Full pipeline yields high completeness score."""
    g = GranularityGate()
    g._index_built = True
    g._knowledge_checked = True
    g.record_read('e.py')
    g.record_search('e.py')
    g.record_edit('e.py')
    g.record_verify('e.py')
    g.record_convention('e.py')
    g.record_import_cleanup('e.py')
    g.record_test('e.py')
    score = g.compute_completeness('e.py')
    # IndexBuild(5) + KnowledgeSearch(5) + Read/Search(15) + Verify(20)
    # + Conventions(8) + Imports(7) + Tests(15) = 75
    assert score == 75, f"Expected 75, got {score}"
    print(f"  [OK] Full pipeline score: {score}%")

def test_postgate_enforcement():
    """PostGate flags incomplete pipeline after edit."""
    from src.enforce.gates import PostGate
    pg = PostGate()
    r = pg.check('Edit', {'file_path': 'f.py'}, 'OK')
    assert 'CheckSyntax' in r.reason or 'PIPELINE' in r.reason, \
        f"Expected pipeline flag, got: {r.reason[:100]}"
    print(f"  [OK] PostGate after edit: allowed={r.allowed}")

def test_warn_counts_reset():
    """Reset clears warning counts."""
    g = GranularityGate()
    # GREP-BEFORE-FIX triggers _record_warn on each unsearched Edit
    for _ in range(2):
        g.check_tool_preference('Edit', {'file_path': 'z.py', 'old_string': 'x'})
    assert len(g._warn_counts) > 0, "Should have warnings"
    g.reset()
    assert len(g._warn_counts) == 0, "Reset should clear warnings"
    print("  [OK] Reset clears warning counts")

if __name__ == '__main__':
    tests = [
        test_warn_escalation,
        test_grep_before_fix_escalation,
        test_verify_gap_escalation,
        test_pipeline_stall,
        test_completeness_full,
        test_postgate_enforcement,
        test_warn_counts_reset,
    ]
    passed = 0
    for t in tests:
        try:
            t()
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {t.__name__}: {e}")
    print(f"\n{'='*50}")
    print(f"PASSED: {passed}/{len(tests)}")
    print(f"{'='*50}")
    sys.exit(0 if passed == len(tests) else 1)

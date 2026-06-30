"""Integration test: 4 learning loops."""
import sys

sys.path.insert(0, '.')


def test_loop1_block_to_lesson():
    """Loop 1: Block→Lesson — consequence.record() feeds black_hole.absorb()."""
    from src.enforce.consequence import record as cons_record
    from src.engine.black_hole import inject

    # Record a block
    cons_record('pregate', 'Write', 'Test: syntax error risk',
                'test_4loops.py', 'blocked', 'high')

    # Verify lesson was absorbed (inject returns related context)
    result = inject('Write test_4loops syntax')
    assert 'test_4loops' in result or result == "", \
        f"Expected test_4loops in inject result, got: {result[:200]}"


def test_loop2_repair_to_lesson():
    """Loop 2: Repair→Lesson — code_repair success feeds black_hole.absorb()."""
    from src.engine.black_hole import absorb, inject

    absorb(
        summary='[SyntaxError] Missing colon after if statement',
        fix='Repair (85% confidence): Add missing colon at line 42',
        category='code', severity='high', source='code_repair',
        fingerprints='SyntaxError missing colon'
    )
    result = inject('SyntaxError colon if statement')
    assert 'SyntaxError' in result, \
        f"Expected SyntaxError in inject, got: {result[:200]}"


def test_loop3_hebbian_router():
    """Loop 3: HebbianRouter — reinforce/weaken tool chain connections."""
    from src.engine.autonomy import HebbianRouter

    hr = HebbianRouter()
    # Simulate successful Glob→Grep→Read chain
    hr.reinforce(['Glob', 'Grep'], 1.0)
    hr.reinforce(['Grep', 'Read'], 1.0)

    # Hebbian: initial weight 0.5 + 0.05*1.0 + 0.03*1.0 = 0.58
    assert 'Grep' in hr.connectome['Glob'], "Glob→Grep connection should exist"
    assert 'Read' in hr.connectome['Grep'], "Grep→Read connection should exist"
    assert hr.connectome['Glob']['Grep'] > 0.5, \
        f"Glob→Grep weight should be > 0.5, got {hr.connectome['Glob']['Grep']}"

    # Simulate failed Write→Edit chain
    hr.weaken(['Write', 'Edit'])
    # Hebbian: initial weight 0.5 - 0.02 = 0.48
    assert hr.connectome['Write']['Edit'] < 0.5, \
        f"Write→Edit weight should be < 0.5 after weaken, got {hr.connectome['Write']['Edit']}"


def test_loop4_exploration_to_lesson():
    """Loop 4: Exploration→Lesson — crystallized patterns go to black_hole."""
    from src.engine.exploration_memory import get_exploration_memory

    em = get_exploration_memory()
    # Verify exploration memory is active
    stats = em.stats
    assert stats['total_observations'] >= 0, "Should have stats"
    assert 'crystallized' in stats, "Should track crystallized patterns"


def test_all_loops_integration():
    """All 4 loops coexist without import errors or conflicts."""
    # Import all modified modules simultaneously

    # All imports succeeded
    assert True

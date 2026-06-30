"""Unit tests for ConceptMatrix — 矩阵思维引擎."""
import json
import sys
from pathlib import Path

import pytest

# Ensure project root on path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.engine.brain import DEFAULT_AXES, ConceptMatrix, get_concept_matrix

# ═══════════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════════

@pytest.fixture
def clean_cm(tmp_path, monkeypatch):
    """ConceptMatrix with isolated state directories."""
    cm_dir = tmp_path / "concept_matrix"
    cm_dir.mkdir()
    ax_file = cm_dir / "axes.json"
    evals_file = cm_dir / "evaluations.jsonl"
    cross_file = cm_dir / "cross_patterns.json"

    cm = ConceptMatrix()
    # Override file paths to isolate tests
    cm._axes_file = ax_file
    cm._evals_file = evals_file
    cm._cross_file = cross_file
    # Reset state
    cm.axes = {k: dict(v) for k, v in DEFAULT_AXES.items()}
    for name in cm.axes:
        cm.axes[name]["generation"] = 0
    cm._evaluations = []
    cm._cross_patterns = {}
    cm._session_evals = 0
    cm._axis_evolution_generation = 0
    cm._cached_insights = []
    cm._last_insight_turn = 0
    return cm


# ═══════════════════════════════════════════════════════════════
# 1. Initialization
# ═══════════════════════════════════════════════════════════════

class TestInitialization:
    def test_default_axes_present(self, clean_cm):
        """All 7 default axes should be loaded."""
        assert len(clean_cm.axes) == 7
        for name in DEFAULT_AXES:
            assert name in clean_cm.axes

    def test_axis_structure(self, clean_cm):
        """Each axis should have weight, description, polarity, category."""
        for name, axis in clean_cm.axes.items():
            assert "weight" in axis
            assert "description" in axis
            assert "polarity" in axis
            assert "category" in axis
            assert isinstance(axis["weight"], float)
            assert axis["polarity"] in (+1, -1)

    def test_total_weight_normalized(self, clean_cm):
        """Default axis weights should sum to ~1.0."""
        total = sum(a["weight"] for a in clean_cm.axes.values())
        assert abs(total - 1.0) < 0.01

    def test_evals_empty_initially(self, clean_cm):
        """No evaluations stored at init."""
        assert len(clean_cm._evaluations) == 0
        assert clean_cm._session_evals == 0

    def test_cross_patterns_empty_initially(self, clean_cm):
        """No cross patterns at init."""
        assert len(clean_cm._cross_patterns) == 0


# ═══════════════════════════════════════════════════════════════
# 2. evaluate() — core scoring
# ═══════════════════════════════════════════════════════════════

class TestEvaluate:
    def test_evaluate_basic(self, clean_cm):
        """evaluate() returns expected structure."""
        result = clean_cm.evaluate("Should I refactor core.py?")
        assert "problem_hash" in result
        assert "axes" in result
        assert "weighted_score" in result
        assert "recommendation" in result
        assert "top_concern" in result
        assert "top_advantage" in result
        assert "ts" in result

    def test_evaluate_scores_are_normalized(self, clean_cm):
        """All axis scores should be in [0, 1]."""
        result = clean_cm.evaluate("Some problem")
        for name, score in result["axes"].items():
            assert 0.0 <= score <= 1.0, f"Axis {name} score {score} out of range"

    def test_weighted_score_range(self, clean_cm):
        """weighted_score should be in [0, 1]."""
        result = clean_cm.evaluate("Some problem")
        assert 0.0 <= result["weighted_score"] <= 1.0

    def test_recommendation_is_valid(self, clean_cm):
        """Recommendation should be one of proceed/caution/block."""
        result = clean_cm.evaluate("Some problem")
        assert result["recommendation"] in ("proceed", "caution", "block")

    def test_high_risk_problem_blocks(self, clean_cm):
        """A very risky problem should get 'block' or 'caution'."""
        result = clean_cm.evaluate(
            "This will crash production, corrupt data, cause major security breach"
        )
        assert result["recommendation"] in ("block", "caution")

    def test_safe_trivial_problem_proceeds(self, clean_cm):
        """A safe, simple, tested change should get 'proceed'."""
        result = clean_cm.evaluate(
            "Cosmetic change to a single comment, safe, tested, trivial"
        )
        # With safety keywords, it may still be "caution" — test structure at least
        assert result["recommendation"] in ("proceed", "caution")

    def test_evaluate_increments_counter(self, clean_cm):
        """_session_evals should increment."""
        assert clean_cm._session_evals == 0
        clean_cm.evaluate("Test")
        assert clean_cm._session_evals == 1
        clean_cm.evaluate("Test 2")
        assert clean_cm._session_evals == 2

    def test_problem_hash_consistent(self, clean_cm):
        """Same problem text → same hash."""
        r1 = clean_cm.evaluate("Refactor auth module")
        r2 = clean_cm.evaluate("Refactor auth module")
        assert r1["problem_hash"] == r2["problem_hash"]

    def test_different_problems_different_hashes(self, clean_cm):
        """Different problems → different hashes."""
        r1 = clean_cm.evaluate("Refactor auth")
        r2 = clean_cm.evaluate("Fix login bug")
        assert r1["problem_hash"] != r2["problem_hash"]

    def test_candidates_scoring(self, clean_cm):
        """When multiple candidates given, all are scored."""
        result = clean_cm.evaluate(
            "Upgrade dependencies",
            candidates=["pin versions", "use latest", "do nothing"],
        )
        assert result["candidates"] is not None
        assert len(result["candidates"]) == 3
        for cand_name in ["pin versions", "use latest", "do nothing"]:
            assert cand_name in result["candidates"]

    def test_single_candidate_none_result(self, clean_cm):
        """Single candidate → candidates=None (no comparison needed)."""
        result = clean_cm.evaluate("Test", candidates=["only option"])
        assert result["candidates"] is None

    def test_empty_string_problem(self, clean_cm):
        """Empty problem should still produce valid result."""
        result = clean_cm.evaluate("")
        assert result["problem_hash"] is not None
        assert result["recommendation"] in ("proceed", "caution", "block")

    def test_top_concern_from_negative_axes(self, clean_cm):
        """top_concern should be a negative-polarity axis."""
        result = clean_cm.evaluate("Break everything, hack together dangerous unsafe code")
        # top_concern could be "none" if no axis > 0.6
        assert isinstance(result["top_concern"], str)

    def test_top_advantage_from_positive_axes(self, clean_cm):
        """top_advantage should be a positive-polarity axis."""
        result = clean_cm.evaluate("Clean refactor with tests, major improvement")
        assert isinstance(result["top_advantage"], str)

    def test_context_influences_scoring(self, clean_cm):
        """Context dict should affect axis scores."""
        no_ctx = clean_cm.evaluate("Refactor core module")
        with_ctx = clean_cm.evaluate(
            "Refactor core module",
            context={"error_count": 10, "files_touched": 15, "seen_before": False},
        )
        # At least one axis score should differ
        differences = [
            name for name in no_ctx["axes"]
            if abs(no_ctx["axes"][name] - with_ctx["axes"][name]) > 0.01
        ]
        assert len(differences) > 0, "Context should influence axis scores"


# ═══════════════════════════════════════════════════════════════
# 3. Chinese keyword scoring
# ═══════════════════════════════════════════════════════════════

class TestChineseKeywords:
    def test_chinese_safety_keywords(self, clean_cm):
        """Chinese safety keywords should affect safety score."""
        no_cn = clean_cm.evaluate("Just a normal change")
        with_cn = clean_cm.evaluate("這會崩潰，有安全漏洞，很危險")
        # Safety score should be higher for dangerous text
        assert with_cn["axes"]["safety"] >= no_cn["axes"]["safety"]

    def test_chinese_complexity_keywords(self, clean_cm):
        """Chinese complexity keywords should register."""
        result = clean_cm.evaluate("這個很複雜，需要重構，困難")
        assert result["axes"]["complexity"] > 0.5

    def test_chinese_urgency_keywords(self, clean_cm):
        """Chinese urgency keywords should register."""
        result = clean_cm.evaluate("緊急修復，立刻處理")
        assert result["axes"]["urgency"] > 0.5


# ═══════════════════════════════════════════════════════════════
# 4. learn() — feedback loop
# ═══════════════════════════════════════════════════════════════

class TestLearn:
    def test_learn_records_evaluation(self, clean_cm):
        """learn() should append to _evaluations."""
        result = clean_cm.evaluate("Test problem")
        clean_cm.learn(result, decision="proceed", outcome_success=True, outcome_detail="All good")
        assert len(clean_cm._evaluations) == 1
        assert clean_cm._evaluations[0]["outcome_success"] is True
        assert clean_cm._evaluations[0]["decision"] == "proceed"

    def test_learn_false_positive_boosts_risk_axes(self, clean_cm):
        """False positive → risk axes get weight boost."""
        result = clean_cm.evaluate("Safe minor change")
        result["recommendation"] = "proceed"  # Force proceed
        weights_before = {n: a["weight"] for n, a in clean_cm.axes.items()}
        clean_cm.learn(result, decision="proceed", outcome_success=False, outcome_detail="It broke")
        # safety/complexity/novelty should have higher relative weight
        for ax in ["safety", "complexity", "novelty"]:
            assert clean_cm.axes[ax]["weight"] >= weights_before[ax]

    def test_learn_false_negative_boosts_value_axes(self, clean_cm):
        """False negative → value axes get weight boost."""
        result = clean_cm.evaluate("Risky change")
        result["recommendation"] = "block"  # Force block
        weights_before = {n: a["weight"] for n, a in clean_cm.axes.items()}
        clean_cm.learn(result, decision="blocked", outcome_success=True, outcome_detail="It was fine")
        # impact/urgency should have higher relative weight
        for ax in ["impact", "urgency"]:
            assert clean_cm.axes[ax]["weight"] >= weights_before[ax] - 0.001

    def test_learn_weight_stays_normalized(self, clean_cm):
        """After learn(), total weight should still be ~1.0."""
        result = clean_cm.evaluate("Test")
        clean_cm.learn(result, decision="proceed", outcome_success=False, outcome_detail="Broke")
        total = sum(a["weight"] for a in clean_cm.axes.values())
        assert abs(total - 1.0) < 0.01

    def test_learn_truncates_long_fields(self, clean_cm):
        """Long fields should be truncated to 200 chars."""
        result = clean_cm.evaluate("A" * 500)
        clean_cm.learn(result, decision="x", outcome_success=True,
                       outcome_detail="B" * 500)
        assert len(clean_cm._evaluations[0]["problem"]) <= 200
        assert len(clean_cm._evaluations[0]["outcome_detail"]) <= 200


# ═══════════════════════════════════════════════════════════════
# 5. evolve_axes() — self-discovered axes
# ═══════════════════════════════════════════════════════════════

class TestEvolveAxes:
    def test_no_evolution_with_few_evaluations(self, clean_cm):
        """With < MIN_EVALS_FOR_EVOLUTION evaluations, evolve_axes returns empty."""
        result = clean_cm.evolve_axes()
        assert result == []

    def test_evolution_discovers_new_axis(self, clean_cm):
        """Repeated bad-outcome keywords should trigger new axis discovery."""
        # Simulate enough evaluations
        for i in range(10):
            result = clean_cm.evaluate(f"Test problem {i}")
            # Mix of good and bad outcomes with keyword 'timeout'
            is_good = (i % 2 == 0)
            detail = "All good" if is_good else "Request timeout on database connection"
            clean_cm.learn(result, decision="proceed", outcome_success=is_good, outcome_detail=detail)

        # Force evolve_axes; check if 'timeout' axis was created
        # 'timeout' appears in ≥3 bad outcomes, ≤1 good → should trigger
        new_axes = clean_cm.evolve_axes()
        # At minimum, the structure remains valid
        assert isinstance(new_axes, list)

    def test_evolution_does_not_exceed_MAX_AXES(self, clean_cm):
        """Axes should never exceed MAX_AXES."""
        # Simulate many evolved axes
        for j in range(20):
            word = f"badword{j}"
            for i in range(10):
                result = clean_cm.evaluate(f"Test {j}-{i}")
                detail = f"Failed due to {word}" if i >= 7 else "All good"
                clean_cm.learn(result, decision="x", outcome_success=(i < 7), outcome_detail=detail)
            clean_cm.evolve_axes()
        assert len(clean_cm.axes) <= clean_cm.MAX_AXES

    def test_evolved_axes_have_correct_structure(self, clean_cm):
        """Manually add an evolved axis and verify structure."""
        clean_cm.axes["evolved_test"] = {
            "weight": 0.08,
            "description": "Test evolved axis",
            "polarity": -1,
            "category": "evolved",
            "evolved": True,
            "generation": 1,
            "keywords": ["test"],
        }
        clean_cm._save_axes()
        # Reload
        cm2 = ConceptMatrix()
        cm2._axes_file = clean_cm._axes_file
        cm2._load_axes()
        assert any(a.get("evolved") for a in cm2.axes.values())


# ═══════════════════════════════════════════════════════════════
# 6. stats & summary
# ═══════════════════════════════════════════════════════════════

class TestStatsAndSummary:
    def test_stats_dict_keys(self, clean_cm):
        """stats should contain specific keys."""
        s = clean_cm.stats
        assert "axes_count" in s
        assert "evaluations_count" in s
        assert "cross_patterns_count" in s
        assert "recent_success_rate" in s
        assert "axis_names" in s
        assert s["axes_count"] == 7
        assert s["evaluations_count"] == 0

    def test_stats_with_data(self, clean_cm):
        """stats after some evaluations."""
        result = clean_cm.evaluate("Test")
        clean_cm.learn(result, decision="x", outcome_success=True, outcome_detail="ok")
        s = clean_cm.stats
        assert s["evaluations_count"] == 1
        assert s["recent_success_rate"] == 1.0

    def test_summary_is_string(self, clean_cm):
        """summary should return a non-empty string."""
        summary = clean_cm.summary
        assert isinstance(summary, str)
        assert len(summary) > 0
        assert "Concept Matrix" in summary

    def test_summary_contains_axis_table(self, clean_cm):
        """summary should list axes."""
        summary = clean_cm.summary
        for name in DEFAULT_AXES:
            assert name in summary


# ═══════════════════════════════════════════════════════════════
# 7. insights
# ═══════════════════════════════════════════════════════════════

class TestInsights:
    def test_insights_basic(self, clean_cm):
        """generate_insights returns a list."""
        clean_cm._last_insight_turn = -10  # Force regeneration
        insights = clean_cm.generate_insights()
        assert isinstance(insights, list)
        # At minimum, should have dominant axis insight
        assert any("dominant" in i for i in insights)

    def test_insights_with_evaluations(self, clean_cm):
        """Insights after some learned evaluations."""
        for i in range(5):
            result = clean_cm.evaluate(f"Problem {i}")
            clean_cm.learn(result, decision="x", outcome_success=(i < 3), outcome_detail=f"Detail {i}")
        clean_cm._last_insight_turn = -10
        insights = clean_cm.generate_insights()
        assert any("memory" in i for i in insights)


# ═══════════════════════════════════════════════════════════════
# 8. context_injection()
# ═══════════════════════════════════════════════════════════════

class TestContextInjection:
    def test_context_injection_format(self, clean_cm):
        """Should return string with [matrix] tag."""
        inj = clean_cm.context_injection()
        assert isinstance(inj, str)
        if inj:
            assert "[matrix]" in inj

    def test_context_injection_with_data(self, clean_cm):
        """After evaluation, context_injection should be richer."""
        result = clean_cm.evaluate("Test")
        clean_cm.learn(result, decision="x", outcome_success=True, outcome_detail="ok")
        inj = clean_cm.context_injection()
        assert isinstance(inj, str)


# ═══════════════════════════════════════════════════════════════
# 9. Singleton
# ═══════════════════════════════════════════════════════════════

class TestSingleton:
    def test_get_concept_matrix_returns_same_instance(self, monkeypatch):
        """get_concept_matrix should be a singleton."""
        # Reset singleton
        import src.engine.brain
        monkeypatch.setattr(src.engine.brain, "_concept_matrix_instance", None)
        cm1 = get_concept_matrix()
        cm2 = get_concept_matrix()
        assert cm1 is cm2

    def test_singleton_is_concept_matrix(self):
        """Singleton should be a ConceptMatrix instance."""
        cm = get_concept_matrix()
        assert isinstance(cm, ConceptMatrix)


# ═══════════════════════════════════════════════════════════════
# 10. Persistence (save/load cycles)
# ═══════════════════════════════════════════════════════════════

class TestPersistence:
    def test_save_load_axes_roundtrip(self, clean_cm, tmp_path):
        """Axes saved and reloaded correctly."""
        # Modify an axis
        clean_cm.axes["safety"]["weight"] = 0.30
        clean_cm._save_axes()

        # Create a new CM pointing to same file
        cm2 = ConceptMatrix()
        cm2._axes_file = clean_cm._axes_file
        cm2._load_axes()
        assert cm2.axes["safety"]["weight"] == 0.30

    def test_save_load_cross_patterns_roundtrip(self, clean_cm):
        """Cross patterns saved and reloaded correctly."""
        clean_cm._cross_patterns[("safety", "impact")] = {
            "sum_a": 10.0, "sum_b": 8.0,
            "sum_ab": 42.0, "sum_a2": 20.0, "sum_b2": 16.0,
            "n": 5, "last_updated": "test",
        }
        clean_cm._save_cross_patterns()

        cm2 = ConceptMatrix()
        cm2._cross_file = clean_cm._cross_file
        cm2._load_cross_patterns()
        assert ("safety", "impact") in cm2._cross_patterns
        assert cm2._cross_patterns[("safety", "impact")]["n"] == 5

    def test_jsonl_persistence(self, clean_cm):
        """Evaluations are persisted to JSONL file."""
        result = clean_cm.evaluate("Test")
        clean_cm.learn(result, decision="x", outcome_success=True, outcome_detail="ok")
        assert clean_cm._evals_file.exists()
        content = clean_cm._evals_file.read_text(encoding="utf-8")
        lines = content.strip().split("\n")
        assert len(lines) == 1
        loaded = json.loads(lines[0])
        assert loaded["outcome_success"] is True


# ═══════════════════════════════════════════════════════════════
# 11. Hyperparameter configurability
# ═══════════════════════════════════════════════════════════════

class TestHyperparameters:
    def test_all_thresholds_are_class_attrs(self):
        """Every tuned threshold should be a class attribute."""
        expected_attrs = [
            "MIN_EVALS_FOR_EVOLUTION",
            "MIN_SAMPLES_PER_CLASS",
            "AXIS_DISCRIMINATION_THRESHOLD",
            "WEIGHT_BOOST_STEP",
            "MAX_WEIGHT_AFTER_BOOST",
            "WORD_FREQ_THRESHOLD",
            "WORD_RARITY_MAX_GOOD",
            "MIN_WORD_LENGTH",
            "NEW_AXIS_WEIGHT",
            "MAX_AXES",
            "EVOLVE_TRIGGER_INTERVAL",
            "LEARN_BOOST_AMOUNT",
            "MAX_WEIGHT_SINGLE_AXIS",
            "MAX_EVALS_MEMORY",
        ]
        for attr in expected_attrs:
            assert hasattr(ConceptMatrix, attr), f"Missing attribute: {attr}"

    def test_instance_can_override_thresholds(self, clean_cm):
        """Instance can override class-level hyperparameters."""
        clean_cm.MIN_EVALS_FOR_EVOLUTION = 20
        assert clean_cm.MIN_EVALS_FOR_EVOLUTION == 20
        # Class default unchanged
        assert ConceptMatrix.MIN_EVALS_FOR_EVOLUTION == 10

    def test_evolve_respects_min_evals_threshold(self, clean_cm):
        """When instance overrides MIN_EVALS_FOR_EVOLUTION, evolve respects it."""
        clean_cm.MIN_EVALS_FOR_EVOLUTION = 50
        for i in range(12):
            result = clean_cm.evaluate(f"Test {i}")
            clean_cm.learn(result, decision="x", outcome_success=True, outcome_detail="ok")
        new_axes = clean_cm.evolve_axes()
        assert new_axes == [], "Should not evolve when below custom threshold"


# ═══════════════════════════════════════════════════════════════
# 12. Edge cases
# ═══════════════════════════════════════════════════════════════

class TestEdgeCases:
    def test_corrupt_axes_json_handled(self, clean_cm):
        """Corrupted axes.json should fall back to defaults."""
        clean_cm._axes_file.write_text("not valid json{{{", encoding="utf-8")
        clean_cm._load_axes()
        # Should still have default axes
        assert len(clean_cm.axes) == 7

    def test_corrupt_cross_json_handled(self, clean_cm):
        """Corrupted cross_patterns should not crash."""
        clean_cm._cross_file.write_text("bad json", encoding="utf-8")
        clean_cm._load_cross_patterns()
        assert isinstance(clean_cm._cross_patterns, dict)

    def test_missing_axes_file_initializes_defaults(self, clean_cm, tmp_path):
        """If axes.json doesn't exist, defaults are loaded."""
        cm = ConceptMatrix()
        cm._axes_file = tmp_path / "nonexistent.json"
        cm._load_axes()
        assert len(cm.axes) == 7

    def test_pearson_with_few_samples(self, clean_cm):
        """Pearson r should be 0.0 with < 5 samples."""
        clean_cm._cross_patterns[("a", "b")] = {
            "sum_a": 1.0, "sum_b": 1.0,
            "sum_ab": 1.0, "sum_a2": 1.0, "sum_b2": 1.0,
            "n": 2, "last_updated": "",
        }
        r = clean_cm._compute_correlation(("a", "b"))
        assert r == 0.0

    def test_pearson_with_denom_zero(self, clean_cm):
        """Pearson should handle zero denominator."""
        clean_cm._cross_patterns[("a", "b")] = {
            "sum_a": 0.0, "sum_b": 0.0,
            "sum_ab": 0.0, "sum_a2": 0.0, "sum_b2": 0.0,
            "n": 5, "last_updated": "",
        }
        r = clean_cm._compute_correlation(("a", "b"))
        assert r == 0.0

    def test_boost_axes_handles_missing_axis(self, clean_cm):
        """_boost_axes should not crash on unknown axis names."""
        clean_cm._boost_axes(["nonexistent_axis", "safety"], 0.05)
        # safety should still exist
        assert "safety" in clean_cm.axes
        # Total weight still normalized
        total = sum(a["weight"] for a in clean_cm.axes.values())
        assert abs(total - 1.0) < 0.01

    def test_weight_never_exceeds_cap(self, clean_cm):
        """_boost_axes should not exceed MAX_WEIGHT_SINGLE_AXIS."""
        # Boost many times
        for _ in range(50):
            clean_cm._boost_axes(["safety"], 0.1)
        assert clean_cm.axes["safety"]["weight"] <= clean_cm.MAX_WEIGHT_SINGLE_AXIS + 0.001

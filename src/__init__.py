"""
Ralph Engine — lazy-loaded organ-level API.

Usage:
    from src import Ralph, KnowledgeGraph, SelfHealer
    from src import web_search, CodeRepairer

Modules are lazy-loaded — only imported when first accessed.
No startup penalty for unused subsystems.
"""

import importlib

_LAZY = {
    # (attr_name, module_path, export_name_or_list)
    # ── Core ──
    "Ralph":              ("src.organs.core", "Ralph"),
    "execute_tool":       ("src.organs.core", "execute_tool"),
    "call_llm":           ("src.organs.core", "call_llm"),
    "save_session":       ("src.organs.core", "save_session"),
    # ── Knowledge ──
    "KnowledgeGraph":     ("src.organs.knowledge", "KnowledgeGraph"),
    "AnalogyEngine":      ("src.organs.knowledge", "AnalogyEngine"),
    # ── Brain ──
    "ErrorDB":            ("src.organs.brain", "ErrorDB"),
    "Interoception":      ("src.organs.brain", "Interoception"),
    "Intuition":          ("src.organs.brain", "Intuition"),
    "ConceptMatrix":      ("src.organs.brain", "ConceptMatrix"),
    # ── Evolution ──
    "SelfHealer":         ("src.organs.evolution", "SelfHealer"),
    "SelfModify":         ("src.organs.evolution", "SelfModify"),
    "SelfEvolution":      ("src.organs.evolution", "SelfEvolution"),
    "SkillCrystallizer":  ("src.organs.evolution", "SkillCrystallizer"),
    "ModelRouter":        ("src.organs.evolution", "ModelRouter"),
    "CompetitionEngine":  ("src.organs.evolution", "CompetitionEngine"),
    "AdversarialAgent":   ("src.organs.evolution", "AdversarialAgent"),
    "EvolutionLoop":      ("src.organs.evolution", "EvolutionLoop"),
    # ── Enforcement ──
    "PreGate":            ("src.organs.enforcement", "PreGate"),
    "PostGate":           ("src.organs.enforcement", "PostGate"),
    "AutoVerify":         ("src.organs.enforcement", "AutoVerify"),
    "ComplianceTracker":  ("src.organs.enforcement", "ComplianceTracker"),
    "RiskScorer":         ("src.organs.enforcement", "RiskScorer"),
    "ConventionChecker":  ("src.organs.enforcement", "ConventionChecker"),
    "BrainGate":          ("src.organs.enforcement", "BrainGate"),
    # ── Diagnosis ──
    "CodeRepairer":       ("src.organs.diagnosis", "CodeRepairer"),
    "HealValidator":      ("src.organs.diagnosis", "HealValidator"),
    "GapAnalyzer":        ("src.organs.diagnosis", "GapAnalyzer"),
    "CorrectionLearner":  ("src.organs.diagnosis", "CorrectionLearner"),
    # ── Heartbeat ──
    "HeartbeatScheduler": ("src.organs.heartbeat", "HeartbeatScheduler"),
    "SelfPreservation":   ("src.organs.heartbeat", "SelfPreservation"),
    "DeadManSwitch":      ("src.organs.heartbeat", "DeadManSwitch"),
    "LoopDetector":       ("src.organs.heartbeat", "LoopDetector"),
    "ErrorOracle":        ("src.organs.heartbeat", "ErrorOracle"),
    # ── Memory ──
    "ProjectMemory":      ("src.organs.memory", "ProjectMemory"),
    "CrossProjectMemory": ("src.organs.memory", "CrossProjectMemory"),
    "MemoryConsolidator": ("src.organs.memory", "MemoryConsolidator"),
    "DistillationPipeline": ("src.organs.memory", "DistillationPipeline"),
    "AutoLearner":        ("src.organs.memory", "AutoLearner"),
    "PatternDistiller":   ("src.organs.memory", "PatternDistiller"),
    # ── Autonomy ──
    "PriorityQueue":      ("src.organs.autonomy", "PriorityQueue"),
    "HebbianRouter":      ("src.organs.autonomy", "HebbianRouter"),
    "AnomalyDetector":    ("src.organs.autonomy", "AnomalyDetector"),
    "SelfGovernor":       ("src.organs.autonomy", "SelfGovernor"),
    "AutonomousLoop":     ("src.organs.autonomy", "AutonomousLoop"),
    "MotivationEngine":   ("src.organs.autonomy", "MotivationEngine"),
    "GoalEngine":         ("src.organs.autonomy", "GoalEngine"),
    # ── Coordination ──
    "MatrixOrchestrator": ("src.organs.coordination", "MatrixOrchestrator"),
    "TaskDAG":            ("src.organs.coordination", "TaskDAG"),
    "Grounder":           ("src.organs.coordination", "Grounder"),
    "ThinkEngine":        ("src.organs.coordination", "ThinkEngine"),
    "AutoCoordinator":    ("src.organs.coordination", "AutoCoordinator"),
    # ── Efficiency ──
    "CostTracker":        ("src.organs.efficiency", "CostTracker"),
    "TokenBudget":        ("src.organs.efficiency", "TokenBudget"),
    "ContextCache":        ("src.organs.efficiency", "ContextCache"),
    "ContextOptimizer":    ("src.organs.efficiency", "ContextOptimizer"),
    "CostOptimizer":       ("src.organs.efficiency", "CostOptimizer"),
    "ContextPreserver":    ("src.organs.efficiency", "ContextPreserver"),
    # ── Identity ──
    "PersonalKB":         ("src.organs.identity", "PersonalKB"),
    "DecisionArchive":    ("src.organs.identity", "DecisionArchive"),
    "CodexEngraver":      ("src.organs.identity", "CodexEngraver"),
    "DesignIntent":       ("src.organs.identity", "DesignIntent"),
    # ── Learning ──
    "absorb":             ("src.organs.learning", "absorb"),
    "recall":             ("src.organs.learning", "recall"),
    "FrictionDetector":   ("src.organs.learning", "FrictionDetector"),
    "Blackboard":         ("src.organs.learning", "Blackboard"),
    "FailurePredictor":   ("src.organs.learning", "FailurePredictor"),
    "PreCommitPipeline":  ("src.organs.learning", "PreCommitPipeline"),
    "ImmuneSystem":       ("src.organs.learning", "ImmuneSystem"),
    # ── Tools ──
    "TOOL_SCHEMAS":       ("src.organs.tools", "TOOL_SCHEMAS"),
    "web_search":         ("src.organs.tools", "web_search"),
    "web_fetch":          ("src.organs.tools", "web_fetch"),
    "git_status":         ("src.organs.tools", "git_status"),
    "git_diff":           ("src.organs.tools", "git_diff"),
    "git_commit":         ("src.organs.tools", "git_commit"),
    "multi_read":         ("src.organs.tools", "multi_read"),
    "FileIndex":          ("src.organs.tools", "FileIndex"),
    "check_syntax":       ("src.organs.tools", "check_syntax"),
    # ── Config (always loaded — tiny) ──
    "PROJECT_ROOT":       ("src.engine.config", "PROJECT_ROOT"),
    "STATE_DIR":          ("src.engine.config", "STATE_DIR"),
    "MODEL":              ("src.engine.config", "MODEL"),
    "SYSTEM_PROMPT":      ("src.engine.config", "SYSTEM_PROMPT"),
}

_CACHE: dict[str, object] = {}


def __getattr__(name: str) -> object:
    if name in _CACHE:
        return _CACHE[name]
    if name not in _LAZY:
        raise AttributeError(f"module 'src' has no attribute '{name}'")
    mod_path, attr = _LAZY[name]
    module = importlib.import_module(mod_path)
    obj = getattr(module, attr)
    _CACHE[name] = obj
    return obj


__all__ = sorted(_LAZY.keys())

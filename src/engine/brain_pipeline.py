"""
brain_pipeline.py — PERCEIVE + MOTIVATE phases as hook.

Central perception hub. Each sensor is a thin callable registered in
PERCEIVE_SENSORS. Runs once per context build — individual modules that
already have their own on_context_build hooks (auto_learner, personal_kb)
are NOT duplicated here.

Accesses Ralph instance via module-level _ralph reference, set by on_init hook.
"""

# Module-level Ralph reference (set by hook on_init)
_ralph = None


def _safe_append(fn, ctx_parts: list):
    """Call fn() and append non-empty string result to ctx_parts. Silently ignore errors."""
    try:
        result = fn()
        if result:
            ctx_parts.append(result)
    except Exception:
        pass


def _perceive(user_input: str, ctx_parts: list):
    """Run all perception sensors. Each sensor is a () -> str|None callable."""
    r = _ralph
    if r is None:
        return

    sensors = []

    # ── Black hole recall ──
    def _bh():
        from src.engine.black_hole import inject as bh_inject
        return bh_inject(user_input)
    sensors.append(_bh)

    # ── Correction learner ──
    def _corr():
        return r.correction_learner.context_injection(user_input)
    sensors.append(_corr)

    # ── Friction ──
    def _friction():
        fr = r.friction.detect(user_input)
        if fr["verdict"] == "clean":
            return None
        extra = ""
        if r.friction.should_delegate():
            extra = "\n[friction: high recurring - consider delegating]"
        return f"[friction: {fr['verdict']} ({fr['friction_score']:.2f}) > {fr['suggested_action'][:100]}]{extra}"
    sensors.append(_friction)

    # ── Immune pre-check (L1+L2+L3) ──
    def _immune():
        ic = r.friction.full_check(user_input)
        parts = []
        if ic.get("has_memory_response"):
            parts.append(f"[immune: L3 memory hit! speed={ic.get('memory_speed','fast')} "
                         f"amp={ic.get('memory_amplification',1.0):.1f}x hits={ic.get('memory_hits',0)}]")
        adaptive = ic.get("adaptive_matches", [])
        if adaptive:
            a0 = adaptive[0]
            parts.append(f"[immune: {a0.get('source','vaccine')} matched — {a0.get('fix','')[:80]}]")
        if not ic.get("safe", True):
            msgs = [b.get("message", "")[:80] for b in ic.get("innate_blocks", [])[:3]]
            parts.append("[immune: BLOCKED] " + " | ".join(msgs))
        return "\n".join(parts) if parts else None
    sensors.append(_immune)

    # ── Emotion ──
    def _emotion():
        from src.engine.brain import detect_emotion
        em = detect_emotion(user_input)
        return f"[brain: user emotion={em}]" if em != "FLOW" else None
    sensors.append(_emotion)

    # ── Intuition ──
    def _intuition():
        pred = r.intuition.predict(user_input)
        return f"[intuition: predicted approach='{pred}']" if pred else None
    sensors.append(_intuition)

    # ── Interoception ──
    def _intero():
        istate = r.intero.state
        if istate["stress"] > 0.5:
            return f"[intero: stress={istate['stress']}, energy={istate['energy']}]"
        return None
    sensors.append(_intero)

    # ── Salience ──
    def _salience():
        sr = r.salience.evaluate(user_input)
        if not sr["passed"]:
            return f"[salience: filtered - rel={sr['relevance']:.2f} nov={sr['novelty']:.2f}]"
        return None
    sensors.append(_salience)

    # ── Compliance ──
    def _compliance():
        violations = r.compliance.audit()
        return "[compliance] " + " | ".join(violations[:3]) if violations else None
    sensors.append(_compliance)

    # ── Blackboard ──
    def _blackboard():
        pending = r.blackboard.get_all_pending()
        if pending:
            total = sum(len(t) for t in pending.values())
            return f"[blackboard: {total} pending tasks]"
        return None
    sensors.append(_blackboard)

    # ── Token budget ──
    def _budget():
        if not (r.messages and len(r.messages) > 1):
            return None
        tb = r.token_budget
        if tb.should_compact() or tb.should_use_fast_model():
            pct = tb.used_input / max(tb.budget_input, 1) * 100
            return f"[budget: {tb.used_input}/{tb.budget_input} tokens ({pct:.0f}%) - prefer brevity]"
        return None
    sensors.append(_budget)

    # ── Motive (governor) ──
    def _motive():
        assessment = r.governor.assess(error_db=r.error_db)
        score = assessment.get("score", 100)
        issues = assessment.get("issues", [])
        next_action = assessment.get("next_action", "")
        if score < 85 or issues:
            parts = [f"[motive] score={score}"]
            for iss in issues[:3]:
                parts.append(f"{iss.get('severity','?')}: {iss['detail'][:100]}")
            if next_action:
                parts.append(f"next: {next_action[:120]}")
            return " ".join(parts)
        return None
    sensors.append(_motive)

    # ── Enforcement consequence summary ──
    def _enforce():
        from src.enforce.consequence import summary_tag as cons_tag
        return cons_tag() or None
    sensors.append(_enforce)

    # ── BrainGate: cognitive-layer health check ──
    def _brain_gate():
        try:
            from src.enforce.brain_gate import get_brain_gate
            gate = get_brain_gate()
            results = gate.check_all(_ralph)
            failures = [r for r in results if not r.passed]
            if failures:
                parts = ["[brain-gate: FAIL]"]
                for r in failures[:3]:
                    parts.append(f"{r.component}: {r.detail[:80]}")
                return " | ".join(parts)
            return "[brain-gate: OK]"  # silent in normal mode
        except Exception:
            return None  # fail silently — don't block the turn
    sensors.append(_brain_gate)

    # ── ConceptMatrix: 矩阵思维 — multi-axis evaluation context ──
    def _concept_matrix():
        try:
            from src.engine.brain import get_concept_matrix
            cm = get_concept_matrix()
            injection = cm.context_injection()
            # Also feed the evaluation into intuition for learning
            if user_input and len(user_input.strip()) > 8:
                eval_result = cm.evaluate(user_input)
                if _ralph is not None and hasattr(_ralph, 'intuition') and eval_result.get("recommendation"):
                    _ralph.intuition.learn(
                        user_input[:80],
                        f"matrix:{eval_result['recommendation']} "
                        f"w={eval_result['weighted_score']:.2f}"
                    )
            return injection if injection.strip() else None
        except Exception:
            return None
    sensors.append(_concept_matrix)

    # NOTE: auto_learner and personal_kb have their own on_context_build
    # hooks (priorities 42, 43). They fire right after this pipeline — no
    # need to call them here (was a duplicate, fixed).

    # ── Parallel sensor execution ──
    # All sensors are independent (read-only state access).
    # ThreadPoolExecutor cuts context-build time ~3x.
    from concurrent.futures import ThreadPoolExecutor, as_completed
    results: list[tuple[int, str | None]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(sensors))) as pool:
        futures = {pool.submit(sensor): i for i, sensor in enumerate(sensors)}
        for future in as_completed(futures):
            idx = futures[future]
            try:
                result = future.result()
                if result:
                    results.append((idx, result))
            except Exception:
                pass
    # Sort by original order to keep output stable
    results.sort(key=lambda x: x[0])
    for _, result in results:
        if result:
            ctx_parts.append(result)


def _on_init(ralph):
    """Set module-level Ralph reference for hook access."""
    global _ralph
    _ralph = ralph


def _on_context_build(user_input: str, ctx_parts: list):
    _perceive(user_input, ctx_parts)


RALPH_HOOKS = {
    "on_init": (40, _on_init),
    "on_context_build": (40, _on_context_build),
}

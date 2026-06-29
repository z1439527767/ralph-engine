"""
brain_pipeline.py — PERCEIVE + MOTIVATE phases as hook.

Phase 1: PERCEIVE — black_hole, correction, friction, emotion, intuition,
          interoception, salience, compliance, blackboard, budget.
Phase 4: MOTIVATE — governor assessment.
(Hook-based: storm, matrix, codegraph, think now run via their own hooks.)

Accesses Ralph instance via module-level _ralph reference, set by on_init hook.
"""
import re

# Module-level Ralph reference (set by hook on_init)
_ralph = None


def _perceive(user_input: str, ctx_parts: list):
    """Run all perception checks and append to ctx_parts."""
    r = _ralph
    if r is None:
        return

    # Black hole recall
    try:
        from src.black_hole import inject as bh_inject
        ctx = bh_inject(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass

    # Correction learner
    try:
        ctx = r.correction_learner.context_injection(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass

    # Friction
    try:
        fr = r.friction.detect(user_input)
        if fr["verdict"] != "clean":
            ctx_parts.append(
                f"[friction: {fr['verdict']} ({fr['friction_score']:.2f}) "
                f"> {fr['suggested_action'][:100]}]"
            )
            if r.friction.should_delegate():
                ctx_parts.append("[friction: high recurring - consider delegating]")
    except Exception:
        pass

    # Emotion
    try:
        from src.brain import detect_emotion
        emotion = detect_emotion(user_input)
        if emotion != "FLOW":
            ctx_parts.append(f"[brain: user emotion={emotion}]")
    except Exception:
        pass

    # Intuition
    try:
        pred = r.intuition.predict(user_input)
        if pred:
            ctx_parts.append(f"[intuition: predicted approach='{pred}']")
    except Exception:
        pass

    # Interoception
    try:
        istate = r.intero.state
        if istate["stress"] > 0.5:
            ctx_parts.append(f"[intero: stress={istate['stress']}, energy={istate['energy']}]")
    except Exception:
        pass

    # Salience
    try:
        sr = r.salience.evaluate(user_input)
        if not sr["passed"]:
            ctx_parts.append(f"[salience: filtered - rel={sr['relevance']:.2f} nov={sr['novelty']:.2f}]")
    except Exception:
        pass

    # Compliance
    try:
        violations = r.compliance.audit()
        if violations:
            ctx_parts.append("[compliance] " + " | ".join(violations[:3]))
    except Exception:
        pass

    # Personal Knowledge Base
    try:
        ctx = r.personal_kb.context_injection(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass

    # Auto-Learner context
    try:
        ctx = r.auto_learner.context_injection(user_input)
        if ctx:
            ctx_parts.append(ctx)
    except Exception:
        pass

    # Blackboard
    try:
        pending = r.blackboard.get_all_pending()
        if pending:
            total = sum(len(t) for t in pending.values())
            ctx_parts.append(f"[blackboard: {total} pending tasks]")
    except Exception:
        pass

    # Token budget
    try:
        if r.messages and len(r.messages) > 1:
            tb = r.token_budget
            if tb.should_compact() or tb.should_use_fast_model():
                pct = tb.used_input / max(tb.budget_input, 1) * 100
                ctx_parts.append(
                    f"[budget: {tb.used_input}/{tb.budget_input} tokens ({pct:.0f}%) - prefer brevity]"
                )
    except Exception:
        pass

    # Motive (governor)
    try:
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
            ctx_parts.append(" ".join(parts))
    except Exception:
        pass

    # Enforcement consequence summary
    try:
        from src.enforce.consequence import summary_tag as cons_tag
        etag = cons_tag()
        if etag:
            ctx_parts.append(etag)
    except Exception:
        pass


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

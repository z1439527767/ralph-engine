"""
_registry.py — Register engine implementations as bone virtual subclasses.

This makes isinstance() and issubclass() work without modifying engine files.
Lazy: registers only when first accessed.

After registration:
    from src.bones.evolve import SelfHealerBone
    from src.engine.evolve import SelfHealer
    assert issubclass(SelfHealer, SelfHealerBone)  # True
"""
import importlib

# (bone_module, bone_class, engine_module, engine_class)
_REGISTRATIONS = [
    # ── Knowledge ──
    ("src.bones.knowledge",     "KnowledgeGraphBone",
     "src.engine.knowledge",     "KnowledgeGraph"),
    # ── Brain ──
    ("src.bones.brain",          "ErrorDBBone",
     "src.engine.brain",         "ErrorDB"),
    ("src.bones.brain",          "InteroceptionBone",
     "src.engine.brain",         "Interoception"),
    ("src.bones.brain",          "IntuitionBone",
     "src.engine.brain",         "Intuition"),
    # ── Evolution ──
    ("src.bones.evolve",         "SelfHealerBone",
     "src.engine.evolve",         "SelfHealer"),
    ("src.bones.evolve",         "SelfModifyBone",
     "src.engine.evolve",         "SelfModify"),
    ("src.bones.evolve",         "SkillCrystallizerBone",
     "src.engine.evolve",         "SkillCrystallizer"),
    ("src.bones.evolve",         "ModelRouterBone",
     "src.engine.evolve",         "ModelRouter"),
    # ── Enforcement ──
    ("src.bones.enforce",        "PreGateBone",
     "src.enforce.gates",         "PreGate"),
    ("src.bones.enforce",        "PostGateBone",
     "src.enforce.gates",         "PostGate"),
    ("src.bones.enforce",        "AutoVerifyBone",
     "src.enforce.verify",        "AutoVerify"),
    # ── Heartbeat ──
    ("src.bones.heartbeat",      "HealthMonitorBone",
     "src.engine.heartbeat",      "HeartbeatScheduler"),
    # ── LSP ──
    ("src.bones.lsp",            "SymbolIndexBone",
     "src.engine.lsp",            "SymbolIndex"),
]

_registered = False


def ensure_registered():
    """Lazy one-shot: register all engine classes with their bones."""
    global _registered
    if _registered:
        return
    for bone_mod, bone_cls, eng_mod, eng_cls in _REGISTRATIONS:
        try:
            bone = getattr(importlib.import_module(bone_mod), bone_cls)
            engine = getattr(importlib.import_module(eng_mod), eng_cls)
            bone.register(engine)
        except (ImportError, AttributeError, TypeError):
            pass
    _registered = True


def is_registered(engine_class: type, bone_class: type) -> bool:
    """Check if engine_class is registered as implementing bone_class."""
    ensure_registered()
    return issubclass(engine_class, bone_class)


def list_bones() -> list[str]:
    """List all registered bone→engine pairs."""
    ensure_registered()
    return [f"{b} → {e}" for _, b, _, e in _REGISTRATIONS]

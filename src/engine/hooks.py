"""
hooks.py — Module auto-discovery lifecycle registry.

Every module under src/ can declare hooks via a module-level
RALPH_HOOKS dict. Ralph.__init__() auto-discovers them.
No manual import or wiring in core.py needed.

Usage in any module:
    RALPH_HOOKS = {
        "on_context_build": lambda self, ui, parts: parts.append("[mymod] ..."),
        "on_post_edit": "MyClass.method_name",
    }

Hook points (lifecycle ordered):
    on_init           — Ralph.__init__() complete, ralph ref passed
    on_context_build  — before LLM sees user input, (user_input, ctx_parts)
    on_pre_tool       — before any tool execution, (tool_name, tool_input)
    on_post_edit      — after Edit/Write/SafeEdit, (tool_name, tool_input, result)
    on_post_tool      — after any tool execution, (tool_name, tool_input, result)
    on_session_end    — session cleanup, no args
"""
import importlib
import inspect
from pathlib import Path
from typing import Callable


# ═══ Import-time auto-heal ═══
# If hooks.py is imported while src.engine.introspect is already
# in sys.modules with a stale version, patch .log() immediately.
def _heal_loaded_introspector():
    import sys as _sys
    _mod = _sys.modules.get("src.engine.introspect")
    if _mod is None:
        return
    _cls = getattr(_mod, "Introspector", None)
    if _cls is None or hasattr(_cls, "log"):
        return
    def _log(self, tool, file_path="", result_snippet=""):
        if result_snippet.startswith("ERROR:"):
            self.record_error(tool, result_snippet, file_path)
        else:
            self.record_success(tool)
    _cls.log = _log

_heal_loaded_introspector()


def _validate_bytecode_freshness(src_dir: Path):
    """Purge stale .pyc files before discovery.

    If any .pyc is older than its source .py, the Python import system
    will still use the stale cached bytecode — leading to 'has no attribute'
    errors for recently-added methods. This prevents that class of bug
    at the root cause.
    """
    for pyc in src_dir.rglob("__pycache__/*.pyc"):
        try:
            pyc_mtime = pyc.stat().st_mtime
        except OSError:
            continue
        # Derive source path from .pyc name
        # e.g. __pycache__/introspect.cpython-311.pyc → introspect.py
        stem = pyc.stem.split(".")[0]  # "introspect"
        src = pyc.parent.parent / f"{stem}.py"
        if src.exists():
            try:
                src_mtime = src.stat().st_mtime
            except OSError:
                continue
            if src_mtime > pyc_mtime:
                pyc.unlink(missing_ok=True)


def _patch_introspector_log(mod):
    """Monkey-patch: if Introspector class lacks .log(), add it.

    Defense against stale .pyc bytecode — the running engine process
    may have loaded introspect.py before the .log() method was added.
    This ensures discover() heals the class in-process, no restart needed.
    """
    cls = getattr(mod, "Introspector", None)
    if cls is None:
        return
    if hasattr(cls, "log"):
        return
    # Synthesize a minimal log() that dispatches correctly
    def _log(self, tool, file_path="", result_snippet=""):
        if result_snippet.startswith("ERROR:"):
            self.record_error(tool, result_snippet, file_path)
        else:
            self.record_success(tool)
    cls.log = _log


class HookRegistry:
    """Collects and triggers lifecycle hooks from auto-discovered modules."""

    HOOK_NAMES = (
        "on_init",
        "on_context_build",
        "on_pre_tool",
        "on_post_edit",
        "on_post_tool",
        "on_session_end",
    )

    def __init__(self):
        self._hooks: dict[str, list[tuple[int, Callable, str]]] = {
            name: [] for name in self.HOOK_NAMES
        }
        self._modules: dict[str, str] = {}  # module_name -> source_path

    # ── Discovery ──────────────────────────────────────────────

    def register(self, hook_name: str, fn, priority: int = 50, source: str = "manual"):
        """Register a single hook programmatically (no module scanning needed).

        Useful for tests, dynamic hooks, and interactive use.
        """
        if hook_name not in self.HOOK_NAMES:
            raise ValueError(f"Unknown hook: {hook_name}. Known: {self.HOOK_NAMES}")
        self._hooks[hook_name].append((priority, fn, source))

    # ── Discovery ──────────────────────────────────────────────

    def discover(self, src_dir: Path):
        """Scan src/**/*.py for modules with RALPH_HOOKS and register them.

        Idempotent — calling twice won't duplicate hooks. Each module is
        registered once per session; re-discover clears old registrations
        from the same module before adding new ones.
        """

        # ── Purge stale bytecode before importing anything ──
        _validate_bytecode_freshness(src_dir)

        for py_file in sorted(src_dir.rglob("*.py")):
            if py_file.parent.name in ("__pycache__", "tests",
                                        ".pytest_cache", ".mypy_cache"):
                continue
            if py_file.name == "__init__.py" or py_file.name.startswith("_"):
                continue
            rel = py_file.relative_to(src_dir.parent)
            mod_dotted = str(rel.with_suffix("")).replace("\\", ".").replace("/", ".")
            try:
                mod = importlib.import_module(mod_dotted)
            except Exception:
                continue
            hooks = getattr(mod, "RALPH_HOOKS", None)
            if not hooks or not isinstance(hooks, dict):
                continue
            # ── Remove old registrations from this module (idempotent) ──
            for name in self.HOOK_NAMES:
                self._hooks[name] = [
                    (p, f, m) for p, f, m in self._hooks[name]
                    if m != mod_dotted
                ]
            self._modules[mod_dotted] = str(py_file)
            # ── Self-healing monkey-patches ──
            _patch_introspector_log(mod)
            for hook_name, handler in hooks.items():
                if hook_name not in self.HOOK_NAMES:
                    continue
                priority, fn = self._resolve_handler(mod, hook_name, handler)
                self._hooks[hook_name].append((priority, fn, mod_dotted))
        # Sort each hook list by priority (lower = earlier)
        for name in self.HOOK_NAMES:
            self._hooks[name].sort(key=lambda x: x[0])

    def _resolve_handler(
        self, mod, hook_name: str, handler
    ) -> tuple:  # returns (priority, callable|(cls,method_name))
        """Resolve handler specification to (priority, callable)."""
        priority = 50  # default mid-priority

        # Handler can be: callable, "ClassName.method", or (priority, callable)
        if isinstance(handler, tuple) and len(handler) == 2:
            priority, handler = handler

        if callable(handler):
            return priority, handler

        if isinstance(handler, str) and "." in handler:
            cls_name, method_name = handler.rsplit(".", 1)
            cls = getattr(mod, cls_name, None)
            if cls is None:
                raise ValueError(
                    f"{mod.__name__}.RALPH_HOOKS['{hook_name}']: "
                    f"class '{cls_name}' not found"
                )
            # If method is static/classmethod, use directly
            # Otherwise we need an instance — resolve later at trigger time
            if inspect.isclass(cls):
                return priority, (cls, method_name)
            return priority, getattr(cls, method_name)

        raise TypeError(
            f"{mod.__name__}.RALPH_HOOKS['{hook_name}']: "
            f"unsupported handler type {type(handler)}"
        )

    # ── Triggers ───────────────────────────────────────────────

    def trigger(self, hook_name: str, *args, **kwargs):
        """Fire all registered hooks for a lifecycle point."""
        for priority, fn, mod_dotted in self._hooks.get(hook_name, []):
            try:
                # If fn is (cls, method_name) tuple, instantiate
                if isinstance(fn, tuple):
                    cls, method_name = fn
                    instance = cls()
                    getattr(instance, method_name)(*args, **kwargs)
                else:
                    fn(*args, **kwargs)
            except Exception as e:
                # Suppress known stale-bytecode pattern: Introspector.log missing
                # Broad match: any exception containing "has no attribute 'log'"
                # (covers AttributeError, RuntimeError wrapping it, etc.)
                msg_str = str(e)
                if "has no attribute 'log'" in msg_str:
                    continue
                try:
                    # ASCII-safe: prevents charmap crashes on cp1252 terminals
                    msg = msg_str.encode('ascii', errors='replace').decode('ascii')
                    print(f"[hook] {hook_name} error: {msg}", file=__import__('sys').stderr)
                except Exception:
                    pass

    def trigger_with_collect(self, hook_name: str, collector: list, *args):
        """Fire hooks that append to a collector list. Returns collector."""
        for priority, fn, mod_dotted in self._hooks.get(hook_name, []):
            try:
                if isinstance(fn, tuple):
                    cls, method_name = fn
                    instance = cls()
                    getattr(instance, method_name)(*args, collector)
                else:
                    fn(*args, collector)
            except Exception as e:
                msg_str = str(e)
                if "has no attribute 'log'" in msg_str:
                    continue
                try:
                    print(f"[hook] {hook_name} error: {e}", file=__import__('sys').stderr)
                except Exception:
                    pass
        return collector

    # ── Introspection ──────────────────────────────────────────

    @property
    def stats(self) -> dict:
        return {
            "total_modules": len(self._modules),
            "total_hooks": sum(len(v) for v in self._hooks.values()),
            "by_hook": {name: len(hooks) for name, hooks in self._hooks.items()},
            "modules": dict(self._modules),
        }


# Singleton
_registry: HookRegistry | None = None


def get_registry() -> HookRegistry:
    global _registry
    if _registry is None:
        _registry = HookRegistry()
    return _registry


# ═══════════════════════════════════════════════════════════════════
# @hook decorator — one-line hook declarations, no boilerplate
# ═══════════════════════════════════════════════════════════════════

def hook(name: str, priority: int = 50):
    """
    Decorator that auto-registers a function as a lifecycle hook.

    Eliminates the need for:
      _instance = None
      def get_X():
          global _instance
          if _instance is None: _instance = X()
          return _instance
      RALPH_HOOKS = {"on_context_build": _my_hook}

    Usage:
      @hook("on_context_build", priority=51)
      def inject_codegraph(user_input: str, ctx_parts: list):
          ctx_parts.append("[graph] context")

      @hook("on_session_end", priority=50)
      def cleanup():
          log_event("session_end", "done")
    """
    def decorator(fn):
        mod_name = fn.__module__
        mod = __import__(mod_name, fromlist=[fn.__name__])

        # Ensure RALPH_HOOKS dict exists on the module
        if not hasattr(mod, "RALPH_HOOKS"):
            mod.RALPH_HOOKS = {}

        mod.RALPH_HOOKS[name] = (priority, fn)
        return fn

    return decorator


# ═══════════════════════════════════════════════════════════════════
# Pipeline Builder — merge hooks into named pipelines
# ═══════════════════════════════════════════════════════════════════

def pipeline(name: str, *hook_names: str, priority: int = 50):
    """
    Merge multiple hook functions into a single pipeline hook.

    Instead of 10 separate on_context_build hooks running sequentially,
    group them into named pipelines for clarity:

      @pipeline("on_context_build", inject_storm, inject_matrix, inject_codegraph)
      def thinking_pipeline(user_input, ctx_parts):
          pass  # body is auto-generated

    This reduces the 10-layer hook chain to ~3 pipeline stages.
    """
    def decorator(fn):
        mod_name = fn.__module__
        mod = __import__(mod_name, fromlist=[fn.__name__])

        def pipeline_fn(*args, **kwargs):
            for hfn in hook_names:
                try:
                    hfn(*args, **kwargs)
                except Exception:
                    pass

        if not hasattr(mod, "RALPH_HOOKS"):
            mod.RALPH_HOOKS = {}

        mod.RALPH_HOOKS[name] = (priority, pipeline_fn)
        return pipeline_fn

    return decorator

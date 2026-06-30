"""Plugin registry — extensible tool, hook, and command system.

Plugins can be registered at runtime without modifying core.py.
Each plugin provides: tools, hooks, commands, optional init/shutdown.

Architecture:
    PluginRegistry
      ├── tools:   {name: {schema, execute_fn}}
      ├── hooks:   {event: [callback_fn, ...]}
      └── commands:{name: {description, handler_fn}}

Usage:
    registry = PluginRegistry()
    registry.register_tool("MyTool", schema, execute_fn)
    registry.register_hook("on_init", my_init_fn)
    registry.register_command("/deploy", "Deploy project", deploy_fn)
"""
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable


class PluginRegistry:
    """Central registry for tools, hooks, and commands."""

    def __init__(self):
        self.tools: dict[str, dict] = {}       # name → {schema, execute}
        self.hooks: dict[str, list[Callable]] = defaultdict(list)
        self.commands: dict[str, dict] = {}     # /name → {description, handler}
        self._plugins: list[str] = []           # loaded plugin names

    # ── Tools ──

    def register_tool(self, name: str, description: str,
                      parameters: dict, required: list[str],
                      execute_fn: Callable[[dict], str]):
        """Register a tool callable by the LLM."""
        self.tools[name] = {
            "schema": {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {
                        "type": "object",
                        "properties": parameters,
                        "required": required,
                    },
                },
            },
            "execute": execute_fn,
        }

    def get_tool_schemas(self) -> list[dict]:
        """Return all registered tool schemas for LLM function calling."""
        return [t["schema"] for t in self.tools.values()]

    def execute_tool(self, name: str, tool_input: dict) -> str | None:
        """Execute a registered tool. Returns None if tool not found."""
        tool = self.tools.get(name)
        if tool:
            try:
                return tool["execute"](tool_input)
            except Exception as e:
                return f"ERROR: Plugin tool '{name}' failed: {e}"
        return None

    # ── Hooks ──

    def register_hook(self, event: str, callback: Callable):
        """Register a hook callback for an event.

        Events: on_init, on_session_start, on_session_end, on_pre_tool,
                on_post_tool, on_context_build, on_shutdown
        """
        self.hooks[event].append(callback)

    def trigger_hook(self, event: str, *args, **kwargs):
        """Fire all callbacks for an event. Errors are caught per-callback."""
        for cb in self.hooks.get(event, []):
            try:
                cb(*args, **kwargs)
            except Exception as e:
                try:
                    from src.engine.log_mixin import get_logger
                    get_logger().warn("hook_error",
                                      f"{event}: {cb.__name__}: {e}")
                except Exception:
                    pass

    # ── Commands ──

    def register_command(self, name: str, description: str,
                         handler: Callable[[list[str]], str]):
        """Register a slash command (e.g. /deploy, /health)."""
        if not name.startswith("/"):
            name = "/" + name
        self.commands[name] = {"description": description, "handler": handler}

    def handle_command(self, cmd: str, args: list[str]) -> str | None:
        """Handle a slash command. Returns None if unknown."""
        entry = self.commands.get(cmd)
        if entry:
            try:
                return entry["handler"](args)
            except Exception as e:
                return f"ERROR: Command '{cmd}' failed: {e}"
        return None

    def list_commands(self) -> list[dict]:
        """List all registered commands."""
        return [
            {"name": name, "description": info["description"]}
            for name, info in sorted(self.commands.items())
        ]

    # ── Plugin loading ──

    def load_plugin(self, name: str, module_path: str):
        """Load a plugin module by dotted path. Calls on_init if defined."""
        import importlib
        try:
            mod = importlib.import_module(module_path)
            if hasattr(mod, 'register'):
                mod.register(self)
            self._plugins.append(name)
            return True
        except ImportError as e:
            try:
                from src.engine.log_mixin import get_logger
                get_logger().warn("plugin_load_failed",
                                  f"{name} ({module_path}): {e}")
            except Exception:
                pass
            return False

    @property
    def loaded_plugins(self) -> list[str]:
        return list(self._plugins)

    def auto_discover(self, plugin_dir: str = ""):
        """Discover and load plugins from a directory.

        Each .py file in the directory is loaded as a plugin module.
        Skips files starting with _.
        """
        if not plugin_dir:
            return
        p = Path(plugin_dir)
        if not p.exists():
            return
        for fp in sorted(p.glob("*.py")):
            if fp.stem.startswith("_"):
                continue
            self.load_plugin(fp.stem, f"plugins.{fp.stem}")


# ── Global registry ──
_global_registry: PluginRegistry = None


def get_registry() -> PluginRegistry:
    global _global_registry
    if _global_registry is None:
        _global_registry = PluginRegistry()
        # Register built-in commands
        _global_registry.register_command(
            "/plugins", "List loaded plugins",
            lambda args: "\n".join(
                [f"Plugins ({len(_global_registry._plugins)}):"]
                + [f"  - {p}" for p in _global_registry._plugins]
            ) or "No plugins loaded."
        )
        _global_registry.register_command(
            "/tools", "List available tools",
            lambda args: "\n".join(
                [f"Tools ({len(_global_registry.tools)}):"]
                + [f"  - {n}" for n in sorted(_global_registry.tools)]
            ) or "No tools registered."
        )
    return _global_registry

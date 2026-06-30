"""Test that trigger() suppresses 'has no attribute log' errors."""
from pathlib import Path
from src.engine.hooks import HookRegistry

h = HookRegistry()
h.discover(Path('src'))

def broken_hook(tool_name, tool_input, result):
    raise AttributeError("Introspector has no attribute 'log'")

h.register('on_post_tool', broken_hook)
h.trigger('on_post_tool', 'test_tool', {}, 'ok')
print('SUCCESS: suppression worked')

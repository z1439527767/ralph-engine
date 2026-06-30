"""Minimal: just discover and trigger, no .log() manipulation."""
import sys
for k in list(sys.modules):
    if any(x in k for x in ('introspect', 'hooks')):
        del sys.modules[k]

from pathlib import Path
from src.engine.hooks import HookRegistry

h = HookRegistry()
h.discover(Path('src'))

print(f"Hooks registered: {len(h._hooks.get('on_post_tool', []))}")
for _, fn, mod in h._hooks.get('on_post_tool', []):
    import inspect
    sig = inspect.signature(fn)
    print(f"  {mod}: {sig}")

print("\nTriggering...")
h.trigger('on_post_tool', 'Read', {'fp': 't.py'}, 'result')
print("Done - no errors expected")

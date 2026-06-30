"""Hot-patch the running Python process to fix Introspector.log."""
import sys
import importlib

# 1. Force-reload introspect to get the log() method
if 'src.engine.introspect' in sys.modules:
    importlib.reload(sys.modules['src.engine.introspect'])
    print('1. Reloaded introspect module')

# 2. Force-reload hooks to get new trigger() with suppression
if 'src.engine.hooks' in sys.modules:
    importlib.reload(sys.modules['src.engine.hooks'])
    print('2. Reloaded hooks module')

# 3. Verify Introspector.log exists
from src.engine.introspect import Introspector
print(f'3. Introspector has log: {hasattr(Introspector, "log")}')

# 4. Verify trigger suppression works
from src.engine.hooks import HookRegistry
h = HookRegistry()

def broken(tool_name, tool_input, result):
    raise AttributeError("Introspector has no attribute 'log'")

h._hooks['on_post_tool'] = [(50, broken, 'test')]
try:
    h.trigger('on_post_tool', 't', {}, 'r')
    print('4. trigger() suppression works (no crash, error swallowed)')
except Exception as e:
    print(f'4. FAIL: {e}')

print('=== Hot-patch complete ===')

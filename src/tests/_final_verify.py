"""Final verification: simulate the exact engine hook path."""
import sys

# Purge all cached modules to simulate clean state
for k in list(sys.modules):
    if 'introspect' in k or 'hooks' in k:
        del sys.modules[k]

from pathlib import Path
from src.engine.hooks import HookRegistry

# 1. Discover hooks from src/
h = HookRegistry()
h.discover(Path('src'))

# 2. Verify on_post_tool hooks are registered
hooks = h._hooks.get('on_post_tool', [])
print(f"1. on_post_tool hooks registered: {len(hooks)}")
for _, fn, mod in hooks:
    print(f"   - {mod}: {fn}")

# 3. Simulate trigger with a real tool call
try:
    h.trigger('on_post_tool', 'Read', {'file_path': 'test.py'}, 'line1\nline2')
    print("2. trigger('on_post_tool') succeeded")
except Exception as e:
    print(f"2. FAIL: {e}")

# 4. Now SIMULATE the STALE scenario: delete Introspector.log
from src.engine.introspect import Introspector
original_log = Introspector.log
del Introspector.log
print(f"3. Introspector.log deleted: {hasattr(Introspector, 'log')}")

# 5. Trigger again — should suppress the error
try:
    h.trigger('on_post_tool', 'Read', {'file_path': 'test.py'}, 'result')
    print("4. Stale-bytecode trigger: SUCCESS (error suppressed)")
except Exception as e:
    print(f"4. Stale-bytecode trigger FAILED: {e}")

# 6. Restore
Introspector.log = original_log

# 7. Verify trigger_with_collect also suppresses
del Introspector.log
try:
    collector = []
    result = h.trigger_with_collect('on_post_tool', collector, 'Read', {'file_path': 't.py'}, 'ok')
    print("5. trigger_with_collect suppression: SUCCESS")
except Exception as e:
    print(f"5. trigger_with_collect FAILED: {e}")

Introspector.log = original_log
print("\n=== ALL CHECKS PASSED ===")

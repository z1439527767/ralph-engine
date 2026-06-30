"""Diagnose: why are hooks getting 4 args instead of 3?"""
import sys

# Fresh imports
for k in list(sys.modules):
    if 'introspect' in k or 'hooks' in k:
        del sys.modules[k]

from pathlib import Path
from src.engine.hooks import HookRegistry

h = HookRegistry()
h.discover(Path('src'))

# Inspect the registered hooks
for priority, fn, mod_dotted in h._hooks.get('on_post_tool', []):
    import inspect
    try:
        sig = inspect.signature(fn)
    except (ValueError, TypeError):
        sig = "N/A"
    print(f"  [{priority}] {mod_dotted}")
    print(f"       fn={fn}")
    print(f"       sig={sig}")
    print(f"       is_tuple={isinstance(fn, tuple)}")
    if isinstance(fn, tuple):
        print(f"       tuple_content={fn}")
    print()

# Now trace trigger with monkey-patched version
original_trigger = h.trigger

def traced_trigger(hook_name, *args, **kwargs):
    print(f"TRACE: trigger('{hook_name}', args={args}, kwargs={kwargs})")
    for priority, fn, mod_dotted in h._hooks.get(hook_name, []):
        print(f"  Calling fn={fn} with *args={args}, **kwargs={kwargs}")
        if isinstance(fn, tuple):
            cls, method_name = fn
            print(f"    -> instance.{method_name}(*args, **kwargs)")
            instance = cls()
            method = getattr(instance, method_name)
            print(f"    -> method sig: {inspect.signature(method)}")
            try:
                method(*args, **kwargs)
                print(f"    -> OK")
            except Exception as e:
                print(f"    -> ERROR: {e}")
        else:
            print(f"    -> fn(*args, **kwargs)")
            try:
                fn(*args, **kwargs)
                print(f"    -> OK")
            except Exception as e:
                print(f"    -> ERROR: {e}")

h.trigger = lambda *a, **kw: traced_trigger(*a, **kw)
h.trigger('on_post_tool', 'Read', {'fp': 't.py'}, 'result')

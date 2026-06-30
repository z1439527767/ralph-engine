#!/usr/bin/env python3
"""Ralph Engine — deterministic self-evolving AI coding assistant."""
import os
import sys

# ── Fix sys.path so `from src.engine.core import Ralph` works from src/ ──
_sys_path_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _sys_path_root not in sys.path:
    sys.path.insert(0, _sys_path_root)

# ── Fix Windows UnicodeEncodeError ──
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
elif hasattr(sys.stdout, "buffer"):
    sys.stdout = open(
        sys.stdout.fileno(), mode="w", encoding="utf-8", errors="replace", buffering=1
    )


def _purge_pycache():
    if os.environ.get("RALPH_PURGE_PYCACHE", "").lower() not in ("1", "true", "yes"):
        return
    import shutil

    for root, dirs, _files in os.walk(_sys_path_root):
        if "__pycache__" in dirs:
            cache = os.path.join(root, "__pycache__")
            try:
                shutil.rmtree(cache, ignore_errors=True)
            except Exception:
                pass


_purge_pycache()

from src.engine.core import Ralph


def main():
    """Entry point. Ralph loads Agent Skills from standard directories."""
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    resume = "--resume" in sys.argv
    r = Ralph(resume=resume)
    if args:
        cmd = " ".join(args)
        if cmd.startswith("/"):
            r._handle_command(cmd)
        else:
            r.run(cmd)
    else:
        r.repl()


if __name__ == "__main__":
    main()

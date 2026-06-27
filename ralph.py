#!/usr/bin/env python3
"""Ralph — your terminal AI coding assistant."""
import sys
from src.core import Ralph

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    resume = '--resume' in sys.argv
    r = Ralph(resume=resume)
    if args: r.run(' '.join(args))
    else: r.repl()

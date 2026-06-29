"""Audit enforcement blocks by category."""
import json, sys
from collections import Counter

with open(r"C:\Users\z1439\.ralph\enforce_consequences\consequences.jsonl", encoding='utf-8') as f:
    lines = [json.loads(l) for l in f if l.strip()]

cats = Counter()
tools = Counter()
for l in lines:
    reason = l['reason']
    if reason.startswith('DESTRUCTIVE'):
        cats['DESTRUCTIVE'] += 1
    elif reason.startswith('PRECOMMIT'):
        cats['PRECOMMIT'] += 1
    elif reason.startswith('NONETYPE-PREVENT'):
        cats['NONETYPE-PREVENT'] += 1
    elif reason.startswith('READ-REQUIRED'):
        cats['READ-REQUIRED'] += 1
    elif reason.startswith('SAFEEDIT-PREVENT'):
        cats['SAFEEDIT-PREVENT'] += 1
    elif reason.startswith('GIT-SAFETY'):
        cats['GIT-SAFETY'] += 1
    else:
        cats[f'OTHER: {reason[:60]}'] += 1
    tools[l['tool']] += 1

print("=== By Category ===")
for k, v in cats.most_common():
    print(f"  [{v:2d}x] {k}")

print(f"\n=== By Tool ===")
for k, v in tools.most_common():
    print(f"  [{v:2d}x] {k}")

print(f"\nTotal: {len(lines)} blocks")

# Show the DESTRUCTIVE commands if dedup was applied
print("\n=== DESTRUCTIVE timeline ===")
for l in lines:
    if 'DESTRUCTIVE' in l['reason']:
        print(f"  {l['ts'][11:19]}  {l['reason'][:60]}")

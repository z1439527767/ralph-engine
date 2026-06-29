"""Precise analysis: which blocks are covered by current fixes?"""
import json

with open(r"C:\Users\z1439\.ralph\enforce_consequences\consequences.jsonl") as f:
    events = [json.loads(l) for l in f if l.strip()]

print("=== Block-by-block analysis ===")
print()
covered = 0
uncovered = 0
legit = 0
for i, e in enumerate(events, 1):
    ts = e['ts'][:19]
    tool = e['tool']
    reason = e['reason'][:65]
    fname = e.get('file','')
    basename = fname.split('/')[-1] if '/' in fname else fname.split('\\')[-1] if '\\' in fname else fname

    status = "???"
    detail = ""

    if reason.startswith("DESTRUCTIVE"):
        status = "COVERED"
        detail = "dedup cache + PYTHON_INLINE_RE chain detection"
        covered += 1

    elif reason.startswith("PRECOMMIT"):
        status = "COVERED"
        detail = "conditional: edit_count==0 or Self-review: passes"
        covered += 1

    elif reason.startswith("NONETYPE-PREVENT"):
        is_enforce = "src/enforce/" in fname.replace('\\','/')
        is_underscore = basename.startswith("_")
        if is_enforce:
            status = "COVERED"
            detail = "src/enforce/ excluded from scan"
            covered += 1
        elif is_underscore:
            status = "COVERED"
            detail = "_-prefix temp files excluded"
            covered += 1
        else:
            status = "UNCOVERED"
            detail = "!!! Legit file blocked: " + basename
            uncovered += 1

    elif reason.startswith("READ-REQUIRED"):
        is_new_temp = any(fname.endswith(x) for x in
            ['_search_none.py','_scan_concat.py','_test_bad.py',
             '_test_gates.py','debug_nc.py'])
        is_config = '.ralph/config.json' in fname
        if is_new_temp or is_config:
            status = "COVERED"
            detail = "new file Write exempt (Path.exists()==False)"
            covered += 1
        else:
            status = "UNCOVERED"
            detail = "!!! Unknown READ-REQUIRED: " + fname
            uncovered += 1

    elif reason.startswith("SAFEEDIT-PREVENT"):
        status = "LEGIT"
        detail = "genuine old_string not found"
        legit += 1

    elif reason.startswith("GIT-SAFETY"):
        status = "LEGIT"
        detail = "genuine dangerous git op"
        legit += 1

    else:
        status = "OTHER"
        detail = reason[:50]

    print("[%2d] %s  %-5s  %-10s  %s" % (i, ts, tool, status, reason[:55]))
    if detail:
        print("     -> " + detail)

print()
print("=== Summary ===")
print("  COVERED (no longer trigger): %d" % covered)
print("  UNCOVERED (still need fix):  %d" % uncovered)
print("  LEGIT   (correct blocks):    %d" % legit)
print("  Total:                       %d" % len(events))

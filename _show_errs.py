import sys, json

data = json.load(sys.stdin)
errs = [d for d in data.get("generalDiagnostics", []) if d.get("severity", "") == "error"]
for d in errs:
    f = d.get("file", "?").split("\\")[-1]
    line = d.get("range", {}).get("start", {}).get("line", 0) + 1
    rule = d.get("rule", "?")
    msg = d.get("message", "")[:150]
    print(f"{f}:{line}  [{rule}] {msg}")

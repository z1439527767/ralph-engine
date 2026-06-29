"""Scan for subprocess.run violations: missing text=True/encoding/errors."""
from pathlib import Path
from src.config import safe_read_text

src = Path('src')
violations = []
for fp in sorted(src.rglob('*.py')):
    if '__pycache__' in str(fp):
        continue
    try:
        c = safe_read_text(fp)
    except Exception:
        continue
    if 'subprocess.run' not in c:
        continue
    lines = c.split('\n')
    for n, l in enumerate(lines):
        if 'subprocess.run(' not in l:
            continue
        parts = [l]
        d = l.count('(') - l.count(')')
        k = n + 1
        while d > 0 and k < len(lines):
            parts.append(lines[k])
            d += lines[k].count('(') - lines[k].count(')')
            k += 1
        full = '\n'.join(parts)
        if 'capture_output=True' not in full:
            continue
        t = 'text=True' in full
        e = 'encoding=' in full
        r = 'errors=' in full
        if not (t and e and r):
            m = []
            if not t: m.append('text=True')
            if not e: m.append('encoding')
            if not r: m.append('errors')
            violations.append(f'{fp}:{n+1} missing {m} | {full[:80].replace(chr(10), " ")}')

out = Path('C:/Users/z1439/OneDrive/Desktop/tmp_violations.txt')
if violations:
    out.write_text(f'Found {len(violations)} violations:\n' + '\n'.join(violations), encoding='utf-8')
else:
    out.write_text('No violations found.', encoding='utf-8')

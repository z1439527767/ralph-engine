"""
diagnose.py — Language-driven issue detection & diagnostic engine.

Understands natural language descriptions of problems and automatically:
1. Detects intent (fix, create, refactor, explain, optimize, secure)
2. Identifies affected code areas from description
3. Runs automatic diagnostics (syntax, lint, security scan)
4. Maps symptoms to root causes
5. Generates a fix plan before touching any code
"""
import re, json, subprocess
from pathlib import Path
from collections import defaultdict
from src.config import STATE_DIR

DIAG_DIR = STATE_DIR / 'diagnostics'
DIAG_DIR.mkdir(exist_ok=True)

# ═══ Intent Detection ═══
INTENT_PATTERNS = [
    # (keywords, priority, action)
    {
        'keywords': ['fix', 'repair', 'correct', 'resolve', 'patch', 'mend',
                     '修', '修復', '修好', '修補', '改正', '改好', '糾正', '搞定',
                     'bug', 'error', 'crash', 'broken', 'wrong', 'incorrect', 'fail',
                     '壞', '錯', '崩', '爛', '不行', '不對', '報錯', '異常', '出錯'],
        'priority': 1,
        'action': 'diagnose and fix the issue'
    },
    {
        'keywords': ['create', 'build', 'make', 'generate', 'scaffold', 'new',
                     '創建', '建立', '新建', '生成', '做一個', '寫一個', '弄一個',
                     'add', 'implement', '開發', '加', '增加'],
        'priority': 2,
        'action': 'create new code following project patterns'
    },
    {
        'keywords': ['refactor', 'restructure', 'reorganize', 'clean', 'rewrite', 'rework',
                     '重構', '重写', '整理', '清理', '改寫', '改造', '優化結構',
                     'simplify', 'extract', 'split', 'merge', 'rename'],
        'priority': 2,
        'action': 'restructure existing code without changing behavior'
    },
    {
        'keywords': ['optimize', 'speed', 'fast', 'slow', 'performance', 'perf',
                     '優化', '加速', '變快', '太慢', '性能', '效率',
                     'bottleneck', 'latency', 'throughput', 'memory', 'cpu'],
        'priority': 3,
        'action': 'optimize performance without changing correctness'
    },
    {
        'keywords': ['explain', 'describe', 'what', 'how', 'why', 'understand', 'analyze',
                     '解釋', '說明', '描述', '分析', '了解', '是什麼', '為什麼',
                     'document', 'docs', '文檔', '註釋'],
        'priority': 4,
        'action': 'analyze and explain, no code changes'
    },
    {
        'keywords': ['security', 'secure', 'vulnerability', 'vuln', 'exploit', 'inject',
                     '安全', '漏洞', '攻擊', '注入', '洩漏', '泄露',
                     'xss', 'csrf', 'sqli', 'auth', 'permission', 'token leak'],
        'priority': 1,
        'action': 'security audit and fix vulnerabilities'
    },
    {
        'keywords': ['test', 'testing', 'spec', 'coverage', 'mock', 'stub',
                     '測試', '測驗', '覆蓋', '單元測試', '集成測試',
                     'assert', 'expect', 'verify', 'validate'],
        'priority': 2,
        'action': 'write or improve tests'
    },
    {
        'keywords': ['migrate', 'upgrade', 'update version', 'bump',
                     '遷移', '升級', '更新版本', 'v2 to v3',
                     'python 2 to 3', 'breaking change'],
        'priority': 1,
        'action': 'safe migration with rollback plan'
    }
]

INTENT_NAMES = ['fix', 'create', 'refactor', 'optimize', 'explain',
                'secure', 'test', 'migrate']


def detect_intent(text: str) -> dict:
    """Detect user intent from natural language input."""
    text_lower = text.lower()

    best = None
    best_score = 0

    for i, pattern in enumerate(INTENT_PATTERNS):
        score = sum(
            1 for kw in pattern['keywords']
            if kw in text_lower
        )
        if score > best_score:
            best_score = score
            best = {
                'intent': INTENT_NAMES[i] if i < len(INTENT_NAMES) else 'unknown',
                'priority': pattern['priority'],
                'action': pattern['action'],
                'confidence': min(score / 3, 1.0)
            }

    return best or {
        'intent': 'unknown',
        'priority': 5,
        'action': 'clarify intent',
        'confidence': 0.0
    }


# ═══ Code Smell Scanner ═══
SMELL_PATTERNS = [
    # (regex, description)
    (r'def\s+\w+.*\n(?:.*\n){50,}',
     'Function exceeds 50 lines — consider splitting'),
    (r'^(?:    ){4,}\S',
     'Deep nesting detected (>4 levels) — extract to functions'),
    (r'except\s*:',
     'Bare except clause — catch specific exceptions'),
    (r'(?:password|secret|token|api_key|apikey)\s*=\s*["\'][^"\']+["\']',
     'Hardcoded secret/credential found'),
    (r'print\s*\(.*\)',
     'Print statement found — use logging instead'),
    (r'(?:TODO|FIXME|HACK|XXX)\b',
     'Unresolved TODO/FIXME comment'),
    (r'def\s+\w+\([^)]*=\s*\[\s*\]',
     'Mutable default argument — use None'),
    (r'from\s+\S+\s+import\s+\*',
     'Wildcard import — import specific names'),
    (r'^.{120,}$',
     'Line exceeds 120 characters')
]

SMELL_NAMES = ['long_function', 'deep_nesting', 'bare_except',
               'hardcoded_secret', 'print_debug', 'todo_fixme',
               'mutable_default', 'import_wildcard', 'long_line']


def scan_smells(filepath: str) -> list[dict]:
    """Scan a file for code smells."""
    path = Path(filepath)
    if not path.exists():
        return []

    smells = []
    try:
        lines = path.read_text(encoding='utf-8').split('\n')
    except Exception:
        return []

    for i, (pattern, desc) in enumerate(SMELL_PATTERNS):
        for j, line in enumerate(lines):
            if re.search(pattern, line, re.MULTILINE if '\n' in pattern else 0):
                smells.append({
                    'file': filepath,
                    'line': j + 1,
                    'smell': SMELL_NAMES[i] if i < len(SMELL_NAMES) else 'unknown',
                    'description': desc,
                    'snippet': line.strip()[:100]
                })

    return smells


# ═══ Auto Diagnose ═══
def auto_diagnose(root_dir: str = '.', scope: str = 'all') -> list[dict]:
    """Run automatic diagnostics on project files."""
    root = Path(root_dir)
    findings = []

    # Determine which files to scan
    if scope == 'all':
        patterns = ['**/*.py', '**/*.ps1', '**/*.json']
    else:
        patterns = [f'**/*.{scope}']

    files = []
    for p in patterns:
        files.extend(root.glob(p))

    for fp in files[:200]:  # Limit to 200 files
        fp_str = str(fp)

        # Python syntax check
        if fp.suffix == '.py':
            try:
                r = subprocess.run(
                    ['python', '-m', 'py_compile', str(fp)],
                    capture_output=True, text=True, timeout=5
                )
                if r.returncode != 0:
                    findings.append({
                        'type': 'syntax_error',
                        'file': fp_str,
                        'detail': r.stderr[:200]
                    })
            except Exception as e:
                findings.append({
                    'type': 'check_error',
                    'file': fp_str,
                    'detail': str(e)
                })

        # JSON validation
        elif fp.suffix == '.json':
            try:
                json.loads(fp.read_text(encoding='utf-8'))
            except json.JSONDecodeError as e:
                findings.append({
                    'type': 'json_error',
                    'file': fp_str,
                    'detail': str(e)
                })

        # Code smell scan for Python files
        if fp.suffix == '.py':
            smells = scan_smells(fp_str)
            findings.extend({'type': 'smell', **s} for s in smells)

    return findings


def _generate_fix_plan(diagnostic: dict) -> str:
    """Generate a fix plan from a diagnostic finding."""
    t = diagnostic.get('type', 'unknown')

    plans = {
        'syntax_error': '1. Read the file\n2. Fix syntax error at reported line\n3. Verify with py_compile',
        'json_error': '1. Read the file\n2. Fix JSON structure\n3. Validate with json.loads',
        'smell': '1. Review the code smell\n2. Apply best practice fix\n3. Verify no behavior change',
        'check_error': '1. Investigate why the check failed\n2. Ensure file is readable\n3. Re-run diagnostic'
    }

    return plans.get(t, '1. Analyze finding\n2. Apply appropriate fix\n3. Verify resolution')


def find_affected_files(description: str, root_dir: str = '.') -> list[str]:
    """Find files potentially affected by a problem description."""
    root = Path(root_dir)
    words = set(re.findall(r'\w{3,}', description.lower()))
    affected = []

    for fp in root.glob('**/*.py'):
        try:
            content = fp.read_text(encoding='utf-8').lower()
            score = sum(1 for w in words if w in content)
            if score >= 2:
                affected.append(str(fp))
        except Exception:
            pass

    return affected[:20]


def pipeline(user_input: str, root_dir: str = '.') -> dict:
    """Full diagnostic pipeline: intent → affected files → diagnostics → plan."""
    # Step 1: Detect intent
    intent = detect_intent(user_input)

    # Step 2: Find affected files
    affected = find_affected_files(user_input, root_dir)

    # Step 3: Run diagnostics on affected files
    findings = []
    for fp in affected[:10]:
        findings.extend(auto_diagnose(fp, 'py'))

    # Step 4: Generate fix plans
    plans = []
    for f in findings:
        plans.append({
            'finding': f,
            'plan': _generate_fix_plan(f)
        })

    return {
        'intent': intent,
        'affected_files': affected,
        'findings': findings,
        'plans': plans,
        'summary': (f"Intent: {intent['action']} (priority {intent['priority']})\n"
                    f"Affected files: {len(affected)}\n"
                    f"Findings: {len(findings)}\n"
                    f"Plans generated: {len(plans)}")
    }

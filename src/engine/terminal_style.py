"""
终端视觉风格系统 — Terminal Visual Style System

集中管理所有 ANSI 颜色、排版、UI 元素，确保一致的视觉体验。

设计原则:
  1. 语义化命名 > 原始 ANSI 码 (semantic > raw codes)
  2. 信息层级清晰 (clear info hierarchy)
  3. Windows Terminal / CMD 兼容
  4. 支持暗色主题 (dark-theme optimized)
  5. 可通过环境变量 TERM_COLOR=off 禁用颜色

使用:
  from src.engine.terminal_style import Style, Box, Spinner, Table, icon
  print(f"{Style.header('Title')}")
  print(f"{Style.dim('hint')}")
"""

import os as _os
import sys as _sys
import threading as _threading
import time as _time

# ═══ Feature Detection ═══

def _supports_unicode() -> bool:
    """Check if terminal supports Unicode box-drawing characters.

    Detection layers (first match wins):
      1. Non-Windows → always True
      2. WT_SESSION / TERM_PROGRAM env vars → True (modern terminals)
      3. PYTHONIOENCODING=utf-8 / PYTHONUTF8=1 → True (explicit override)
      4. sys.stdout.encoding starts with 'utf' → True
      5. Live test: write a Unicode char, verify no error (most reliable)
      6. Windows GetConsoleOutputCP() == 65001 → True
      7. Fallback → False
    """
    if _os.name != 'nt':
        return True

    # Windows Terminal (WT_SESSION) or VSCode/other (TERM_PROGRAM)
    if _os.environ.get('WT_SESSION') or _os.environ.get('TERM_PROGRAM'):
        return True

    # Explicit UTF-8 I/O overrides (set by core.py, PEP 540, etc.)
    if _os.environ.get('PYTHONIOENCODING', '').lower() == 'utf-8':
        return True
    if _os.environ.get('PYTHONUTF8') == '1':
        return True

    # Python stdout encoding is utf-8 → terminal is handling it
    try:
        if hasattr(_sys.stdout, 'encoding') and _sys.stdout.encoding:
            if _sys.stdout.encoding.lower().startswith('utf'):
                return True
    except Exception:
        pass

    # Live test: actually try rendering a Unicode char
    # This catches Windows Terminal even when GetConsoleOutputCP() lies
    try:
        _sys.stdout.write('\u2500')  # ─ box-drawing horizontal
        _sys.stdout.flush()
        # If we got here without error, terminal handled it
        # Erase the test character
        _sys.stdout.write('\b \b')
        _sys.stdout.flush()
        return True
    except Exception:
        pass

    # Legacy: Windows code page 65001 = UTF-8
    try:
        import ctypes
        return ctypes.windll.kernel32.GetConsoleOutputCP() == 65001
    except Exception:
        return False


SUPPORT_UNICODE = _supports_unicode()
COLOR_ENABLED = _os.environ.get('TERM_COLOR', '').lower() not in ('off', 'no', '0', 'false')
# NO_COLOR spec: https://no-color.org/
if _os.environ.get('NO_COLOR'):
    COLOR_ENABLED = False


# ═══ Base ANSI Codes ═══

class _Code:
    """ANSI escape code constants. Use Style class for semantic access."""
    RST = '\033[0m'
    BLD = '\033[1m'
    DIM = '\033[2m'
    ITL = '\033[3m'
    UND = '\033[4m'
    BLK = '\033[30m'
    RED = '\033[31m'
    GRN = '\033[32m'
    YLW = '\033[33m'
    BLU = '\033[34m'
    MAG = '\033[35m'
    CYN = '\033[36m'
    WHT = '\033[37m'
    # Bright
    BBLK = '\033[90m'
    BRED = '\033[91m'
    BGRN = '\033[92m'
    BYLW = '\033[93m'
    BBLU = '\033[94m'
    BMAG = '\033[95m'
    BCYN = '\033[96m'
    BWHT = '\033[97m'
    # Backgrounds
    BGRED = '\033[41m'
    BGYLW = '\033[43m'
    BGGRN = '\033[42m'
    BGCYN = '\033[46m'
    BGMAG = '\033[45m'


# ═══ Color & Style Access ═══

if COLOR_ENABLED:
    class _C:
        RST = _Code.RST
        BLD = _Code.BLD
        DIM = _Code.DIM
        ITL = _Code.ITL
        UND = _Code.UND
        RED = _Code.RED
        GRN = _Code.GRN
        YLW = _Code.YLW
        BLU = _Code.BLU
        MAG = _Code.MAG
        CYN = _Code.CYN
        WHT = _Code.WHT
        BBLK = _Code.BBLK
        BRED = _Code.BRED
        BGRN = _Code.BGRN
        BYLW = _Code.BYLW
        BBLU = _Code.BBLU
        BMAG = _Code.BMAG
        BCYN = _Code.BCYN
        BWHT = _Code.BWHT
        BGRED = _Code.BGRED
        BGYLW = _Code.BGYLW
        BGGRN = _Code.BGGRN
        BGCYN = _Code.BGCYN
        BGMAG = _Code.BGMAG
else:
    class _C:
        RST = ''
        BLD = ''
        DIM = ''
        ITL = ''
        UND = ''
        RED = ''
        GRN = ''
        YLW = ''
        BLU = ''
        MAG = ''
        CYN = ''
        WHT = ''
        BBLK = ''
        BRED = ''
        BGRN = ''
        BYLW = ''
        BBLU = ''
        BMAG = ''
        BCYN = ''
        BWHT = ''
        BGRED = ''
        BGYLW = ''
        BGGRN = ''
        BGCYN = ''
        BGMAG = ''


# ═══ Box Drawing Characters ═══

if SUPPORT_UNICODE:
    # Unicode box drawing (modern terminals)
    _BOX = {
        'h': '─',   # horizontal
        'v': '│',   # vertical
        'tl': '┌',  # top-left
        'tr': '┐',  # top-right
        'bl': '└',  # bottom-left
        'br': '┘',  # bottom-right
        't': '┬',   # T-down
        'b': '┴',   # T-up
        'l': '├',   # T-right
        'r': '┤',   # T-left
        'x': '┼',   # cross
        'dh': '╌',  # dashed horizontal
        'dv': '╎',  # dashed vertical
        'rarr': '→',
        'darr': '↓',
        'bull': '•',
        'check': '✓',
        'cross': '✗',
        'warn': '⚠',
        'star': '★',
        'gear': '⚙',
        'spark': '✨',
        'brain': '🧠',
        'lock': '🔒',
        'key': '🔑',
        'fire': '🔥',
        'bug': '🐛',
        'rocket': '🚀',
        'shield': '🛡',
        'hourglass': '⏳',
        'pulse': '📶',
        'link': '🔗',
        'target': '🎯',
        'hammer': '🔨',
        'wrench': '🔧',
        'magnify': '🔍',
        'clipboard': '📋',
        'alert': '⚠',
        'dots': '…',
        'pipe': '│',
    }
else:
    # ASCII fallback (legacy CMD)
    _BOX = {
        'h': '-',
        'v': '|',
        'tl': '+', 'tr': '+', 'bl': '+', 'br': '+',
        't': '+', 'b': '+', 'l': '+', 'r': '+', 'x': '+',
        'dh': '-', 'dv': ':',
        'rarr': '->', 'darr': 'v', 'bull': '*',
        'check': 'v', 'cross': 'x', 'warn': '!', 'star': '*',
        'gear': '(*)', 'spark': '', 'brain': '',
        'lock': '', 'key': '', 'fire': '', 'bug': '',
        'rocket': '', 'shield': '', 'hourglass': '', 'pulse': '',
        'link': '', 'target': '', 'hammer': '', 'wrench': '',
        'magnify': '', 'clipboard': '', 'alert': '!',
        'dots': '...', 'pipe': '|',
    }


# ═══ Public API ═══

class Style:
    """语义化样式方法。返回带 ANSI 码的字符串。"""

    @staticmethod
    def bold(s: str) -> str:
        return f"{_C.BLD}{s}{_C.RST}"

    @staticmethod
    def dim(s: str) -> str:
        return f"{_C.DIM}{s}{_C.RST}"

    @staticmethod
    def italic(s: str) -> str:
        return f"{_C.ITL}{s}{_C.RST}"

    @staticmethod
    def underline(s: str) -> str:
        return f"{_C.UND}{s}{_C.RST}"

    # ── Semantic Colors ──

    @staticmethod
    def success(s: str) -> str:
        """成功 / OK / 通过"""
        return f"{_C.GRN}{s}{_C.RST}"

    @staticmethod
    def warn(s: str) -> str:
        """警告"""
        return f"{_C.YLW}{s}{_C.RST}"

    @staticmethod
    def error(s: str) -> str:
        """错误 / 失败"""
        return f"{_C.RED}{s}{_C.RST}"

    @staticmethod
    def info(s: str) -> str:
        """信息 / 中性提示"""
        return f"{_C.CYN}{s}{_C.RST}"

    @staticmethod
    def highlight(s: str) -> str:
        """高亮 / 强调"""
        return f"{_C.BLD}{_C.CYN}{s}{_C.RST}"

    @staticmethod
    def muted(s: str) -> str:
        """弱化 / 次要信息"""
        return f"{_C.BBLK}{s}{_C.RST}"

    @staticmethod
    def code(s: str) -> str:
        """代码 / 文件名"""
        return f"{_C.BBLU}{s}{_C.RST}"

    @staticmethod
    def path(s: str) -> str:
        """文件路径"""
        return f"{_C.BCYN}{s}{_C.RST}"

    @staticmethod
    def number(s: str) -> str:
        """数字 / 计数"""
        return f"{_C.MAG}{s}{_C.RST}"

    @staticmethod
    def label(s: str) -> str:
        """标签 / 键名"""
        return f"{_C.BBLK}{s}{_C.RST}"

    @staticmethod
    def critical(s: str) -> str:
        """严重 / P0 级别"""
        return f"{_C.BG}{_C.RED}{_C.BLD} {s} {_C.RST}"

    @staticmethod
    def branch(s: str) -> str:
        """Git 分支名"""
        return f"{_C.MAG}{s}{_C.RST}"

    @staticmethod
    def model(s: str) -> str:
        """模型名称"""
        return f"{_C.BYLW}{s}{_C.RST}"

    @staticmethod
    def tool_name(s: str) -> str:
        """工具名称"""
        return f"{_C.CYN}{s}{_C.RST}"

    @staticmethod
    def timestamp(s: str) -> str:
        """时间戳"""
        return f"{_C.DIM}{s}{_C.RST}"

    # ── Semantic Status ──

    @staticmethod
    def ok() -> str:
        return f"{_C.GRN}{_BOX['check']}{_C.RST}"

    @staticmethod
    def fail() -> str:
        return f"{_C.RED}{_BOX['cross']}{_C.RST}"

    @staticmethod
    def pending() -> str:
        return f"{_C.YLW}{_BOX['hourglass']}{_C.RST}"

    # ── Headers & Sections ──

    @staticmethod
    def header(text: str, width: int = 52) -> str:
        """Section header: ═══ Title ═══"""
        bar = _BOX['h'] * max(4, width - len(text) - 4)
        return f"\n{_C.CYN}{_BOX['h']*3} {_C.BLD}{text}{_C.RST}{_C.CYN} {bar}{_C.RST}"

    @staticmethod
    def subheader(text: str) -> str:
        """Sub-section: ── Title ──"""
        return f"\n{_C.DIM}{_BOX['h']*2} {text} {_BOX['h']*2}{_C.RST}"

    @staticmethod
    def rule(width: int = 52) -> str:
        """Horizontal rule."""
        return f"{_C.DIM}{_BOX['h'] * width}{_C.RST}"

    # ── Prefixes ──

    @staticmethod
    def bullet(text: str = "") -> str:
        """• item"""
        return f"{_C.DIM}{_BOX['bull']}{_C.RST} {text}"

    @staticmethod
    def arrow(text: str = "") -> str:
        """→ text"""
        return f"{_C.MAG}{_BOX['rarr']}{_C.RST} {text}"

    @staticmethod
    def pipe() -> str:
        """│ (vertical connector)"""
        return f"{_C.DIM}{_BOX['v']}{_C.RST}"

    # ── Status Lines ──

    @staticmethod
    def status_line(icon_char: str, label: str, status: str, detail: str = "") -> str:
        """Formatted status line:  icon  label  status  detail"""
        parts = [f"  {icon_char}  {Style.bold(label):<24} {status}"]
        if detail:
            parts.append(f"  {Style.muted(detail)}")
        return ''.join(parts)


# ═══ Symbol Helpers ═══

def icon(name: str) -> str:
    """Get a display-safe icon character."""
    return _BOX.get(name, '')

icons = _BOX  # direct dict access for bulk use


# ═══ Box Drawing ═══

class Box:
    """绘制方框 / 面板。"""

    @staticmethod
    def top(label: str = "", width: int = 52) -> str:
        """┌─ label ───────────────────────────────┐"""
        if label:
            left = f"{_BOX['tl']}{_BOX['h']} {label} {_BOX['h']}"
            remaining = width - len(label) - 5
        else:
            left = _BOX['tl']
            remaining = width - 1
        bar = _BOX['h'] * max(0, remaining)
        return f"{_C.DIM}{left}{bar}{_BOX['tr']}{_C.RST}"

    @staticmethod
    def bottom(width: int = 52) -> str:
        """└──────────────────────────────────────┘"""
        return f"{_C.DIM}{_BOX['bl']}{_BOX['h'] * max(0, width)}{_BOX['br']}{_C.RST}"

    @staticmethod
    def row(*cols: str, widths: list[int] = None, align: str = '') -> str:
        """│ col1  │ col2  │ col3 │"""
        pipe = f"{_C.DIM}{_BOX['v']}{_C.RST}"
        parts = [pipe]
        if widths:
            for i, col in enumerate(cols):
                w = widths[i] if i < len(widths) else 12
                parts.append(f" {str(col)[:w]:<{w}} {pipe}")
        else:
            for col in cols:
                parts.append(f" {col} {pipe}")
        return ''.join(parts)

    @staticmethod
    def card(title: str, lines: list[str], width: int = 52) -> str:
        """Draw a titled card with content lines."""
        out = [Box.top(title, width)]
        for line in lines:
            out.append(f"{_C.DIM}{_BOX['v']}{_C.RST} {line:<{width-2}} {_C.DIM}{_BOX['v']}{_C.RST}")
        out.append(Box.bottom(width))
        return '\n'.join(out)


# ═══ Table ═══

class Table:
    """格式化表格输出。"""

    @staticmethod
    def header(*cols: str) -> str:
        """表格头行 (bold)"""
        return '  '.join(f"{_C.BLD}{c}{_C.RST}" for c in cols)

    @staticmethod
    def row(*cols: str) -> str:
        """表格数据行"""
        return '  '.join(cols)

    @staticmethod
    def separator(width: int = 52) -> str:
        return f"{_C.DIM}{_BOX['h'] * width}{_C.RST}"


# ═══ Spinner ═══

class Spinner:
    """简易旋转指示器。用于长时间操作。"""

    _FRAMES = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']
    _ASCII = ['|', '/', '-', '\\']

    def __init__(self, text: str = ""):
        self.text = text
        self._idx = 0
        self._running = False
        self._thread: _threading.Thread = None
        self._use_unicode = SUPPORT_UNICODE

    def _spin(self):
        frames = self._FRAMES if self._use_unicode else self._ASCII
        while self._running:
            frame = frames[self._idx % len(frames)]
            _sys.stdout.write(f"\r{_C.CYN}{frame}{_C.RST} {self.text}")
            _sys.stdout.flush()
            self._idx += 1
            _time.sleep(0.08)

    def start(self):
        self._running = True
        self._thread = _threading.Thread(target=self._spin, daemon=True)
        self._thread.start()

    def stop(self, final: str = ""):
        self._running = False
        if self._thread:
            self._thread.join(timeout=0.3)
        if final:
            _sys.stdout.write(f"\r{final}\n")
        else:
            _sys.stdout.write('\r' + ' ' * (len(self.text) + 4) + '\r')
        _sys.stdout.flush()


# ═══ Progressive Display ═══

def write(s: str):
    """Write to stdout and flush immediately (for streaming feedback)."""
    _sys.stdout.write(s)
    _sys.stdout.flush()

def writeln(s: str = ""):
    """Write line + newline + flush."""
    _sys.stdout.write(s + '\n')
    _sys.stdout.flush()


# ═══ Quick Test ═══

if __name__ == '__main__':
    print(Style.header("Terminal Style Demo"))
    print(Style.bold("Bold text"))
    print(Style.dim("Dim text"))
    print(Style.success("Success!"))
    print(Style.warn("Warning"))
    print(Style.error("Error"))
    print(Style.info("Info"))
    print(Style.muted("Subtle"))
    print(Style.code("filename.py"))
    print(Style.path("C:/path/to/file"))
    print(Style.number("42"))
    print(f"  {Style.ok()} Task done")
    print(f"  {Style.fail()} Build failed")
    print(f"  {Style.pending()} In progress")

    print(Style.subheader("Box Demo"))
    print(Box.card("Test Card", [
        f"{Style.bold('Key')}  {Style.muted('value')}",
        f"{Style.success('OK')}  All checks passed",
        "",
        f"{Style.warn('!')}  1 warning found",
    ]))

    print(Style.subheader("Status Table"))
    print(Table.header("Check", "Status", "Time"))
    print(Table.separator(42))
    print(Table.row(f"{Style.ok()} Syntax", Style.success("PASS"), "1.2s"))
    print(Table.row(f"{Style.ok()} Tests", Style.success("67/67"), "5.3s"))
    print(Table.row(f"{Style.fail()} Lint", Style.error("3 issues"), "0.8s"))

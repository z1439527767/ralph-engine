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
  from src.engine.terminal_style import (
      Style, Box, Spinner, Table, Tree, Progress, icon, write, writeln,
  )
  print(f"{Style.header('Title')}")
  print(f"{Style.dim('hint')}")
  # OSC 8 超链接
  print(f"打开文件: {Style.link('file:///C:/path/to/file.py', 'file.py')}")
  # 进度条
  p = Progress()
  tid = p.add_task("Processing...", total=100)
  p.update(tid, advance=50); p.render()
  # 树形结构
  t = Tree("src/")
  t.add("engine/core.py").add("main()").add("repl()")
  print(t)
"""

import os as _os
import shutil as _shutil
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
    REV = '\033[7m'   # reverse/invert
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
        REV = _Code.REV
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
        BLK = _Code.BLK
        BG = ''  # transparent "background" sentinel
else:
    class _C:  # type: ignore[no-redef]
        RST = ''
        BLD = ''
        DIM = ''
        ITL = ''
        UND = ''
        REV = ''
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
        BLK = ''
        BG = ''


# ═══ Box Drawing Characters ═══

_BOX_SINGLE = {
    'h': '─', 'v': '│',
    'tl': '┌', 'tr': '┐', 'bl': '└', 'br': '┘',
    't': '┬', 'b': '┴', 'l': '├', 'r': '┤', 'x': '┼',
    'dh': '╌', 'dv': '╎',
}

_BOX_DOUBLE = {
    'h': '═', 'v': '║',
    'tl': '╔', 'tr': '╗', 'bl': '╚', 'br': '╝',
    't': '╦', 'b': '╩', 'l': '╠', 'r': '╣', 'x': '╬',
    'dh': '╌', 'dv': '╎',
}

_BOX_HEAVY = {
    'h': '━', 'v': '┃',
    'tl': '┏', 'tr': '┓', 'bl': '┗', 'br': '┛',
    't': '┳', 'b': '┻', 'l': '┣', 'r': '┫', 'x': '╋',
    'dh': '╌', 'dv': '╎',
}

_BOX_ROUNDED = {
    'h': '─', 'v': '│',
    'tl': '╭', 'tr': '╮', 'bl': '╰', 'br': '╯',
    't': '┬', 'b': '┴', 'l': '├', 'r': '┤', 'x': '┼',
    'dh': '╌', 'dv': '╎',
}

_BOX_ASCII = {
    'h': '-', 'v': '|',
    'tl': '+', 'tr': '+', 'bl': '+', 'br': '+',
    't': '+', 'b': '+', 'l': '+', 'r': '+', 'x': '+',
    'dh': '-', 'dv': ':',
}

# Tree drawing characters
_TREE_UNICODE = {
    'v': '│',    # vertical continuation
    'b': '├── ', # branch
    'e': '└── ', # end (last child)
    's': '    ', # spacer (no continuation)
    'c': '│   ', # continuation spacer
}

_TREE_ASCII = {
    'v': '|',
    'b': '|-- ',
    'e': '`-- ',
    's': '    ',
    'c': '|   ',
}

_TREE = _TREE_UNICODE if SUPPORT_UNICODE else _TREE_ASCII

# ── Border style lookup ──

def _get_border(style: str = "single") -> dict:
    """Get box-drawing character set by style name."""
    if not SUPPORT_UNICODE:
        return _BOX_ASCII
    return {
        "single": _BOX_SINGLE,
        "double": _BOX_DOUBLE,
        "heavy": _BOX_HEAVY,
        "rounded": _BOX_ROUNDED,
        "ascii": _BOX_ASCII,
    }.get(style, _BOX_SINGLE)


if SUPPORT_UNICODE:
    # Primary set: single-line (default)
    _BOX = dict(_BOX_SINGLE)
    # Symbols / icons
    _BOX.update({
        'rarr': '→',
        'darr': '↓',
        'uarr': '↑',
        'larr': '←',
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
        # Progress bar characters
        'bar_full': '█',
        'bar_partial': '▓',
        'bar_half': '▒',
        'bar_light': '░',
        'bar_empty': ' ',
    })
    # Merge all border sets for icon access (double/heavy/rounded not in _BOX)
    _BOX_ALL = {}
    _BOX_ALL.update(_BOX_SINGLE)
    _BOX_ALL.update(_BOX_DOUBLE)
    _BOX_ALL.update(_BOX_HEAVY)
    _BOX_ALL.update(_BOX_ROUNDED)
else:
    _BOX = {
        'h': '-', 'v': '|',
        'tl': '+', 'tr': '+', 'bl': '+', 'br': '+',
        't': '+', 'b': '+', 'l': '+', 'r': '+', 'x': '+',
        'dh': '-', 'dv': ':',
        'rarr': '->', 'darr': 'v', 'uarr': '^', 'larr': '<-',
        'bull': '*',
        'check': 'v', 'cross': 'x', 'warn': '!', 'star': '*',
        'gear': '(*)', 'spark': '', 'brain': '',
        'lock': '', 'key': '', 'fire': '', 'bug': '',
        'rocket': '', 'shield': '', 'hourglass': '', 'pulse': '',
        'link': '', 'target': '', 'hammer': '', 'wrench': '',
        'magnify': '', 'clipboard': '', 'alert': '!',
        'dots': '...', 'pipe': '|',
        'bar_full': '#', 'bar_partial': '#', 'bar_half': '=',
        'bar_light': '-', 'bar_empty': ' ',
    }
    _BOX_ALL = dict(_BOX)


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

    @staticmethod
    def reverse(s: str) -> str:
        """反色/高对比度文字（白色背景深色字）"""
        return f"{_C.REV}{s}{_C.RST}"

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
        return f"{_C.BGRED}{_C.BLD} {s} {_C.RST}"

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
    def rule(
        width: int | None = None,
        style: str = "single",
        title: str = "",
    ) -> str:
        """Horizontal rule with style variants.

        Args:
            width: Total width (None = auto-detect terminal width).
            style: "single" (─), "double" (═), "heavy" (━), "dotted" (╌).
            title: Optional centered title text.

        Examples:
            Style.rule(style="double")
            Style.rule(title="Section 1", style="heavy")
            Style.rule()  # auto-width single line
        """
        if width is None:
            try:
                width = _shutil.get_terminal_size().columns
            except Exception:
                width = 80

        box = _get_border(style)
        h_char = box.get('h', _BOX['h'])

        if title:
            # Centered title: ──── Title ────
            t = f" {title} "
            side_len = max(2, (width - len(t)) // 2)
            left = h_char * side_len
            right = h_char * (width - side_len - len(t))
            return f"{_C.DIM}{left}{_C.RST}{_C.BLD}{t}{_C.RST}{_C.DIM}{right}{_C.RST}"
        else:
            return f"{_C.DIM}{h_char * max(1, width)}{_C.RST}"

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

    # ── OSC 8 Hyperlinks ──

    @staticmethod
    def link(url: str, text: str = "") -> str:
        """Create a clickable hyperlink (OSC 8 escape sequence).

        Supported by: Windows Terminal, iTerm2, VSCode terminal, Kitty, WezTerm, etc.
        Falls back gracefully to styled text on unsupported terminals.

        Args:
            url: Full URL (file://, https://, etc.)
            text: Display text (defaults to url).

        Returns:
            ANSI-wrapped hyperlink or fallback styled text.

        Example:
            Style.link("https://github.com", "GitHub")
            Style.link("file:///C:/path/to/file.py", "file.py")
        """
        if not text:
            text = url
        # OSC 8: ESC ] 8 ; ; URL ST text ESC ] 8 ; ; ST
        osc8 = f"\033]8;;{url}\033\\{_C.UND}{text}{_C.RST}\033]8;;\033\\"
        return osc8

    # ── Status Lines ──

    @staticmethod
    def status_line(
        icon_char: str, label: str, status: str, detail: str = ""
    ) -> str:
        """Formatted status line:  icon  label  status  detail"""
        parts = [f"  {icon_char}  {Style.bold(label):<24} {status}"]
        if detail:
            parts.append(f"  {Style.muted(detail)}")
        return ''.join(parts)

    # ── RGB Color (24-bit) ──

    @staticmethod
    def rgb(text: str, r: int, g: int, b: int, background: bool = False) -> str:
        """24-bit true color text (works in modern terminals).

        Args:
            text: The text to color.
            r, g, b: Color components (0-255).
            background: If True, apply to background instead of foreground.
        """
        if not COLOR_ENABLED:
            return text
        mode = 48 if background else 38
        return f"\033[{mode};2;{r};{g};{b}m{text}{_C.RST}"

    @staticmethod
    def hex(text: str, hex_color: str, background: bool = False) -> str:
        """Color text using a hex color string.

        Args:
            text: The text to color.
            hex_color: e.g. '#ff8800' or 'ff8800'.
        """
        h = hex_color.lstrip('#')
        if len(h) == 3:
            h = ''.join(c * 2 for c in h)
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return Style.rgb(text, r, g, b, background)


# ═══ Symbol Helpers ═══

def icon(name: str) -> str:
    """Get a display-safe icon character."""
    return _BOX.get(name, '')

icons = _BOX  # direct dict access for bulk use


# ═══ Box Drawing ═══

class Box:
    """绘制方框 / 面板，支持多种边框风格。"""

    # Available border styles
    BORDER_STYLES = ("single", "double", "heavy", "rounded", "ascii")

    @staticmethod
    def top(
        label: str = "",
        width: int = 52,
        border_style: str = "single",
    ) -> str:
        """┌─ label ───────────────────────────────┐

        Args:
            label: Optional title text in the top border.
            width: Total box width.
            border_style: "single", "double", "heavy", "rounded", "ascii".
        """
        box = _get_border(border_style)
        h = box['h']
        if label:
            left = f"{box['tl']}{h} {label} {h}"
            remaining = width - len(label) - 5
        else:
            left = box['tl']
            remaining = width - 1
        bar = h * max(0, remaining)
        return f"{_C.DIM}{left}{bar}{box['tr']}{_C.RST}"

    @staticmethod
    def bottom(
        width: int = 52,
        border_style: str = "single",
    ) -> str:
        """└──────────────────────────────────────┘"""
        box = _get_border(border_style)
        return f"{_C.DIM}{box['bl']}{box['h'] * max(0, width)}{box['br']}{_C.RST}"

    @staticmethod
    def row(
        *cols: str,
        widths: list[int] | None = None,
        border_style: str = "single",
    ) -> str:
        """│ col1  │ col2  │ col3 │"""
        box = _get_border(border_style)
        pipe = f"{_C.DIM}{box['v']}{_C.RST}"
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
    def card(
        title: str,
        lines: list[str],
        width: int = 52,
        border_style: str = "single",
    ) -> str:
        """Draw a titled card with content lines.

        Args:
            title: Card title (in top border).
            lines: Content lines (strings).
            width: Total width of the card.
            border_style: "single" (default), "double", "heavy", "rounded", "ascii".

        Example:
            print(Box.card("Status", [
                "✓ Build:   OK",
                "✓ Tests:   67/67",
                "✗ Lint:    3 issues",
            ], border_style="rounded"))
        """
        box = _get_border(border_style)
        v = box['v']
        out = [Box.top(title, width, border_style)]
        for line in lines:
            # Pad or truncate to fit inside borders
            content = line[:width - 2] if len(line) > width - 2 else line
            padding = width - 2 - len(content)
            out.append(
                f"{_C.DIM}{v}{_C.RST} {content}{' ' * max(0, padding)} "
                f"{_C.DIM}{v}{_C.RST}"
            )
        out.append(Box.bottom(width, border_style))
        return '\n'.join(out)


# ═══ Table ═══

class Table:
    """格式化表格输出 — 支持列配置、对齐、排序指示符。

    Usage:
        t = Table()
        t.add_column("File", width=24)
        t.add_column("Status", align="center")
        t.add_column("Size", justify="right")
        t.add_row("core.py", "OK", "12K")
        t.add_row("brain.py", "WARN", "45K")
        print(t.render())
    """

    def __init__(self, title: str = ""):
        self.title = title
        self._columns: list[dict] = []  # {name, width, align, min_width, max_width, sortable}
        self._rows: list[list[str]] = []
        self._sort_col: int | None = None
        self._sort_asc: bool = True

    def add_column(
        self,
        name: str,
        *,
        width: int | None = None,
        min_width: int = 4,
        max_width: int | None = None,
        align: str = "left",
    ) -> None:
        """Add a column definition.

        Args:
            name: Column header text.
            width: Fixed width. Auto-calculated if None.
            min_width: Minimum column width.
            max_width: Maximum column width.
            align: "left", "center", or "right".
        """
        self._columns.append({
            "name": name,
            "width": width,
            "min_width": min_width,
            "max_width": max_width,
            "align": align,
        })

    def add_row(self, *cells: str) -> None:
        """Add a data row."""
        self._rows.append(list(cells))

    def sort(self, col_idx: int, ascending: bool = True) -> None:
        """Sort rows by column index."""
        self._sort_col = col_idx
        self._sort_asc = ascending
        if col_idx < len(self._columns):
            self._rows.sort(
                key=lambda r: r[col_idx] if col_idx < len(r) else "",
                reverse=not ascending,
            )

    def _compute_widths(self, max_total: int = 120) -> list[int]:
        """Calculate optimal column widths."""
        n = len(self._columns)
        if n == 0:
            return []

        try:
            term_w = _shutil.get_terminal_size().columns
        except Exception:
            term_w = 80
        available = min(max_total, term_w - 2)  # -2 for padding

        # Fixed widths first
        widths = []
        for col in self._columns:
            w = col.get("width")
            if w is not None:
                w = max(col.get("min_width", 4), w)
                if col.get("max_width"):
                    w = min(w, col["max_width"])
                widths.append(w)
            else:
                widths.append(-1)  # marker for auto

        # Auto-calculate remaining
        fixed_used = sum(w for w in widths if w > 0) + (n - 1) * 2  # gaps
        remaining = available - fixed_used
        auto_cols = [i for i, w in enumerate(widths) if w < 0]
        if auto_cols:
            per_col = max(4, remaining // len(auto_cols))
            for i in auto_cols:
                col = self._columns[i]
                # Check content widths
                max_cell = len(col["name"])
                for row in self._rows:
                    if i < len(row):
                        max_cell = max(max_cell, len(str(row[i])))
                w = max(per_col, max_cell + 2)
                w = max(col.get("min_width", 4), w)
                if col.get("max_width"):
                    w = min(w, col["max_width"])
                widths[i] = w

        return [max(4, w) for w in widths]

    def _align_text(self, text: str, width: int, align: str) -> str:
        """Align text within a fixed width."""
        s = str(text)
        if len(s) > width:
            s = s[:width - 1] + _BOX['dots']
        if align == "right":
            return s.rjust(width)
        elif align == "center":
            return s.center(width)
        else:
            return s.ljust(width)

    def render(self) -> str:
        """Render the full table to a string."""
        if not self._columns:
            return ""

        widths = self._compute_widths()
        n = len(self._columns)

        # Use border style
        box = _get_border("single")
        h, v = box['h'], box['v']
        lj, rj, xj = box['l'], box['r'], box['x']
        tj, bj = box['t'], box['b']

        lines = []

        # Optional separator line helper
        def _sep(left: str, mid: str, right: str) -> str:
            parts = [left]
            for i, w in enumerate(widths):
                parts.append(h * (w + 2))
                if i < n - 1:
                    parts.append(mid)
            parts.append(right)
            return f"{_C.DIM}{''.join(parts)}{_C.RST}"

        # Title
        if self.title:
            lines.append(f"\n{_C.BLD}{self.title}{_C.RST}\n")

        # Top border
        lines.append(_sep(box['tl'], tj, box['tr']))

        # Header row
        header_parts = [f"{_C.DIM}{v}{_C.RST}"]
        for i, col in enumerate(self._columns):
            name = col["name"]
            # Add sort indicator
            if self._sort_col == i:
                arrow = _BOX['uarr'] if self._sort_asc else _BOX['darr']
                name = f"{name}{arrow}"
            header_parts.append(
                f" {_C.BLD}{self._align_text(name, widths[i], 'left')}{_C.RST} "
            )
            header_parts.append(f"{_C.DIM}{v}{_C.RST}")
        lines.append(''.join(header_parts))

        # Header separator
        lines.append(_sep(lj, xj, rj))

        # Data rows
        for row in self._rows:
            row_parts = [f"{_C.DIM}{v}{_C.RST}"]
            for i, cell in enumerate(row):
                if i >= n:
                    break
                align = self._columns[i]["align"] if i < n else "left"
                row_parts.append(
                    f" {self._align_text(cell, widths[i], align)} "
                )
                row_parts.append(f"{_C.DIM}{v}{_C.RST}")
            # Fill missing columns
            for i in range(len(row), n):
                row_parts.append(f" {'':<{widths[i]}} ")
                row_parts.append(f"{_C.DIM}{v}{_C.RST}")
            lines.append(''.join(row_parts))

        # Bottom border
        lines.append(_sep(box['bl'], bj, box['br']))

        return '\n'.join(lines)

    # ── Static convenience methods (backward compatible) ──

    @staticmethod
    def header(*cols: str) -> str:
        """表格头行 (bold) — 快速单行表头"""
        return '  '.join(f"{_C.BLD}{c}{_C.RST}" for c in cols)

    @staticmethod
    def row(*cols: str) -> str:
        """表格数据行 — 快速单行"""
        return '  '.join(cols)

    @staticmethod
    def separator(width: int = 52) -> str:
        """分隔线"""
        return Style.rule(width)


# ═══ Tree ═══

class Tree:
    """树形结构渲染。支持 Unicode 树线字符，ASCII 自动降级。

    Usage:
        t = Tree("src/")
        engine = t.add("engine/")
        engine.add("core.py")
        engine.add("terminal_style.py")  # last child
        t.add("tests/")
        print(t)
        # src/
        # ├── engine/
        # │   ├── core.py
        # │   └── terminal_style.py
        # └── tests/
    """

    def __init__(self, label: str, *, style: str = ""):
        """Create a tree node.

        Args:
            label: Node label text.
            style: Optional ANSI style for the label (e.g. "bold", "dim").
        """
        self.label = label
        self.style = style
        self.children: list["Tree"] = []

    def add(self, label: str, *, style: str = "") -> "Tree":
        """Add a child node and return it for chaining.

        Args:
            label: Child node label.
            style: Optional ANSI style.

        Returns:
            The child Tree node, for further chaining.

        Example:
            t = Tree("root")
            t.add("child1").add("grandchild")
        """
        child = Tree(label, style=style)
        self.children.append(child)
        return child

    def _render_lines(self, prefix: str = "", is_last: bool = True) -> list[str]:
        """Recursively render to a list of lines."""
        lines = []

        # Apply style to label
        label = self.label
        if self.style == "bold":
            label = f"{_C.BLD}{label}{_C.RST}"
        elif self.style == "dim":
            label = f"{_C.DIM}{label}{_C.RST}"
        elif self.style == "info":
            label = f"{_C.CYN}{label}{_C.RST}"
        elif self.style == "success":
            label = f"{_C.GRN}{label}{_C.RST}"
        elif self.style == "warn":
            label = f"{_C.YLW}{label}{_C.RST}"
        elif self.style == "error":
            label = f"{_C.RED}{label}{_C.RST}"

        # First line: this node
        if prefix:
            connector = _TREE['e'] if is_last else _TREE['b']
            lines.append(f"{_C.DIM}{prefix}{connector}{_C.RST}{label}")
        else:
            # Root node — no prefix
            lines.append(f"{_C.BLD}{label}{_C.RST}" if not self.style else label)

        # Children
        child_prefix = prefix + (_TREE['s'] if is_last else _TREE['c'])
        for i, child in enumerate(self.children):
            child_is_last = (i == len(self.children) - 1)
            lines.extend(child._render_lines(child_prefix, child_is_last))

        return lines

    def __str__(self) -> str:
        return '\n'.join(self._render_lines())

    def render(self) -> str:
        """Render the tree to a string (same as str(tree))."""
        return str(self)


# ═══ Progress Bar ═══

class Progress:
    """多任务进度条渲染器。支持描述、百分比、ETA、速度显示。

    Usage:
        p = Progress()
        tid = p.add_task("Downloading...", total=100)
        for i in range(100):
            time.sleep(0.02)
            p.update(tid, advance=1)
            p.render()
        p.finish(tid, "Download complete")

        # 或者用上下文管理器：
        with Progress.column("Processing files...") as p:
            p.update(tid, advance=10)
    """

    def __init__(self):
        self._tasks: dict[int, dict] = {}
        self._next_id = 1
        self._start_times: dict[int, float] = {}
        self._lock = _threading.Lock()

    def add_task(
        self,
        description: str = "",
        total: float = 100.0,
        *,
        completed: float = 0.0,
        visible: bool = True,
    ) -> int:
        """Register a new task and return its ID.

        Args:
            description: Task label shown next to the bar.
            total: Total units (e.g. 100 for percentage, or bytes, items).
            completed: Initial completed units.
            visible: If False, don't render this task (hidden).
        """
        tid = self._next_id
        self._next_id += 1
        self._tasks[tid] = {
            "description": description,
            "total": max(1, total),
            "completed": completed,
            "visible": visible,
            "finished": False,
        }
        self._start_times[tid] = _time.time()
        return tid

    def update(
        self,
        task_id: int,
        *,
        advance: float = 0.0,
        completed: float | None = None,
        description: str | None = None,
    ) -> None:
        """Update task progress.

        Args:
            task_id: Task ID from add_task().
            advance: Amount to increment completed by.
            completed: Set completed to an absolute value.
            description: Change the task description.
        """
        if task_id not in self._tasks:
            return
        t = self._tasks[task_id]
        if completed is not None:
            t["completed"] = completed
        else:
            t["completed"] += advance
        t["completed"] = min(t["completed"], t["total"])
        if description is not None:
            t["description"] = description

    def finish(self, task_id: int, final_message: str = "") -> None:
        """Mark task as finished. Renders a final line."""
        if task_id not in self._tasks:
            return
        t = self._tasks[task_id]
        t["finished"] = True
        t["completed"] = t["total"]
        if final_message:
            t["description"] = final_message

    def _format_time(self, secs: float) -> str:
        """Human-readable time."""
        if secs < 0.01:
            return "0s"
        if secs < 60:
            return f"{secs:.0f}s"
        if secs < 3600:
            return f"{secs//60:.0f}m{secs%60:.0f}s"
        h = secs // 3600
        m = (secs % 3600) // 60
        return f"{h:.0f}h{m:.0f}m"

    def _format_size(self, n: float) -> str:
        """Human-readable size/quantity."""
        if n < 1000:
            return f"{n:.0f}"
        if n < 1_000_000:
            return f"{n/1000:.1f}K"
        if n < 1_000_000_000:
            return f"{n/1e6:.1f}M"
        return f"{n/1e9:.1f}G"

    def _render_line(self, task_id: int, width: int) -> str:
        """Render a single progress bar line."""
        t = self._tasks[task_id]
        desc = t["description"]
        total = t["total"]
        completed = t["completed"]
        ratio = completed / total if total > 0 else 0
        pct = ratio * 100

        # ETA
        elapsed = _time.time() - self._start_times.get(task_id, _time.time())
        if ratio > 0.01:
            eta_secs = (elapsed / ratio) - elapsed
            eta_str = self._format_time(eta_secs)
        else:
            eta_str = "?"

        # Speed
        if elapsed > 0.1:
            speed = completed / elapsed
            speed_str = f"{self._format_size(speed)}/s"
        else:
            speed_str = ""

        # Bar width
        bar_total = max(10, width - len(desc) - 25)
        filled = int(bar_total * ratio)

        # Build bar
        bar = (
            f"{_C.GRN}{_BOX['bar_full'] * filled}{_C.RST}"
            f"{_C.DIM}{_BOX['bar_light'] * max(0, bar_total - filled)}{_C.RST}"
        )

        # Compose line
        left = f"  {desc:<24}"[:24]
        info = f"{pct:5.1f}%"
        if eta_str != "?" and not t["finished"]:
            info += f"  eta {eta_str}"
        if speed_str and not t["finished"]:
            info += f" {_C.DIM}{speed_str}{_C.RST}"

        return f"{left} {bar} {info}"

    def render(self) -> None:
        """Render all visible tasks to stdout (overwrites previous render).

        Uses ANSI cursor-up sequences to rewrite in place.
        Call this after each update() to show live progress.
        """
        try:
            term_w = _shutil.get_terminal_size().columns
        except Exception:
            term_w = 80

        visible = [
            tid for tid, t in self._tasks.items()
            if t.get("visible", True)
        ]

        if not visible:
            return

        with self._lock:
            # Move cursor up to previous render position
            prev_count = getattr(self, '_prev_line_count', 0)
            if prev_count > 0:
                _sys.stdout.write(f"\033[{prev_count}A")

            for tid in visible:
                line = self._render_line(tid, term_w)
                _sys.stdout.write(f"\033[K{line}\n")

            _sys.stdout.flush()
            self._prev_line_count = len(visible)

    def clear(self) -> None:
        """Remove progress bars from screen."""
        prev = getattr(self, '_prev_line_count', 0)
        if prev > 0:
            _sys.stdout.write(f"\033[{prev}A")
            for _ in range(prev):
                _sys.stdout.write("\033[K\n")
            _sys.stdout.write(f"\033[{prev}A")
            _sys.stdout.flush()
            self._prev_line_count = 0

    @staticmethod
    def column(description: str = "", total: float = 100.0):
        """Context manager for a single-task progress display.

        Usage:
            with Progress.column("Building...", total=3) as p:
                tid = p._tasks[1]  # auto-created
                p.update(1, advance=1); p.render()
        """
        # This is a simplified context manager
        # For the full version, use the class directly
        return _ProgressContext(description, total)


class _ProgressContext:
    """Internal context manager for Progress.column()."""

    def __init__(self, description: str, total: float):
        self._p = Progress()
        self._tid = self._p.add_task(description, total=total)

    def __enter__(self):
        return self._p

    def __exit__(self, *args):
        self._p.clear()


# ═══ Spinner ═══

class Spinner:
    """简易旋转指示器。用于长时间操作。"""

    _FRAMES = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']
    _ASCII = ['|', '/', '-', '\\']

    def __init__(self, text: str = ""):
        self.text = text
        self._idx = 0
        self._running = False
        self._thread: _threading.Thread | None = None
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


# ═══════════════════════════════════════════════════════════════════
# ═══ Badge — Small inline status labels ═══
# ═══════════════════════════════════════════════════════════════════

class Badge:
    """Small colored label for status/type indicators.

    Usage:
        print(Badge("PASS", variant="success"))
        print(Badge("ERR", variant="error"))
        print(Badge("WARN", variant="warn"))
        print(Badge("v2.1", variant="info"))
        print(Badge("py", variant="neutral"))
    """

    VARIANTS = {
        "success": (_C.BGRN, _C.WHT),
        "error":   (_C.BRED, _C.WHT),
        "warn":    (_C.BGYLW, _C.BLK),
        "info":    (_C.BGCYN, _C.BLK),
        "neutral": (_C.BBLK, _C.WHT),
    }

    @staticmethod
    def _render(text: str, variant: str = "neutral", *, pad: int = 1) -> str:
        bg, fg = Badge.VARIANTS.get(variant, Badge.VARIANTS["neutral"])
        inner = f" {' ' * pad}{text}{' ' * pad} "
        return f"{bg}{fg}{inner}{_C.RST}"

    @staticmethod
    def success(text: str = "OK") -> str:
        return Badge._render(text, "success")

    @staticmethod
    def error(text: str = "ERR") -> str:
        return Badge._render(text, "error")

    @staticmethod
    def warn(text: str = "WARN") -> str:
        return Badge._render(text, "warn")

    @staticmethod
    def info(text: str = "INFO") -> str:
        return Badge._render(text, "info")

    @staticmethod
    def neutral(text: str) -> str:
        return Badge._render(text, "neutral")

    def __new__(cls, text: str = "", variant: str = "neutral"):
        """Allow Badge('OK', 'success') as shorthand."""
        return Badge._render(text, variant)


# ═══════════════════════════════════════════════════════════════════
# ═══ Tag — Selectable / dismissible tags ═══
# ═══════════════════════════════════════════════════════════════════

class Tag:
    """Inline tag chip, optionally closable.

    Usage:
        print(Tag("python"))
        print(Tag("bug", closable=True))
        print(Tag("urgent", variant="error", closable=True))
        tags = Tag.group(["py", "js", "rs"], closable=True)
    """

    @staticmethod
    def _render(label: str, variant: str = "neutral", closable: bool = False) -> str:
        bg, fg = Badge.VARIANTS.get(variant, Badge.VARIANTS["neutral"])
        close = f" {_C.DIM}×{_C.RST}" if closable else ""
        return f"{bg}{fg} {label} {close}{_C.RST}"

    @staticmethod
    def group(labels: list[str], variant: str = "neutral", closable: bool = False) -> str:
        """Render a row of tags with spacing."""
        return ' '.join(Tag._render(l, variant, closable) for l in labels)

    def __new__(cls, label: str = "", variant: str = "neutral", closable: bool = False):
        return Tag._render(label, variant, closable)


# ═══════════════════════════════════════════════════════════════════
# ═══ InputField — Styled text input placeholder ═══
# ═══════════════════════════════════════════════════════════════════

class InputField:
    """Styled input field (for non-REPL UI prompts).

    Usage:
        f = InputField(placeholder="filename.py", value="core")
        print(f)
        f.cursor_at(3)
        print(f)
    """

    def __init__(
        self,
        placeholder: str = "",
        value: str = "",
        *,
        width: int = 40,
        border_style: str = "single",
    ):
        self.placeholder = placeholder
        self.value = value
        self.width = width
        self._box = _get_border(border_style)
        self._cursor = len(value)

    @property
    def cursor(self) -> int:
        return self._cursor

    def cursor_at(self, pos: int) -> None:
        """Move cursor to position (clamped)."""
        self._cursor = max(0, min(pos, len(self.value)))

    def _rendered_text(self) -> str:
        """The visible text portion: value padded with placeholder hints."""
        if self.value:
            return self.value[:self.width - 2]
        if self.placeholder:
            return f"{_C.DIM}{self.placeholder[:self.width - 2]}{_C.RST}"
        return ' ' * (self.width - 2)

    def __str__(self) -> str:
        inner_w = self.width - 2
        text = self._rendered_text()
        # Truncate or pad
        if len(text) > inner_w:
            text = text[:inner_w - 1] + _BOX['dots']
        text = text.ljust(inner_w)
        return (
            f"{_C.DIM}{self._box['tl']}{self._box['h'] * self.width}{self._box['tr']}{_C.RST}\n"
            f"{_C.DIM}{self._box['v']}{_C.RST} {text} {_C.DIM}{self._box['v']}{_C.RST}\n"
            f"{_C.DIM}{self._box['bl']}{self._box['h'] * self.width}{self._box['br']}{_C.RST}"
        )

    def render(self) -> str:
        return str(self)


# ═══════════════════════════════════════════════════════════════════
# ═══ Panel — Collapsible content box ═══
# ═══════════════════════════════════════════════════════════════════

class Panel:
    """Bordered content panel with optional collapse toggle.

    Usage:
        p = Panel("Logs", ["line 1", "line 2", "line 3"], collapsed=False)
        print(p)
        p.toggle()
        print(p)  # single-line header only
    """

    def __init__(
        self,
        title: str = "",
        lines: list[str] | None = None,
        *,
        collapsed: bool = False,
        width: int = 52,
        border_style: str = "single",
        max_lines: int = 20,
    ):
        self.title = title
        self.lines = lines or []
        self.collapsed = collapsed
        self.width = width
        self._box = _get_border(border_style)
        self.max_lines = max_lines

    def toggle(self) -> None:
        self.collapsed = not self.collapsed

    def expand(self) -> None:
        self.collapsed = False

    def collapse(self) -> None:
        self.collapsed = True

    def __str__(self) -> str:
        box = self._box
        v = box['v']
        h = box['h']
        w = max(10, self.width)
        inner_w = w - 2

        out = []

        # Top border with title + collapse indicator
        toggle_icon = _BOX['rarr'] if self.collapsed else _BOX['darr']
        title_line = f"{toggle_icon} {self.title}" if self.title else ""
        if title_line:
            left = f"{box['tl']}{h} {title_line} "
            remaining = max(0, w - len(title_line) - 5)
            bar = h * remaining
        else:
            left = box['tl']
            bar = h * (w - 1)
        out.append(f"{_C.DIM}{left}{bar}{box['tr']}{_C.RST}")

        if not self.collapsed:
            visible = self.lines[:self.max_lines]
            for line in visible:
                content = str(line)[:inner_w]
                padding = inner_w - len(content)
                out.append(
                    f"{_C.DIM}{v}{_C.RST} {content}{' ' * max(0, padding)} "
                    f"{_C.DIM}{v}{_C.RST}"
                )
            if len(self.lines) > self.max_lines:
                more = f"... {len(self.lines) - self.max_lines} more lines"
                out.append(
                    f"{_C.DIM}{v}{_C.RST} {_C.DIM}{more}{_C.RST}"
                    f"{' ' * max(0, inner_w - len(more))} "
                    f"{_C.DIM}{v}{_C.RST}"
                )
            if not self.lines:
                empty = _C.DIM + "(empty)" + _C.RST
                out.append(
                    f"{_C.DIM}{v}{_C.RST} {empty}"
                    f"{' ' * max(0, inner_w - 7)} "
                    f"{_C.DIM}{v}{_C.RST}"
                )

        # Bottom border
        out.append(f"{_C.DIM}{box['bl']}{h * w}{box['br']}{_C.RST}")
        return '\n'.join(out)

    def render(self) -> str:
        return str(self)


# ═══════════════════════════════════════════════════════════════════
# ═══ Layout — Multi-column / row layout engine ═══
# ═══════════════════════════════════════════════════════════════════

class Layout:
    """Arrange multiple renderable objects into columns or rows.

    Usage:
        left = Panel("Left", ["a", "b"])
        right = Panel("Right", ["1", "2"])
        print(Layout(left, right))

        # Vertical stacking
        print(Layout(top, bottom, direction="vertical"))
    """

    def __init__(
        self,
        *children,
        direction: str = "horizontal",
        widths: list[int] | None = None,
        gap: int = 2,
    ):
        self.children = list(children)
        self.direction = direction
        self.widths = widths
        self.gap = gap

    def _layout_horizontal(self, total_w: int) -> str:
        n = len(self.children)
        if n == 0:
            return ""

        # Compute column widths
        if self.widths and len(self.widths) == n:
            col_widths = list(self.widths)
        else:
            per_col = (total_w - (n - 1) * self.gap) // n
            col_widths = [per_col] * n

        # Render each child, split into lines
        rendered = []
        max_h = 0
        for child, cw in zip(self.children, col_widths):
            child_str = str(child)
            if hasattr(child, 'width'):
                # Resize Panel/Box to fit column
                try:
                    child.width = cw
                except Exception:
                    pass
                child_str = str(child)
            lines = child_str.split('\n')
            max_h = max(max_h, len(lines))
            # Pad/truncate each line to column width
            padded = []
            for ln in lines:
                if len(ln) > cw:
                    ln = ln[:cw - 1] + _BOX['dots']
                padded.append(ln.ljust(cw))
            rendered.append(padded)

        # Merge rows
        gap_str = ' ' * self.gap
        result = []
        for row_i in range(max_h):
            row_parts = []
            for col_i in range(n):
                if row_i < len(rendered[col_i]):
                    row_parts.append(rendered[col_i][row_i])
                else:
                    row_parts.append(' ' * col_widths[col_i])
            result.append(gap_str.join(row_parts))
        return '\n'.join(result)

    def _layout_vertical(self, total_w: int) -> str:
        sep = _C.DIM + _BOX['h'] * min(total_w, 80) + _C.RST
        parts = []
        for i, child in enumerate(self.children):
            if i > 0:
                parts.append(sep)
            parts.append(str(child))
        return '\n'.join(parts)

    def __str__(self) -> str:
        try:
            tw = _shutil.get_terminal_size().columns
        except Exception:
            tw = 80
        if self.direction == "vertical":
            return self._layout_vertical(tw)
        return self._layout_horizontal(tw)

    def render(self) -> str:
        return str(self)

    @staticmethod
    def columns(*children, widths: list[int] | None = None, gap: int = 2) -> "Layout":
        """Shorthand for horizontal layout."""
        return Layout(*children, direction="horizontal", widths=widths, gap=gap)

    @staticmethod
    def rows(*children) -> "Layout":
        """Shorthand for vertical layout."""
        return Layout(*children, direction="vertical")


# ═══════════════════════════════════════════════════════════════════
# ═══ Markdown — Lightweight MD → ANSI renderer ═══
# ═══════════════════════════════════════════════════════════════════

class Markdown:
    """Render a subset of Markdown as ANSI-styled terminal text.

    Supports: headings (# ## ###), bold (**text**), italic (*text*),
    inline code (`code`), fenced code blocks (```), unordered lists (- *),
    blockquotes (>), horizontal rules (---).

    Usage:
        md = Markdown("# Title\\n\\n- item 1\\n- item 2\\n\\n```py\\nprint(1)\\n```")
        print(md)
    """

    def __init__(self, source: str, *, width: int = 80):
        self.source = source
        self.width = width

    def _render_inline(self, text: str) -> str:
        """Apply inline styles: **bold**, *italic*, `code`."""
        # Bold **text**
        import re as _re
        text = _re.sub(r'\*\*(.+?)\*\*', lambda m: f"{_C.BLD}{m.group(1)}{_C.RST}", text)
        # Italic *text* (but not **)
        text = _re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', lambda m: f"{_C.ITL}{m.group(1)}{_C.RST}", text)
        # Inline code `text`
        text = _re.sub(r'`([^`]+)`', lambda m: f"{_C.BBLU}{m.group(1)}{_C.RST}", text)
        return text

    def _render_block(self, lines: list[str]) -> list[str]:
        """Render a block of markdown lines."""
        import re as _re
        out = []
        in_code_block = False
        code_lang = ""

        for line in lines:
            # Fenced code block
            if line.strip().startswith('```'):
                if in_code_block:
                    in_code_block = False
                    continue
                else:
                    in_code_block = True
                    code_lang = line.strip()[3:].strip()
                    out.append(f"{_C.DIM}{_BOX['h'] * 4} {code_lang or 'code'} {_BOX['h'] * 4}{_C.RST}")
                    continue

            if in_code_block:
                out.append(f"  {_C.BBLU}{line}{_C.RST}")
                continue

            stripped = line.strip()

            # Headings
            if stripped.startswith('### '):
                out.append(f"\n{_C.BLD}{self._render_inline(stripped[4:])}{_C.RST}")
            elif stripped.startswith('## '):
                out.append(f"\n{_C.BLD}{_C.UND}{self._render_inline(stripped[3:])}{_C.RST}")
            elif stripped.startswith('# '):
                out.append(f"\n{_C.BLD}{_C.CYN}{self._render_inline(stripped[2:])}{_C.RST}")
            # Horizontal rule
            elif _re.match(r'^[-*_]{3,}$', stripped):
                out.append(f"{_C.DIM}{_BOX['h'] * min(self.width, 60)}{_C.RST}")
            # Blockquote
            elif stripped.startswith('> '):
                prefix = f"{_C.DIM}{_BOX['v']}{_C.RST} "
                out.append(f"{prefix}{_C.ITL}{self._render_inline(stripped[2:])}{_C.RST}")
            # Unordered list
            elif _re.match(r'^[-*]\s', stripped):
                content = self._render_inline(_re.sub(r'^[-*]\s', '', stripped))
                out.append(f"  {_C.DIM}{_BOX['bull']}{_C.RST} {content}")
            # Ordered list
            elif _re.match(r'^\d+[.)]\s', stripped):
                num = _re.match(r'^(\d+)[.)]', stripped).group(1)
                content = self._render_inline(_re.sub(r'^\d+[.)]\s', '', stripped))
                out.append(f"  {_C.DIM}{num}.{_C.RST} {content}")
            # Empty line → blank
            elif not stripped:
                out.append("")
            # Regular paragraph
            else:
                out.append(self._render_inline(line))

        return out

    def __str__(self) -> str:
        lines = self.source.split('\n')
        return '\n'.join(self._render_block(lines))

    def render(self) -> str:
        return str(self)


# ═══════════════════════════════════════════════════════════════════
# ═══ StatusBar — Bottom status bar ═══
# ═══════════════════════════════════════════════════════════════════

class StatusBar:
    """Terminal bottom status bar with left/center/right segments.

    Usage:
        bar = StatusBar(left="NORMAL", center="core.py", right="L12 C45")
        print(bar)
    """

    def __init__(
        self,
        left: str = "",
        center: str = "",
        right: str = "",
        *,
        width: int | None = None,
        variant: str = "default",
    ):
        self.left = left
        self.center = center
        self.right = right
        self._width = width
        self.variant = variant

    @property
    def width(self) -> int:
        if self._width is not None:
            return self._width
        try:
            return _shutil.get_terminal_size().columns
        except Exception:
            return 80

    def __str__(self) -> str:
        w = self.width
        # Left: fixed at start
        left_s = f" {self.left} " if self.left else ""
        # Right: fixed at end
        right_s = f" {self.right} " if self.right else ""
        # Center: fill remaining space
        remaining = w - len(left_s) - len(right_s)
        if remaining < 4:
            center_s = self.center[:max(0, remaining)]
        else:
            # Center the text
            pad_left = (remaining - len(self.center)) // 2
            pad_right = remaining - len(self.center) - pad_left
            center_s = f"{' ' * max(0, pad_left)}{self.center}{' ' * max(0, pad_right)}"

        if self.variant == "inverse":
            return f"{_C.REV}{left_s}{center_s}{right_s}{_C.RST}"
        else:
            return f"{_C.BLD}{_C.BBLK}{left_s}{center_s}{right_s}{_C.RST}"

    def render(self) -> str:
        return str(self)


# ═══ Quick Test ═══

if __name__ == '__main__':
    print(Style.header("Terminal Style Demo"))

    # ── Basic Styles ──
    print(Style.bold("Bold text"))
    print(Style.dim("Dim text"))
    print(Style.italic("Italic text"))
    print(Style.underline("Underline text"))
    print(Style.reverse("Reversed text"))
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

    # ── RGB Colors ──
    print(Style.subheader("RGB Colors"))
    print(f"  {Style.rgb('Orange text', 255, 136, 0)}")
    print(f"  {Style.hex('Purple via hex', '#9966ff')}")

    # ── OSC 8 Link ──
    print(Style.subheader("Hyperlinks (OSC 8)"))
    print(f"  Open: {Style.link('https://github.com/Textualize/rich', 'Rich on GitHub')}")
    file_link = Style.link(
        'file:///C:/Users/z1439/OneDrive/Desktop/引擎/src/engine/core.py',
        'core.py',
    )
    print(f"  File: {file_link}")

    # ── Rules ──
    print(Style.subheader("Rule Variants"))
    print(Style.rule(40, style="single"))
    print(Style.rule(40, style="double"))
    print(Style.rule(40, style="heavy"))
    print(Style.rule(40, style="dotted"))
    print(Style.rule(40, title="Section 1", style="double"))
    print(Style.rule(40, title="README", style="heavy"))

    # ── Box Cards ──
    print(Style.subheader("Box Cards — Border Styles"))
    for bs in Box.BORDER_STYLES:
        print(Box.card(f" {bs} ", [
            f"{Style.bold('Key')}  {Style.muted('value')}",
            f"{Style.success('OK')}  All checks passed",
        ], width=36, border_style=bs))

    # ── Tree ──
    print(Style.subheader("Tree Rendering"))
    t = Tree("src/engine/")
    t.add("core.py")
    mod = t.add("terminal_style.py", style="bold")
    mod.add("Style class")
    mod.add("Box class")
    mod.add("Table class")
    t.add("brain.py")
    tests = t.add("tests/", style="dim")
    tests.add("test_core.py")
    tests.add("test_terminal.py")
    print(t)

    # ── Enhanced Table ──
    print(Style.subheader("Enhanced Table"))
    tbl = Table(title="Build Results")
    tbl.add_column("Check", width=16)
    tbl.add_column("Status", align="center")
    tbl.add_column("Time", align="right")
    tbl.add_row(f"{Style.ok()} Syntax", Style.success("PASS"), "1.2s")
    tbl.add_row(f"{Style.ok()} Tests", Style.success("67/67"), "5.3s")
    tbl.add_row(f"{Style.fail()} Lint", Style.error("3 issues"), "0.8s")
    tbl.sort(2, ascending=True)
    print(tbl.render())

    # ── Progress Bar Demo ──
    print(Style.subheader("Progress Bar"))
    p = Progress()
    tid = p.add_task("Loading modules...", total=100)
    for i in range(0, 101, 25):
        p.update(tid, completed=i)
        p.render()
        if i < 100:
            _time.sleep(0.15)
    p.finish(tid, f"Done! {Style.ok()}")
    p.render()
    print()  # extra newline

    # Multi-task progress
    print(Style.subheader("Multi-Task Progress"))
    mp = Progress()
    t1 = mp.add_task("Downloading assets...", total=100)
    t2 = mp.add_task("Compiling shaders...", total=50)
    t3 = mp.add_task("Indexing files...", total=200)
    for step in range(0, 101, 20):
        mp.update(t1, completed=step)
        mp.update(t2, completed=min(50, step * 0.5))
        mp.update(t3, completed=min(200, step * 2))
        mp.render()
        if step < 100:
            _time.sleep(0.1)
    mp.finish(t1, f"Assets {Style.ok()}")
    mp.finish(t2, f"Shaders {Style.ok()}")
    mp.finish(t3, f"Index {Style.ok()}")
    mp.render()
    print()

    # ── Backward Compat Table ──
    print(Style.subheader("Static Table (backward compat)"))
    print(Table.header("Check", "Status", "Time"))
    print(Table.separator(42))
    print(Table.row(f"{Style.ok()} Syntax", Style.success("PASS"), "1.2s"))
    print(Table.row(f"{Style.ok()} Tests", Style.success("67/67"), "5.3s"))
    print(Table.row(f"{Style.fail()} Lint", Style.error("3 issues"), "0.8s"))

    print()
    print(Style.dim("— All terminal_style features verified —"))

    # ── New Components ──
    print(Style.header("New Components"))

    # Badge
    print(Style.subheader("Badge"))
    print(f"  {Badge('PASS', 'success')}  {Badge('ERR', 'error')}  "
          f"{Badge('WARN', 'warn')}  {Badge('v2.1', 'info')}  {Badge('py', 'neutral')}")
    print(f"  {Badge.success()} {Badge.error()} {Badge.warn()} {Badge.info()}")

    # Tag
    print(Style.subheader("Tag"))
    print(f"  {Tag('python')}  {Tag('bug', variant='error', closable=True)}  "
          f"{Tag('urgent', variant='warn', closable=True)}")
    print(f"  {Tag.group(['py', 'js', 'rs', 'go'], closable=True)}")

    # InputField
    print(Style.subheader("InputField"))
    fld = InputField(placeholder="filename.py", value="core", width=30)
    print(fld)

    # Panel
    print(Style.subheader("Panel"))
    p = Panel("System Status", [
        f"{Style.ok()} Build:   {Style.success('PASS')}",
        f"{Style.ok()} Tests:   {Style.success('67/67')}",
        f"{Style.fail()} Lint:    {Style.error('3 issues')}",
        f"{Style.pending()} Deploy:  {Style.warn('pending')}",
    ], border_style="rounded")
    print(p)
    print("  Collapsed:")
    p.collapse()
    print(p)

    # Layout
    print(Style.subheader("Layout — Columns"))
    left = Panel("Left", ["alpha", "beta", "gamma"], border_style="rounded")
    right = Panel("Right", ["1. setup", "2. build", "3. test"], border_style="rounded")
    print(Layout.columns(left, right))
    print(Style.subheader("Layout — Rows"))
    print(Layout.rows(left, right))

    # Markdown
    print(Style.subheader("Markdown"))
    md_src = (
        "# Hello World\n\n"
        "This is **bold** and *italic* and `code`.\n\n"
        "- item one\n"
        "- item two\n\n"
        "> A blockquote here\n\n"
        "```py\n"
        "def hello():\n"
        "    print('hi')\n"
        "```\n\n"
        "## Section 2\n\n"
        "1. First step\n"
        "2. Second step"
    )
    print(Markdown(md_src))

    # StatusBar
    print(Style.subheader("StatusBar"))
    print(StatusBar(left="NORMAL", center="ralph.py", right="L12 C45"))
    print(StatusBar(left="INSERT", center="config.json", right="TOP", variant="inverse"))

"""设置面板的布局与行定义——**纯几何，不 import Qt**。

为什么单独一个模块：面板要画一次、命中一次。项目里抬杆档位条的经验是
"render 里算一遍、main 里再抄一遍"，两边一旦不同步，就会出现"看着点在格子里、
实际选中的是隔壁"。这里把坐标和行定义各写一次，render 与 main 都来取，
命中与显示从此不可能对不上。

面板有两页：
  · 设置：滑杆 / 开关 / 分段按钮，鼠标点也行、键盘 ↑↓←→ 也行；
  · 键位：全部快捷键一览（键位也放在面板里，玩到一半想查不用翻 README）。

坐标一律是**设计像素**（1568×978 那套），乘屏幕缩放的事交给调用方。
"""

from __future__ import annotations

from dataclasses import dataclass

from .constants import PH, PW, TABLE_OX, TABLE_OY, WIN_W
from .settings import (
    AIM_SENS_MAX,
    AIM_SENS_MIN,
    ARROW_LEN_MAX,
    ARROW_LEN_MIN,
    CHARGE_RATE_MAX,
    CHARGE_RATE_MIN,
    CHARGE_RATE_STEP,
    POWER_CAP_MAX,
    POWER_CAP_MIN,
    VOLUME_MAX,
    VOLUME_MIN,
    Settings,
)

# ---------------- 面板几何 ----------------
PANEL_W = 680.0
PAD = 28.0           # 面板内左右留白
HEADER_H = 68.0      # 标题栏（含两个页签）
ROW_H = 44.0         # 每行高度（44 是"标签 + 说明两行字"不挤的下限）
FOOTER_H = 62.0      # 底部按钮区
PAD_BOTTOM = 6.0

CTRL_X = 300.0                 # 控件区左缘（相对面板左缘）
CTRL_W = 280.0                 # 滑杆轨道 / 分段按钮区总宽
VALUE_W = 72.0                 # 右侧数值文字宽度
TOGGLE_W, TOGGLE_H = 58.0, 24.0
SEG_H = 26.0
KNOB_R = 7.5
TRACK_H = 5.0

PANEL_X = TABLE_OX + (PW - PANEL_W) / 2.0

# 顶栏「设置」按钮。夹在中间信息块（右缘约 cx+150）与右侧比分框（左缘
# WIN_W−322）之间，正好 169px 的空档，放一个 76px 的按钮不挤。
GEAR_W, GEAR_H = 76.0, 30.0
GEAR_X = WIN_W - 22.0 - 300.0 - 26.0 - GEAR_W
GEAR_Y = 18.0

PAGE_SETTINGS, PAGE_KEYS = 0, 1
TAB_NAMES = ("选项", "键位")
TAB_W, TAB_H = 76.0, 26.0
TAB_GAP = 6.0


@dataclass(frozen=True)
class Row:
    """一行设置。kind 决定用哪种控件画、点击/按键怎么处理。"""

    kind: str            # slider / toggle / choice
    key: str             # Settings 字段名
    label: str
    hint: str = ""
    lo: float = 0.0
    hi: float = 1.0
    step: float = 0.05
    unit: str = "pct"    # 数值怎么显示：pct / sec / int
    options: tuple = ()  # choice 用


ROWS: tuple[Row, ...] = (
    Row("slider", "aim_sensitivity", "瞄准灵敏度",
        "100% = 瞄准线直接跟手，越低越稳、微调越细", AIM_SENS_MIN, AIM_SENS_MAX, 0.05),
    Row("toggle", "aim_line", "显示瞄准线",
        "画到第一颗球或库边为止；关掉只留球杆"),
    Row("toggle", "target_arrow", "目标球方向箭头",
        "进球后目标球会往哪走（已计入拨球偏角）"),
    Row("slider", "target_arrow_len", "箭头长度",
        "100% = 58px；嫌短看不清就拉长，嫌乱就缩短",
        ARROW_LEN_MIN, ARROW_LEN_MAX, 0.05),
    Row("toggle", "cue_path", "母球分离路线",
        "撞球后白球往哪走，含缩杆回拉 / 高杆跟进 / 加塞弧线"),
    Row("slider", "power_cap", "力度上限",
        "满力只打到这里，防止手滑打飞", POWER_CAP_MIN, POWER_CAP_MAX, 0.05),
    Row("slider", "charge_rate", "蓄力速度",
        "每秒涨多少力度；满力秒数 = 100 ÷ 这个数",
        CHARGE_RATE_MIN, CHARGE_RATE_MAX, CHARGE_RATE_STEP, "rate"),
    Row("slider", "volume", "音量", "撞击与落袋音效的响度",
        VOLUME_MIN, VOLUME_MAX, 0.05),
    Row("toggle", "sound", "音效", "全部音效开关（M 键同效）"),
    Row("toggle", "ai_opponent", "AI 对手", "玩家 2 由 AI 接管（Tab 同效）"),
    Row("choice", "best_of", "赛制", "先赢一半局数者胜，改档会重开整场",
        options=(1, 3, 5, 7)),
    Row("toggle", "hints", "操作提示", "屏幕底部那行快捷键提示"),
)

PANEL_H = HEADER_H + ROW_H * len(ROWS) + FOOTER_H + PAD_BOTTOM
PANEL_Y = TABLE_OY + (PH - PANEL_H) / 2.0

# 底部三个按钮：重新开始（左，主操作）/ 恢复默认 / 关闭（右）
BTN_H = 32.0
RESTART_W, RESET_W, CLOSE_W = 108.0, 108.0, 88.0
BTN_GAP = 10.0
_BTN_Y = PANEL_Y + PANEL_H - FOOTER_H + 16.0
RESTART_RECT = (PANEL_X + PAD, _BTN_Y, RESTART_W, BTN_H)
RESET_RECT = (PANEL_X + PAD + RESTART_W + BTN_GAP, _BTN_Y, RESET_W, BTN_H)
CLOSE_RECT = (PANEL_X + PANEL_W - PAD - CLOSE_W, _BTN_Y, CLOSE_W, BTN_H)

# ---------------- 键位一览 ----------------
# 只写「真的能用」的组合，main.py 里每一个都能找到对应分支。
# 两列排布，长度尽量对齐，免得一列长一列短看着歪。
KEYS: tuple[tuple[str, str], ...] = (
    ("鼠标移动", "瞄准，方向指向鼠标"),
    ("按住左键", "蓄力，松开出杆"),
    ("点 D 区", "白球落袋后点哪儿摆哪儿"),
    ("右键", "取消这一杆蓄力"),
    ("拖顶部圆盘", "调击球点（杆法）"),
    ("↑↓←→", "微调击球点（每档 0.12 R）"),
    ("0 / Backspace", "击球点复位到中杆"),
    ("Z / X", "杆尾抬高 / 放平一档"),
    ("点击档位条", "直接选抬杆档位"),
    ("H", "算一杆建议，只画不打"),
    ("A", "让 AI 替当前这一方出杆"),
    ("Tab", "让 AI 接管玩家 2"),
    ("B", "切换赛制 1/3/5/7 局"),
    ("M", "音效静音开关"),
    ("R", "重开整场"),
    ("空格 / 回车", "摆白球用默认点 / 开下一局"),
    ("S", "打开或关闭设置面板"),
    ("Esc", "面板开着就关面板，否则退出"),
)

KEY_COLS = 2
KEY_ROWS = (len(KEYS) + KEY_COLS - 1) // KEY_COLS
# 行高按可用高度摊开：键位页不跟着设置页的行数走，否则下面会空一大块
KEY_ROW_H = min(52.0, (PANEL_H - HEADER_H - FOOTER_H - 16.0) / KEY_ROWS)
KEY_TOP = PANEL_Y + HEADER_H + (PANEL_H - HEADER_H - FOOTER_H - KEY_ROW_H * KEY_ROWS) / 2.0


# ---------------- 几何查询 ----------------
def panel_rect() -> tuple[float, float, float, float]:
    return (PANEL_X, PANEL_Y, PANEL_W, PANEL_H)


def header_baseline() -> float:
    return PANEL_Y + 14.0


def row_rect(i: int) -> tuple[float, float, float, float]:
    return (PANEL_X, PANEL_Y + HEADER_H + i * ROW_H, PANEL_W, ROW_H)


def row_center_y(i: int) -> float:
    return PANEL_Y + HEADER_H + i * ROW_H + ROW_H / 2.0


def track_rect(i: int) -> tuple[float, float, float, float]:
    """滑杆轨道（两端各留一个旋钮半径，旋钮中心正好走满 CTRL_W）。"""
    y = row_center_y(i)
    return (PANEL_X + CTRL_X + KNOB_R, y - TRACK_H / 2.0,
            CTRL_W - KNOB_R * 2.0, TRACK_H)


def value_rect(i: int) -> tuple[float, float, float, float]:
    return (PANEL_X + CTRL_X + CTRL_W + 6.0, row_center_y(i) - 10.0,
            VALUE_W - 6.0, 20.0)


def toggle_rect(i: int) -> tuple[float, float, float, float]:
    y = row_center_y(i)
    return (PANEL_X + CTRL_X, y - TOGGLE_H / 2.0, TOGGLE_W, TOGGLE_H)


def segment_rects(i: int, n: int) -> list[tuple[float, float, float, float]]:
    gap = 6.0
    w = (CTRL_W - gap * (n - 1)) / n if n > 1 else CTRL_W
    y = row_center_y(i)
    return [(PANEL_X + CTRL_X + k * (w + gap), y - SEG_H / 2.0, w, SEG_H)
            for k in range(n)]


def tab_rects() -> list[tuple[float, float, float, float]]:
    """两个页签：紧跟在标题右边。"""
    y = PANEL_Y + 16.0
    x0 = PANEL_X + 118.0
    return [(x0 + k * (TAB_W + TAB_GAP), y, TAB_W, TAB_H)
            for k in range(len(TAB_NAMES))]


def key_cell_rect(col: int, row: int) -> tuple[float, float, float, float]:
    """键位页的一格。两列，列间留 28 的空档。"""
    col_w = (PANEL_W - PAD * 2 - 28.0) / KEY_COLS
    x = PANEL_X + PAD + col * (col_w + 28.0)
    y = KEY_TOP + row * KEY_ROW_H
    return (x, y, col_w, KEY_ROW_H)


def key_cell_of(idx: int) -> tuple[int, int]:
    """按列优先排：先填满左列再填右列，读起来像一列清单而不是表格。"""
    return idx // KEY_ROWS, idx % KEY_ROWS


def _inside(rect, x: float, y: float) -> bool:
    rx, ry, rw, rh = rect
    return rx <= x <= rx + rw and ry <= y <= ry + rh


def hit(x: float, y: float) -> tuple[str, str] | None:
    """面板内命中：("tab", "@0") / ("restart"|"reset"|"close", "") / ("row", key)。

    面板外返回 None——调用方据此判断"这一下要不要透传给球台"。
    """
    if not _inside(panel_rect(), x, y):
        return None
    for k, rect in enumerate(tab_rects()):
        if _inside(rect, x, y):
            return ("tab", f"@{k}")
    if _inside(RESTART_RECT, x, y):
        return ("restart", "")
    if _inside(RESET_RECT, x, y):
        return ("reset", "")
    if _inside(CLOSE_RECT, x, y):
        return ("close", "")
    for i, row in enumerate(ROWS):
        if _inside(row_rect(i), x, y):
            return ("row", row.key)
    return None


def hit_gear(x: float, y: float) -> bool:
    return _inside((GEAR_X, GEAR_Y, GEAR_W, GEAR_H), x, y)


def row_index(key: str) -> int:
    for i, row in enumerate(ROWS):
        if row.key == key:
            return i
    return -1


def row_by_key(key: str) -> Row | None:
    i = row_index(key)
    return ROWS[i] if i >= 0 else None


# ---------------- 取值 / 改值 ----------------
def value_at(row: Row, x: float) -> float:
    """把鼠标横坐标换算成滑杆数值（吸附到 step，夹在区间内）。"""
    t = (x - (PANEL_X + CTRL_X + KNOB_R)) / max(1e-6, CTRL_W - KNOB_R * 2.0)
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    v = row.lo + (row.hi - row.lo) * t
    n = round((v - row.lo) / row.step)
    return round(min(row.hi, max(row.lo, row.lo + n * row.step)), 6)


def knob_x(row: Row, v: float) -> float:
    t = (v - row.lo) / (row.hi - row.lo) if row.hi > row.lo else 0.0
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return PANEL_X + CTRL_X + KNOB_R + (CTRL_W - KNOB_R * 2.0) * t


def fraction(row: Row, v) -> float:
    if row.kind == "toggle":
        return 1.0 if v else 0.0
    t = (float(v) - row.lo) / (row.hi - row.lo) if row.hi > row.lo else 0.0
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def segment_at(row: Row, x: float) -> int:
    """点在第几个分段按钮上（choice 用）。"""
    i = row_index(row.key)
    rects = segment_rects(i, len(row.options))
    for k, rect in enumerate(rects):
        if rect[0] <= x <= rect[0] + rect[2]:
            return k
    return len(rects) - 1 if x > rects[-1][0] else 0


def format_value(row: Row, v) -> str:
    if row.unit == "rate":
        return f"{v:.0f}%/s"
    if row.unit == "sec":
        return f"{v:.1f} s"
    if row.kind == "choice":
        return f"{int(v)} 局"
    return f"{v:.0%}"


def set_value(settings: Settings, row: Row, v) -> None:
    setattr(settings, row.key, v)
    settings.clamp()


def toggle_value(settings: Settings, row: Row) -> bool:
    v = not bool(getattr(settings, row.key))
    setattr(settings, row.key, v)
    return v


def step_value(settings: Settings, row: Row, direction: int) -> None:
    """键盘 ←→：滑杆走一格，开关直接翻，分段按钮换一档。"""
    if row.kind == "toggle":
        if direction:
            toggle_value(settings, row)
        return
    if row.kind == "choice":
        opts = row.options
        cur = getattr(settings, row.key)
        i = opts.index(cur) if cur in opts else 0
        set_value(settings, row, opts[(i + direction) % len(opts)])
        return
    cur = float(getattr(settings, row.key))
    set_value(settings, row, cur + row.step * (1 if direction >= 0 else -1))


def cycle_choice(settings: Settings, row: Row) -> None:
    """点分段按钮以外的地方：按顺序换到下一档。"""
    step_value(settings, row, +1)


def summary(settings: Settings) -> list[tuple[str, str]]:
    """给探针用：把每行当前值拍成 (标签, 读数)。"""
    out = []
    for row in ROWS:
        v = getattr(settings, row.key)
        if row.kind == "toggle":
            out.append((row.label, "开" if v else "关"))
        else:
            out.append((row.label, format_value(row, v)))
    return out

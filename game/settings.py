"""用户设置：瞄准灵敏度、力度、瞄准线开关、箭头长度、母球路线、音效、AI 与赛制。

单独一个模块的理由：
  · 物理/状态层不 import Qt，设置也不该 import —— 无头测试要能直接 `Settings()`；
  · 存档要能单独读写（JSON），文件坏了就回退默认值，绝不让游戏起不来；
  · 默认值必须**等于改动前的手感**：不带设置跑出来的每一杆，与加设置之前逐位相同。
    所以 aim_sensitivity = 1.0（直接跟随、无平滑）、power_cap = 1.0（不封顶）、
    charge_rate = 87 %/s（= 100 ÷ 1.15 s，原蓄力时长）、target_arrow_len = 1.0（58px，原长度）。

关于「瞄准线」：只留开关，不留长度。瞄准线的意义是**告诉你白球会撞到哪**，
截断在半路就变成了纯装饰——真要短，玩家宁可关掉看球杆。所以这里去掉长度，
而把「长度」给目标球箭头：箭头表达的是**趋势**，短一点更干净，也不容易被
误读成"球会停在那儿"。

蓄力同理：只留「每秒涨多少力度」，不再给「蓄满要几秒」。两者互为倒数，
同时给两个滑杆必然出现"一个说 1 秒、一个说 3 秒"的矛盾，游戏只能偷偷选一个，
玩家就会觉得设置不生效。

存档位置：`%APPDATA%\\Snooker\\settings.json`（Windows），
其他平台 `~/.config/snooker/settings.json`。存的是**偏好**不是进度，
换局、重开赛都不该丢，所以 `Game.reset()` 不碰它。
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .constants import BEST_OF_CHOICES, BEST_OF_DEFAULT, CHARGE_TIME

# ---------------- 取值范围 ----------------
# 灵敏度：1.0 = 瞄准角直接等于鼠标方向（改动前的行为）。
# 往下调是给瞄准加一阶惯性，让指针抖一下不至于把线甩偏：
#     d(aim)/dt = (目标角 − aim) / τ,   τ = AIM_TAU_MAX·(1 − k)
# 取 k = 1 时 τ = 0，退化成"瞬时对齐"，逐位等于老代码；
# 取 k = 0.2 时 τ = 0.28 s，是"能微调半度"的手感，再慢就明显拖手了。
# 用时间常数而不是"每次鼠标移动转 k 倍"，是因为后者依赖事件频率：
# 换成 1000Hz 的游戏鼠标，同一个 k 会转得快一倍。
AIM_SENS_MIN = 0.20
AIM_SENS_MAX = 1.00
AIM_TAU_MAX = 0.35          # k = AIM_SENS_MIN 时的一阶时间常数（秒）

# 力度上限：满力只打到这个比例。练球时把上限压到 60%，蓄力条一半就顶住，
# 出手速度也封在那里——不是"难度"，是"别手滑打飞"。
POWER_CAP_MIN = 0.50
POWER_CAP_MAX = 1.00

# 蓄力速度：**每秒钟涨多少力度**（%/s），不是"多久充满"。
# 二者是倒数关系（满力秒数 = 100 ÷ 速度），所以只能留一个滑杆——两个都给，
# 玩家调到互相矛盾的值时游戏就没法解释"到底听谁的"。
# 换成速度而不是时长，是因为手感上真正想调的是"轻推一下能出多少力"，
# 而"充满要几秒"在力度上限被压到 60% 时已经不等于玩家按住的时长了。
# 87 %/s 是出厂值：100 ÷ 87 ≈ 1.15 s，与加设置之前一致。
CHARGE_RATE_MIN = 25.0      # 慢：4 秒才满力
CHARGE_RATE_MAX = 200.0     # 快：0.5 秒满力
CHARGE_RATE_STEP = 1.0
CHARGE_RATE_DEFAULT = round(100.0 / CHARGE_TIME)   # 87 %/s ≈ 1.15 s 充满，单一口径

# 目标球箭头长度：按倍率给，1.0 = 原来的 58px。
# 0.6 时箭头尖只探出球沿 9px，够指个方向又不遮挡下一颗球；2.0 时探出 90px，
# 长台翻袋想看清"目标球究竟往哪条线走"时用得上。
ARROW_LEN_MIN = 0.60
ARROW_LEN_MAX = 2.00
ARROW_LEN_BASE_PX = 58.0    # 1.0 倍率对应的箭头长度（设计像素）

VOLUME_MIN, VOLUME_MAX = 0.0, 1.0


def default_path() -> Path:
    """设置文件位置。Windows 走 %APPDATA%，其馀走 XDG。"""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "Snooker" / "settings.json"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "snooker" / "settings.json"


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _snap(v: float, lo: float, hi: float, step: float) -> float:
    """夹到区间并吸到步长上——滑块读数和存档里都别留 0.7000000000000001。"""
    v = _clamp(v, lo, hi)
    n = round((v - lo) / step)
    return round(_clamp(lo + n * step, lo, hi), 6)


# 一行设置对应一个字段；顺序就是面板里从上到下的顺序（见 game/settings_ui.py）
FIELDS = (
    "aim_sensitivity", "power_cap", "charge_rate",
    "aim_line", "target_arrow", "target_arrow_len", "cue_path",
    "volume", "sound", "ai_opponent", "best_of", "hints",
)
# 老版本存档里是「蓄力时长」，读档时换算成速度（见 from_dict）
LEGACY_CHARGE_TIME = "charge_time"
BOOL_FIELDS = ("aim_line", "target_arrow", "cue_path", "sound",
               "ai_opponent", "hints")


@dataclass
class Settings:
    """全部用户可调项。任何字段越界都会被 `clamp()` 拉回来，不抛异常。"""

    aim_sensitivity: float = 1.0      # 0.2 ~ 1.0，1.0 = 直接跟随
    power_cap: float = 1.0            # 0.5 ~ 1.0，满力上限
    charge_rate: float = CHARGE_RATE_DEFAULT   # 25 ~ 200 %/s，每秒涨多少力度
    aim_line: bool = True             # 是否画瞄准线（含幽灵球）
    target_arrow: bool = True         # 目标球受力方向箭头
    target_arrow_len: float = 1.0     # 箭头长度倍率（1.0 = 58px）
    cue_path: bool = True             # 母球撞球后的预测路线
    volume: float = 0.8               # 0 ~ 1
    sound: bool = True
    ai_opponent: bool = False         # 玩家 2 由 AI 接管
    best_of: int = BEST_OF_DEFAULT
    hints: bool = True                # 底部操作提示

    def __post_init__(self) -> None:
        self.clamp()

    # ---------------- 合法性 ----------------
    def clamp(self) -> "Settings":
        self.aim_sensitivity = _snap(self.aim_sensitivity, AIM_SENS_MIN,
                                     AIM_SENS_MAX, 0.05)
        self.power_cap = _snap(self.power_cap, POWER_CAP_MIN, POWER_CAP_MAX, 0.05)
        self.charge_rate = _snap(self.charge_rate, CHARGE_RATE_MIN,
                                CHARGE_RATE_MAX, CHARGE_RATE_STEP)
        self.target_arrow_len = _snap(self.target_arrow_len, ARROW_LEN_MIN,
                                      ARROW_LEN_MAX, 0.05)
        self.volume = _snap(self.volume, VOLUME_MIN, VOLUME_MAX, 0.05)
        for k in BOOL_FIELDS:
            setattr(self, k, bool(getattr(self, k)))
        # 赛制只认预设档位，存档里被人手改成 4 局时取最近的一档
        if self.best_of not in BEST_OF_CHOICES:
            self.best_of = min(BEST_OF_CHOICES,
                               key=lambda n: abs(n - int(self.best_of)))
        self.best_of = int(self.best_of)
        return self

    # ---------------- 派生量 ----------------
    def charge_time(self) -> float:
        """从 0 打到满力（100%）要几秒。速度的倒数——只为显示和探针方便。"""
        return 100.0 / max(1e-6, self.charge_rate)

    def arrow_len_px(self) -> float:
        """目标球箭头从球心画到多远（设计像素）。"""
        return ARROW_LEN_BASE_PX * self.target_arrow_len

    # ---------------- 存档 ----------------
    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in FIELDS}

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        """只认已知字段：多出来的键直接忽略（老版本存档不至于把新版本带崩）。"""
        s = cls()
        if not isinstance(data, dict):
            return s
        for k in FIELDS:
            if k in data:
                try:
                    setattr(s, k, data[k])
                except (TypeError, ValueError):
                    pass          # 单个字段坏了就留默认值，不影响其他项
        # 老存档只有「蓄力时长」，没有速度：换算成速度，别把人家的手感改掉
        if LEGACY_CHARGE_TIME in data and "charge_rate" not in data:
            try:
                s.charge_rate = 100.0 / float(data[LEGACY_CHARGE_TIME])
            except (TypeError, ValueError, ZeroDivisionError):
                pass
        return s.clamp()

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Settings":
        """读存档。文件不存在、不是 JSON、字段类型不对——一律回默认值。"""
        p = Path(path) if path is not None else default_path()
        try:
            raw = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            return cls()
        s = cls.from_dict(raw)
        # 开关项只接受真正的 bool：JSON 里写 "false" 字符串是 True，得拦下来
        if isinstance(raw, dict):
            for k in BOOL_FIELDS:
                if k in raw and not isinstance(raw[k], bool):
                    setattr(s, k, getattr(cls(), k))
        return s

    def save(self, path: str | Path | None = None) -> bool:
        """写存档。失败（只读目录、磁盘满）返回 False，绝不让调用方炸掉。"""
        p = Path(path) if path is not None else default_path()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                         encoding="utf-8")
            return True
        except OSError:
            return False

    def copy(self) -> "Settings":
        return Settings.from_dict(self.to_dict())


def aim_gain(settings: "Settings | None") -> float:
    """取灵敏度系数；没有 settings 时返回 1.0（= 老行为）。"""
    return 1.0 if settings is None else settings.aim_sensitivity

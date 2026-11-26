"""设置项探针：把「灵敏度 / 力度 / 蓄力 / 箭头」这几个旋钮的物理含义量化出来。

跑法：
    python tools/settings_probe.py            # 读本机存档（%APPDATA%\\Snooker）
    python tools/settings_probe.py --default  # 用出厂默认值

只读，不写存档。六张表：
  1. 当前生效的设置 + 取值范围；
  2. 面板几何自检（面板/行/键位格是否都在台面内）；
  3. 旋钮的量化影响：灵敏度的阶跃响应、力度上限对应的出杆速度、蓄力速度→按住秒数、箭头长度换算；
  4. 母球分离路线：预测方向与真打一杆的差、三种杆法的路线长度。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game import settings_ui as sui  # noqa: E402
from game.core import Game  # noqa: E402
from game.physics import Ball, World  # noqa: E402
from game.constants import (  # noqa: E402
    MAX_SHOT_SPEED,
    MIN_SHOT_SPEED,
    PH,
    PW,
    SHOT_SPEED_COMP,
    TABLE_OX,
    TABLE_OY,
)
from game.settings import (  # noqa: E402
    AIM_SENS_MIN,
    AIM_TAU_MAX,
    ARROW_LEN_BASE_PX,
    ARROW_LEN_MAX,
    ARROW_LEN_MIN,
    CHARGE_RATE_MAX,
    CHARGE_RATE_MIN,
    default_path,
    Settings,
)

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def show_settings(st: Settings) -> None:
    print("[当前设置]")
    lo_hi = {
        "aim_sensitivity": f"{AIM_SENS_MIN:.0%}~100%",
        "power_cap": "50%~100%",
        "charge_rate": f"{CHARGE_RATE_MIN:.0f}~{CHARGE_RATE_MAX:.0f}%/s",
        "target_arrow_len": f"{ARROW_LEN_MIN:.0%}~{ARROW_LEN_MAX:.0%}",
        "volume": "0%~100%",
        "best_of": "1/3/5/7 局",
    }
    for label, val in sui.summary(st):
        key = next((r.key for r in sui.ROWS if r.label == label), "")
        rng = lo_hi.get(key, "开/关")
        print(f"  {label:<8} {val:>8}   （{rng}）")
    print(f"  存档位置：{default_path()}")


def show_geometry() -> None:
    print("[面板几何]")
    px, py, pw, ph = sui.panel_rect()
    check(px > TABLE_OX and px + pw < TABLE_OX + PW
          and py > TABLE_OY and py + ph < TABLE_OY + PH,
          f"面板 {pw:.0f}×{ph:.0f} 落在台面内（{px:.0f},{py:.0f}）")
    check(len(sui.ROWS) == len({r.key for r in sui.ROWS}),
          f"{len(sui.ROWS)} 行设置，字段不重复")
    check(len(sui.KEYS) == sui.KEY_ROWS * sui.KEY_COLS,
          f"键位 {len(sui.KEYS)} 条，正好排满 {sui.KEY_COLS} 列 × {sui.KEY_ROWS} 行")
    last = sui.key_cell_rect(sui.KEY_COLS - 1, sui.KEY_ROWS - 1)
    check(last[1] + last[3] < py + ph - sui.FOOTER_H,
          f"键位最后一格底边 {last[1] + last[3]:.0f} < 按钮区顶边 {py + ph - sui.FOOTER_H:.0f}")
    check(sui.hit(px + 30, sui.row_center_y(0)) == ("row", sui.ROWS[0].key),
          "行命中与绘制用同一套坐标")
    check(sui.GEAR_X > px + pw and sui.GEAR_X + sui.GEAR_W < 1246,
          f"顶栏设置按钮 {sui.GEAR_X:.0f}~{sui.GEAR_X + sui.GEAR_W:.0f} 不压比分框")


def show_sensitivity() -> None:
    """阶跃响应：目标角突变 90° 后，还剩多少角度没跟上。

    一阶惯性 + 指数推进，剩余比例只取决于 τ：
        e^(−t/τ)，τ = AIM_TAU_MAX·(1−k)
    100% 那一档 τ=0，是"瞬时对齐"（等于改动前的行为）。
    """
    print("[瞄准灵敏度：90° 阶跃后剩余角差]")
    print("     k     τ(s)   0.05s   0.10s   0.20s   0.40s")
    for k in (1.0, 0.8, 0.6, 0.4, AIM_SENS_MIN):
        tau = AIM_TAU_MAX * (1.0 - k)
        cells = []
        for t in (0.05, 0.10, 0.20, 0.40):
            if tau <= 1e-9:
                cells.append(" 0.0% ")
            else:
                cells.append(f"{math.exp(-t / tau) * 100:5.1f}%")
        tail = "  0.0" if tau <= 1e-9 else f"{tau:5.3f}"
        print(f"  {k:4.0%}  {tail}  " + "  ".join(cells))
    check(math.exp(-0.4 / (AIM_TAU_MAX * (1 - AIM_SENS_MIN))) < 0.25,
          "最低灵敏度在 0.4s 内也能走完 75% 以上（不会拖手到难受）")


def show_power(st: Settings) -> None:
    print("[力度上限：满力对应的出手速度]")
    for cap in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5):
        px_s = (MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * cap) * SHOT_SPEED_COMP
        print(f"  上限 {cap:4.0%} → {px_s:7.1f} px/s"
              f" ≈ {px_s / (PW / 3.569):5.2f} m/s")
    check(st.power_cap <= 1.0, f"当前上限 {st.power_cap:.0%} 不超过 100%")
    check(abs(sui.value_at(sui.row_by_key("power_cap"),
                           sui.PANEL_X + sui.CTRL_X + sui.CTRL_W) - 1.0) < 1e-9,
          "力度滑杆最右端 = 100%")


def show_arrow(st: Settings) -> None:
    """目标球箭头长度：倍率 → 实际像素。

    原来是死写 58px。现在按倍率缩放，但**只影响画多长**，不影响物理：
    目标球真实受力方向由几何 + 拨球偏角决定，箭头拉长拉短都不会让它走偏。
    """
    print("[目标球箭头长度]")
    for f in (ARROW_LEN_MIN, 0.8, 1.0, 1.4, ARROW_LEN_MAX):
        px_ = ARROW_LEN_BASE_PX * f
        print(f"  {f:5.0%} → {px_:6.1f} px（球心起算，球半径 26.25px）")
    check(ARROW_LEN_MIN * ARROW_LEN_BASE_PX > 26.25,
          f"最短 {ARROW_LEN_MIN:.0%} 时箭头尖仍在球沿外 "
          f"（{ARROW_LEN_MIN * ARROW_LEN_BASE_PX:.0f}px > 26px）")
    check(st.target_arrow_len >= ARROW_LEN_MIN,
          f"当前 {st.target_arrow_len:.0%} 不会短到看不见")


def show_charge(st: Settings) -> None:
    """蓄力速度：%/s → 打到 100% 和打到「力度上限」各要几秒。

    这是**线性**蓄力（老版本是「几秒蓄满」，等价于 100 ÷ 秒数），
    所以速度翻倍 = 时间减半，逐帧 60fps 下误差不超过一帧。
    """
    print("[蓄力速度：按住多久到多少力度]")
    print("     速度   到 50%   到 100%   到当前上限"
          f"（{st.power_cap:.0%}）")
    for r in (CHARGE_RATE_MIN, 50.0, 87.0, 120.0, CHARGE_RATE_MAX):
        print(f"  {r:5.0f}%/s  {50 / r:6.2f}s  {100 / r:7.2f}s  "
              f"{100 * st.power_cap / r:12.2f}s")
    # 逐帧积分要和解析解一致：60fps 下 87%/s 打满要 1.149s ≈ 69 帧
    dt, p, n = 1 / 60, 0.0, 0
    while p < 1.0 and n < 1000:
        p = min(1.0, p + dt * st.charge_rate / 100.0)
        n += 1
    want = 100.0 / st.charge_rate
    check(abs(n * dt - want) <= dt + 1e-9,
          f"逐帧积分 {n} 帧 = {n * dt:.3f}s ≈ 解析解 {want:.3f}s（差不到一帧）")
    check(abs(st.charge_time() - want) < 1e-9,
          f"当前 {st.charge_rate:.0f}%/s → 满力 {st.charge_time():.2f}s")


def show_cue_path() -> None:
    """母球撞球后的预测路线：预测方向 vs 真打一杆。

    `cue_path()` 与 `_collide_balls` 用的是同一套法向/切向冲量公式，所以这两列
    应当只差"接触速度是估的"这一点点（<2°）。差值一大就说明有人只改了一边。
    """
    print("[母球分离路线：预测 vs 真打]")
    print("    杆法    预测出射   真打出射    差    路线长   终点")

    def shot(sy: float, label: str) -> None:
        cue = Ball("cue", 400.0, 350.0, is_cue=True)
        obj = Ball("red", 760.0, 350.0)
        g = Game(seed=7)
        g.world = World([cue, obj])
        g.state = "aim"
        g.aim = math.atan2(-8.0, obj.x - cue.x)
        g.spin_y = sy
        g.begin_charge()
        g.power = 0.6
        path = g.cue_path()
        pred = math.degrees(math.atan2(path[1][1] - path[0][1],
                                       path[1][0] - path[0][0]))
        g.release()
        real = None
        for _ in range(800):
            g.world.step(1 / 400)
            if any(e[0] == "hit" for e in g.world.events):
                real = math.degrees(math.atan2(cue.vy, cue.vx))
                break
        span = math.hypot(path[-1][0] - path[0][0], path[-1][1] - path[0][1])
        print(f"  {label:<6} {pred:8.1f}° {real:8.1f}° {pred - real:+6.2f}°"
              f" {span:8.0f}px  ({path[-1][0]:.0f},{path[-1][1]:.0f})")
        check(abs(pred - real) < 2.0,
              f"{label}：预测与真打差 {abs(pred - real):.2f}°（同一套冲量公式）")

    shot(0.0, "定杆")
    shot(0.5, "高杆")
    shot(-0.5, "缩杆")

    cue = Ball("cue", 400.0, 350.0, is_cue=True)
    g = Game(seed=7)
    g.world = World([cue])
    g.state = "aim"
    g.aim = -math.pi / 2
    check(g.cue_path() == [], "前面没有球 → 不画母球路线（打空就没有撞后）")
    check(Settings().cue_path, "默认开启；设置面板里可关")


def main() -> int:
    st = Settings() if "--default" in sys.argv else Settings.load()
    show_settings(st)
    print()
    show_geometry()
    print()
    show_sensitivity()
    print()
    show_power(st)
    print()
    show_charge(st)
    print()
    show_arrow(st)
    print()
    show_cue_path()
    print()
    print(f"失败 {len(FAILS)} 项")
    for m in FAILS:
        print("  ✗", m)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

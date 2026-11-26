"""杆法数值探针：量化缩杆/跟杆/定杆的实际位移，用来定参数。

跑法：python tools/spin_probe.py
不产生文件，只打印表格。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import BALL_D  # noqa: E402
from game.core import Game  # noqa: E402
from game.physics import Ball, World  # noqa: E402


def straight(power: float, sy: float, sx: float = 0.0, dist: float = 300.0):
    """白球在 (400,350) 正对 (400+dist,350) 的红球，看撞完白球停在哪。

    「相对位移」以接触点为原点：0 = 撞完原地停住（定杆），
    正值 = 跟着往前跑（跟杆），负值 = 倒回来（缩杆）。
    """
    cue = Ball("cue", 400.0, 350.0, is_cue=True)
    red = Ball("red", 400.0 + dist, 350.0)
    w = World([cue, red])
    g = Game.__new__(Game)          # 借用一个空壳，只要 release 的逻辑
    g.world = w
    g.on_event = None
    g.state = "charge"
    g.power = power
    g.spin_x, g.spin_y = sx, sy
    g.aim = 0.0
    g.shots = 0

    class _R:
        def begin_shot(self):
            pass

    g.rules = _R()
    g.release()
    v0 = cue.speed

    n = 0
    while w.moving and n < 4000:
        w.step(1 / 400)
        n += 1
    contact = 400.0 + dist - BALL_D
    return dict(
        v0=v0,
        cue_x=cue.x,
        rel=cue.x - contact,       # >0 跟杆，<0 缩杆
        red_x=red.x,
        frames=n,
    )


def cushion_spin(sx: float, sx_speed: float = 700.0):
    """白球斜射顶库，看侧塞把出库角改了多少。"""
    cue = Ball("cue", 700.0, 350.0, is_cue=True)
    w = World([cue])
    ang = math.radians(-38.0)          # 朝右上
    cue.vx = math.cos(ang) * sx_speed
    cue.vy = math.sin(ang) * sx_speed
    cue.wz = -sx * 26.0
    n = 0
    out = float("nan")
    while w.moving and n < 4000:
        w.step(1 / 400)
        n += 1
        if out != out and any(e[0] == "cushion" for e in w.events):
            out = math.degrees(math.atan2(cue.vy, cue.vx))
    return out, cue.x, cue.y


def main() -> int:
    print("== 定杆/跟杆/缩杆（力量 0.5；相对位移 0=定杆, +=跟杆, -=缩杆）==")
    print(f"{'距离':>6} {'杆法':>8} {'初速':>7} {'相对位移':>9}")
    for dist in (240.0, 320.0, 420.0):
        for sy, label in ((0.0, "中杆"), (1.0, "高杆"), (-1.0, "低杆")):
            r = straight(0.5, sy, dist=dist)
            print(f"{dist:6.0f} {label:>8} {r['v0']:7.0f} {r['rel']:+9.1f}")

    print()
    print("== 力量对缩杆的影响（距离 300）==")
    for p in (0.25, 0.4, 0.6, 0.8, 1.0):
        r = straight(p, -1.0)
        print(f"力量 {p:.2f}  相对位移 {r['rel']:+8.1f}px  初速 {r['v0']:.0f}")

    print()
    print("== 侧塞碰库（入射 -38°，撞右库）==")
    base = None
    for sx, label in ((-1.0, "左塞"), (0.0, "无塞"), (1.0, "右塞")):
        ang, x, y = cushion_spin(sx)
        if base is None:
            base = ang
        print(f"{label:>4}  出库角 {ang:8.1f}°  相对无塞 {ang - base:+7.1f}°   停位 ({x:.0f},{y:.0f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""杆法三兄弟的数值探针：拨球（throw）、弧线（swerve）、碰库（cushion）。

跑法：.venv\\Scripts\\python.exe tools\\throw_probe.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.constants import (  # noqa: E402
    BALL_D,
    BALL_R,
    PHYS_DT,
    SIDE_SPIN_MAX,
)
from game.physics import Ball, World, ball_friction  # noqa: E402

# tilt = sinφ 是弧线的唯一成因（φ = 杆尾抬起的角度）。10° 对应游戏默认"常规"档，
# SWERVE_ACC 就是按这个角度、b/R 0.5 的满塞校准出来的。
ELEV_DEG = 10.0
TILT = math.sin(math.radians(ELEV_DEG))


def _run(w: World, limit: int = 6000) -> int:
    n = 0
    while w.moving and n < limit:
        w.step(PHYS_DT)
        n += 1
    return n


def throw(cut_deg: float, spin_x: float = 0.0, speed: float = 900.0) -> float:
    """白球沿 +x 击打目标球，返回目标球实际出射角相对几何线（球心连线）的偏差（度）。

    两球按"刚好贴合"起手，所以 speed 就是撞球那一刻的速度（不含行进掉速）。
    正 = 偏向上方（屏幕坐标里 -y 是上）。
    """
    cut = math.radians(cut_deg)
    obx, oby = 560.0, 350.0
    cue = Ball("cue", obx - BALL_D * math.cos(cut), oby - BALL_D * math.sin(cut),
               is_cue=True)
    ob = Ball("red", obx, oby)
    w = World([cue, ob])
    cue.vx = speed
    cue.usx = speed            # 中心击球：接触点滑动速度 = 球心速度
    cue.wz = -spin_x * SIDE_SPIN_MAX
    cue.tilt = 0.0             # 量 throw 时把弧线关掉，否则白球自己拐跑了

    n = 0
    while not ob.speed and n < 400:
        w.step(PHYS_DT)
        n += 1
    if not ob.speed:
        return float("nan")
    dev = math.degrees(math.atan2(ob.vy, ob.vx)) - cut_deg
    while dev > 90:
        dev -= 180
    while dev < -90:
        dev += 180
    return dev


def swerve(spin_x: float, speed: float = 1100.0, dist: float = 1000.0) -> float:
    """白球沿 +x 直走，满塞时的横向偏移（px，正 = 向下/右）。"""
    cue = Ball("cue", 120.0, 350.0, is_cue=True)
    w = World([cue])
    cue.vx = speed
    cue.usx = speed
    # 弧线的受力方向在出杆那一刻由转轴定死，必须走 set_side_spin 这个入口
    cue.set_side_spin(-spin_x * SIDE_SPIN_MAX, TILT, 1.0, 0.0)
    x0, y0 = cue.x, cue.y
    n = 0
    while n < 4000 and cue.x - x0 < dist:
        w.step(PHYS_DT)
        n += 1
    return cue.y - y0


def cushion(spin_x: float, speed: float = 1100.0) -> float:
    """白球斜射上库（入射 −38°），返回出射角（度）。"""
    cue = Ball("cue", 700.0, 350.0, is_cue=True)
    w = World([cue])
    ang = math.radians(-38.0)
    cue.vx = math.cos(ang) * speed
    cue.vy = math.sin(ang) * speed
    cue.usx, cue.usy = cue.vx, cue.vy
    cue.wz = -spin_x * SIDE_SPIN_MAX
    cue.tilt = 0.0
    n = 0
    while w.moving and n < 6000:
        w.step(PHYS_DT)
        n += 1
        if cue.vy > 0:
            return math.degrees(math.atan2(cue.vy, cue.vx))
    return float("nan")


def main() -> int:
    print("== 拨球 throw：目标球相对几何线偏了几度（正 = 偏上/左，速度 900px/s）==")
    print(f"{'切角':>6} {'无塞':>8} {'左塞':>8} {'右塞':>8}")
    for cut in (0, 15, 30, 45, 60):
        row = [throw(cut, s) for s in (0.0, -1.0, 1.0)]
        print(f"{cut:6d} " + " ".join(f"{v:+8.2f}" for v in row))

    print("\n== 拨球的速度依赖：撞球瞬间速度越快，偏得越少（真台实测的同一个形状）==")
    speeds = (300, 400, 600, 900, 1200, 1600, 2000, 2300)
    print(f"{'速度':>6} {'μ@30°':>7} {'30°无塞':>9} {'0°右塞':>9} {'45°无塞':>9}")
    for sp in speeds:
        print(
            f"{sp:6d} {ball_friction(0.5 * sp):7.4f}"
            f" {throw(30, 0.0, sp):+9.2f} {throw(0, 1.0, sp):+9.2f} {throw(45, 0.0, sp):+9.2f}"
        )

    print("\n== 拨球上限：满塞、慢球，切角扫一遍（看库仑上限在哪顶住）==")
    for sp in (300, 2300):
        row = [abs(throw(c, 1.0, sp)) for c in (0, 15, 30, 45, 60)]
        print(f"  {sp:4d}px/s: " + " ".join(f"{c}°:{v:.2f}" for c, v in
                                           zip((0, 15, 30, 45, 60), row)))

    print("\n== 弧线 swerve：走 1000px 的横向偏移 ==")
    print(f"{'塞':>6} {'偏移 px':>10} {'角度':>8}")
    for s in (0.25, 0.5, 1.0):
        d = swerve(s)
        print(f"{s:6.2f} {d:+10.1f} {math.degrees(math.atan2(abs(d), 1000)):8.2f}°")

    print("\n== 碰撞前后侧旋变化（半厚球）==")
    cut = math.radians(30.0)
    cue = Ball("cue", 300.0, 350.0, is_cue=True)
    ob = Ball("red", 560.0 + BALL_D * math.cos(cut), 350.0 + BALL_D * math.sin(cut))
    w = World([cue, ob])
    cue.vx, cue.usx = 900.0, 900.0
    cue.wz, cue.tilt = -SIDE_SPIN_MAX, 0.0
    n = 0
    while not ob.speed and n < 4000:
        w.step(PHYS_DT)
        n += 1
    print(f"  白球 wz = {cue.wz:+6.2f} rad/s，目标球 wz = {ob.wz:+6.2f} rad/s")

    print("\n== 碰库角（入射 −38°）==")
    for s, name in ((-1.0, "左塞"), (0.0, "无塞"), (1.0, "右塞")):
        print(f"  {name} 出射 {cushion(s):+6.1f}°")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

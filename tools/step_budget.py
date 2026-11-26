"""真实一杆需要的仿真步数：验证 simulate() 的 max_steps 上限够不够用。

背景：台呢摩擦按 AJP 09 实测调小（μ_roll 0.0127）之后球滚得久，
一次仿真要跑的步数从 1.2k 涨到 1.86k。2026-11 又补上了**库边鼻线高度**那条
力矩（鼻线 36mm 高，冲量作用在球心上方，出库后不再残留一大块滑移），
球撞库之后能滚的距离比原来长一截，最坏的一杆从 3238 步涨到 6176 步。
simulate() 的上限因此从 5000 抬到 9000 步（22.5 秒）。

上限不够的话，AI 拿到的就是"球还在滚"的假局面，走位评估会看错落点。

这里扫遍各种力度 × 各种角度（故意让球走最长的路线），测最坏情况需要多少步。
"""
import math
import sys

sys.path.insert(0, ".")

from game.constants import (MAX_SHOT_SPEED, MIN_SHOT_SPEED, PHYS_DT, PW, PH)
from game.physics import Ball, World
from game.ai import simulate as _simulate

# simulate() 的真实步数上限（从函数默认值读，别再写死数字——写死的那个已经过期过）
SIM_MAX = _simulate.__defaults__[0]


def steps_for(power: float, ang_deg: float, elev: float = 0.0) -> tuple[int, bool]:
    """打一杆，返回 (步数, 是否会被 simulate() 的上限截断)。"""
    w = World([Ball("cue", 60.0, PH / 2, is_cue=True),
               Ball("red", 700.0, PH / 2)])
    cue = w.balls[0]
    speed = MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power
    phi = math.radians(elev)
    a = math.radians(ang_deg)
    cue.vx, cue.vy = math.cos(a) * speed, math.sin(a) * speed
    u = speed * (1.0 - 2.5 * 0.0 * math.cos(phi))
    cue.usx, cue.usy = math.cos(a) * u, math.sin(a) * u
    n = 0
    while n < 60000:
        w.step(PHYS_DT)
        n += 1
        if not w.moving:
            break
    return n, n >= SIM_MAX


def main() -> int:
    worst = 0
    worst_desc = ""
    over = []
    print("力度 × 角度 全扫描（每格跑一杆，直到全部球停住）")
    print(f"{'power':>7} {'角度':>6} {'步数':>7} {'秒':>7} {'台长':>7}  状态")
    for power in (0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.65, 0.8, 0.9, 1.0):
        for ang in range(0, 180, 10):
            n, trunc = steps_for(power, float(ang))
            if n > worst:
                worst = n
                worst_desc = f"power={power:.2f} ang={ang}°"
            if trunc:
                over.append((power, ang, n))
            if n > 2500:
                print(f"{power:7.2f} {ang:6d} {n:7d} {n * PHYS_DT:7.2f} "
                      f"{n * PHYS_DT / (SIM_MAX * PHYS_DT):7.2f}  "
                      f"{'⚠超上限' if trunc else 'ok'}")
    print()
    print(f"最坏：{worst} 步 = {worst * PHYS_DT:.2f}s  ({worst_desc})")
    print(f"simulate() 上限 {SIM_MAX} 步 = {SIM_MAX * PHYS_DT:.2f}s"
          f"（余量 {SIM_MAX / max(worst, 1):.2f} 倍）")
    print(f"超限的组合：{len(over)} 个")
    for p, a, n in over[:20]:
        print(f"  power={p:.2f} ang={a}°  {n} 步")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""物理等价性回归：当前 game/physics.py 必须与冻结基准 tools/phys_ref.py 逐位一致。

跑法：python tools/phys_equiv.py [局面数]

背景（2026-11）：
  台呢摩擦按实测调小之后，球滚得久、仿真步数涨到中位 1600 步，
  AI 决策一度要 457ms。于是给物理层做了三轮性能优化：
    ① 广相剔除——本帧开始时两颗都停住的球对直接跳过；
    ② 几何核验缓存——位置没变的球不再重算库边/袋口判定；
    ③ 冻结球跳过——v、u、wz 全零的球不进积分循环。
  这三轮都必须是"纯性能、零物理变化"。这个脚本就是那道保险：
  随便改一杆物理、改一个摩擦系数，跑到这里就会红。

判定标准是**逐位相等**（不是"误差够小"）—— 性能优化不该动任何一位有效数字。
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game import physics  # noqa: E402
from game.constants import (  # noqa: E402
    BALL_D,
    BALL_R,
    MAX_SHOT_SPEED,
    MIN_SHOT_SPEED,
    PH,
    PHYS_DT,
    PW,
    SHOT_SPEED_COMP,
    SIDE_SPIN_PER_BR,
    squirt_rad,
)
from game.physics import Ball, World  # noqa: E402
from tools.phys_ref import RefWorld  # noqa: E402


def make_balls(rng: random.Random, n_red: int) -> list[Ball]:
    """随机摆一个合法局面：球不能重叠、不能出台、不能压在库里。"""
    balls = [Ball("cue", 220.0 + rng.uniform(-30, 30),
                  PH / 2 + rng.uniform(-40, 40), is_cue=True)]
    names = ["red"] * n_red + ["yellow", "green", "brown", "blue", "pink", "black"]
    for nm in names:
        balls.append(Ball(nm, 600.0 + rng.uniform(-260, 420),
                          60.0 + rng.uniform(0, PH - 120)))
    for _ in range(300):
        moved = False
        for i in range(len(balls)):
            for j in range(i + 1, len(balls)):
                a, b = balls[i], balls[j]
                d = math.hypot(a.x - b.x, a.y - b.y)
                if d < BALL_D + 0.6:
                    moved = True
                    ux = (a.x - b.x) / max(d, 1e-6)
                    uy = (a.y - b.y) / max(d, 1e-6)
                    push = (BALL_D + 0.6 - d) / 2.0 + 0.05
                    a.x += ux * push
                    a.y += uy * push
                    b.x -= ux * push
                    b.y -= uy * push
        if not moved:
            break
    for b in balls:
        b.x = min(max(b.x, BALL_R + 1), PW - BALL_R - 1)
        b.y = min(max(b.y, BALL_R + 1), PH - BALL_R - 1)
    return balls


def apply_shot(balls: list[Ball], rng: random.Random) -> None:
    """随机一杆：方向、力度、左右塞、上下塞、抬杆全都随机。"""
    cue = balls[0]
    ang = rng.uniform(-math.pi, math.pi)
    power = rng.uniform(0.15, 1.0)
    speed = (MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power) * SHOT_SPEED_COMP
    sx = rng.uniform(-0.45, 0.45)
    sy = rng.uniform(-0.45, 0.45)
    phi = rng.uniform(0.0, 0.78)
    dx, dy = physics.dir_rot(math.cos(ang), math.sin(ang), squirt_rad(sx))
    cue.vx, cue.vy = dx * speed, dy * speed
    u = speed * (1.0 - 2.5 * sy * math.cos(phi))
    cue.usx, cue.usy = dx * u, dy * u
    cue.wz = -sx * SIDE_SPIN_PER_BR
    cue.set_side_spin(cue.wz, math.sin(phi), dx, dy)


def snapshot(world) -> list[tuple]:
    return [(b.name, b.alive, b.x, b.y, b.vx, b.vy, b.usx, b.usy, b.wz)
            for b in world.balls]


def run(balls: list[Ball], cls, steps: int):
    w = cls([Ball(b.name, b.x, b.y, b.is_cue) for b in balls])
    for b, b0 in zip(w.balls, balls):
        b.alive = b0.alive
        b.vx, b.vy = b0.vx, b0.vy
        b.usx, b.usy = b0.usx, b0.usy
        b.wz, b.tilt = b0.wz, b0.tilt
        b.swx, b.swy = b0.swx, b0.swy
    potted: list[str] = []
    for _ in range(steps):
        w.step(PHYS_DT)
        for ev in w.events:
            if ev[0] == "pot":
                potted.append(ev[1].name)
        if not w.moving:
            break
    return potted, snapshot(w)


def main() -> int:
    trials = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    rng = random.Random(99887766)
    bad = 0
    for trial in range(trials):
        balls = make_balls(rng, rng.choice([4, 8, 14]))
        apply_shot(balls, rng)
        p_new, s_new = run(balls, World, 6000)
        p_old, s_old = run(balls, RefWorld, 6000)
        if p_new != p_old:
            print(f"  FAIL 局面 {trial}: 落袋不同\n        新 {p_new}\n        旧 {p_old}")
            bad += 1
            continue
        worst, where = 0.0, ""
        for a, b in zip(s_new, s_old):
            for i, (f1, f2) in enumerate(zip(a, b)):
                if isinstance(f1, float):
                    d = abs(f1 - f2)
                    if d > worst:
                        worst, where = d, f"{a[0]}.field#{i}"
        if worst > 0.0:
            print(f"  FAIL 局面 {trial}: 最大偏差 {worst:.3e}（{where}）")
            bad += 1
    if bad == 0:
        print(f"物理结果与冻结基准逐位一致（{trials} 个随机局面："
              f"坐标/速度/落袋全等）")
        return 0
    print(f"{bad}/{trials} 个局面出现差异")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

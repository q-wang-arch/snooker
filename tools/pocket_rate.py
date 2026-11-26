"""袋口松紧量化：同样的完美几何瞄准，袋口收紧到底难了多少。

跑法：
    python tools/pocket_rate.py            # 测当前几何的进球率
    python tools/pocket_rate.py --compare  # 和 2026-11 收紧前的旧几何对照

怎么测：
    随机摆若干「白球 + 目标球」局面，对每个袋口都按**幽灵球**算准瞄点、
    用固定速度打一杆，看目标球到底进不进袋。没有任何误差项，测的是
    "这个袋口本身有多宽容"——净宽越大，能进的球位就越多。

    注意这跟 AI 的命中率不是一回事：AI 每个候选都会真跑一遍物理再排序，
    袋口收紧它只会挑更稳的那一杆，命中率几乎不变；受冲击的是**人**。
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game import constants as C  # noqa: E402
from game import physics as P  # noqa: E402
from game.physics import Ball, World  # noqa: E402

# 2026-11 收紧袋口之前的几何（当时是手感值，不是规范值）：
#   GAP_CORNER = 26（角袋弦长 36.77px = 93.7mm）、GAP_MIDDLE = 23（中袋 117.3mm）
#   吃球半径 = POCKET_R(21) + BALL_R * (0.45 角 / 0.38 中)
OLD = dict(
    gap_corner=26.0,
    gap_middle=23.0,
    capture=(25.6337, 24.9129, 25.6337, 25.6337, 24.9129, 25.6337),
)


def apply_geometry(gap_corner: float, gap_middle: float, capture) -> None:
    """把袋口几何整套换掉（含库边缺口、袋角表与物理层的预计算表）。"""
    C.GAP_CORNER = gap_corner
    C.GAP_MIDDLE = gap_middle
    C.JAWS = (
        ((gap_corner, 0.0), (0.0, gap_corner)),
        ((C.PW / 2 - gap_middle, 0.0), (C.PW / 2 + gap_middle, 0.0)),
        ((C.PW - gap_corner, 0.0), (C.PW, gap_corner)),
        ((gap_corner, C.PH), (0.0, C.PH - gap_corner)),
        ((C.PW / 2 - gap_middle, C.PH), (C.PW / 2 + gap_middle, C.PH)),
        ((C.PW - gap_corner, C.PH), (C.PW, C.PH - gap_corner)),
    )
    C.CUSHIONS = (
        ((gap_corner, 0.0), (C.PW / 2 - gap_middle, 0.0)),
        ((C.PW / 2 + gap_middle, 0.0), (C.PW - gap_corner, 0.0)),
        ((gap_corner, C.PH), (C.PW / 2 - gap_middle, C.PH)),
        ((C.PW / 2 + gap_middle, C.PH), (C.PW - gap_corner, C.PH)),
        ((0.0, gap_corner), (0.0, C.PH - gap_corner)),
        ((C.PW, gap_corner), (C.PW, C.PH - gap_corner)),
    )
    C.CUSHION_BOUNDS = tuple(
        (min(x1, x2) - C.BALL_R, min(y1, y2) - C.BALL_R,
         max(x1, x2) + C.BALL_R, max(y1, y2) + C.BALL_R)
        for (x1, y1), (x2, y2) in C.CUSHIONS
    )
    C.POCKET_CAPTURE = tuple(capture)
    P.CUSHIONS = C.CUSHIONS
    P.CUSHION_BOUNDS = C.CUSHION_BOUNDS
    P._CUSHION_SEGS = tuple(
        ((x1, y1), (x2, y2), b)
        for ((x1, y1), (x2, y2)), b in zip(C.CUSHIONS, C.CUSHION_BOUNDS)
    )
    P.POCKET_CAPTURE = C.POCKET_CAPTURE
    P._POCKET_SPECS = tuple(
        (px, py, C.POCKET_CAPTURE[i]) for i, (px, py) in enumerate(C.POCKETS)
    )


def scenarios(n: int, seed: int = 20261124):
    rng = random.Random(seed)
    out = []
    while len(out) < n:
        cx = rng.uniform(60, C.PW - 60)
        cy = rng.uniform(60, C.PH - 60)
        tx = rng.uniform(60, C.PW - 60)
        ty = rng.uniform(60, C.PH - 60)
        if math.hypot(cx - tx, cy - ty) < 5 * C.BALL_R:
            continue
        out.append((cx, cy, tx, ty))
    return out


def pot_rate(cases, speed: float):
    """对每个袋口打一杆，返回 (进球数, 总杆数)。"""
    hit = total = 0
    for cx, cy, tx, ty in cases:
        for pk in C.POCKETS:
            ang = math.atan2(pk[1] - ty, pk[0] - tx)
            gx = tx - 2 * C.BALL_R * math.cos(ang)
            gy = ty - 2 * C.BALL_R * math.sin(ang)
            if not (C.BALL_R <= gx <= C.PW - C.BALL_R):
                continue
            if not (C.BALL_R <= gy <= C.PH - C.BALL_R):
                continue
            aim = math.atan2(gy - cy, gx - cx)
            cue = Ball("cue", cx, cy, is_cue=True)
            ob = Ball("red", tx, ty)
            w = World([cue, ob])
            cue.vx = cue.usx = math.cos(aim) * speed
            cue.vy = cue.usy = math.sin(aim) * speed
            n = 0
            while w.moving and n < 3000:
                w.step(1 / 400)
                n += 1
            total += 1
            if not ob.alive:
                hit += 1
    return hit, total


def main() -> int:
    compare = "--compare" in sys.argv
    n = 40
    cases = scenarios(n)
    print(f"随机局面 {len(cases)} 个，每个 6 个袋口，完美几何瞄准、无误差项")
    geos = [("旧几何（角93.7mm / 中117.3mm，收紧前）", OLD)] if compare else []
    geos.append(("当前几何", dict(
        gap_corner=C.GAP_CORNER,
        gap_middle=C.GAP_MIDDLE,
        capture=tuple(C.POCKET_CAPTURE),
    )))
    for name, geo in geos:
        apply_geometry(geo["gap_corner"], geo["gap_middle"], geo["capture"])
        corner_mm = math.hypot(geo["gap_corner"], geo["gap_corner"]) / C.PX_PER_MM
        middle_mm = 2 * geo["gap_middle"] / C.PX_PER_MM
        print(f"\n  {name}")
        print(f"    袋口净宽：角 {corner_mm:.1f}mm / 中 {middle_mm:.1f}mm")
        for speed in (700.0, 1200.0):
            hit, total = pot_rate(cases, speed)
            print(f"    速度 {speed:6.0f}：进球 {hit}/{total} = "
                  f"{hit / max(1, total) * 100:5.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""袋口判定探针：验证「球心越过袋口线才吃球」是否生效。

跑法：python tools/pocket_probe.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import (  # noqa: E402
    BALL_R, GAP_CORNER, PH, POCKETS, PW, pocket_capture, past_mouth,
)
from game.physics import Ball, World  # noqa: E402


def quiet(x: float, y: float) -> bool:
    """把球**静止地**放在这里，走一帧物理，看会不会被吃掉。"""
    cue = Ball("cue", PW / 2, PH / 2, is_cue=True)
    ob = Ball("red", x, y)
    w = World([cue, ob])
    w.step(1 / 240)
    return not ob.alive


def main() -> int:
    print("袋口吃球半径：", [round(pocket_capture(i), 1) for i in range(6)])
    print("\n== 角袋（左上 0,0）沿对角线的吃球点 ==")
    print(f"{'位置':>16} {'离袋心':>8} {'越线':>6} {'会被吃':>8}")
    for d in (30.0, 26.0, 24.0, 22.0, 20.0, 18.0, 14.0, 10.0):
        x = y = d / math.sqrt(2.0)
        print(f"  ({x:5.1f},{y:5.1f}) {math.hypot(x, y):8.1f} "
              f"{str(past_mouth(0, x, y)):>6} {str(quiet(x, y)):>8}")

    print("\n== 沿库边擦过左上角袋（x=BALL_R，y 从 30 递减）==")
    for y in (30.0, 26.0, 24.0, 22.0, 20.0, 18.0, 15.0, 12.0):
        print(f"  (10.3,{y:5.1f}) 离袋心 {math.hypot(BALL_R, y):5.1f}  "
              f"越线 {str(past_mouth(0, BALL_R, y)):>5}  会被吃 {str(quiet(BALL_R, y)):>5}")

    print("\n== 中袋（上中 700,0）沿正中线 ==")
    for y in (30.0, 26.0, 24.0, 22.0, 20.0, 18.0, 12.0):
        print(f"  (700,{y:5.1f}) 离袋心 {y:5.1f}  会被吃 {str(quiet(700.0, y)):>5}")

    print("\n== 真打一杆：目标球瞄左上角袋，看是否进袋 ==")
    cue = Ball("cue", 420.0, 350.0, is_cue=True)
    ob = Ball("red", 200.0, 160.0)
    w = World([cue, ob])
    gx, gy = 0.0, 0.0
    ang = math.atan2(gy - ob.y, gx - ob.x)
    ghost = (ob.x - 2 * BALL_R * math.cos(ang), ob.y - 2 * BALL_R * math.sin(ang))
    aim = math.atan2(ghost[1] - cue.y, ghost[0] - cue.x)
    cue.vx, cue.usx = math.cos(aim) * 900.0, math.cos(aim) * 900.0
    cue.vy, cue.usy = math.sin(aim) * 900.0, math.sin(aim) * 900.0
    n = 0
    while w.moving and n < 4000:
        w.step(1 / 400)
        n += 1
    print(f"  目标球是否进袋：{' 是' if not ob.alive else ' 否'}（{n} 帧后停下）")
    print(f"  白球位置：({cue.x:.0f}, {cue.y:.0f})")
    print(f"  袋角断头位置：{(GAP_CORNER, 0.0)} 与 {(0.0, GAP_CORNER)}")
    print(f"  袋心：{POCKETS[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

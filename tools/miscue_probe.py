"""滑杆（miscue）探针：摩擦锥几何 + 风险表 + 实测统计 + 滑杆后的实际后果。

击球点用真实 b/R 表示（b = 皮头接触点离球心距离，R = 球半径 26.25mm），
判据是摩擦锥椭圆：横半轴恒为 B_R_LIMIT，竖半轴随抬杆拉长到 B_R_LIMIT/cosφ。

跑法：.venv\\Scripts\\python.exe tools\\miscue_probe.py
"""

from __future__ import annotations

import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import (  # noqa: E402
    B_D_MM,
    B_R_LIMIT,
    ELEV_LABELS,
    ELEV_STEPS,
    MAX_SHOT_SPEED,
    MISCUE_HARD,
    SHOT_SPEED_COMP,
    TIP_MU,
    spin_axes,
)
from game.core import Game, miscue_chance  # noqa: E402

NOMINAL = MAX_SHOT_SPEED * SHOT_SPEED_COMP


def _mm(v: float) -> str:
    return f"{v * B_D_MM:5.1f}mm"


def main() -> int:
    print("== 摩擦锥几何（μ = %.2f）==" % TIP_MU)
    print(f"  横半轴 Bx = μ/√(1+μ²) = {B_R_LIMIT:.4f} b/R = {_mm(B_R_LIMIT)}")
    print("  竖半轴 By = Bx/cosφ（抬杆拉长，封顶 1.0 b/R = 球面边缘）")
    for i, phi in enumerate(ELEV_STEPS):
        bx, by = spin_axes(phi)
        print(f"  {phi:4.0f}° {ELEV_LABELS[i]:<6} Bx={bx:.3f}  By={by:.3f}"
              f"  安全区面积 ∝ {bx * by:.3f}"
              f"  （比平杆多 {(bx * by) / (B_R_LIMIT ** 2) - 1:+.0%}）")

    print("\n== 风险表：竖排 b_y/R、横排 b_x/R（满力，平杆 φ=0°）==")
    cols = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, B_R_LIMIT, 0.6, 0.8, 1.0]
    print(f"{'b_y':>6} " + " ".join(f"{c:>6.3f}" for c in cols))
    for by in (1.0, 0.8, 0.6, B_R_LIMIT, 0.4, 0.2, 0.0):
        row = " ".join(f"{miscue_chance(c, by, 0.0, 1.0):6.0%}" for c in cols)
        print(f"{by:6.2f} {row}")
    print(f"  横向前提：ρ = √((bx/Bx)²+(by/By)²) ≤ 1 必不滑，≥ {MISCUE_HARD} 必滑")

    print("\n== 抬杆把竖轴拉长（同一击球点 b=(0, 0.60) 的命运）==")
    for i, phi in enumerate(ELEV_STEPS):
        print(f"  {phi:4.0f}° {ELEV_LABELS[i]:<6} 风险 {miscue_chance(0.0, 0.60, phi, 1.0):4.0%}"
              f"   （竖直安全线 b_y ≤ {spin_axes(phi)[1]:.3f}）")

    print("\n== 实测滑杆率 vs 理论（每档 600 杆，满力，平杆）==")
    print(f"{'b_x':>6} {'理论':>7} {'实测':>7} {'偏差':>7}")
    for bx in (0.45, 0.55, 0.62, 0.70):
        g = Game(seed=int(bx * 1000))
        n = 600
        hits = 0
        for _ in range(n):
            g.set_spin(bx, 0.0)
            g.set_elev_index(0)
            g.begin_charge()
            g.power = 1.0
            g.release()
            hits += 1 if g.miscue else 0
            g.reset()
        rate = hits / n
        want = miscue_chance(bx, 0.0, 0.0, 1.0)
        print(f"{bx:6.2f} {want:7.0%} {rate:7.0%} {rate - want:+7.1%}")

    print("\n== 同一个 b_y=0.62 抬杆前后的实测（每档 400 杆，满力）==")
    for i in (0, 2, 4):
        g = Game(seed=900 + i)
        hits = 0
        for _ in range(400):
            g.set_spin(0.0, 0.62)
            g.set_elev_index(i)
            g.begin_charge()
            g.power = 1.0
            g.release()
            hits += 1 if g.miscue else 0
            g.reset()
        phi = ELEV_STEPS[i]
        print(f"  {phi:4.0f}° {ELEV_LABELS[i]:<6} 实测 {hits / 400:4.0%}"
              f"  理论 {miscue_chance(0.0, 0.62, phi, 1.0):4.0%}")

    print("\n== 滑杆之后这一杆变成了什么样（b_x=0.75 满力、右塞，统计 200 杆）==")
    g = Game(seed=2026)
    speeds, devs, wzs = [], [], []
    for _ in range(200):
        g.set_spin(0.75, 0.0)
        g.set_elev_index(0)
        g.begin_charge()
        g.power = 1.0
        g.release()
        if g.miscue:
            cue = g.world.cue
            speeds.append(cue.speed / NOMINAL)
            devs.append(g.miscue_dev)
            wzs.append(cue.wz)
        g.reset()
    print(f"  滑杆 {len(speeds)} / 200 杆（理论 {miscue_chance(0.75, 0.0, 0.0, 1.0):.0%}）")
    if speeds:
        print(f"  力量保留：{statistics.mean(speeds):.0%}"
              f"（{min(speeds):.0%} ~ {max(speeds):.0%}）")
        print(f"  方向偏差：{statistics.mean(devs):+.1f}°"
              f"（{min(devs):+.1f}° ~ {max(devs):+.1f}°）")
        print(f"  侧旋：{statistics.mean(wzs):+.1f} rad/s（正常满塞是 −52，滑杆被擦得更大）")

    print("\n== 力度的影响（同一击球点 b_x=0.60，刚好落在软硬之间 ρ=1.17）==")
    for pw in (0.2, 0.4, 0.6, 0.8, 1.0):
        print(f"  力度 {pw:4.0%} → 风险 {miscue_chance(0.60, 0.0, 0.0, pw):4.0%}"
              f"   （k = 0.75 + 0.50·力度 = {0.75 + 0.50 * pw:.2f}）")

    print("\n== 极限杆法值不值（平杆、满力）==")
    for bx, name in ((B_R_LIMIT, "摩擦锥边"), (0.60, "越界 0.09"), (0.70, "越界 0.19"),
                     (1.00, "球面边缘")):
        print(f"  {name:>8} b_x={bx:.2f}（{_mm(bx)}）："
              f"{miscue_chance(bx, 0.0, 0.0, 1.0):4.0%} 概率打不出来，"
              f"滑杆后只剩约 34% 力量且方向被甩偏")
    print(f"  抬到 45° 后竖轴到 {spin_axes(45.0)[1]:.2f} b/R，"
          f"但前冲只剩 {math.cos(math.radians(45.0)):.0%}——安全是用力量换的")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

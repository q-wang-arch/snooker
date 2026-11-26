"""末段逐帧检查：白球最后 1.5 秒的速度/位移，看有没有"突然刹停"的截断伪影。

用法：
    .venv\\Scripts\\python.exe tools\\roll_tail_probe.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game import physics as P  # noqa: E402
from game.constants import FRICTION, PHYS_DT, PX_PER_MM  # noqa: E402
from game.physics import Ball, World  # noqa: E402

PX_PER_M = PX_PER_MM * 1000.0


class _OpenTable:
    def __enter__(self):
        self._s, self._p = P._CUSHION_SEGS, P._POCKET_SPECS
        self._pw, self._ph = P.PW, P.PH
        P._CUSHION_SEGS = ()
        P._POCKET_SPECS = ()
        P.PW = P.PH = 1e7
        return self

    def __exit__(self, *a):
        P._CUSHION_SEGS, P._POCKET_SPECS = self._s, self._p
        P.PW, P.PH = self._pw, self._ph
        return False


def main() -> int:
    v0 = 1000.0
    with _OpenTable():
        w = World([Ball("cue", 0.0, 0.0, is_cue=True)])
        b = w.balls[0]
        b.vx = v0
        b.usx = v0
        t = 0.0
        rec = []
        while w.moving:
            w.step(PHYS_DT)
            t += PHYS_DT
            rec.append((t, b.speed, b.x))
        t_end = t

    print(f"初速 {v0} px/s ({v0/PX_PER_M:.2f} m/s)，全程 {t_end:.2f}s")
    print(f"FRICTION = {FRICTION} px/s² = {FRICTION/PX_PER_M:.4f} m/s²\n")

    # 末段：最后 1.5 秒，每 0.05s 打一个点
    print("末段 1.5 秒（每 0.05s）：")
    print("    t(s)     v(px/s)   v(m/s)    x(mm)     dv/dt实测  理论")
    want = [t_end - 1.5 + 0.05 * i for i in range(31)]
    wi = 0
    for tt in want:
        while wi + 1 < len(rec) and rec[wi + 1][0] < tt:
            wi += 1
        if wi + 1 >= len(rec):
            break
        t_a, v_a, x_a = rec[wi]
        t_b, v_b, x_b = rec[wi + 1]
        a_meas = (v_b - v_a) / (t_b - t_a)
        print(f"  {t_a:6.3f}   {v_a:8.2f}  {v_a/PX_PER_M:7.4f}  {x_a/PX_PER_MM:8.1f}"
              f"   {a_meas:8.1f}   {-FRICTION:7.1f}")

    # 最大跳变检查：整个行程里相邻帧的 dv/dt 极值
    worst = 0.0
    worst_t = 0.0
    for i in range(1, len(rec)):
        a = (rec[i][1] - rec[i - 1][1]) / (rec[i][0] - rec[i - 1][0])
        if abs(a) > abs(worst):
            worst, worst_t = a, rec[i][0]
    print(f"\n全程 |dv/dt| 最大值 = {worst:.1f} px/s² 出现在 t={worst_t:.3f}s")
    print(f"  （FRICTION={FRICTION}, SLIDE_FRICTION=769；"
          f"若出现远超两者的值 = 有截断伪影）")

    # 末段距离占比
    v10 = v0 * 0.1
    tail_d = v10 * v10 / (2 * FRICTION)
    total_d = rec[-1][2] - rec[0][2]
    print(f"\n末段(10%初速→停) 距离 {tail_d/PX_PER_MM:.0f}mm，"
          f"占全程 {tail_d/total_d*100:.1f}%")
    print(f"  真实台呢参考(AJP 09, μ=0.0128): 末段 "
          f"{v10*v10/(2*0.0128*9.81*PX_PER_M)/PX_PER_MM:.0f}mm，"
          f"占全程 {v10*v10/(2*0.0128*9.81*PX_PER_M)/total_d*100:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

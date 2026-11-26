"""白球减速曲线探针 —— 定位"末尾停得太快"的成因。

用无限长台呢（临时清掉库边与袋口）单独测滚动相，排除碰库干扰；
再跑一杆真实的（含库边）看完整速度曲线。

用法：
    .venv\\Scripts\\python.exe tools\\roll_probe.py
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game import physics as P  # noqa: E402
from game.constants import (  # noqa: E402
    FRICTION,
    MAX_SHOT_SPEED,
    MIN_SHOT_SPEED,
    PHYS_DT,
    PX_PER_MM,
    SLIDE_FRICTION,
    STOP_SPEED,
)
from game.physics import Ball, World  # noqa: E402

PX_PER_M = PX_PER_MM * 1000.0     # 1 米 = 392.27 px


def to_m(px: float) -> float:
    return px / PX_PER_M


def to_mm(px: float) -> float:
    return px / PX_PER_MM


class _OpenTable:
    """把物理层的库边和袋口临时摘掉，得到一张无限长台呢。"""

    def __enter__(self):
        self._seg = P._CUSHION_SEGS
        self._pkt = P._POCKET_SPECS
        self._pw = P.PW
        self._ph = P.PH
        P._CUSHION_SEGS = ()
        P._POCKET_SPECS = ()
        P.PW = 1e7
        P.PH = 1e7
        return self

    def __exit__(self, *a):
        P._CUSHION_SEGS = self._seg
        P._POCKET_SPECS = self._pkt
        P.PW = self._pw
        P.PH = self._ph
        return False


def roll_free(v0: float, spin_y: float = 0.0) -> dict:
    """无限台呢上跑完一杆，返回时间/距离/分段信息。"""
    with _OpenTable():
        w = World([Ball("cue", 0.0, 0.0, is_cue=True)])
        b = w.balls[0]
        b.vx = v0
        b.vy = 0.0
        # 与 core.release() 同一套初速：u = v(1 − 2.5·b⊥/R)
        u = v0 * (1.0 - 2.5 * spin_y)
        b.usx = u
        b.usy = 0.0

        t = 0.0
        x0 = b.x
        seg = []            # (t, v, phase)  phase: 'slide' / 'roll'
        phase = "slide"
        while w.moving:
            w.step(PHYS_DT)
            t += PHYS_DT
            p = "roll" if (abs(b.usx) < 1e-9 and abs(b.usy) < 1e-9) else "slide"
            if p != phase:
                seg.append((t, b.speed, phase))
                phase = p
            if len(seg) > 400000:
                break
        seg.append((t, b.speed, phase))
        return {
            "t": t,
            "dist": b.x - x0,
            "seg": seg,
            "samples": (t, b.speed),
        }


def analyse(v0: float) -> None:
    r = roll_free(v0)
    t, dist = r["t"], r["dist"]
    seg = r["seg"]

    # 滚动相的拟合减速度：用滚动相区间内、速度从 90% 降到 30% 的两点
    roll = [(tt, vv) for tt, vv, ph in seg if ph == "roll"]
    a_fit = None
    if len(roll) >= 2:
        t0, v0r = roll[0]
        t1, v1r = roll[-1]
        # 只用中间段（避开刚转滚动的过渡与最后的截断）
        mid = [(tt, vv) for tt, vv in roll if vv <= v0r * 0.9 and vv >= v0r * 0.3]
        if len(mid) >= 2:
            ta, va = mid[0]
            tb, vb = mid[-1]
            a_fit = (vb - va) / (tb - ta)

    print(f"\n  v0 = {v0:6.0f} px/s  ({to_m(v0):.2f} m/s)")
    print(f"    停住耗时 {t:6.2f} s")
    print(f"    总距离   {dist:8.0f} px = {to_mm(dist):7.0f} mm = {to_m(dist):.2f} m"
          f"  ({dist/1400.0:.2f} 个台长)")
    for tt, vv, ph in seg:
        print(f"      [{ph:5s}] t={tt:6.3f}s  v={vv:7.1f} px/s ({to_m(vv):.3f} m/s)")
    if a_fit is not None:
        print(f"    滚动相拟合减速度 = {a_fit:8.2f} px/s² = {to_m(a_fit)*1000:.4f} m/s²"
              f"  → μ = {abs(a_fit)/PX_PER_M/9.81:.4f}")
        print(f"    代码常量 FRICTION = {FRICTION:.1f} px/s² = {to_m(FRICTION)*1000:.4f} m/s²"
              f"  → μ = {FRICTION/PX_PER_M/9.81:.4f}")
        if a_fit:
            print(f"    → 代码比实测 {'高' if FRICTION > -a_fit else '低'} "
                  f"{abs(FRICTION+a_fit)/abs(a_fit)*100:.0f}%")
    # 末段：从 10% 初速到停住
    v10 = v0 * 0.1
    print(f"    末段(10%初速→停)：理论耗时 {v10/FRICTION:.2f}s，"
          f"占全程 {v10/FRICTION/t*100:.1f}%")


def shot_with_cushions(speed: float, spin_y: float = 0.0) -> None:
    """真实一杆（含库边）：打印速度曲线。"""
    w = World([Ball("cue", 200.0, 350.0, is_cue=True)])
    b = w.balls[0]
    b.vx = speed
    b.vy = 0.0
    b.usx = speed * (1.0 - 2.5 * spin_y)
    b.usy = 0.0

    t = 0.0
    hits = 0
    samples = []
    while w.moving:
        w.step(PHYS_DT)
        t += PHYS_DT
        for ev in w.events:
            if ev[0] == "cushion":
                hits += 1
        samples.append((t, b.speed))
        if len(samples) > 400000:
            break

    print(f"\n--- 真实一杆 初速 {speed:.0f} px/s ({to_m(speed):.2f} m/s), "
          f"spin_y={spin_y:+.1f} ---")
    print(f"  停住耗时 {t:.2f}s，碰库 {hits} 次")
    n = len(samples)
    step = max(1, n // 24)
    row = []
    for k in range(0, n, step):
        tt, vv = samples[k]
        row.append(f"{to_m(vv):5.2f}")
        if len(row) == 6:
            print("    v(m/s): " + " ".join(row))
            row = []
    if row:
        print("    v(m/s): " + " ".join(row))


def main() -> int:
    print("=" * 74)
    print(f"1 米 = {PX_PER_M:.2f} px；台面 {1400:.0f}×{700:.0f} px "
          f"({to_mm(1400):.0f}×{to_mm(700):.0f} mm)")
    print(f"  FRICTION       = {FRICTION:7.1f} px/s² = {to_m(FRICTION)*1000:.4f} m/s²"
          f"  → μ = {FRICTION/PX_PER_M/9.81:.4f}")
    print(f"  SLIDE_FRICTION = {SLIDE_FRICTION:7.1f} px/s² = {to_m(SLIDE_FRICTION)*1000:.4f} m/s²"
          f"  → μ = {SLIDE_FRICTION/PX_PER_M/9.81:.4f}")
    print(f"  STOP_SPEED     = {STOP_SPEED:7.1f} px/s = {to_mm(STOP_SPEED):.2f} mm/s")
    print("\n  AJP 09（AJP 2009, 高速摄影实测斯诺克台）:")
    print("    滚动相减速度 0.124–0.126 m/s²  → μ_roll = 0.0127–0.0129")
    print("    滑动相减速度 1.75–2.40 m/s²    → μ_slide = 0.178–0.245")
    print("    滚动摩擦系数与速度无关（常数）")
    print("  Marlow（台球, 卷尺+秒表）: μ = 0.011–0.024, 均值 0.016")
    print("  Alciatore TP B-2（台球）:      μ = 0.010")

    print("\n" + "=" * 74)
    print("无限台呢上的自由滚动（排除碰库干扰）：")
    for v0 in (400.0, 1000.0):
        analyse(v0)

    print("\n" + "=" * 74)
    print("各 μ_roll 下，1 m/s 的球能滚多远：")
    for mu in (0.010, 0.0127, 0.0128, 0.016, 0.020):
        a = mu * 9.81 * PX_PER_M
        d = (PX_PER_M ** 2) / (2 * a)          # v=1 m/s
        print(f"  μ={mu:.4f}  a={a:6.1f}px/s²  距离 {d/PX_PER_M:5.2f} m "
              f"({d/1400.0:4.2f} 台长)  耗时 {PX_PER_M/a:5.2f} s")

    print("\n" + "=" * 74)
    print("真实一杆速度曲线（m/s）：")
    shot_with_cushions(1200.0, 0.0)
    shot_with_cushions(1200.0, 0.6)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

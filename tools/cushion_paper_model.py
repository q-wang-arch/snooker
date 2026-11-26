"""IMechE 2010 库边撞击算法的**独立**参考实现（冲量形式）。

用途
----
按 Mathavan / Jackson / Parkin, *A theoretical analysis of billiard ball
dynamics under cushion impacts*, Proc. IMechE Part C 224(9):1863-1873 (2010)
第 2~3 章逐条实现，用来：
  1) 复现论文自己的数值结果（Fig.7 / Fig.8 / Fig.9 / Fig.10）；
  2) 与本项目 `game/physics.py::cushion_impulse` 做交叉校验。

坐标系（与论文一致）
--------------------
  X —— 沿库边（切向）      Y —— 指向库边      Z —— 竖直向上

  鼻线高度 h，球心高 R；接触点 I 相对球心在 R(0, cosθ, sinθ)，
  公法线 Z' = (0, −cosθ, −sinθ)（沿连心线 → 对球心无力矩），
  切向基 Y' = (0, −sinθ, cosθ)，sinθ = (h−R)/R。

论文方程（全部按**每单位质量**写，PI 即每单位质量的累积法向冲量）
----------------------------------------------------------------
  (3a) Δẋ_G = jx + jcx                       jx  = 库边摩擦冲量沿 X
  (3b) Δẏ_G = −jn·cosθ − jy·sinθ + jcy      jy  = 库边摩擦冲量沿 Y'
  (3c) Δż_G = 0  →  jc = jn·sinθ − jy·cosθ  jc  = 台呢法向冲量
  (4a) Δθ̇x = (5/2R)(jy + jcy)
  (4b) Δθ̇y = (5/2R)(jx·sinθ − jcx)
  (4c) Δθ̇z = −(5/2R)·jx·cosθ
  (7)  库仑：库边摩擦方向与接触点滑移相反，幅值 μw·jn；
       台呢摩擦幅值 μs·jc，方向与台呢接触点滑移相反。
  (16) 恢复：沿公法线的功 W(Pf) = (1 − e²)·W(Pc)，Pc 处 ż'_I = 0。

论文的算法对「滑动速度归零」的处理是**忽略粘着效应**（§3.2）：
滑移一旦归零就把摩擦冲量置零。本实现提供 `stick=True` 选项改用标准的
「咬住」判据（让滑移归零所需的冲量 |s|/(1+5/2) = |s|/3.5，小于库仑上限就咬住），
用来检查这一简化对结果的影响。
"""

from __future__ import annotations

import math

M_BALL = 0.1406          # kg
R_BALL = 0.02625         # m
MU_W = 0.14              # 球-库 滑动摩擦系数（论文 §3.5）
MU_S = 0.212             # 球-台呢 滑动摩擦系数（论文 §2.2）
E_MATERIAL = 0.98        # 球-库 材料恢复系数（论文 §3.5）
TANG_BETA = 3.5          # 切向有效质量 1+5/2：咬住冲量 = |s|/3.5


def paper_impact(
    v0: float,
    alpha_deg: float,
    k_top: float = 1.0,
    k_side: float = 0.0,
    e: float = E_MATERIAL,
    mu_w: float = MU_W,
    mu_s: float = MU_S,
    steps: int = 4000,
    r: float = R_BALL,
    sin_theta: float = 0.4,
    stick: bool = False,
) -> dict:
    """按论文算法算一次库边撞击。

    v0        入射速度 m/s
    alpha_deg 入射角（**从库边切线起算**：0° = 擦边，90° = 垂直撞库）
    k_top     顶旋系数：ωT0 = k_top · V0 / R（1 天然滚动、0 顿球、2 过旋）
    k_side    侧旋系数：ωS0 = k_side · V0 / R（正 = 论文的右塞）
    """
    st = sin_theta
    ct = math.sqrt(1.0 - st * st)
    a = math.radians(alpha_deg)

    vx = v0 * math.cos(a)          # ẋ_G
    vy = v0 * math.sin(a)          # ẏ_G（朝库边为正）
    wx = -k_top * v0 / r * math.sin(a)
    wy = k_top * v0 / r * math.cos(a)
    wz = k_side * v0 / r

    d_pi = (1.0 + e) * v0 * math.sin(a) / steps
    w_sum = 0.0
    w_c = None
    target = None

    for _ in range(400000):
        # 接触点 I 的滑移（论文 12a/12b）
        xi = vx + r * wy * st - r * wz * ct
        yip = -vy * st + r * wx
        # 台呢接触点 C 的滑移（论文 13a/13b）
        xc = vx - r * wy
        yc = vy + r * wx
        s_i = math.hypot(xi, yip)
        s_c = math.hypot(xc, yc)

        # ---- 库边摩擦冲量 (jx, jy) ----
        if s_i <= 1e-14:
            jx = jy = 0.0
        elif stick and s_i / TANG_BETA <= mu_w * d_pi:
            jx = -xi / TANG_BETA
            jy = -yip / TANG_BETA
        else:
            jx = -mu_w * d_pi * xi / s_i
            jy = -mu_w * d_pi * yip / s_i

        # ---- 台呢法向冲量（由 (3c) 得到）与台呢摩擦 ----
        jc = d_pi * st - jy * ct
        if s_c <= 1e-14:
            jcx = jcy = 0.0
        elif stick and s_c / TANG_BETA <= mu_s * jc:
            jcx = -xc / TANG_BETA
            jcy = -yc / TANG_BETA
        else:
            jcx = -mu_s * jc * xc / s_c
            jcy = -mu_s * jc * yc / s_c

        # ---- 状态更新（论文 3a/3b/4a/4b/4c）----
        z_old = -vy * ct
        vx += jx + jcx
        vy += -d_pi * ct - jy * st + jcy
        wx += 2.5 * (jy + jcy) / r
        wy += 2.5 * (jx * st - jcx) / r
        wz += -2.5 * jx * ct / r
        z_new = -vy * ct
        w_sum += 0.5 * (z_old + z_new) * d_pi

        if w_c is None:
            if z_new < 0.0:
                continue
            w_c = w_sum
            target = (1.0 - e * e) * w_c
        if w_sum >= target:
            break

    speed = math.hypot(vx, vy)
    return {
        'vx': vx, 'vy': vy, 'wx': wx, 'wy': wy, 'wz': wz,
        'speed': speed,
        'ratio': speed / v0 if v0 > 0 else 0.0,
        # 出射角：从库边切线起算（论文 Fig.9(b) 的定义）
        'out_angle': math.degrees(math.atan2(abs(vx), abs(vy))) if vy < 0 else None,
    }


if __name__ == '__main__':
    fig9 = {0: 1.000, 20: 0.900, 40: 0.850, 60: 0.875, 90: 0.912}
    print('=== 复现论文 Fig.9(a)：V0=1 m/s、sinθ=2/5、无侧旋 ===')
    print('  α    论文读图   不咬住(4000步)  咬住(4000步)  咬住(256步)')
    for a in (0, 20, 40, 60, 90):
        p1 = paper_impact(1.0, a, steps=4000)['ratio']
        p2 = paper_impact(1.0, a, steps=4000, stick=True)['ratio']
        p3 = paper_impact(1.0, a, steps=256, stick=True)['ratio']
        print(f'  {a:3d}    {fig9[a]:.3f}        {p1:.4f}         {p2:.4f}       {p3:.4f}')

    print()
    print('=== 复现论文 Fig.9(a) 的四条曲线（α=40° / 90°）===')
    print('  k      论文读图(40/90)   不咬住(40/90)      咬住(40/90)')
    fig9k = {(-1.0): (0.800, 0.865), 0.0: (0.757, 0.838),
             1.0: (0.850, 0.912), 2.0: (0.835, 1.005)}
    for k in (-1.0, 0.0, 1.0, 2.0):
        r40 = paper_impact(1.0, 40.0, k_top=k, steps=4000)['ratio']
        r90 = paper_impact(1.0, 90.0, k_top=k, steps=4000)['ratio']
        s40 = paper_impact(1.0, 40.0, k_top=k, steps=4000, stick=True)['ratio']
        s90 = paper_impact(1.0, 90.0, k_top=k, steps=4000, stick=True)['ratio']
        print(f'  {k:+.1f}   {fig9k[k][0]:.3f} / {fig9k[k][1]:.3f}      '
              f'{r40:.4f} / {r90:.4f}      {s40:.4f} / {s90:.4f}')

    print()
    print('=== 复现论文 Fig.10(a)：侧旋 ωS0 = k·V0/R、V0=1、天然滚动 ===')
    print('  k      论文读图(40/90)   不咬住(40/90)      咬住(40/90)')
    fig10k = {(-2.0): (0.840, 1.005), (-1.0): (0.840, 0.965),
              0.0: (0.850, 0.912), 1.0: (0.905, 0.980), 2.0: (1.115, 1.000)}
    for k in (-2.0, -1.0, 0.0, 1.0, 2.0):
        r40 = paper_impact(1.0, 40.0, k_side=k, steps=4000)['ratio']
        r90 = paper_impact(1.0, 90.0, k_side=k, steps=4000)['ratio']
        s40 = paper_impact(1.0, 40.0, k_side=k, steps=4000, stick=True)['ratio']
        s90 = paper_impact(1.0, 90.0, k_side=k, steps=4000, stick=True)['ratio']
        print(f'  {k:+.1f}   {fig10k[k][0]:.3f} / {fig10k[k][1]:.3f}      '
              f'{r40:.4f} / {r90:.4f}      {s40:.4f} / {s90:.4f}')

    print()
    print('=== 论文 Fig.8(a)：不同球速（滚动、无侧旋）===')
    print('  V0     40°   90°     论文读图(90°)')
    for v0 in (0.5, 1.0, 1.5, 2.0, 2.5):
        r40 = paper_impact(v0, 40.0, steps=4000)['ratio']
        r90 = paper_impact(v0, 90.0, steps=4000)['ratio']
        print(f'  {v0:.1f}   {r40:.4f} {r90:.4f}     {0.91*1.0:.3f}·V0')

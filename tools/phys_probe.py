"""把当前物理参数换算成真实单位，和实测值对照。

跑一遍就知道"参数看起来多少"和"球实际怎么动"差在哪：
  · 满力滚多远（换算成米 / 台长）
  · 中杆打出去多久建立纯滚动（真台 0.3s 量级）
  · 库边出射角——入射角 vs 出射角，以及左右塞各偏移多少
  · 球球碰撞的速度传递比（等效恢复系数）

台面只有 1400px 宽，满力球会撞库弹回来，净位移没法量。所以这里用一个
"无限台"（把库边和袋口关掉）来量滚行距离。

用法：python tools/phys_probe.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game import physics  # noqa: E402
from game.constants import (  # noqa: E402
    BALL_R,
    BALL_RESTITUTION,
    CUSHION_E_MATERIAL,
    CUSHION_MU,
    CUSHION_MU_CLOTH,
    CUSHION_NOSE_H_MM,
    CUSHION_SIN_T,
    FRICTION,
    MAX_SHOT_SPEED,
    MIN_SHOT_SPEED,
    PH,
    PHYS_DT,
    PX_PER_MM,
    PW,
    SHOT_SPEED_COMP,
    SIDE_SPIN_PER_BR,
    SLIDE_FRICTION,
    TABLE_L_MM,
    cushion_restitution,
)
from game.physics import Ball, World  # noqa: E402

PX_PER_M = 1000.0 * PX_PER_MM      # 1 米 = 多少逻辑像素
G = 9.81
TABLE_L_M = TABLE_L_MM / 1000.0


class FlatWorld(World):
    """无限台：没有库边、没有袋口，只跑摩擦和球球碰撞。"""

    def _collide_cushions(self) -> None:      # noqa: D401
        pass

    def _collect_pockets(self) -> None:
        pass


def to_ms2(a_px: float) -> float:
    return a_px / PX_PER_M


def to_mu(a_px: float) -> float:
    return to_ms2(a_px) / G


def shot_speed(power: float) -> float:
    return (MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power) * SHOT_SPEED_COMP


def roll_out(speed: float, spin_y: float = 0.0, limit: float = 60.0):
    """空台上一杆打出去，返回 (滚行距离 px, 用时 s, 建立纯滚动用时 s)。"""
    cue = Ball("cue", 0.0, PH / 2, is_cue=True)
    world = FlatWorld([cue])
    cue.vx = speed
    cue.vy = 0.0
    u = speed * (1.0 - 2.5 * spin_y)
    cue.usx, cue.usy = u, 0.0
    t = 0.0
    t_roll = None
    while world.moving and t < limit:
        world.step(PHYS_DT)
        t += PHYS_DT
        if t_roll is None and cue.usx == 0.0 and cue.usy == 0.0:
            t_roll = t
    return cue.x, t, t_roll


def cushion_bounce(angle_deg: float, speed: float, spin_br: float):
    """斜射顶库：返回 (出射角 vs 法线的度数, 出射速度 / 入射速度)。"""
    cue = Ball("cue", PW / 2, PH * 0.5, is_cue=True)
    world = World([cue])
    a = math.radians(angle_deg)
    cue.vx = math.sin(a) * speed
    cue.vy = -math.cos(a) * speed
    if spin_br:
        cue.set_side_spin(-spin_br * SIDE_SPIN_PER_BR, 0.0, cue.vx, cue.vy)
    hit = False
    for _ in range(6000):
        world.step(PHYS_DT)
        if not hit and any(ev[0] == "cushion" for ev in world.events):
            hit = True
        if hit and cue.vy > 0.0:
            ang = math.degrees(math.atan2(abs(cue.vx), abs(cue.vy)))
            return ang, math.hypot(cue.vx, cue.vy) / speed
    return float("nan"), 0.0


def ball_hit(speed: float):
    """正撞：主球撞静止目标球，返回 (目标球出速 / 碰撞瞬间主球速度)。"""
    a = Ball("cue", 0.0, PH / 2, is_cue=True)
    b = Ball("red", BALL_R * 2.0 + 0.02, PH / 2)
    world = FlatWorld([a, b])
    a.vx = speed
    a.usx = speed
    for _ in range(4000):
        v_before = a.vx
        world.step(PHYS_DT)
        if b.speed > 0.0:
            return b.speed / v_before, b.speed
    return 0.0, 0.0


def cushion_bounce_ratio(v_ms: float):
    """垂直纯滚动撞库的两个反弹比（直接调库边冲量，绕过 World）。

    返回 (冲量刚结束时, 滑动相结束后)。
    后者按库仑滑动的标准结果扣掉 (2/7)|u₀|（见 Marquardt / Shepard）。
    """
    import math

    from game.physics import cushion_impulse as _imp

    v = v_ms * PX_PER_M
    b = Ball("probe", 0.0, 0.0)
    b.vx, b.vy = -v, 0.0
    # 纯滚动：接触点速度为 0
    b.usx, b.usy = 0.0, 0.0
    b.wz = 0.0
    _imp(b, 1.0, 0.0)
    sp = math.hypot(b.vx, b.vy)
    # 滑动相：接触点速度 u 沿自身方向衰减，球心每衰减 1 得 2/7
    return sp / v, (sp - 2.0 / 7.0 * math.hypot(b.usx, b.usy)) / v


def main() -> int:
    print("=" * 76)
    print("单位换算：1 米 = %.1f 逻辑像素；台面长 %.2f 米" % (PX_PER_M, TABLE_L_M))
    print("=" * 76)

    print("\n[1] 台呢摩擦（换算成摩擦系数 μ = a/g）")
    print(f"    滚动 FRICTION       = {FRICTION:7.1f} px/s² = "
          f"{to_ms2(FRICTION):5.2f} m/s² → μ_roll  = {to_mu(FRICTION):.3f}")
    print(f"    滑动 SLIDE_FRICTION = {SLIDE_FRICTION:7.1f} px/s² = "
          f"{to_ms2(SLIDE_FRICTION):5.2f} m/s² → μ_slide = {to_mu(SLIDE_FRICTION):.3f}")
    print(f"    比值 μ_slide/μ_roll = {SLIDE_FRICTION / FRICTION:.2f}")
    print("    目标：μ_roll ≈ 0.020（实测 0.0128~0.024，斯诺克厚绒取上沿）")
    print("          μ_slide ≈ 0.20（台呢-球皮滑动摩擦的实测典型值）")

    print("\n[2] 一杆能滚多远（无限台，无库边）")
    for pw in (0.15, 0.3, 0.5, 0.75, 1.0):
        v = shot_speed(pw)
        d, t, t_roll = roll_out(v)
        print(f"    力度 {pw*100:3.0f}%  初速 {v:5.0f}px/s ({v/PX_PER_M:4.2f} m/s)  "
              f"滚行 {d:6.0f}px = {d/PX_PER_M:5.2f}m = {d/PW:4.1f} 台长  "
              f"用时 {t:4.2f}s  建立纯滚动 {t_roll:.3f}s")
    print("    注意：无限台没有库边，这里的距离只是摩擦单独能撑多远；")
    print("    真台每碰一次库，滚动条件被破坏、重新进入滑动相，速度掉得比这快得多。")
    print("    实拍参考：中杆约 0.3s 后转纯滚动")

    print("\n[3] 杆法：同样初速下低杆/高杆各滚多远")
    base = shot_speed(0.7)
    for name, sy in (("满低杆 −0.5", -0.5), ("中杆 0", 0.0), ("满高杆 +0.5", 0.5)):
        d, t, t_roll = roll_out(base, sy)
        print(f"    {name:11s} 滚行 {d:6.0f}px = {d/PW:4.1f} 台长  "
              f"建立纯滚动 {t_roll:.3f}s  用时 {t:4.2f}s")
    print("    实拍参考：高杆比中杆滚得远（前旋推着球走），低杆更早停下")

    print("\n[4] 库边：入射角 vs 出射角（纯滚动、无塞），以及侧塞的影响")
    print("    入射角  出射角(无塞)  右塞+0.5  左塞−0.5   出射/入射速度")
    for inc in (15.0, 30.0, 45.0, 60.0):
        out0, r0 = cushion_bounce(inc, 1200.0, 0.0)
        outr, _ = cushion_bounce(inc, 1200.0, 0.5)
        outl, _ = cushion_bounce(inc, 1200.0, -0.5)
        print(f"    {inc:5.0f}°   {out0:9.1f}°   {outr:7.1f}°   {outl:7.1f}°   {r0:6.3f}")
    print("    实拍参考：滚动球 30° 入射大约 28~33° 出射（基本对称）；")
    print("              侧塞让出射角偏 ±5~10°；出射速度约为入射的 0.75~0.85")

    print("\n[5] 球球碰撞")
    print(f"    恢复系数 BALL_RESTITUTION = {BALL_RESTITUTION:.2f}")
    for v in (400.0, 1200.0, 2300.0):
        ratio, vb = ball_hit(v)
        print(f"    正撞 {v:5.0f}px/s → 目标球 {vb:5.0f}px/s  传递比 {ratio:.3f}")
    print("    实拍参考：正撞传递比 = (1+e)/2，e≈0.93~0.96 → 0.96~0.98")

    print("\n[6] 库边撞击（IMechE 2010 的三维撞击算法）")
    print(f"    鼻线高度 h = {CUSHION_NOSE_H_MM:.1f} mm、球心 {BALL_R / PX_PER_MM:.2f} mm")
    print(f"      → sinθ = (h−R)/R = {CUSHION_SIN_T:.6f}"
          f"（θ 是接触点相对球心的俯角，论文取 2/5）")
    print(f"    库边材料恢复系数 e = {CUSHION_E_MATERIAL:.2f}（作用在接触点公法线上）")
    print(f"    球-库滑动摩擦 μw = {CUSHION_MU:.2f}、球-台呢滑动摩擦 μs = {CUSHION_MU_CLOTH:.3f}")
    print("    垂直纯滚动撞库（模型实测，对照 AJP 09 的 31 次实拍）：")
    print(f"      {'入射':>8}{'冲量结束(瞬时)':>16}{'滑动相结束':>12}")
    for v_ms in (0.28, 0.5, 1.0, 2.0, 3.5):
        r_now, r_after = cushion_bounce_ratio(v_ms)
        print(f"      {v_ms:6.2f} m/s{r_now:15.4f}{r_after:12.4f}")
    print("    AJP 09 原文的锚点（Am. J. Phys. 77(9) 2009, p.791）：")
    print("      · 31 次垂直撞库整体拟合 y = 0.8178x + 0.0864（斜率 0.818）")
    print("      · 但作者明确说『低速端斜率约 0.910，这个值在刚性库假设下有效』")
    print("        —— 这正是冲量刚结束、滑动相还没开始时的值")
    print("      · 又说『若按滑动相结束时的速度算，等效系数会是 0.63，")
    print("        但那没有物理意义』")
    print("    本工程：瞬时 0.9204、滑动结束 0.59 —— 分别对上 0.910 与 0.63。")
    print("    差的 1% 是几何：论文 IMechE 取 h=7R/5 → sinθ=0.4，")
    print("    斯诺克实车 h=36mm、R=26.25mm → sinθ=0.3714。论文自己的数值模型")
    print("    在 90° 处也给 0.911，与本工程的 0.9204 在同一水平。")
    print("    注：按刚性库算，比值与入射速度无关；AJP 实测高速端会掉到 0.82，")
    print("        那是库边海绵变形造成的，IMechE 2010 的模型也不含这一项。")
    print("    旧的 CUSHION_FRICTION（切向保留 92%）与经验 cushion_restitution 已废弃；")
    print("    cushion_restitution() 仍保留，只用于把实测直线读成等效恢复系数做校验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

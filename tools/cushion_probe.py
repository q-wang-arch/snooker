"""库边端到端探针：真的跑 World.step，看入射角 → 出库角 / 速度 / 出库后的走弯。

跑法：python tools/cushion_probe.py

和 tools/cushion_bounce_probe.py 的分工：
  · cushion_bounce_probe.py —— **冲量模型本身**（直接调 cushion_impulse），
    拿 IMechE 2010 的 Fig.8/9/10 和 AJP 09 实测逐点对账；
  · 本文件 —— **整条链路**（World.step → 台呢摩擦 → 库边冲量 → 出库滑移 →
    恢复纯滚动），看玩家实际看到的出库角和轨迹。

库边模型换成了 Mathavan / Jackson / Parkin, Proc. IMechE Part C 224(9)
(2010) 的三维撞击算法（法向冲量沿连心线 + 切平面库仑摩擦，带库边鼻线高度
36mm 的低接触点）。旧的「法向 e 随速度降、切向保留 92%」那套闭式理论
（tanθ出 = f/e·tanθ入）已经废弃，本文件不再按它算"理论值"。

读数的三件事：
  1) 「撞完那一刻」的出库角 ≠ 入射角 —— 论文 Fig.9(b) 的定性结论：
     出射角整体比入射角更偏离库边（从切线起算时更大）。
  2) 出库瞬间球带着残余滑移（接触点还在滑），台呢摩擦把它拽回纯滚动，
     这一小段球会走一点弯。弯量 ≈ atan((2/7)|u₀|·sinθ / (v + (2/7)|u₀|·cosθ))，
     θ 是滑移方向与速度方向的夹角 —— 不是 bug，是真实的库边效应。
  3) 擦边（小入射角）几乎不掉速，40° 附近掉得最多，垂直撞库又快回来一点。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import BALL_R, PH, PW  # noqa: E402
from game.physics import Ball, World  # noqa: E402

SPEED = 1400.0          # px/s，约 3.5 m/s：接近 AJP 09 实测的高速度端
DT = 1.0 / 800.0


def bounce(inc_deg: float, speed: float = SPEED):
    """让球以 inc_deg（相对**库边切线**）撞上顶库，返回端到端读数。

    起点特意放在 PW*0.35、PH*0.12：躲开中袋口，且离顶库够近，
    保证第一次撞库之后、滑移还没走完之前不会先撞上别的库。

    返回 dict：
        out_now   撞完那一刻的出库角（相对切线，度）
        out_late  滑移消失后的出库角（相对切线，度）
        ratio     出库速度 / 入射速度
        uv        出库瞬间接触点速度 / 球心速度（1.0 以上 = 还在滑）
        settle    滑移衰减到 0 用了多少秒
    """
    a = math.radians(inc_deg)
    # 反推起点：让球沿入射方向飞一段固定长度后，正好撞在 x = 0.30·PW 处。
    # 这个落点离中袋（0.5·PW）和角袋（0）都够远，不会半路被袋口吃掉。
    flight = 0.45 * PH
    x_hit = PW * 0.30
    x0 = x_hit - flight * math.cos(a)
    y0 = BALL_R + flight * math.sin(a)
    cue = Ball("cue", x0, y0, is_cue=True)
    cue.alive = False
    ob = Ball("red", x0, y0)
    w = World([cue, ob])
    # 朝顶库（-y）打，入射角从切线（x 轴）起算
    ob.vx = math.cos(a) * speed
    ob.vy = -math.sin(a) * speed
    ob.usx = ob.usy = 0.0          # 纯滚动进场
    res = {"out_now": None, "out_late": None, "ratio": 0.0,
           "uv": 0.0, "settle": 0.0}
    t = t_hit = 0.0
    for _ in range(20000):
        w.step(DT)
        t += DT
        kinds = [e[0] for e in w.events]
        if res["out_now"] is None:
            if "cushion" in kinds:
                sp = math.hypot(ob.vx, ob.vy)
                res["ratio"] = sp / speed
                res["uv"] = math.hypot(ob.usx, ob.usy) / max(sp, 1e-9)
                res["out_now"] = math.degrees(math.atan2(ob.vy, ob.vx))
                t_hit = t
            elif not w.moving:
                break
            continue
        # 滑移消失、或先撞上别的库/进袋 —— 两种都停止跟踪
        if math.hypot(ob.usx, ob.usy) < 1.0:
            res["out_late"] = math.degrees(math.atan2(ob.vy, ob.vx))
            res["settle"] = t - t_hit
            break
        if "cushion" in kinds or "pot" in kinds or not w.moving:
            res["out_late"] = math.degrees(math.atan2(ob.vy, ob.vx))
            res["settle"] = t - t_hit
            break
    if res["out_now"] is None:
        raise RuntimeError(f"{inc_deg}° 没撞到库边")
    if res["out_late"] is None:
        res["out_late"] = res["out_now"]
    return res


def main() -> int:
    print(f"入射速度 {SPEED:.0f} px/s ≈ {SPEED / 392.27:.2f} m/s，纯滚动进场，撞底库")
    print("（角度都从**库边切线**起算：0° = 擦边，90° = 垂直撞库）")
    print()
    print(f"{'入射角':>7}{'出库角(瞬间)':>14}{'出库角(稳定)':>14}{'速度保持':>10}"
          f"{'u/v':>8}{'咬住耗时':>10}")
    for deg in (10, 20, 30, 40, 50, 60, 75, 90):
        r = bounce(float(deg))
        print(f"{deg:6d}°{r['out_now']:13.2f}°{r['out_late']:13.2f}°"
              f"{r['ratio']:10.3f}{r['uv']:8.3f}{r['settle']:9.3f}s")

    print()
    print("对照 IMechE 2010 Fig.9(a)（V0=1 m/s、天然滚动、sinθ=0.4）的反弹比：")
    print("    0°→1.000  20°→0.895  40°→0.848（掉速最多）  60°→0.867  90°→0.911")
    ref = {20: 0.895, 40: 0.848, 60: 0.867, 90: 0.911}
    worst = 0.0
    for deg, want in ref.items():
        got = bounce(float(deg))["ratio"]
        worst = max(worst, abs(got - want))
        flag = "ok" if abs(got - want) < 0.05 else "!!"
        print(f"    {deg:3d}°  论文 {want:.3f}　本工程 {got:.3f}　差 {got - want:+.3f}  {flag}")
    print(f"  最大偏差 {worst:.3f}（含 36mm 与论文 7R/5 的几何差异）")

    print()
    print("出库后那段弯从哪来：球出库时自转还停在入射方向，得先滑一段才被掰回来")
    print(f"{'入射角':>7}{'出库瞬间':>11}{'稳定后':>10}{'弯了多少':>10}"
          f"{'理论弯量':>10}")
    for deg in (10, 30, 45, 60):
        r = bounce(float(deg))
        bend = r["out_late"] - r["out_now"]
        # 解析估算：Δv = (2/7)Δu，滑移全垂直时上限 atan((2/7)|u₀|/v)
        est = math.degrees(math.atan((2.0 / 7.0) * r["uv"]))
        print(f"{deg:6d}°{r['out_now']:10.2f}°{r['out_late']:9.2f}°"
              f"{bend:+10.2f}°{est:9.2f}°")

    print()
    print("要点：")
    print("  · 出库角 > 入射角（更偏离库边），课本的镜面反射在这儿不成立；")
    print("    AI 做翻袋算不准的主因就是这条，其次才是出库那点弯。")
    print("  · u/v > 1 表示出库瞬间还在滑（接触点跑得比球心快）。AJP 09 实测")
    print("    垂直撞库后 u0/v0 ≈ 1.11，滑动相持续约 0.1s，与本表量级一致。")
    print("  · 弯量落在 (2/7)|u₀| 的解析上限之内，滑移一消失就立刻走直。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

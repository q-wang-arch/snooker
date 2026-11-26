"""撞库后路线偏转 / 目标球是否走曲线 —— 定量探针（事件驱动，精确对齐碰撞帧）。

跑法：python tools/cushion_route_probe.py

用户报的现象：
    1. 用「定杆」（中心击球、无杆法）打，白球撞库后路线变了；
    2. 白球撞库后再碰到目标球，**目标球**也跟着走曲线。

第 2 条在真实台球里是不该发生的：目标球被撞后接触点滑移方向与球心速度平行，
摩擦只减速、不产生横向力，所以它应该走直线。

关键物理（本探针要验证的核心）：
    球撞库时，库边鼻线在台呢以上 36mm（AJP 09 原文），而球心只有 26.25mm 高 ——
    也就是说**法向冲量作用点在球心上方约 9.75mm**，它对球心形成一个力矩，
    改变了球的滚动自转。真台上这条力矩几乎正好抵消「碰库破坏了纯滚动条件」
    带来的滑移，所以出库后的球基本走直线。
    本工程把冲量当成作用在球心上（Δu = Δv），于是出库后残留一大块接触点滑移，
    球被迫进入滑动相（μ_slide=0.2，减速是滚动相的 16 倍），既掉速又走弯。

场景 C 的几何是「两遍法」量出来的，不是拍脑袋摆的：
    第一遍只放白球，跑到撞库帧；
    第二遍沿白球出库后的**真实弧线**取弧长 L 处的点，把目标球摆在那个点上，
    再重跑 —— 这样白球一定能撞上目标球，且撞上时携带的正是「撞库后残留滑移」的
    真实状态。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import (  # noqa: E402
    BALL_R, PH, PW, PX_PER_M, PX_PER_MM, STOP_SPEED,
)
from game.physics import Ball, World  # noqa: E402

DT = 1 / 400.0


# ---------------------------------------------------------------- 仿真骨架
def run(balls: list[Ball], steps: int = 12000):
    """推进世界，逐帧记录每颗球的运动状态与事件。"""
    w = World(balls)
    rec = {b.name: [] for b in balls}
    events = []
    for _ in range(steps):
        w.step(DT)
        for b in balls:
            rec[b.name].append({
                "x": b.x, "y": b.y,
                "hd": math.degrees(math.atan2(b.vy, b.vx)),
                "v": b.speed,
                "u": math.hypot(b.usx, b.usy),
                "uhd": (math.degrees(math.atan2(b.usy, b.usx))
                        if math.hypot(b.usx, b.usy) > 1e-9 else None),
                "wz": b.wz,
            })
        events.append(list(w.events))
        if not w.moving:
            break
    return rec, events


def find_cushion(events, name):
    """返回该球第一次撞库的事件帧号。"""
    for i, evs in enumerate(events):
        for e in evs:
            if e[0] == "cushion" and e[1].name == name:
                return i
    return None


def find_hits(events, name):
    """返回该球参与的**全部**球球碰撞事件帧号（按时间序）。"""
    out = []
    for i, evs in enumerate(events):
        for e in evs:
            if e[0] == "hit" and name in (e[1].name, e[2].name):
                out.append(i)
    return out


def turn(rec, i0: int, i1: int) -> float:
    """从第 i0 帧到第 i1 帧，方向累计转了多少度（考虑 ±180 跨越）。

    球慢到 STOP_SPEED 以下时方向已经没有意义（引擎会直接把它判停，
    atan2(0,0)=0°，而残余的一点点速度可能指向 180°），直接累加会凭空
    冒出「180° 的假弯」。所以速度低于阈值的帧一律跳过，方向沿用上一个有效值。
    """
    if i1 <= i0:
        return 0.0
    total = 0.0
    prev = None
    for i in range(i0, i1 + 1):
        if rec[i]["v"] <= STOP_SPEED:
            continue
        d = rec[i]["hd"]
        if prev is not None:
            dd = d - prev
            while dd > 180:
                dd -= 360
            while dd < -180:
                dd += 360
            total += dd
        prev = d
    return total


def first_leg(rec, i0: int, events, name: str) -> tuple[float, int | None]:
    """从第 i0 帧起，到**下一次撞库之前**这一段的累计转向。

    「全程」这种指标没意义——球出库后迟早还会撞第二次库，
    那一段的弯跟第一次撞库无关。返回 (转向角度, 下一次撞库帧号)。
    """
    nxt = None
    for i in range(i0 + 1, len(rec)):
        for e in events[i]:
            if e[0] == "cushion" and e[1].name == name:
                nxt = i
                break
        if nxt is not None:
            break
    end = (nxt - 1) if nxt is not None else len(rec) - 1
    return turn(rec, i0, end), nxt


def turn_detail(rec, i0: int, i1: int) -> list[tuple[int, float, float, float]]:
    """逐帧列出 (帧号, 方向, 速度, 滑移)，只给还在动的帧 —— 用来抓「弯从哪一刻开始」。"""
    out = []
    for i in range(i0, i1 + 1):
        if rec[i]["v"] <= 1e-6:
            continue
        out.append((i, rec[i]["hd"], rec[i]["v"], rec[i]["u"]))
    return out


def straightness(rec, i0: int) -> float:
    """从第 i0 帧起走完的整段，方向累计变化多少度（0 = 完美直线）。"""
    return turn(rec, i0, len(rec) - 1)


def ang_between(hd: float, uhd: float | None) -> float | None:
    """速度方向与滑移方向之间的夹角（度）。0 = 平行，90 = 垂直。"""
    if uhd is None:
        return None
    d = uhd - hd
    while d > 180:
        d -= 360
    while d < -180:
        d += 360
    return d


def fmt_angle(hd: float, uhd: float | None) -> str:
    a = ang_between(hd, uhd)
    return "  —  " if a is None else f"{a:6.1f}°"


def point_at_arc(rec, f: int, L: float):
    """从第 f 帧起沿轨迹走 L 像素弧长，返回 (x, y, 帧号)。"""
    acc = 0.0
    for i in range(f + 1, len(rec)):
        dx = rec[i]["x"] - rec[i - 1]["x"]
        dy = rec[i]["y"] - rec[i - 1]["y"]
        d = math.hypot(dx, dy)
        if acc + d >= L:
            t = (L - acc) / max(d, 1e-9)
            return (rec[i - 1]["x"] + dx * t, rec[i - 1]["y"] + dy * t, i)
        acc += d
    return None


# ---------------------------------------------------------------- 场景 A
def case_cushion(deg: float, speed_mps: float = 1.5):
    """定杆白球以 deg（相对库边法线）撞顶库。

    顶库在 y=0，法线朝 +y。入射方向 = (sin deg, -cos deg)。
    """
    a = math.radians(deg)
    speed = speed_mps * PX_PER_M
    cue = Ball("cue", 700.0, 500.0, is_cue=True)
    cue.vx = math.sin(a) * speed
    cue.vy = -math.cos(a) * speed
    cue.usx, cue.usy = cue.vx, cue.vy      # 定杆：中心击球 → 无自转，纯滑动起步
    rec, events = run([cue])
    r = rec["cue"]
    f = find_cushion(events, "cue")
    if f is None:
        return None
    v_before = r[f - 1]["v"]
    v_after = r[f]["v"]
    j = min(f + 60, len(r) - 1)
    extra = turn(r, f, j)
    leg, nxt = first_leg(r, f, events, "cue")
    return dict(
        deg=deg, v_before=v_before, v_after=v_after,
        ratio=v_after / max(v_before, 1e-9),
        extra=extra,
        slip_after=r[f]["u"],
        slip_ratio=r[f]["u"] / max(v_after, 1e-9),
        straight=leg,
        next_cushion=nxt,
    )


# ---------------------------------------------------------------- 场景 C
def case_cushion_then_ball(deg: float, arc: float = 300.0,
                           speed_mps: float = 1.6):
    """白球撞库 → 反弹后撞目标球。目标球摆在白球出库真实弧线上 arc 处。"""
    a = math.radians(deg)
    speed = speed_mps * PX_PER_M
    v0 = (math.sin(a) * speed, -math.cos(a) * speed)
    cue0 = Ball("cue", 420.0, 520.0, is_cue=True)
    cue0.vx, cue0.vy = v0
    cue0.usx, cue0.usy = v0          # 定杆：中心击球 → 无自转，纯滑动起步

    # --- 第一遍：只放白球，量出撞库后的真实弧线 ---
    rec0, ev0 = run([cue0])
    fc = find_cushion(ev0, "cue")
    if fc is None:
        return dict(why="白球没撞到库", fc=None, fc0=None)
    pt = point_at_arc(rec0["cue"], fc, arc)
    if pt is None:
        return dict(why=f"出库弧长不足 {arc:.0f}px（可能落袋了）", fc=fc, fc0=fc)
    tx, ty, _ = pt

    # --- 第二遍：目标球摆在那条弧线上，重跑 ---
    cue = Ball("cue", 420.0, 520.0, is_cue=True)
    cue.vx, cue.vy = v0
    cue.usx, cue.usy = v0
    tgt = Ball("red", tx, ty)
    rec, events = run([cue, tgt])
    fh = find_hits(events, "red")
    return dict(
        fc=fc, fh=fh, tgt_pos=(tx, ty), rec=rec, events=events,
        cue0=rec0["cue"], fc0=fc,
    )


def report_cushion_then_ball(deg: float, arc: float = 300.0):
    r = case_cushion_then_ball(deg, arc)
    if r.get("why"):
        print(f"  ── 入射 {deg}°：{r['why']} ──")
        return
    rec, events = r["rec"], r["events"]
    cue, red = rec["cue"], rec["red"]
    fh = r["fh"]
    print(f"  ── 入射 {deg}°，目标球摆在出库弧长 {arc:.0f}px 处 "
          f"({r['tgt_pos'][0]:.0f},{r['tgt_pos'][1]:.0f}) ──")
    if not fh:
        print("     目标球没被撞到")
        return
    f0 = fh[0]
    print(f"     白球撞库帧 {r['fc0']}；白球↔目标球碰撞帧 {fh}")
    # 撞上之前白球的状态
    c = cue[f0 - 1]
    print(f"     撞上前白球: v={c['v']:.0f} 方向{c['hd']:.1f}° "
          f"滑移u={c['u']:.0f} (u/v={c['u']/max(c['v'],1e-9):.2f}) "
          f"u与v夹角 {fmt_angle(c['hd'], c['uhd'])}")
    t = red[f0]
    print(f"     目标球被撞: v={t['v']:.0f} 方向{t['hd']:.2f}° "
          f"滑移u={t['u']:.0f} (u/v={t['u']/max(t['v'],1e-9):.2f}) "
          f"u与v夹角 {fmt_angle(t['hd'], t['uhd'])}")
    # 目标球撞库之前的那一段
    fc_red = find_cushion(events, "red")
    end = (fc_red - 1) if fc_red is not None else len(red) - 1
    leg_c, _ = first_leg(cue, f0, events, "cue")
    print(f"     目标球撞库帧 {fc_red}；"
          f"撞库前方向变化 {turn(red, f0, end):+.3f}°，"
          f"0.15s 内 {turn(red, f0, min(f0+60, end)):+.3f}°")
    print(f"     白球到下次撞库累计转向 {leg_c:+.3f}°")


def main() -> int:
    print("=" * 92)
    print("A. 定杆白球撞顶库：出库后的速度、残余滑移、额外弯")
    print("=" * 92)
    print(f"{'入射角':>6} {'入射v':>7} {'出库v':>7} {'反弹比':>7} "
          f"{'出库滑移u':>11} {'u/v':>7} {'0.15s内额外弯':>14} {'到下次撞库累计弯':>17}")
    for deg in (20, 30, 40, 50, 60):
        r = case_cushion(deg)
        if r is None:
            print(f"{deg:5d}°        ——")
            continue
        print(f"{deg:5d}° {r['v_before']:7.0f} {r['v_after']:7.0f} {r['ratio']:7.3f} "
              f"{r['slip_after']:11.0f} {r['slip_ratio']:7.2f} "
              f"{r['extra']:+13.2f}° {r['straight']:+16.2f}°")

    print()
    print("=" * 92)
    print("B. 对照组：定杆白球**不撞库**，直接正面撞目标球")
    print("=" * 92)
    cue = Ball("cue", 300.0, 350.0, is_cue=True)
    cue.vx, cue.vy = 900.0, 0.0
    cue.usx, cue.usy = cue.vx, cue.vy
    tgt = Ball("red", 620.0, 350.0)
    rec, events = run([cue, tgt])
    red = rec["red"]
    fh = find_hits(events, "red")
    f0 = fh[0]
    t = red[f0]
    leg_r, _ = first_leg(red, f0, events, "red")
    leg_c, _ = first_leg(rec["cue"], f0, events, "cue")
    print(f"  被撞帧 {f0}：目标球 v={t['v']:.0f} 方向{t['hd']:.2f}° "
          f"滑移u={t['u']:.0f}（u/v={t['u']/max(t['v'],1e-9):.2f}）")
    print(f"  目标球到下次撞库累计转向 {leg_r:+.3f}°（直线应为 0.000°）")
    print(f"  白球到下次撞库累计转向   {leg_c:+.3f}°")

    print()
    print("=" * 92)
    print("C. 白球撞库后再撞目标球：目标球还走直线吗？")
    print("=" * 92)
    for deg in (30, 45, 60):
        report_cushion_then_ball(deg)

    print()
    print("=" * 92)
    print("D. 目标球自己撞库：目标球走弯吗？")
    print("=" * 92)
    tgt = Ball("red", 700.0, 500.0)
    sp = 800.0
    a = math.radians(35.0)
    tgt.vx, tgt.vy = math.sin(a) * sp, -math.cos(a) * sp
    tgt.usx, tgt.usy = tgt.vx, tgt.vy
    rec, events = run([tgt])
    r = rec["red"]
    f = find_cushion(events, "red")
    leg, nxt = first_leg(r, f, events, "red")
    print(f"  撞库帧 {f}：出库 v={r[f]['v']:.0f}，滑移 u={r[f]['u']:.0f}"
          f"（u/v={r[f]['u']/max(r[f]['v'],1e-9):.2f}）")
    print(f"  出库后到下次撞库累计转向 {leg:+.3f}°")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

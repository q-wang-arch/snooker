"""不依赖 Qt 的自检脚本。

跑法：python tests/sim_test.py
覆盖：布局合法性、物理不穿透/不越界/能停住、袋口吃球、计分与犯规、摆球限制。
"""

from __future__ import annotations

import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import (  # noqa: E402
    BALL_D,
    BALL_D_MM,
    BALL_R,
    BALL_VALUES,
    BEST_OF_CHOICES,
    BEST_OF_DEFAULT,
    B_D_MM,
    B_R_LIMIT,
    CUSHION_E_MATERIAL,
    CUSHION_MU,
    CUSHION_NOSE_H_MM,
    CHARGE_TIME,
    CUSHION_SIN_T,
    ELEV_STEPS,
    FRICTION,
    GAP_CORNER,
    GAP_MIDDLE,
    MAX_SHOT_SPEED,
    MIN_SHOT_SPEED,
    PH,
    PHYS_DT,
    POCKET_CAPTURE,
    POCKETS,
    POT_FX_TIME,
    PW,
    PX_PER_M,
    PX_PER_MM,
    SEQUENCE,
    SHOT_SPEED_COMP,
    SIDE_SPIN_MAX,
    SLIDE_FRICTION,
    SPIN_EDGE,
    SPOTS,
    STOP_SPEED,
    TABLE_OX,
    TABLE_OY,
    WIN_W,
    cushion_restitution,
    elev_aim_sigma,
    jump_chance,
    nearest_pocket_index,
    past_mouth,
    spin_axes,
    squirt_rad,
)
from game.core import (  # noqa: E402
    STATE_AIM,
    STATE_OVER,
    STATE_PLACE,
    Game,
    build_world,
    elev_speed_factor,
    miscue_chance,
)
from game.physics import Ball, World, cushion_impulse  # noqa: E402
from game.rules import Match, Rules  # noqa: E402
from game.settings import (  # noqa: E402
    AIM_SENS_MAX,
    AIM_SENS_MIN,
    ARROW_LEN_MAX,
    ARROW_LEN_MIN,
    CHARGE_RATE_DEFAULT,
    CHARGE_RATE_MAX,
    CHARGE_RATE_MIN,
    FIELDS,
    POWER_CAP_MAX,
    POWER_CAP_MIN,
    Settings,
    aim_gain,
)
from game import settings_ui as sui  # noqa: E402
from game import physics as physics_mod  # noqa: E402

PASS = 0
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    global PASS
    if cond:
        PASS += 1
        print(f"  ok   {msg}")
    else:
        FAILS.append(msg)
        print(f"  FAIL {msg}")


def run_until_still(g: Game, max_frames: int = 3600) -> int:
    f = 0
    while f < max_frames:
        g.update(1 / 60)
        f += 1
        if not g.world.moving and g.state != "roll":
            return f
    return f


# ---------------------------------------------------------------- 布局
def test_layout() -> None:
    print("[布局]")
    w = build_world()
    reds = [b for b in w.balls if b.name == "red"]
    check(len(w.balls) == 22, "共 22 颗球（白 + 15 红 + 6 彩）")
    check(len(reds) == 15, "红球 15 颗")
    bad = []
    for i in range(len(w.balls)):
        for j in range(i + 1, len(w.balls)):
            a, b = w.balls[i], w.balls[j]
            if math.hypot(a.x - b.x, a.y - b.y) < BALL_D - 0.05:
                bad.append((a.name, b.name))
    check(not bad, f"开局无重叠（发现 {len(bad)} 对）")
    out = [
        b.name
        for b in w.balls
        if not (BALL_R - 0.1 <= b.x <= PW - BALL_R + 0.1)
        or not (BALL_R - 0.1 <= b.y <= PH - BALL_R + 0.1)
    ]
    check(not out, f"开局都在台面内（越界 {out}）")
    cue = w.cue
    from game.constants import in_d

    check(in_d(cue.x, cue.y), "白球在 D 区内")


# ---------------------------------------------------------------- 物理
def test_physics() -> None:
    print("[物理]")
    g = Game()
    g.set_pointer(SPOTS["pink"][0], PH / 2)  # 正对红球堆
    g.begin_charge()
    g.power = 1.0
    g.release()
    frames = run_until_still(g)
    check(not g.world.moving, f"满力开球后所有球停下（{frames} 帧 ≈ {frames/60:.1f}s）")

    alive = g.world.alive()
    out = [
        (b.name, round(b.x), round(b.y))
        for b in alive
        if not (-BALL_D <= b.x <= PW + BALL_D) or not (-BALL_D <= b.y <= PH + BALL_D)
    ]
    check(not out, f"活球都在台面范围内（越界 {out}）")

    overlap = []
    for i in range(len(alive)):
        for j in range(i + 1, len(alive)):
            a, b = alive[i], alive[j]
            d = math.hypot(a.x - b.x, a.y - b.y)
            if d < BALL_D - 0.6:
                overlap.append((a.name, round(d, 2)))
    check(not overlap, f"停下时没有球重叠（{len(overlap)} 处）")
    moved = max(
        (math.hypot(b.x - b.home_x, b.y - b.home_y) for b in alive if b.name == "red"),
        default=0.0,
    )
    check(moved > 120, f"开球把红球堆撞散（红球最大位移 {moved:.0f}px）")

    # 高速斜射不穿透库边
    w = World([Ball("cue", 700, 350, is_cue=True)])
    cue = w.cue
    cue.vx, cue.vy = 2300.0, 1700.0
    worst = 0.0
    for _ in range(900):
        w.step()
        worst = max(worst, cue.x, cue.y, PW - cue.x, PH - cue.y)
    check(worst > -BALL_D, f"极端速度下白球没有穿出库边（最小余量 {min(cue.x, cue.y):.1f}px）")

    # 袋口吃球
    w = World([Ball("cue", 700, 350, is_cue=True), Ball("red", 30, 30)])
    red = [b for b in w.balls if b.name == "red"][0]
    red.vx = red.vy = -140.0
    for _ in range(60):
        w.step()
    check(not red.alive, "滚进角袋的球被吃掉")

    # 袋口线：球心必须真的走进两颗袋角之间
    check(past_mouth(0, 10.0, 10.0), "袋口一侧算越线")
    check(not past_mouth(0, 100.0, 100.0), "台面中间不算越线")
    check(not past_mouth(0, 15.0, 20.0), "袋口外侧（还在台面上）不算越线")
    check(past_mouth(1, 700.0, 5.0) and past_mouth(1, 700.0, 60.0),
          "中袋的袋口线压在库边上，球心永远在袋口一侧")

    # 沿库边擦过角袋：没越过袋口线之前不许被吃
    w = World([Ball("cue", 700, 350, is_cue=True), Ball("red", BALL_R, 42.0)])
    red = [b for b in w.balls if b.name == "red"][0]
    red.vy = -600.0
    red.usy = -600.0
    y_die = None
    for _ in range(600):
        w.step()
        if not red.alive:
            y_die = red.y
            break
    check(y_die is not None, "贴库滚向角袋的球最终会掉")
    if y_die is not None:
        check(BALL_R + y_die <= GAP_CORNER + 1.0,
              f"越过袋口线之后才吃球（吃球点 x+y={BALL_R + y_die:.1f}，"
              f"袋口线 {GAP_CORNER:.0f}）")


def test_perf() -> None:
    print("[性能]")
    g = Game()
    g.set_pointer(SPOTS["pink"][0], PH / 2)
    g.begin_charge()
    g.power = 1.0
    g.release()
    t0 = time.perf_counter()
    n = 0
    while g.world.moving and n < 3000:
        g.update(1 / 60)
        n += 1
    cost = (time.perf_counter() - t0) / max(1, n) * 1000
    check(cost < 6.0, f"单帧物理耗时 {cost:.2f} ms（60fps 预算 16.7ms）")


# ---------------------------------------------------------------- 物理参数
def test_phys_constants() -> None:
    """物理参数必须落在实测区间里，反对"手感调参"。

    数值来源：Mathavan / Jackson / Parkin, *Am. J. Phys.* 09, 1-9（2009）——
    单相机高速摄影跟踪斯诺克球到 1 mm 精度，直接在斯诺克台上测得：
      · 滚动相减速度 0.124~0.126 m/s²（μ_roll = 0.0127~0.0129）
      · 滑动相减速度 1.75~2.40 m/s²（μ_slide = 0.178~0.245）
      · "滑动摩擦是滚动摩擦的 15~20 倍"
    Marlow（台球，米尺+秒表）给的是 μ 0.011~0.024；Alciatore TP B-2 给 0.010。
    库边恢复系数 0.6~0.9 且随速度下降（Dr. Dave 汇总）。
    """
    print("[物理参数]")
    g = 9.81
    px_per_m = 1000.0 * PW / 3569.0        # 1 米 = 多少逻辑像素
    mu_roll = FRICTION / (g * px_per_m)
    mu_slide = SLIDE_FRICTION / (g * px_per_m)

    # —— AJP 09 的直接实测值，写死成硬约束 ——
    decel_roll = FRICTION / px_per_m
    check(0.124 <= decel_roll <= 0.126,
          f"滚动减速度 = {decel_roll:.4f} m/s²（AJP 09 实测 0.124~0.126）")
    decel_slide = SLIDE_FRICTION / px_per_m
    check(1.75 <= decel_slide <= 2.40,
          f"滑动减速度 = {decel_slide:.2f} m/s²（AJP 09 实测 1.75~2.40）")
    ratio = decel_slide / decel_roll
    check(15.0 <= ratio <= 20.0,
          f"μ_slide / μ_roll = {ratio:.1f}（AJP 09 实测 15~20 倍）")
    # 宽松区间也留着（Marlow 台球数据），提醒这两个值不是随便来的
    check(0.010 <= mu_roll <= 0.025, f"滚动阻力 μ = {mu_roll:.4f}（台球实测 0.011~0.024）")
    check(0.15 <= mu_slide <= 0.40, f"滑动摩擦 μ = {mu_slide:.3f}（实测 0.15~0.40）")

    # 端到端守护：已经在纯滚动的 1 m/s 的球，应该滚约 4.0 m（≈1.1 个台长）。
    # 这一条是玩家直接看得见的量——常数对了但积分写错了，这里也会红。
    seg, pkt, pw0, ph0 = (physics_mod._CUSHION_SEGS, physics_mod._POCKET_SPECS,
                          physics_mod.PW, physics_mod.PH)
    try:
        physics_mod._CUSHION_SEGS = ()      # 摘掉库边与袋口 = 无限长台呢
        physics_mod._POCKET_SPECS = ()
        physics_mod.PW = physics_mod.PH = 1e7
        cue = Ball("cue", 0.0, 0.0, is_cue=True)
        w = World([cue])
        cue.vx = px_per_m                    # 1 m/s，且已经是纯滚动（u = 0）
        n = 0
        while w.moving and n < 20000:
            w.step(1 / 400)
            n += 1
        dist_m = cue.x / px_per_m
    finally:
        physics_mod._CUSHION_SEGS = seg
        physics_mod._POCKET_SPECS = pkt
        physics_mod.PW, physics_mod.PH = pw0, ph0
    check(3.85 <= dist_m <= 4.20,
          f"1 m/s 的纯滚动球滚 {dist_m:.2f} m（实测约 4.0 m ≈ 1.1 个台长）")

    # 中杆打出去，建立纯滚动的时间 = v / (3.5·μ_slide·g)（滑动相的理论解）
    v_px = 1700.0
    cue = Ball("cue", 300.0, PH / 2, is_cue=True)
    w = World([cue])
    cue.vx = v_px
    cue.usx = v_px
    n = 0
    while w.moving and n < 4000 and (cue.usx or cue.usy):
        w.step(1 / 400)
        n += 1
    t_roll = n / 400.0
    t_theory = (v_px / px_per_m) / (3.5 * mu_slide * g)
    check(abs(t_roll - t_theory) < t_theory * 0.10,
          f"中杆 {t_roll:.2f}s 后建立纯滚动（理论 {t_theory:.2f}s）")

    # ---- 库边恢复系数：直接对照 AJP 09 的 31 次实测拟合式 ----
    # 论文对 31 次垂直撞库（无侧旋、碰前纯滚动）拟合出
    #     y = -0.0877x² + 1.131x - 0.0953   (x 入射速度, y 反弹速度, m/s)
    # 即 e = y/x；实测区间 0.28~3.5 m/s，最佳拟合直线给出 e = 0.818。
    def paper_e(x: float) -> float:
        return -0.0877 * x + 1.131 - 0.0953 / x

    for v_ms in (0.3, 0.5, 1.0, 1.5, 2.0, 2.7, 3.5):
        e = cushion_restitution(v_ms * PX_PER_M)
        pe = paper_e(v_ms)
        check(abs(e - pe) < 0.01,
              f"库边恢复系数 {e:.3f} @ {v_ms} m/s（论文拟合 {pe:.3f}）")
    # 论文还报告了对 31 个实测点的**最佳拟合直线**给出 e = 0.818。
    # 把论文的二次式在实测区间上均匀采样再重新做一次直线拟合，斜率应当落回
    # 0.818 附近 —— 这说明二次式与直线结论是自洽的（两者不是两个独立数据源，
    # 直线只是二次式的粗略近似）。
    def paper_y(x: float) -> float:
        return -0.0877 * x * x + 1.131 * x - 0.0953

    xs = [0.28 + (3.5 - 0.28) * i / 30.0 for i in range(31)]
    ys = [paper_y(x) for x in xs]
    mx = sum(xs) / 31.0
    my = sum(ys) / 31.0
    slope = (sum((xs[i] - mx) * (ys[i] - my) for i in range(31))
             / sum((x - mx) ** 2 for x in xs))
    check(0.79 <= slope <= 0.84,
          f"论文二次式回代直线拟合斜率 {slope:.3f}（论文最佳拟合直线 0.818）")
    # 曲线形状是**单峰**的：论文图 9 也是先升后降（刚性库在低速端梯度 0.910，
    # 高速端因橡胶受压变形而下降），峰值落在 1 m/s 附近
    peak = max(range(60, 360), key=lambda i: cushion_restitution(i / 100.0 * PX_PER_M))
    check(0.80 <= peak / 100.0 <= 1.30,
          f"库边恢复系数峰值在 {peak / 100.0:.2f} m/s（论文拟合式峰值 1.04 m/s）")
    # 极低速端不能出现负值（多项式直接外推会给出负的荒谬结果）
    check(cushion_restitution(0.05 * PX_PER_M) > 0.45,
          f"极低速库边恢复系数 {cushion_restitution(0.05 * PX_PER_M):.3f}（不会为负）")

    # 无塞斜射：出射角略大于入射角、出射速度约为入射的 0.75~0.88
    def bounce(inc: float, speed: float = 1200.0):
        cue = Ball("cue", PW / 2, PH / 2, is_cue=True)
        w = World([cue])
        a = math.radians(inc)
        cue.vx, cue.vy = math.sin(a) * speed, -math.cos(a) * speed
        hit = False
        for _ in range(6000):
            w.step(1 / 400)
            if not hit and any(e[0] == "cushion" for e in w.events):
                hit = True
            if hit and cue.vy > 0.0:
                ang = math.degrees(math.atan2(abs(cue.vx), abs(cue.vy)))
                return ang, math.hypot(cue.vx, cue.vy) / speed
        return float("nan"), 0.0

    # 30° 入射（离法线）→ 出射约 21°：球被库边「压平」向库边方向。
    # 这就是论文 Fig.9(b) 里曲线整体**高于** y=x 的那条性质（出射角从切线起算时变大）。
    a30, r30 = bounce(30.0)
    check(18.0 <= a30 <= 25.0,
          f"30° 入射出射 {a30:.1f}°（论文 Fig.9(b) 同向偏移，约 21°）")
    check(0.82 <= r30 <= 0.90, f"碰库后速度剩 {r30:.3f}（论文 Fig.9 约 0.87）")

    # ---- 白球末段必须平滑减速，不能"突然刹车" ----
    # 用户反馈过"白球末尾停的好像有点快"。根因是滚动摩擦取得太大（μ 0.020），
    # 球整体滚得短；改成 AJP 09 实测的 0.0127 之后，末段自然拉长。
    # 这里量三件事：末段减速度恒定、末段距离与实测一致、截断不产生可见跳变。
    seg2 = physics_mod._CUSHION_SEGS
    pkt2 = physics_mod._POCKET_SPECS
    pw2, ph2 = physics_mod.PW, physics_mod.PH
    try:
        physics_mod._CUSHION_SEGS = ()
        physics_mod._POCKET_SPECS = ()
        physics_mod.PW = physics_mod.PH = 1e7
        cue = Ball("cue", 0.0, 0.0, is_cue=True)
        w = World([cue])
        cue.vx = 1000.0                       # 2.55 m/s，纯滚动
        tail: list[tuple[float, float]] = []
        last_v = cue.vx
        n = 0
        while w.moving and n < 20000:
            w.step(1 / 400)
            n += 1
            v = cue.vx
            if v < 100.0:                      # 只看末段（10% 初速以下）
                tail.append((n / 400.0, v))
            last_v = v
    finally:
        physics_mod._CUSHION_SEGS = seg2
        physics_mod._POCKET_SPECS = pkt2
        physics_mod.PW, physics_mod.PH = pw2, ph2

    check(len(tail) > 20, f"末段采样点够多（{len(tail)} 个）")
    # 末段减速度：除了最后一帧的硬截断，其余都应恒等于 FRICTION
    dvs = [abs(tail[i][1] - tail[i + 1][1]) * 400.0 for i in range(len(tail) - 1)]
    body = dvs[:-1]                          # 最后一帧是 STOP_SPEED 截断，不算
    if body:
        worst_dv = max(body)
        check(abs(worst_dv - FRICTION) < 1.0,
              f"末段匀减速 {worst_dv:.1f} px/s²（应恒为 FRICTION={FRICTION}）")
    # 末段距离（10% 初速 → 停）：AJP 09 实测 259mm
    v10 = 100.0
    d_tail_mm = (v10 ** 2) / (2 * FRICTION) / PX_PER_MM
    check(230.0 <= d_tail_mm <= 290.0,
          f"末段距离 {d_tail_mm:.0f}mm（实测 259mm）")
    # 硬截断丢掉的那一丁点距离必须远小于一个像素级可见量
    d_cut_mm = (STOP_SPEED ** 2) / (2 * FRICTION) / PX_PER_MM
    check(d_cut_mm < 1.0, f"停止截断丢掉 {d_cut_mm:.3f}mm（肉眼看不出来）")

    # ---- 仿真步数预算：真实一杆不能被 simulate() 的上限截断 ----
    # 摩擦变小后球滚得久，仿真步数从 1.2k 涨到 1.86k；补上库边鼻线高度的力矩之后
    # （球撞库后不再被"幻影滑移"急刹），撞库后的球能滚得更远，最坏一杆从 3238 步
    # 涨到 6176 步。上限不够的话，AI 拿到的是"球还在滚"的假局面，走位评估会看错落点。
    from game import ai as _ai
    sig = _ai.simulate.__defaults__ or ()
    check(sig and sig[0] >= 8500,
          f"simulate() 的步数上限留足余量（{sig[0] if sig else '?'} 步）")
    # 最坏的一杆（满力斜射）实测要 6000 步左右 —— 这里用一个更宽松的界来守住
    w_max = World([Ball("cue", 60.0, PH / 2, is_cue=True),
                   Ball("red", 700.0, PH / 2)])
    cu = w_max.balls[0]
    sp = MAX_SHOT_SPEED
    cu.vx = sp * math.cos(math.radians(30.0))
    cu.vy = sp * math.sin(math.radians(30.0))
    cu.usx, cu.usy = cu.vx, cu.vy
    mm = 0
    while w_max.moving and mm < 20000:
        w_max.step(1 / 400)
        mm += 1
    check(mm < (sig[0] if sig else 3600),
          f"满力斜射要 {mm} 步，在上限 {(sig[0] if sig else '?')} 步之内")


# ------------------------------------------- 库边鼻线高度：法向冲量的作用点
def _cushion_leg(deg: float, speed: float = 1200.0, rolling: bool = True):
    """定杆白球以 deg（相对库边法线）撞顶库，返回逐帧轨迹。

    顶库在 y=0，法线朝 +y，入射方向 = (sin deg, −cos deg)。
    rolling=True 时球是**纯滚动**抵达库边（u=0），这样能把「库边冲量本身
    带来多少滑移」和「球本来就在滑动相」两件事分开。
    """
    a = math.radians(deg)
    cue = Ball("cue", PW / 2, PH / 2, is_cue=True)
    cue.vx = math.sin(a) * speed
    cue.vy = -math.cos(a) * speed
    if rolling:
        cue.usx, cue.usy = 0.0, 0.0            # 纯滚动
    else:
        cue.usx, cue.usy = cue.vx, cue.vy      # 定杆：中心击球，纯滑动起步
    w = World([cue])
    rec = []
    for _ in range(8000):
        w.step(1 / 400)
        rec.append((cue.x, cue.y, cue.speed,
                    math.hypot(cue.usx, cue.usy),
                    math.degrees(math.atan2(cue.vy, cue.vx)),
                    cue.usx, cue.usy, cue.vx, cue.vy))
        if len(rec) > 400:
            break
    return rec


def _bounce_frame(rec) -> int | None:
    """撞库帧：速度方向第一次大翻转的那一帧。"""
    for i in range(1, len(rec)):
        d = rec[i][4] - rec[i - 1][4]
        while d > 180:
            d -= 360
        while d < -180:
            d += 360
        if abs(d) > 60.0:
            return i
    return None


def _leg_turn(rec, i0: int, i1: int | None = None) -> float:
    """从第 i0 帧起累计转了多少度（停球帧跳过，否则 atan2(0,0) 会造出假弯）。"""
    total = 0.0
    prev = None
    end = len(rec) if i1 is None else i1
    for i in range(i0, end):
        v = rec[i][2]
        if v <= STOP_SPEED:
            continue
        h = rec[i][4]
        if prev is not None:
            d = h - prev
            while d > 180:
                d -= 360
            while d < -180:
                d += 360
            total += d
        prev = h
    return total


def test_cushion_impact() -> None:
    """库边撞击：IMechE 2010 的三维撞击算法（法向冲量 + 切平面库仑摩擦）。

    背景（2026-11）：用户反馈「球碰库反弹速度不正常」。根因是同一个法向冲量
    被施加了两次 —— 先 `v -= (1+e)vn·n`，后面又 `v += dvn·n`，
    反弹速度成了入射的 (1+2e) ≈ 2.8 倍。

    同时换掉了两个凑出来的经验系数（切向保留 92%、侧旋按固定比例转成切向
    速度）：那样侧旋转平动时不带走角动量，库边等于给球做功，深侧旋下
    出库速度比入射还快。

    现在实现 Mathavan / Jackson / Parkin, Proc. IMechE Part C 224(9):1863-1873
    (2010) 第 2~3 章的撞击算法本身，本函数守住它的几条硬性质。

    约定：alpha 从**库边切线**起算（0° = 擦边、90° = 垂直撞库），与论文
    Fig.8/9/10 的横轴一致。
    """
    def state(v0, alpha, k_top=1.0, k_side=0.0):
        """按论文初始条件造球，再换到游戏坐标系（det=+1 的真旋转）。"""
        a = math.radians(alpha)
        v = v0 * PX_PER_M
        vx_p, vy_p = v * math.cos(a), v * math.sin(a)
        wx_p = -k_top * v / BALL_R * math.sin(a)
        wy_p = k_top * v / BALL_R * math.cos(a)
        wz_p = k_side * v / BALL_R
        b = Ball("probe", 0.0, 0.0)
        b.vx, b.vy = -vy_p, -vx_p
        b.wz = -wz_p
        b.usx = -(vy_p + BALL_R * wx_p)
        b.usy = -(vx_p - BALL_R * wy_p)
        return b, v

    def e_total(b):
        return (0.5 * (b.vx * b.vx + b.vy * b.vy)
                + 0.2 * ((b.vx - b.usx) ** 2 + (b.vy - b.usy) ** 2)
                + 0.2 * BALL_R * BALL_R * b.wz * b.wz)

    def shoot(v0, alpha, k_top=1.0, k_side=0.0):
        b, v = state(v0, alpha, k_top, k_side)
        e0 = e_total(b)
        cushion_impulse(b, 1.0, 0.0)
        sp = math.hypot(b.vx, b.vy)
        # 换回论文标架后，出射角 = atan2(vy_paper 的反号, vx_paper)；
        # vx_paper = -b.vy、vy_paper = -b.vx（见 state() 的坐标映射）。
        beta = math.degrees(math.atan2(b.vx, -b.vy))
        return sp / v, e_total(b) / e0, beta, b

    # 1) 垂直纯滚动撞库：反弹比必须 ≈ 0.92，绝不能超过 1
    #    论文 Fig.9 的 0.911、AJP 09 实测 1 m/s 处 0.904。
    #    这条就是「法向冲量只施加一次」的守护：重复施加会得到 ≈2.8。
    for v0 in (0.5, 1.0, 2.0, 3.5):
        r, _, _, _ = shoot(v0, 90.0)
        check(0.90 <= r <= 0.94,
              f"{v0} m/s 垂直纯滚动撞库反弹比 {r:.4f}（论文 0.911）")

    # 2) 撞库后的残余滑移：球出库还在「边滑边滚」，u/v 约 1.26
    #    （AJP 09 实测 u0/v0 ≈ 1.11；当成作用在球心会到 1.6 以上）
    _, _, _, bb = shoot(1.0, 90.0)
    ur = math.hypot(bb.usx, bb.usy) / math.hypot(bb.vx, bb.vy)
    check(1.15 <= ur <= 1.35, f"垂直撞库后 u/v = {ur:.3f}（实测约 1.11）")

    # 3) 纯滚动时速度损失最大在 40° 附近（论文定性结论 1）
    ratios = {a: shoot(1.0, float(a))[0] for a in range(0, 91, 5)}
    amin = min(ratios, key=ratios.get)
    check(30 <= amin <= 50, f"最小反弹比落在 α={amin}°（论文 40° 附近）")
    check(abs(ratios[0] - 1.0) < 1e-6, f"擦边（α=0）不损失速度：{ratios[0]:.6f}")
    check(ratios[90] > ratios[amin] + 0.04,
          f"垂直撞库 {ratios[90]:.3f} 明显高于最差角 {ratios[amin]:.3f}")

    # 4) 出射角只取决于入射角，与入射速度无关（论文定性结论 2）
    for a in (20, 40, 60, 80):
        angs = [shoot(v, float(a))[2] for v in (0.5, 1.0, 2.0, 3.5)]
        check(max(angs) - min(angs) < 1e-6,
              f"{a}° 出射角与速度无关（极差 {max(angs) - min(angs):.2e}°）")

    # 5) 出射角大于入射角（论文 Fig.9(b) 的曲线整体在 y=x 之上）
    for a in (20, 40, 60):
        beta = shoot(1.0, float(a))[2]
        check(beta > a, f"{a}° 入射出射 {beta:.2f}°（偏外侧，论文 Fig.9(b)）")

    # 6) 总能量（平动 + 自转）必须不增 —— 库边不能给球做功
    worst = 1.0
    for v0 in (0.3, 1.0, 3.0):
        for a in range(5, 91, 10):
            for kt in (-2.0, 0.0, 1.0, 2.0):
                for ks in (-2.0, 0.0, 2.0):
                    worst = max(worst, shoot(v0, float(a), kt, ks)[1])
    check(worst <= 1.0 + 1e-9, f"撞库最大能量比 {worst:.6f}（必须 ≤ 1）")

    # 7) 垂直撞库不应产生侧旋
    _, _, _, bb = shoot(1.0, 90.0)
    check(abs(bb.wz) < 1e-9, f"垂直撞库不产生侧旋 |ω_z| = {abs(bb.wz):.2e}")

    # 8) 侧旋能把自转能量换成平动：右塞 40° 出库速度 > 入库
    #    （论文 Fig.10 的 1.115）
    r_spin, _, _, _ = shoot(1.0, 40.0, 1.0, 2.0)
    check(1.08 <= r_spin <= 1.15,
          f"侧旋 k=+2、40° 出库 {r_spin:.4f}（论文 Fig.10 的 1.115）")

    # 9) 侧旋足够大时球会弹回原来那一侧（反弹角 > 90°，论文 Fig.10(b)）
    _, _, beta_back, _ = shoot(1.0, 90.0, 1.0, -2.0)
    check(beta_back > 95.0,
          f"k=−2 垂直撞库反弹角 {beta_back:.1f}°（> 90° = 弹回同侧）")

    # 10) 接触几何与材料参数必须由实测值推出来，不能是随手拍的数
    r_mm = BALL_D_MM / 2.0
    check(abs(CUSHION_SIN_T - (CUSHION_NOSE_H_MM - r_mm) / r_mm) < 1e-12,
          f"sinθ = {CUSHION_SIN_T:.6f}（由 h={CUSHION_NOSE_H_MM}mm、R={r_mm}mm 推出）")
    check(0.0 < CUSHION_MU < 0.5 and 0.9 < CUSHION_E_MATERIAL <= 1.0,
          f"μw={CUSHION_MU}、e={CUSHION_E_MATERIAL} 在合理区间")

    # 11) 端到端：真实 World.step 走一遍。
    #     出库瞬间球带着残余滑移（接触点在滑，u/v ≈ 1.03），台呢摩擦把它拽回
    #     纯滚动 —— 这段过渡里球**确实会走一点弯**，弯量由 (2/7)Δu 决定：
    #         |u₀| ≈ 1.03v、滑移方向与速度约 60°，(2/7)|u₀| ≈ 0.29v
    #         → 转角 ≈ atan(0.29·sin60° / (1 + 0.29·cos60°)) ≈ 12.5°
    #     45° 入射实测 12.7°，与解析值一致。这是真实现象（库边引发的走弯），
    #     不是 bug；修之前的 bug 是弯 −209°（画螺线），而且滑移永不衰减。
    #     所以这里守两件事：弯量在解析范围内、滑移结束后必须走直。
    for deg in (30, 45):
        rec = _cushion_leg(float(deg), 700.0, rolling=True)
        f0 = _bounce_frame(rec)
        if f0 is None:
            check(False, f"{deg}° 没撞到库边")
            continue
        t15 = _leg_turn(rec, f0, f0 + 60)
        check(abs(t15) < 16.0,
              f"{deg}° 出库后 0.15s 内弯 {t15:+.2f}°（残余滑移的真实量，上限约 16°）")
        # 滑移必须在 ~0.3s 内衰减到 0（纯滚动），此后方向不再变
        t_late = _leg_turn(rec, f0 + 130, len(rec))
        u_end = rec[min(f0 + 130, len(rec) - 1)][3]
        check(u_end < 1.0,
              f"{deg}° 出库 0.325s 后接触点速度 {u_end:.2f}（应已恢复纯滚动）")
        check(abs(t_late) < 1.5,
              f"{deg}° 恢复纯滚动后仍在弯 {t_late:+.2f}°（修之前是螺线）")


# ------------------------------------------- AJP 09 球球碰撞实测对照
# 论文：Mathavan / Jackson & Parkin, "Application of high-speed imaging to
# determine the dynamics of billiards", Am. J. Phys. 77 (2009) 788.
# Table I：纯滚动白球撞静止目标球，碰后**滑动相结束、恢复纯滚动**时的速度。
#
#   V m/s   α°   实测 Vc   实测 Vo   理论 Vc   理论 Vo   Vc误差%  Vo误差%
#   1.539  33.83   0.816     0.836     0.932     0.913    12.40     8.43
#   1.032  26.36   0.520     0.629     0.529     0.660     1.70     4.70
#   1.364  40.52   0.925     0.700     0.934     0.740     0.96     5.40
#   1.731  46.50   1.275     0.787     1.301     0.851     2.00     7.52
#   0.942  18.05   0.365     0.581     0.388     0.640     5.93     9.22
#
# 理论列来自 Wallace & Schroeder (1988)：刚体碰撞 + 台呢摩擦收敛回纯滚动。
# 实测比理论**系统性低 1.7%~12.4%**，论文归因于球间摩擦，并承认也可能
# 混进了侧旋的影响（实验里没能测到自转）。
#
# 这组数据在本项目里的作用是**外部基准**：本工程是 2D 简化模型，不可能逐项
# 复现"球间摩擦 + 残余侧旋 + 绒毛"的合成效果，但至少要落在实测附近，
# 而且不能随参数调整悄悄跑偏。
TABLE_I = (
    (1.539, 33.83, 0.816, 0.836, 0.932, 0.913),
    (1.032, 26.36, 0.520, 0.629, 0.529, 0.660),
    (1.364, 40.52, 0.925, 0.700, 0.934, 0.740),
    (1.731, 46.50, 1.275, 0.787, 1.301, 0.851),
    (0.942, 18.05, 0.365, 0.581, 0.388, 0.640),
)


def _impact_run(v_mps: float, alpha_deg: float):
    """跑一次球球碰撞，返回 (白球滚动速度, 目标球滚动速度, 白球方向, 目标球方向)。

    单位 m/s、度。库边和袋口都被摘掉（无限长台呢），摆位在台面正中，
    否则会被 `_collect_pockets` 的"出界兜底"判成进袋。
    """
    v = v_mps * PX_PER_M
    a = math.radians(alpha_deg)
    ox = oy = 5e6
    cue = Ball("cue", ox, oy, is_cue=True)
    obj = Ball("red", ox + (BALL_D + 1.0) * math.cos(a),
               oy + (BALL_D + 1.0) * math.sin(a))
    w = World([cue, obj])
    cue.vx, cue.vy = v, 0.0
    cue.usx, cue.usy = 0.0, 0.0        # 纯滚动：接触点滑移速度为零
    cr = orr = 0.0
    c_dir = o_dir = 0.0
    c_sl = o_sl = False
    for _ in range(4000):
        w.step(1 / 400)
        c_now = bool(cue.usx or cue.usy)
        o_now = bool(obj.usx or obj.usy)
        # 滑动相结束（u 归零）= 恢复纯滚动 = 论文的读数时刻
        if c_sl and not c_now and not cr:
            cr = cue.speed
            c_dir = math.degrees(math.atan2(cue.vy, cue.vx))
        if o_sl and not o_now and not orr:
            orr = obj.speed
            o_dir = math.degrees(math.atan2(obj.vy, obj.vx))
        c_sl, o_sl = c_now, o_now
        if not w.moving:
            break
    return ((cr or cue.speed) / PX_PER_M, (orr or obj.speed) / PX_PER_M,
            c_dir, o_dir)


def test_ajp09_impact() -> None:
    print("[AJP 09 球球碰撞实测对照]")
    seg = physics_mod._CUSHION_SEGS
    pkt = physics_mod._POCKET_SPECS
    pw0, ph0 = physics_mod.PW, physics_mod.PH
    try:
        physics_mod._CUSHION_SEGS = ()
        physics_mod._POCKET_SPECS = ()
        physics_mod.PW = physics_mod.PH = 1e7

        # 1) 理论公式必须精确复现论文的 Theoretical 列（否则下面的对照无从谈起）
        for v, al, _mc, _mo, th_c, th_o in TABLE_I:
            a = math.radians(al)
            vc = (5.0 / 7.0) * v * math.sqrt(1.8 * math.sin(a) ** 2 + 0.16)
            vo = (5.0 / 7.0) * v * math.cos(a)
            check(abs(vc - th_c) < 0.002,
                  f"理论 Vc {vc:.3f} @ V={v} α={al}°（论文 {th_c}）")
            check(abs(vo - th_o) < 0.002,
                  f"理论 Vo {vo:.3f} @ V={v} α={al}°（论文 {th_o}）")

        # 2) 本工程的碰撞结果要落在论文实测附近
        #    容差 15%：论文自己的"理论 vs 实测"最大差 12.4%（白球第一组），
        #    剩下那点余量留给实验里没测到的残余侧旋。
        errs_c: list[float] = []
        errs_o: list[float] = []
        seps: list[float] = []
        for v, al, mc, mo, _th_c, _th_o in TABLE_I:
            vc, vo, c_dir, o_dir = _impact_run(v, al)
            dc = (vc - mc) / mc * 100.0
            do = (vo - mo) / mo * 100.0
            errs_c.append(dc)
            errs_o.append(do)
            sep = abs(c_dir - o_dir)
            sep = min(sep, 360.0 - sep)
            seps.append(sep)
            check(abs(dc) < 15.0,
                  f"白球碰后 {vc:.3f} m/s vs 实测 {mc:.3f}（{dc:+.1f}%，V={v} α={al}°）")
            check(abs(do) < 15.0,
                  f"目标球碰后 {vo:.3f} m/s vs 实测 {mo:.3f}（{do:+.1f}%，V={v} α={al}°）")

        # 3) 分离角：90° 法则只在 e=1 时严格成立
        #    Bayes & Scott (1962) 在台呢上实测约 67°，在光滑肥皂玻璃上才 89.9°。
        check(all(s < 88.0 for s in seps),
              f"分离角都小于 90°（{[f'{s:.1f}' for s in seps]}）")
        avg_sep = sum(seps) / len(seps)
        check(45.0 <= avg_sep <= 78.0,
              f"平均分离角 {avg_sep:.1f}°（台呢实测约 67°，刚性体才 90°）")
    finally:
        physics_mod._CUSHION_SEGS = seg
        physics_mod._POCKET_SPECS = pkt
        physics_mod.PW, physics_mod.PH = pw0, ph0

    # 4) 7R/5 法则（Salazar & Sanchez-Lavega 1990，论文引用）：
    #    球只有在被水平击打、且击球点高度为台面上方 7R/5 时才**立即**开始纯滚动。
    #    击球点高度 7R/5 → 相对球心偏移 0.4R → u = v(1 − 2.5·b_y/R) = 0。
    cue = Ball("cue", 400.0, 350.0, is_cue=True)
    w = World([cue])
    g = _bare_game(w, 0.5, 0.0, 0.4, elev_i=0)      # 平杆，击球点在球心上方 0.4R
    g.release()
    check(abs(cue.usx) < 1e-6 and abs(cue.usy) < 1e-6,
          f"击球点在 7R/5 高度时碰后立即纯滚动（接触点滑移 {cue.usx:.3e}）")
    check(abs(cue.vx) > 0.0, "7R/5 高度击球后球确实在走")

    cue2 = Ball("cue", 400.0, 350.0, is_cue=True)
    w2 = World([cue2])
    g2 = _bare_game(w2, 0.5, 0.0, 0.0, elev_i=0)     # 中杆：全滑动起步
    g2.release()
    check(abs(cue2.usx) > 0.9 * abs(cue2.vx),
          f"中杆击球是全滑动起步（u={cue2.usx:.1f} v={cue2.vx:.1f}）")


# ---------------------------------------------------------------- 杆法
def _bare_game(world: World, power: float, sx: float, sy: float,
               elev_i: int = 1) -> Game:
    """绕开 __init__ 造一个"刚好能 release()"的 Game（不起窗口、不摆球）。

    elev_i 默认 1（10° 常规姿势）——平杆打不出弧线也打不出强低杆，跟真人一样。
    """
    g = Game.__new__(Game)
    g.world, g.on_event, g.state = world, None, "charge"
    g.power, g.spin_x, g.spin_y, g.aim, g.shots = power, sx, sy, 0.0, 0
    g.elev_i = elev_i
    g.miscue = False
    g.miscue_dev = 0.0
    g.miscue_risk_now = 0.0
    g.ai_hint = None
    g.acc = 0.0
    g.message, g.message_ttl = "", 0.0
    g.rules = Rules(world)
    g.rng = random.Random(20261124)
    return g


def _straight(power: float, sy: float, dist: float = 300.0, sx: float = 0.0,
              elev_i: int = 1):
    """白球正对红球打一杆，返回 (撞完之后的球心速度, 是否停下, 帧数)。

    >0 跟杆、<0 缩杆、≈0 定杆。量的是「滑动相结束、进入纯滚动那一刻」的速度，
    不是最终位移——摩擦按实测值（μ_roll 0.02）之后球会滚很远，最终位移会被
    库边反弹截断，量不出杆法强弱；这个速度有界，也正是真台上「打完这杆白球
    往前 / 往后走多快」的直接对应量。

    红球一碰就撤场：它撞库弹回来会二次碰撞，白球的位移就不再是杆法的功劳了。
    sy 是真实 b_y/R。
    """
    cue = Ball("cue", 400.0, 350.0, is_cue=True)
    red = Ball("red", 400.0 + dist, 350.0)
    w = World([cue, red])
    g = _bare_game(w, power, sx, sy, elev_i)
    g.release()

    hit = False
    v_after = None
    n = 0
    while w.moving and n < 8000:
        w.step(1 / 400)
        n += 1
        if not hit and any(e[0] == "hit" for e in w.events):
            hit = True
            red.alive = False
        elif hit and v_after is None and cue.usx == 0.0 and cue.usy == 0.0:
            v_after = cue.vx
    return (v_after if v_after is not None else 0.0), (not w.moving), n


def test_spin() -> None:
    print("[杆法]")
    # 0.45 就是真球的滑杆极限（b/R ≈ 0.51）内侧一点，再往外要靠抬杆
    mid, ok1, _ = _straight(0.5, 0.0, dist=240.0)
    high, ok2, _ = _straight(0.5, 0.45, dist=240.0)
    low, ok3, _ = _straight(0.5, -0.45, dist=240.0)

    check(abs(mid) < 220, f"中杆撞完基本定住，只剩轻微前爬（{mid:+.0f}px/s）")
    check(high > mid + 250, f"高杆比中杆更跟（{high:+.0f} vs {mid:+.0f}px/s）")
    check(low < mid - 250, f"低杆比中杆更收（{low:+.0f} vs {mid:+.0f}px/s）")
    check(low < -100, f"近距离低杆能倒回来（{low:+.0f}px/s）")
    check(ok1 and ok2 and ok3, "三种杆法最后都能停下，不会无限滑")

    # 远台杆法自然衰减（真实台球也是这样：同样的击球点，球走得越远、底旋被台呢磨掉越多）
    far_low, ok4, _ = _straight(0.5, -0.45, dist=460.0)
    check(far_low > low + 40, f"距离拉远后缩杆明显减弱（{low:+.0f} → {far_low:+.0f}px/s）")
    check(ok4, "远台低杆也能停住")

    # 力量越大缩杆越强：出杆越快，底旋越多（u 与 v 成正比），摩擦来不及磨掉
    p6, _, _ = _straight(0.6, -0.45, dist=300.0)
    p1, _, _ = _straight(1.0, -0.45, dist=300.0)
    check(p1 < p6 - 150, f"力量越大缩杆越强（0.6→{p6:+.0f}，1.0→{p1:+.0f}px/s）")

    # 抬杆会把杆法"打钝"：b⊥ = b_y·cosφ，立杆时 b⊥→0，只剩中杆。
    flat_low, _, _ = _straight(0.5, -0.45, dist=300.0, elev_i=0)
    steep_low, _, _ = _straight(0.5, -0.45, dist=300.0, elev_i=4)
    check(flat_low < -40, f"平杆低杆能缩回来（{flat_low:+.0f}px/s）")
    check(steep_low > flat_low + 60,
          f"抬得越立，低杆越钝（平杆 {flat_low:+.0f} → 45° {steep_low:+.0f}px/s）")
    check(abs(steep_low) < abs(flat_low) * 0.6,
          f"立杆时杆法只剩不到六成（{steep_low:+.0f} vs {flat_low:+.0f}px/s）")
    check(elev_speed_factor(45.0) < 0.80, "抬杆也要损失前冲力")

    # 侧塞改变碰库出库角
    def cushion_angle(sx: float) -> float:
        cue = Ball("cue", 700.0, 350.0, is_cue=True)
        w = World([cue])
        ang = math.radians(-38.0)
        cue.vx = math.cos(ang) * 700.0
        cue.vy = math.sin(ang) * 700.0
        cue.wz = -sx * SIDE_SPIN_MAX
        n = 0
        out = None
        while w.moving and n < 4000:
            w.step(1 / 400)
            n += 1
            if out is None and any(e[0] == "cushion" for e in w.events):
                out = math.degrees(math.atan2(cue.vy, cue.vx))
        return out if out is not None else float("nan")

    a_left = cushion_angle(-1.0)
    a_none = cushion_angle(0.0)
    a_right = cushion_angle(1.0)
    # 量级说明：这里守的是「方向对、量级物理」，不再是旧模型凑出来的 8°。
    #   旧模型把侧旋按 CUSHION_SPIN_GAIN=0.55 直接折成切向速度、却不扣角动量，
    #   所以侧塞一大出库速度能比入射还快（库边凭空做功）。
    #   现在按 IMechE 2010 的切平面库仑摩擦算：侧塞对出库角的灵敏度是
    #     α=38° 时 k_side=1 → 偏 6.5°；k_side=2 → 偏 12.0°（论文 Fig.10 的斜率）
    #   而游戏当前侧塞上限 SIDE_SPIN_MAX=26 rad/s 只相当于 k_side≈0.38
    #   （物理上限 (5/2)(b/R)=1.25），再叠上飞行途中 0.55/s 的侧旋衰减，
    #   到库边只剩 ~0.2，所以实测只有约 1°。
    #   这是「游戏侧塞偏弱」的问题，不是库边模型的问题（见 README）。
    check(
        0.3 < a_left - a_right < 3.0,
        f"左右塞碰库出库角不同（左 {a_left:.1f}° / 中 {a_none:.1f}° / 右 {a_right:.1f}°）",
    )
    check(a_left > a_none > a_right, "侧塞方向单调：左塞偏左、右塞偏右")

    # 满力低杆开球：球堆炸开后仍能全部停下
    g = Game()
    g.set_pointer(SPOTS["pink"][0], PH / 2)
    g.spin_y = -0.45
    g.begin_charge()
    g.power = 1.0
    g.release()
    n = 0
    while g.world.moving and n < 3000:
        g.update(1 / 60)
        n += 1
    check(not g.world.moving, f"满力低杆开球后所有球停下（{n} 帧）")


def throw_deg(cut_deg: float, sx: float = 0.0, speed: float = 900.0,
              lead: float = 0.0) -> float:
    """白球沿 +x 击打目标球，返回目标球相对几何线（球心连线）的偏差（度，正 = 屏幕下方）。

    两球按"刚好贴合"起手，所以 speed 就是撞球瞬间的速度，不含行进掉速。
    lead 让白球在接触点往回退几像素——几何完全不变，只改接触落在子步的哪个相位，
    用来检查碰撞法线有没有跟着相位漂。
    """
    cut = math.radians(cut_deg)
    obx, oby = 560.0, 350.0
    cue = Ball("cue", obx - BALL_D * math.cos(cut) - lead,
               oby - BALL_D * math.sin(cut), is_cue=True)
    ob = Ball("red", obx, oby)
    w = World([cue, ob])
    cue.vx, cue.usx = speed, speed
    cue.wz = -sx * SIDE_SPIN_MAX
    cue.tilt = 0.0          # 隔离弧线，只看拨球
    n = 0
    while not ob.speed and n < 400:
        w.step(1 / 400)
        n += 1
    if not ob.speed:
        return float("nan")
    return math.degrees(math.atan2(ob.vy, ob.vx)) - cut_deg


def test_throw_swerve() -> None:
    print("[拨球/弧线]")

    def throw(cut_deg: float, sx: float, speed: float = 900.0) -> float:
        return throw_deg(cut_deg, sx, speed)

    # 满球对心：右塞把目标球带向玩家左侧（屏幕上方 = 负），左塞反之
    t_none = throw(0.0, 0.0)
    t_left = throw(0.0, -1.0)
    t_right = throw(0.0, 1.0)
    check(abs(t_none) < 0.05, f"正面对心、无塞时不偏（{t_none:+.2f}°）")
    check(t_right < -1.5, f"右塞把目标球带向左侧（{t_right:+.2f}°）")
    check(t_left > 1.5, f"左塞把目标球带向右侧（{t_left:+.2f}°）")
    check(abs(abs(t_left) - abs(t_right)) < 0.3, "左右塞对称")
    check(abs(t_left) < 6.0, f"拨球角度在真实范围内（{abs(t_left):.1f}° < 6°）")

    # 切球就算无塞也会被带偏（cut-induced throw），方向朝主球的来路
    c_none = throw(30.0, 0.0)
    check(c_none < -1.0, f"无塞切球也会被带薄（30° 切角偏 {c_none:+.2f}°）")

    # 侧塞叠在切球上：右塞更薄、左塞回推，顺序必须单调
    # （三者必须取同一个切角来比——以前这里 c_none 用的是 30°，纯属巧合过关）
    n15 = throw(15.0, 0.0)
    c_left = throw(15.0, -1.0)
    c_right = throw(15.0, 1.0)
    check(
        c_right < n15 < c_left,
        f"切入角上侧塞方向正确（左 {c_left:+.2f}° / 中 {n15:+.2f}° / 右 {c_right:+.2f}°）",
    )
    check(c_left > 0 > n15, f"左塞足量时能把拨球推过零点（{c_left:+.2f}°）")

    # 接触相位：几何不变、只把白球往回退几像素，结果不该变（子步内的接触时刻修正）
    leads = (0.0, 0.6, 1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
    lead_vals = [throw_deg(30.0, 0.0, 2300.0, lead) for lead in leads]
    spread = max(lead_vals) - min(lead_vals)
    check(spread < 0.1, f"满力下拨球不随接触相位漂（{len(leads)} 相位极差 {spread:.3f}°）")

    # 目标球会分到一点反向自转（真实存在），但远小于主球
    cue = Ball("cue", 300.0, 350.0, is_cue=True)
    ob = Ball("red", 580.0, 350.0)
    w = World([cue, ob])
    cue.vx, cue.usx = 900.0, 900.0
    cue.wz, cue.tilt = -SIDE_SPIN_MAX, 0.0
    n = 0
    while not ob.speed and n < 4000:
        w.step(1 / 400)
        n += 1
    check(ob.wz > 0 > cue.wz, f"右塞撞完：主球 wz={cue.wz:+.1f}、目标球 wz={ob.wz:+.1f}（反向）")
    check(abs(ob.wz) < abs(cue.wz) * 0.6, "目标球只分到小部分自转")

    def swerve(sx: float, speed: float = 1100.0, dist: float = 1000.0) -> float:
        cue = Ball("cue", 120.0, 350.0, is_cue=True)
        w = World([cue])
        cue.vx, cue.usx = speed, speed
        cue.set_side_spin(-sx * SIDE_SPIN_MAX, 0.2, 1.0, 0.0)
        y0, n = cue.y, 0
        while n < 4000 and cue.x - 120.0 < dist:
            w.step(1 / 400)
            n += 1
        return cue.y - y0

    s_right = swerve(1.0)
    s_left = swerve(-1.0)
    s_mid = swerve(0.0)
    s_half = swerve(0.5)
    check(abs(s_mid) < 0.5, f"无塞走直线（偏移 {s_mid:+.1f}px）")
    check(s_right > 15.0, f"右塞向右走弧线（{s_right:+.1f}px / 1000px）")
    check(s_left < -15.0, f"左塞向左走弧线（{s_left:+.1f}px / 1000px）")
    check(abs(s_right + s_left) < 3.0, "左右弧线对称")
    check(s_right < 120.0, f"弧线量级合理（不是拐弯球，{s_right:.0f}px < 120px）")
    check(abs(s_half) < abs(s_right) * 0.75, "塞越小弧线越小")

    # 没有转轴倾角（没被杆打过的球）不会走弧线
    cue = Ball("cue", 120.0, 350.0, is_cue=True)
    w = World([cue])
    cue.vx, cue.usx = 900.0, 900.0
    cue.wz, cue.tilt = -SIDE_SPIN_MAX, 0.0
    y0, n = cue.y, 0
    while n < 4000 and cue.x - 120.0 < 800.0:
        w.step(1 / 400)
        n += 1
    check(abs(cue.y - y0) < 0.5, f"纯竖直自转不走弧线（偏移 {cue.y - y0:+.2f}px）")

    # 静止的球不会因为自转而自己跑起来
    cue = Ball("cue", 700.0, 350.0, is_cue=True)
    w = World([cue])
    cue.wz, cue.tilt = SIDE_SPIN_MAX, 1.0
    for _ in range(400):
        w.step(1 / 400)
    check(
        abs(cue.x - 700.0) < 0.01 and abs(cue.y - 350.0) < 0.01,
        "停着的球不会靠侧旋自己移动",
    )


# ---------------------------------------------------------------- 拨球的速度依赖
def test_throw_speed() -> None:
    print("[拨球的速度依赖]")
    speeds = (300, 600, 900, 1400, 1900, 2300)
    row = [abs(throw_deg(30.0, 0.0, s)) for s in speeds]
    check(
        all(row[i] > row[i + 1] for i in range(len(row) - 1)),
        "切球拨球随速度单调变小（" + " / ".join(f"{v:.2f}" for v in row) + "°）",
    )
    check(3.6 < row[0] < 4.8, f"慢球拨球接近真台量级（300px/s → {row[0]:.2f}°）")
    check(row[-1] < 2.2, f"快球几乎擦不动（2300px/s → {row[-1]:.2f}°）")
    check(row[0] / row[-1] > 1.8, f"首尾比 {row[0] / row[-1]:.1f}×，低速偏得多、高速偏得少")

    side = [abs(throw_deg(0.0, 1.0, s)) for s in speeds]
    check(
        all(side[i] > side[i + 1] for i in range(len(side) - 1)),
        "侧塞拨球同样随速度变小（" + " / ".join(f"{v:.2f}" for v in side) + "°）",
    )
    check(side[0] > 3.6 and side[-1] < 1.2, f"满塞偏角 {side[0]:.2f}° → {side[-1]:.2f}°")

    # 中间不能有台阶：细扫一遍，任何一处回升都说明库仑上限的切换点没抹平
    fine = [abs(throw_deg(30.0, 0.0, s)) for s in range(300, 2400, 50)]
    rise = max((fine[i + 1] - fine[i] for i in range(len(fine) - 1)), default=0.0)
    check(rise < 0.02, f"速度曲线平滑，没有切换点台阶（最大回升 {rise:+.3f}°）")


def test_miscue() -> None:
    print("[滑杆]")
    bx0, by0 = spin_axes(0.0)
    check(abs(bx0 - B_R_LIMIT) < 1e-9,
          f"平杆横半轴 = 摩擦锥极限 b/R {bx0:.3f}（μ=0.6 推出的 sin(atan μ)）")
    check(abs(miscue_chance(0.0, 0.0) - 0.0) < 1e-12, "中杆不可能滑杆")
    check(miscue_chance(0.0, bx0) == 0.0, "正好压在摩擦锥边界上还不滑（ρ = 1）")
    check(miscue_chance(0.0, 1.0) == 1.0, "打到球面边缘（b/R=1）必然滑杆")
    check(miscue_chance(1.0, 0.0) == 1.0, "横向打到球面边缘也必滑")
    check(miscue_chance(0.0, 0.70) == 1.0, "平杆下超出锥 25% 以上，轻推也救不回来")

    p_close = miscue_chance(0.0, 0.55)
    p_far = miscue_chance(0.0, 0.62)
    check(0.0 < p_close < 0.35, f"刚越界只是小风险（b/R=0.55 → {p_close:.0%}）")
    check(p_close < p_far < 1.0, f"越过界越多越危险（b/R=0.62 → {p_far:.0%}）")
    check(
        miscue_chance(0.0, 0.6, 0.0, 1.0) > miscue_chance(0.0, 0.6, 0.0, 0.2) + 0.02,
        "同一击球点，发力越猛越容易滑",
    )

    # 抬杆扩大安全区：同一个 b_y，立杆时落在锥内，平杆时已经在锥外
    _, by45 = spin_axes(45.0)
    check(by45 > by0 * 1.3, f"抬到 45° 时竖直半轴 {by0:.2f} → {by45:.2f}R")
    check(miscue_chance(0.0, 0.7, 0.0) == 1.0, "平杆打 b_y=0.7 必滑")
    check(miscue_chance(0.0, 0.7, 45.0) == 0.0,
          "同一个点，抬到 45° 就干净了（这才是抬杆的实际意义）")
    p_edge = miscue_chance(0.0, 0.80, 45.0)
    check(0.0 < p_edge < 1.0, f"再往外一点只是勉强能打（b_y=0.80 @45° → {p_edge:.0%}）")
    check(spin_axes(0.0)[0] == spin_axes(45.0)[0], "横向半轴不受抬杆影响（垂直于杆轴）")

    # 必滑的那一杆：右塞横向拉到球面边缘，力量应该掉一大半、方向被甩向左侧
    g = Game(seed=1)
    g.set_spin(SPIN_EDGE, 0.0)
    g.begin_charge()
    g.power = 1.0
    g.release()
    check(g.miscue, "击球点拉到球面边缘，这一杆一定滑")
    cue = g.world.cue
    nominal = (140.0 + (2300.0 - 140.0)) * 1.42 * elev_speed_factor(g.elev_deg())
    check(cue.speed < nominal * 0.55, f"滑杆后力量只剩 {cue.speed / nominal:.0%}")
    check(cue.vy < 0.0 and -6.0 < g.miscue_dev < -0.8,
          f"右塞滑杆把球甩向左（{g.miscue_dev:+.1f}°）")
    check("滑杆" in g.message, f"有明确提示：{g.message}")
    run_until_still(g)
    check(not g.world.moving, "滑杆之后这一杆能正常结算，不会卡住")

    # 安全区内连打 200 杆：一次都不滑（概率严格为 0，不是"很低"）
    g2 = Game(seed=99)
    bad = 0
    for _ in range(200):
        g2.set_spin(0.0, -0.45)
        g2.begin_charge()
        g2.power = 1.0
        g2.release()
        bad += 1 if g2.miscue else 0
        g2.reset()
    check(bad == 0, "安全区内打 200 杆，一次都没滑")

    # 统计检验：把 b_x 取到 ρ=1.12，实测滑杆率要落在理论值附近
    elev = 10.0
    bxt = 1.12 * spin_axes(elev)[0]
    p = miscue_chance(bxt, 0.0, elev, 1.0)
    g3 = Game(seed=7)
    hits = 0
    n = 400
    for _ in range(n):
        g3.set_spin(bxt, 0.0)
        g3.begin_charge()
        g3.power = 1.0
        g3.release()
        hits += 1 if g3.miscue else 0
        g3.reset()
    rate = hits / n
    check(abs(rate - p) < 0.07,
          f"ρ=1.12 实测滑杆率 {rate:.0%}，理论 {p:.0%}（{n} 杆）")

    # 抬杆后同一个击球点的风险要下降（这是玩家能操作的"安全区扩大"）
    check(miscue_chance(0.0, 0.60, 20.0, 1.0) < miscue_chance(0.0, 0.60, 0.0, 1.0),
          "抬杆能降低同一个击球点的滑杆风险")


# ---------------------------------------------------------------- squirt / 打跳
def test_squirt_jump() -> None:
    print("[出杆偏出与打跳]")
    check(squirt_rad(0.0) == 0.0, "中杆不会偏出")
    right = math.degrees(squirt_rad(B_R_LIMIT))
    left = math.degrees(squirt_rad(-B_R_LIMIT))
    check(abs(right + left) < 1e-9, "左右塞的偏出对称")
    check(2.6 < abs(right) < 3.8, f"满塞偏出 {abs(right):.2f}°（真实约 3°）")
    check(math.degrees(squirt_rad(B_R_LIMIT * 0.5)) < abs(right) * 0.75,
          "偏出与 b/R 成正比，不是线性到满塞就饱和")

    # 右塞（spin_x>0）出杆后白球应朝瞄准线的**另一侧**偏
    g = Game(seed=3)
    g.set_spin(0.0, 0.0)
    g.aim = 0.0
    g.begin_charge()
    g.power = 0.5
    g.release()
    cue = g.world.cue
    base = math.degrees(math.atan2(cue.vy, cue.vx))
    check(abs(base) < 1e-9, "中杆出射方向 = 瞄准方向")

    g2 = Game(seed=3)
    g2.set_spin(0.5, 0.0)
    g2.aim = 0.0
    g2.begin_charge()
    g2.power = 0.5
    g2.release()
    cue2 = g2.world.cue
    off = math.degrees(math.atan2(cue2.vy, cue2.vx))
    check(off * right > 0 and abs(off) > 1.0,
          f"右塞实测偏出 {off:+.2f}°，方向与 squirt_rad 一致")
    check(abs(off - right * 0.5 / B_R_LIMIT) < 0.35,
          f"b/R=0.5 实测 {off:+.2f}° 与理论 "
          f"{math.degrees(squirt_rad(0.5)):+.2f}° 对得上")

    # 瞄准提示必须画同一条线：travel_dir 就是出杆后的真实方向
    g3 = Game(seed=5)
    g3.set_spin(-0.45, 0.0)
    g3.aim = 0.7
    g3.begin_charge()
    g3.power = 0.6
    g3.release()
    c3 = g3.world.cue
    tx, ty = g3.travel_dir()
    real = math.atan2(c3.vy, c3.vx)
    check(abs(math.atan2(ty, tx) - real) < 1e-9,
          "瞄准用的 travel_dir 与实际出射方向完全一致（否则带塞必然骗人）")

    # 抬杆放大出杆方向的离散度
    check(elev_aim_sigma(0.0) == 0.0, "平杆出杆方向没有额外抖动")
    check(elev_aim_sigma(ELEV_STEPS[-1]) > 1.0,
          f"几乎立杆时方向标准差 {elev_aim_sigma(ELEV_STEPS[-1]):.2f}°")
    check(elev_aim_sigma(20.0) < elev_aim_sigma(45.0), "抬得越高越不直")
    spreads = {}
    for e_i in (1, 4):
        g4 = Game(seed=21)
        g4.set_elev_index(e_i)
        angs = []
        for _ in range(120):
            g4.set_spin(0.0, 0.0)
            g4.begin_charge()
            g4.power = 0.5
            g4.release()
            angs.append(math.degrees(math.atan2(g4.world.cue.vy, g4.world.cue.vx)))
            g4.reset()
        spreads[e_i] = max(angs) - min(angs)
    check(spreads[4] > spreads[1] * 3.0,
          f"立杆出杆方向散得开（平杆 {spreads[1]:.2f}° → 立杆 {spreads[4]:.2f}°）")

    # 打跳：只有立杆打下沿才会
    check(jump_chance(0.0, -0.5) == 0.0, "平杆不会把球打跳")
    check(jump_chance(10.0, -0.5) == 0.0, "常规档也还不够立")
    check(jump_chance(45.0, 0.4) == 0.0, "立杆打高杆不会跳（力是往下压的）")
    check(jump_chance(45.0, -0.5) > 0.1,
          f"立杆打低杆有 {jump_chance(45.0, -0.5):.0%} 的概率把球顶起来")
    jumps = 0
    g5 = Game(seed=33)
    for _ in range(80):
        g5.set_elev_index(4)          # reset() 会把抬杆档位还原，每杆都要重设
        g5.set_spin(0.0, -0.45)
        g5.begin_charge()
        g5.power = 1.0
        g5.release()
        jumps += 1 if g5.jumped else 0
        g5.reset()
    check(jumps > 0, f"80 杆里打跳 {jumps} 次（不是死数，但确实会发生）")


# ---------------------------------------------------------------- 赛制
def test_match() -> None:
    print("[赛制与单杆最高分]")
    m = Match(3)
    check(m.frames_needed == 2, "3 局 2 胜")
    check(m.breaker == 0, "第 1 局玩家 1 开球")
    m.record_frame(0)
    check(m.frames_won == [1, 0] and not m.over, "赢一局 1:0，比赛还没结束")
    m.next_frame()
    check(m.frame_no == 2 and m.breaker == 1, "第 2 局换人开球")
    m.record_frame(0)
    check(m.over and m.winner == 0, "2 胜后比赛结束（3 局 2 胜）")

    m7 = Match(7)
    check(m7.frames_needed == 4, "7 局 4 胜")

    # 单杆最高分：红彩交替连续进球累加，换手清零，但纪录留着
    g = Game(seed=3)
    r = g.rules
    reds = [b for b in g.world.balls if b.name == "red"]
    blue = next(b for b in g.world.balls if b.name == "blue")
    total = 0
    for i, (b, val, nm) in enumerate((
        (reds[0], 1, "红球"), (blue, 5, "蓝球"), (reds[1], 1, "红球"),
    )):
        r.begin_shot()
        r.note_contact(g.world.cue, b)
        r.note_pot(b)
        b.alive = False
        r.end_shot()
        total += val
        check(r.breaks[0] == total, f"连进第 {i + 1} 颗（{nm}），单杆 {r.breaks[0]} 分")
    check(g.match.high_breaks[0] == 7, "最高单杆纪录同步到 7")
    # 打丢一杆 → 换手，单杆清零
    r.begin_shot()
    r.end_shot()
    check(r.breaks[0] == 0, "换手后本杆单杆清零")
    check(g.match.high_breaks[0] == 7, "但最高单杆纪录还在（7 分）")

    # 整场重开要清纪录，下一局只清本局
    g.next_frame()
    check(g.match.high_breaks[0] == 7, "开下一局时最高单杆保留")
    check(g.rules.scores == [0, 0], "下一局比分归零")
    g.reset()
    check(g.match.high_breaks == [0, 0] and g.match.frames_won == [0, 0],
          "整场重开才清掉局分与最高单杆")

    # 一局打完 → 状态机进入 over，空格能开下一局
    g2 = Game(best_of=3)
    g2.rules.over = True
    g2.rules.winner = 0
    g2.match.record_frame(0)
    g2.state = STATE_OVER
    check(g2.next_frame(), "局间可以开下一局")
    check(g2.state == STATE_AIM and g2.match.frame_no == 2, "开新局后回到瞄准、局号 +1")
    g3 = Game(best_of=1)
    g3.rules.over = True
    g3.match.record_frame(0)
    check(not g3.next_frame(), "1 局制打完就没有下一局了")


# ---------------------------------------------------------------- AI
def test_ai() -> None:
    print("[AI]")
    from game import ai as aimod

    g = Game(seed=11)
    shot = aimod.plan(g.world, g.rules)
    check(shot is not None, "开局 AI 能给出一个方案")
    if shot is None:
        return
    check(0.0 <= shot.power <= 1.0, f"力度在合法区间（{shot.power:.0%}）")
    check(abs(shot.spin_x) <= 1.0 and abs(shot.spin_y) <= 1.0,
          f"击球点按 b/R 给（{shot.spin_x:+.2f}, {shot.spin_y:+.2f}）")
    check(miscue_chance(shot.spin_x, shot.spin_y, shot.elev_deg, shot.power) < 0.05,
          "AI 选的杆法基本不会滑杆（它自己算过风险）")

    # 摆在半台、正前方有角袋的红球：AI 应该能找到"红球→袋口"，且仿真里真进
    cue = Ball("cue", 400.0, 350.0, is_cue=True)
    red = Ball("red", 1000.0, 350.0)
    w = World([cue, red])
    r = Rules(w)
    cands = aimod.candidates(w, cue, red)
    check(cands, f"半台红球有 {len(cands)} 个可行袋口")
    best = max(cands, key=lambda s: s.prob)
    check(best.prob > 0.15, f"最优候选成功率 {best.prob:.0%}")
    # 真的打一杆：物理复核层要能把几何候选里的球打进
    def pots(s) -> bool:
        res = aimod.simulate(w, s)
        return "red" in res["potted"] and not res["cue_potted"]

    hit = [s for s in cands if pots(s)]
    check(hit, f"几何候选中至少有一杆在物理仿真里真进袋（{len(hit)}/{len(cands)}）")
    if hit:
        best_hit = max(hit, key=lambda s: s.prob)
        check(best_hit.prob > 0.15, f"进袋那杆的成功率 {best_hit.prob:.0%}")

    # 拨球补偿：几何线要往薄的方向挪一点点（不能挪多，也不能不挪）
    probe = max(cands, key=lambda s: s.prob)
    px, py = 1400.0, 0.0 if probe.pocket_i == 2 else 700.0
    ux, uy = aimod._unit(px - red.x, py - red.y)
    geom = math.atan2((red.y - uy * BALL_D) - cue.y, (red.x - ux * BALL_D) - cue.x)
    d_comp = math.degrees(probe.aim - geom)
    check(0.0 < abs(d_comp) < 0.6,
          f"拨球补偿角小而必要（{d_comp:+.2f}°，牛顿解不该过冲）")

    # 闭式出射角 vs 真物理：贴身起手（速度不打折，才能公平对比）
    for cut_deg in (5.0, 15.0, 30.0, 42.0, 60.0):
        ang = math.radians(cut_deg)
        lead, off = BALL_D * math.cos(ang), BALL_D * math.sin(ang)
        c4 = Ball("cue", 400.0, 350.0, is_cue=True)
        o4 = Ball("red", 400.0 + lead + 0.05, 350.0 + off)
        w4 = World([c4, o4])
        c4.vx, c4.usx = 900.0, 900.0
        m = 0
        while not o4.speed and m < 600:
            w4.step(1 / 400)
            m += 1
        pred4 = aimod._exit_angle(
            0.0, Ball("cue", 400.0, 350.0, is_cue=True),
            Ball("red", 400.0 + lead, 350.0 + off), 900.0, 0.0)
        e = math.degrees(pred4 - math.atan2(o4.vy, o4.vx))
        check(abs(e) < 0.15, f"{cut_deg:.0f}° 切角：闭式出射角与实测差 {e:+.2f}°")

    # 走位前瞻要认规则：打完红球，下一杆只能打彩球
    w5 = World([Ball("cue", 300.0, 350.0, is_cue=True)])
    for nm in SEQUENCE:
        w5.balls.append(Ball(nm, SPOTS[nm][0], SPOTS[nm][1]))
    for i in range(3):
        w5.balls.append(Ball("red", 900.0 + i * BALL_D, 300.0))
    red5 = [b for b in w5.balls if b.name == "red"][0]
    nxt5 = aimod._next_targets(w5, "red", red5)
    check(nxt5 and all(b.name in SEQUENCE for b in nxt5),
          f"打完红球后只看彩球（{len(nxt5)} 颗）")
    nxt5c = aimod._next_targets(w5, "black", [b for b in w5.balls if b.name == "black"][0])
    check(nxt5c and all(b.name == "red" for b in nxt5c),
          f"打完彩球后只看红球（{len(nxt5c)} 颗）")
    check(aimod._leave_value("black") > aimod._leave_value("red") * 1.5,
          "留在黑球上比留在红球上值钱（分值权重）")

    # 红球被 6 颗彩球围死 → 一个几何候选都没有，要退化成安全球而不是崩
    red2 = Ball("red", 700.0, 350.0)
    blockers = []
    for i, nm in enumerate(("yellow", "green", "brown", "blue", "pink", "black")):
        ang = math.radians(60 * i + 30)
        blockers.append(Ball(nm, 700.0 + BALL_D * math.cos(ang),
                             350.0 + BALL_D * math.sin(ang)))
    w2 = World([Ball("cue", 150.0, 620.0, is_cue=True), red2] + blockers)
    r2 = Rules(w2)
    check(not aimod.candidates(w2, w2.cue, red2), "围死的红球没有任何可行袋口")
    safe = aimod.plan(w2, r2)
    check(safe is not None and safe.safe, f"退化成安全球：{safe.label() if safe else None}")
    check(safe.power <= 0.5, f"安全球力度保守（{safe.power:.0%}）")

    # 安全球必须优先选"路线干净"的球：开球时最近的合法红球前面挡着粉球，
    # 直接打最近的会先碰粉球 → 犯规送分
    g6 = Game(seed=17)
    cue6 = g6.world.cue
    shot6 = aimod.plan(g6.world, g6.rules)
    check(shot6 is not None and shot6.safe, "开球局面判定为安全球")
    res6 = aimod.simulate(g6.world, shot6)
    check("pink" not in res6["potted"], "安全球没有把粉球打进去")
    # 真打一杆看是否先碰到合法球（红球）
    w6 = aimod.clone_world(g6.world)
    c6 = w6.cue
    sp6 = ((140 + (2300 - 140) * shot6.power) * 1.42
           * elev_speed_factor(shot6.elev_deg))
    c6.vx, c6.vy = math.cos(shot6.aim) * sp6, math.sin(shot6.aim) * sp6
    c6.usx, c6.usy = c6.vx, c6.vy
    rr = Rules(w6)
    rr.begin_shot()
    n = 0
    while n < 1200 and rr.hit_first is None:
        w6.step(1 / 400)
        n += 1
        for ev in w6.events:
            if ev[0] == "hit":
                rr.note_contact(ev[1], ev[2])
    check(rr.hit_first is not None and rr.hit_first.name == "red",
          f"安全球第一颗碰到的是"
          f"{rr.hit_first.name if rr.hit_first else '空'}（不是粉球，才不犯规）")
    _ = cue6

    # 白球在手：D 区里挑的位置必须合法
    g4 = Game(seed=5)
    g4.world.cue.alive = False
    spot = aimod.best_cue_spot(g4.world, g4.rules)
    check(spot is not None, "白球在手时 AI 能在 D 区选出位置")
    if spot:
        check(in_d_pt(*spot), f"选出来的位置在 D 区内 {spot[0]:.0f},{spot[1]:.0f}")

    # 真走一遍 ai_shoot：状态机要跟着动
    g5 = Game(seed=13)
    ok = g5.ai_shoot()
    check(ok and g5.state in ("roll", "aim", "place"), f"ai_shoot 让对局推进（{g5.state}）")
    run_until_still(g5)
    check(not g5.world.moving, "AI 那一杆能正常结算完")


def in_d_pt(x: float, y: float) -> bool:
    from game.constants import in_d

    return in_d(x, y)


# ---------------------------------------------------------------- 音效
def test_audio() -> None:
    print("[音效]")
    from game.audio import SoundBoard, build_bank

    bank = build_bank(0.7)
    check(set(bank) == {"hit", "cushion", "pot", "miscue", "cue"},
          f"五种音色齐全（{sorted(bank)}）")
    check(all(len(v) >= 2 for v in bank.values()), "每种音色都有多档强弱")
    check(all(len(w) > 44 and w[:4] == b"RIFF" for v in bank.values() for w in v),
          "每个缓冲都是合法 WAV")
    total = sum(len(w) for v in bank.values() for w in v)
    check(total < 400_000, f"全部音色只占 {total / 1024:.0f}KB，不拖启动")

    # 强度 → 档位：单调、边界封顶
    check(SoundBoard.step_index("hit", 0.0) == 0, "极轻碰撞取最轻档")
    check(SoundBoard.step_index("hit", 1e9) == 7, "极重碰撞取最重档")
    mid = SoundBoard.step_index("hit", 800.0)
    check(0 < mid < 7, f"中等碰撞取中间档（{mid}）")
    check(SoundBoard.step_index("hit", 300.0) < SoundBoard.step_index("hit", 1500.0),
          "撞得越猛档位越高")
    check(SoundBoard.step_index("pot", 0.0) == SoundBoard.step_index("pot", 999.0),
          "落袋音与强度无关")

    # 限流：同一瞬间连撞十几下只放一下
    sb = SoundBoard(enabled=False)      # 只测逻辑，不出声
    sbn = SoundBoard.__new__(SoundBoard)
    sbn.enabled, sbn.muted, sbn.volume = True, False, 0.8
    sbn.kind, sbn._last, sbn._clock = "test", -1.0, 0.0
    played: list[str] = []
    sbn._backend = type("B", (), {"play": lambda self, k: played.append(k),
                                  "close": lambda self: None})()
    for _ in range(12):
        sbn.play("hit", 900.0)
    check(len(played) == 1, f"同一帧 12 次碰撞只放出 {len(played)} 个声音")
    sbn.tick(0.05)
    sbn.play("hit", 900.0)
    check(len(played) == 2, "过了间隔就能再放")
    check(sbn.toggle_mute() and sbn.play("hit", 900.0) is None and len(played) == 2,
          "静音后不再出声")
    sb.close()


# ---------------------------------------------------------------- 规则
def _mk(balls: list[Ball]) -> tuple[World, Rules]:
    w = World(balls)
    return w, Rules(w)


def test_rules() -> None:
    print("[规则]")
    cue = Ball("cue", 300, 350, is_cue=True)
    red = Ball("red", 800, 350)
    w, r = _mk([cue, red])
    r.begin_shot()
    r.note_contact(cue, red)
    r.note_pot(red)
    red.alive = False
    res = r.end_shot()
    check(not res["foul"] and r.scores[0] == 1, "打进红球 +1")
    check(r.expect_red is False, "进红球后目标变成彩球")

    # 接着打彩球
    blue = Ball("blue", SPOTS["blue"][0], SPOTS["blue"][1])
    w.balls.append(blue)
    r.begin_shot()
    r.note_contact(cue, blue)
    r.note_pot(blue)
    blue.alive = False
    res = r.end_shot()
    check(not res["foul"] and r.scores[0] == 6, "进蓝球 +5（累计 6 分）")
    check(blue.alive and abs(blue.x - SPOTS["blue"][0]) < 0.5,
          "红球阶段打进的彩球回到自己的点")
    check(r.expect_red is True, "进彩球后目标回到红球")

    # 空杆犯规
    w2, r2 = _mk([Ball("cue", 300, 350, is_cue=True), Ball("red", 900, 350)])
    r2.begin_shot()
    res = r2.end_shot()
    check(res["foul"] and r2.scores[1] == 4, "空杆罚 4 分给对手")
    check(r2.turn == 1, "犯规后换手")

    # 先碰黑球（目标是红球）→ 罚 7
    w3, r3 = _mk([Ball("cue", 300, 350, is_cue=True), Ball("red", 900, 350),
                  Ball("black", SPOTS["black"][0], SPOTS["black"][1])])
    r3.begin_shot()
    r3.note_contact(w3.cue, [b for b in w3.balls if b.name == "black"][0])
    res = r3.end_shot()
    check(res["foul"] and r3.scores[1] == 7, "先碰黑球罚 7 分")

    # 白球落袋 → 罚分 + 自由摆球
    w4, r4 = _mk([Ball("cue", 300, 350, is_cue=True), Ball("red", 900, 350)])
    r4.begin_shot()
    r4.note_contact(w4.cue, [b for b in w4.balls if b.name == "red"][0])
    r4.note_pot(w4.cue)
    w4.cue.alive = False
    res = r4.end_shot()
    check(res["foul"] and res["cue_in_hand"], "白球落袋：犯规且对手自由摆球")

    # 红球与彩球同时落袋 → 犯规，彩球复位
    cue5 = Ball("cue", 300, 350, is_cue=True)
    red5 = Ball("red", 800, 350)
    pink5 = Ball("pink", SPOTS["pink"][0], SPOTS["pink"][1])
    w5, r5 = _mk([cue5, red5, pink5])
    r5.begin_shot()
    r5.note_contact(cue5, red5)
    r5.note_pot(red5)
    r5.note_pot(pink5)
    red5.alive = pink5.alive = False
    res = r5.end_shot()
    check(res["foul"] and r5.scores[1] == 6, "红球+粉球同落：犯规罚 6 分")
    check(pink5.alive, "犯规打进的粉球复位")
    check(not red5.alive, "犯规打进的 红球 不再复位")

    # 红球清完后按黄绿棕蓝粉黑
    cue6 = Ball("cue", 300, 350, is_cue=True)
    balls6 = [cue6]
    for name in ("yellow", "green", "brown", "blue", "pink", "black"):
        balls6.append(Ball(name, *SPOTS[name]))
    w6, r6 = _mk(balls6)
    check(r6.target() == "yellow", "红球清完后目标先变黄球")
    yellow = [b for b in balls6 if b.name == "yellow"][0]
    r6.begin_shot()
    r6.note_contact(cue6, yellow)
    r6.note_pot(yellow)
    yellow.alive = False
    res = r6.end_shot()
    check(not res["foul"] and r6.target() == "green", "黄球进袋后目标变绿球")
    check(not yellow.alive, "清完红球后彩球不再复位")

    # 比分相同打完黑球 → 黑球重摆
    cue7 = Ball("cue", 300, 350, is_cue=True)
    black7 = Ball("black", *SPOTS["black"])
    w7, r7 = _mk([cue7, black7])
    r7.scores = [10, 10]
    r7.seq_i = 5
    r7.begin_shot()
    r7.note_contact(cue7, black7)
    r7.note_pot(black7)
    black7.alive = False
    res = r7.end_shot()
    check(not res["over"] and black7.alive, "平分时黑球重摆，继续比赛")


def test_place() -> None:
    print("[摆球]")
    g = Game()
    cue = g.world.cue
    cue.alive = False
    g.state = STATE_PLACE
    check(not g.try_place(900, 350), "D 区外不能摆白球")
    check(g.state == STATE_PLACE, "摆球失败仍停在摆球状态")
    ok = g.try_place(200, 350)
    check(ok and g.state == STATE_AIM, "D 区内可以摆球，摆好后回到瞄准")
    check(g.world.cue.alive, "摆好后白球复活")

    g2 = Game()
    g2.world.cue.alive = False
    g2.state = STATE_PLACE
    check(g2.place_default(), "空格默认摆球可用")


def test_respot() -> None:
    """彩球复位三步：自己的点 → 最高分值空点 → 朝顶库最靠近自己的点。"""
    print("[彩球复位规则]")
    # ① 自己的点空着 → 回自己的点（上面 test_rules 已覆盖，这里验"点被占"的两级回退）
    cue = Ball("cue", 300, 350, is_cue=True)
    wk = Ball("red", 900, 350)
    w, r = _mk([cue, wk])

    # ② 粉球点被一颗红球占住 → 粉球该去黑球点（分值最高的空点）
    blocker = Ball("red", SPOTS["pink"][0], SPOTS["pink"][1])
    pink = Ball("pink", 200, 200)
    w.balls += [blocker, pink]
    r.respot(pink)
    check(abs(pink.x - SPOTS["black"][0]) < 0.5 and abs(pink.y - SPOTS["black"][1]) < 0.5,
          "粉球点被占 → 复位到黑球点（最高分值空点）")

    # ③ 所有彩球点都被占 → 沿「自己的点 ↔ 顶库」直线，紧挨自己的点
    w2, r2 = _mk([Ball("cue", 300, 350, is_cue=True), Ball("red", 900, 350)])
    for name in SEQUENCE:
        w2.balls.append(Ball(name, SPOTS[name][0], SPOTS[name][1]))
    pink2 = Ball("pink", 200, 200)
    w2.balls.append(pink2)
    r2.respot(pink2)
    check(pink2.y == SPOTS["pink"][1], "全占时仍停在自己的点那条横线上")
    check(pink2.x > SPOTS["pink"][0], "且朝顶库（+x）方向让位，不是往底库缩")
    check(pink2.x - SPOTS["pink"][0] <= BALL_D + 1.2, "让位距离尽量小（只挪一颗球）")
    check(all(abs(pink2.x - SPOTS[n][0]) > BALL_D - 0.1 or abs(pink2.y - SPOTS[n][1]) > BALL_D - 0.1
              for n in SEQUENCE), "复位后不与任何彩球点重叠")


def test_pot_fx() -> None:
    """落袋动画：判定进袋时球心还在台面里侧，得补一段位移才不掉得莫名。"""
    print("[落袋动画]")
    check(nearest_pocket_index(30.0, 30.0) == 0, "袋口序号：左上角附近算 0 号（左上角袋）")
    check(nearest_pocket_index(PW / 2 + 8.0, 20.0) == 1, "顶库中段偏右算 1 号（上中袋）")
    check(nearest_pocket_index(PW - 10.0, PH - 10.0) == 5, "右下角算 5 号（右下角袋）")

    g = Game(seed=7)
    w = World([Ball("cue", PW / 2, 150.0, is_cue=True), Ball("red", PW / 2, 60.0)])
    g.world, g.rules = w, Rules(w)
    g.rules.begin_shot()
    g.state = "roll"
    w.cue.vy = -420.0
    for _ in range(400):
        g.update(1 / 60)
        if g.pot_fx:
            break
    check(len(g.pot_fx) == 1, "进袋后记下一条落袋动画")
    name, _x0, y0, pi, _t = g.pot_fx[0]
    check(name == "red" and pi == 1, "动画记的是进袋那颗球和袋口序号")
    check(y0 > 0.0, "起点在台面里侧（y>0）：此刻球还看得见压在台呢上")
    for _ in range(int(POT_FX_TIME * 60) + 6):
        g.update(1 / 60)
    check(not g.pot_fx, "动画放完就清掉，不会一直挂着")


# ------------------------------------------------- 广相剔除 / 几何核验缓存
def test_broadphase() -> None:
    """守护 2026-11 的两处性能优化：广相剔除 + 袋口/库边几何核验缓存。

    优化本身必须"物理结果不变"，但优化一旦写错就会出现很难查的现象：
    动球撞静球被跳过、球卡在袋口里不掉、球陷进库边。
    所以这里专门盯这几个失效模式。
    """
    print("[广相剔除与几何缓存]")

    # 1) 动球撞静球：静的那颗必须被撞动（广相剔除最容易把这个漏掉）
    cue = Ball("cue", 300.0, PH / 2, is_cue=True)
    red = Ball("red", 420.0, PH / 2)
    w = World([cue, red])
    cue.vx = 600.0
    cue.usx = 600.0
    for _ in range(200):
        w.step(1 / 400)
        if not w.moving:
            break
    check(red.vx > 100.0 or red.x > 480.0,
          f"动球撞静球：静球被撞走了（red.x={red.x:.1f}）")

    # 2) 停着的球挂在袋口边：必须落袋，不能因为"位置没变就跳过判定"而卡住
    w = World([Ball("cue", 300.0, PH / 2, is_cue=True),
               Ball("red", POCKETS[0][0] + 6.0, POCKETS[0][1] + 6.0)])
    for _ in range(60):
        w.step(1 / 400)
    check(not w.balls[1].alive, "停在袋口边的球照样落袋（不会被缓存卡住）")

    # 3) 缓存失效：球被外部挪了位置（复位），必须重新判定，不能沿用旧位置的结论
    w = World([Ball("cue", 300.0, PH / 2, is_cue=True),
               Ball("red", 500.0, 300.0)])
    for _ in range(30):
        w.step(1 / 400)
    red = w.balls[1]
    check(red.alive, "普通位置的球不会误落袋")
    red.x, red.y = POCKETS[2][0] + 5.0, POCKETS[2][1] + 5.0   # 外部复位到袋口边
    for _ in range(30):
        w.step(1 / 400)
    check(not red.alive, "球被复位到袋口边后，缓存失效 → 重新判定 → 落袋")

    # 4) 库边缓存：压在库边上的球必须被推出来，不能陷进木框里
    #    球心放到 x = BALL_R/2 —— 球心离库边只有半个半径，明显陷进去了
    w = World([Ball("cue", 300.0, PH / 2, is_cue=True),
               Ball("red", BALL_R * 0.5, 300.0)])
    for _ in range(60):
        w.step(1 / 400)
    red = w.balls[1]
    check(red.x >= BALL_R - 0.01,
          f"陷进左库的球被推回台面（red.x={red.x:.2f} ≥ BALL_R={BALL_R}）")

    # 5) 冻结球（v、u、wz 全零）跳过更新后行为不变：位置纹丝不动
    w = World([Ball("cue", 300.0, PH / 2, is_cue=True),
               Ball("red", 500.0, 300.0)])
    x0, y0 = w.balls[1].x, w.balls[1].y
    for _ in range(200):
        w.step(1 / 400)
    check(w.balls[1].x == x0 and w.balls[1].y == y0,
          "完全静止的球不会被物理步挪动")

    # 6) 只有 wz 的球：自转照样在衰减（它决定后面被撞时的"拨球"）
    w = World([Ball("cue", 300.0, PH / 2, is_cue=True),
               Ball("red", 500.0, 300.0)])
    w.balls[1].wz = 30.0
    for _ in range(200):
        w.step(1 / 400)
    check(w.balls[1].wz < 30.0, "只剩自转的球，侧旋照样在衰减")


def test_pocket_spec() -> None:
    """袋口尺寸必须符合 WPBSA 官方模板。

    官方值直接写死在这里（不从 constants 读），这样谁把常量改偏了这条会立刻红。
      · 角袋袋口净宽 85 mm、中袋 101 mm（袋口"净宽"= 两颗袋角之间的弦长）
      · 球径 52.5 mm → 角袋 ≈1.62 球宽（职业赛台的"1.6 原则"）
      · 单边余隙 = (净宽 − 球径)/2：球贴着袋角时还能差多少
    """
    print("[袋口规格]")
    px2mm = 1.0 / PX_PER_MM

    corner_mouth = math.hypot(GAP_CORNER, GAP_CORNER) * px2mm
    middle_mouth = 2 * GAP_MIDDLE * px2mm
    check(abs(corner_mouth - 85.0) <= 0.5,
          f"角袋袋口净宽 {corner_mouth:.2f} mm（官方 85）")
    check(abs(middle_mouth - 101.0) <= 0.5,
          f"中袋袋口净宽 {middle_mouth:.2f} mm（官方 101）")

    ratio = corner_mouth / BALL_D_MM
    check(1.55 <= ratio <= 1.70,
          f"角袋/球径 = {ratio:.3f}（1.6 原则，官方约 1.62）")

    for label, mouth, spec in (("角袋", corner_mouth, (85.0 - 52.5) / 2),
                               ("中袋", middle_mouth, (101.0 - 52.5) / 2)):
        clear = (mouth - BALL_D_MM) / 2
        check(abs(clear - spec) <= 0.5,
              f"{label}单边余隙 {clear:.2f} mm（官方 {spec:.2f}）")

    # 吃球半径 == 洞半径：物理判进袋的圆，和渲染画出来的那个正圆是同一个，
    # 于是球是滚到洞沿上才消失，不会出现"洞还在球先没了"。
    check(abs(POCKET_CAPTURE[0] - GAP_CORNER) < 1e-9,
          "角袋吃球半径与洞半径一致")
    check(abs(POCKET_CAPTURE[1] - GAP_MIDDLE) < 1e-9,
          "中袋吃球半径与洞半径一致")

    # 袋角必须正好落在洞圆上（否则洞和袋口线对不齐，视觉上会错位）
    check(abs(math.dist((GAP_CORNER, 0.0), POCKETS[0]) - GAP_CORNER) < 1e-9,
          "角袋袋角落在洞圆上")
    check(abs(math.dist((POCKETS[1][0] - GAP_MIDDLE, 0.0), POCKETS[1])
              - GAP_MIDDLE) < 1e-9,
          "中袋袋角落在洞圆上")

    # 袋口线（弦）与越线判定必须是同一条线
    check(past_mouth(0, GAP_CORNER * 0.4, GAP_CORNER * 0.4),
          "袋口线内侧算越线")
    check(not past_mouth(0, GAP_CORNER * 0.7, GAP_CORNER * 0.7),
          "袋口线外侧不算越线")


# ---------------------------------------------------------------- 设置
def test_settings() -> None:
    """设置项：默认值等价性、越界收敛、存档健壮性、面板命中。

    这里最要紧的一条是「默认设置 == 改动前的手感」：只要有人把默认灵敏度
    改成 0.8、或者默认力度上限改成 0.9，第一条就会红——基准不能被悄悄改掉。
    """
    print("[设置]")
    d = Settings()
    check(d.aim_sensitivity == 1.0 and d.power_cap == 1.0
          and d.charge_rate == CHARGE_RATE_DEFAULT
          and abs(d.charge_time() - CHARGE_TIME) < 0.02,
          f"默认灵敏度 100% / 力度上限 100% / 蓄力 {d.charge_rate:.0f}%/s"
          f"（满力 {d.charge_time():.2f}s ≈ 原 1.15s）")
    check(d.aim_line and d.target_arrow and d.target_arrow_len == 1.0
          and d.hints and d.sound,
          "默认画瞄准线、目标箭头（58px）、操作提示、音效")
    check(d.best_of == BEST_OF_DEFAULT and abs(d.arrow_len_px() - 58.0) < 1e-9,
          f"默认赛制 {d.best_of} 局；箭头 100% = 58px")
    check("aim_line_len" not in FIELDS and "charge_time" not in FIELDS,
          "瞄准线只留开关、蓄力只留速度（不留互相打架的第二个滑杆）")
    check(aim_gain(None) == 1.0, "没有设置对象时按 100% 处理（老代码路径不变）")

    # ---- 越界收敛：任何离谱的存档值都不该把游戏带崩 ----
    s = Settings(aim_sensitivity=9.0, power_cap=0.1, charge_rate=999.0,
                 volume=-3.0, target_arrow_len=9.0, best_of=4)
    check(s.aim_sensitivity == AIM_SENS_MAX, f"灵敏度 9 → {s.aim_sensitivity:.0%}")
    check(s.power_cap == POWER_CAP_MIN, f"力度上限 0.1 → {s.power_cap:.0%}")
    check(s.charge_rate == CHARGE_RATE_MAX, f"蓄力 999%/s → {s.charge_rate:.0f}%/s")
    check(s.volume == 0.0 and s.target_arrow_len == ARROW_LEN_MAX,
          f"音量负数归 0，箭头 900% 归 {s.target_arrow_len:.0%}")
    check(s.best_of == 3, f"赛制 4 局 → 最近档 {s.best_of} 局")
    check(Settings(charge_rate=1.0).charge_rate == CHARGE_RATE_MIN,
          f"蓄力 1%/s 抬到下限 {CHARGE_RATE_MIN:.0f}%/s")

    # ---- 存档：往返、坏文件、未知键、字符串布尔 ----
    import json
    import tempfile

    s = Settings(aim_sensitivity=0.4, power_cap=0.65, charge_rate=63.0,
                 aim_line=False, target_arrow=False, target_arrow_len=1.6,
                 volume=0.35, sound=False, ai_opponent=True, best_of=7, hints=False)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sub" / "settings.json"
        check(s.save(path) and path.exists(), "存档能写进还不存在的子目录")
        check(Settings.load(path).to_dict() == s.to_dict(), "存下来的每一项都能原样读回")
        path.write_text("{ 这不是 json", encoding="utf-8")
        check(Settings.load(path).to_dict() == Settings().to_dict(),
              "存档写坏了 → 全回默认值，不抛异常")
        path.write_text(json.dumps({"aim_sensitivity": 0.5, "没见过的键": 1}),
                        encoding="utf-8")
        b = Settings.load(path)
        check(b.aim_sensitivity == 0.5 and b.power_cap == 1.0,
              "未知键忽略，已知键照读")
        path.write_text(json.dumps({"sound": "false"}), encoding="utf-8")
        check(Settings.load(path).sound is True,
              '字符串 "false" 不会被当成 False（bool("false") 是 True，得拦）')
        check(Settings.load(Path(tmp) / "不存在.json").to_dict() == Settings().to_dict(),
              "文件不存在 → 默认值")
        # 老存档只有「蓄力时长」：换算成速度，别把人家的手感改掉
        path.write_text(json.dumps({"charge_time": 2.0}), encoding="utf-8")
        older = Settings.load(path)
        check(abs(older.charge_rate - 50.0) < 1e-9
              and abs(older.charge_time() - 2.0) < 1e-9,
              "老存档「蓄力 2 秒」→ 50%/s，手感不变")
        path.write_text(json.dumps({"charge_time": 0, "aim_line_len": 0.3}),
                        encoding="utf-8")
        broken = Settings.load(path)
        check(broken.charge_rate == CHARGE_RATE_DEFAULT
              and broken.target_arrow_len == 1.0,
              "老存档里蓄力时长写成 0 / 已删掉的线长键 → 都不影响读档")

    # ---- 灵敏度：低灵敏度是"追"，100% 是"跳" ----
    g = Game(seed=1)
    cue = g.world.cue
    g.settings.aim_sensitivity = 0.3
    aim0 = g.aim
    g.set_pointer(cue.x, cue.y - 120.0)        # 正上方 → 目标角 −90°
    check(abs(g.aim - aim0) < 1e-12, "灵敏度 30%：aim 不会一步跳到鼠标方向")
    check(abs(g.aim_target + math.pi / 2) < 1e-9, "但目标角立即记下来了")
    prev, mono = g.aim, True
    for _ in range(30):
        g.update(1 / 60)
        if g.aim > prev + 1e-12:               # 应当一路递减朝 −90° 走
            mono = False
        prev = g.aim
    check(mono and g.aim < -0.2,
          f"每帧单调逼近目标（30 帧 ≈ {math.degrees(g.aim):.0f}°）")
    for _ in range(300):
        g.update(1 / 60)
    check(abs(g.aim + math.pi / 2) < math.radians(0.5),
          f"5 秒内收敛到目标（误差 {abs(math.degrees(g.aim + math.pi/2)):.2f}°）")

    g100 = Game(seed=1)
    cue100 = g100.world.cue
    g100.set_pointer(cue100.x, cue100.y - 120.0)
    check(abs(g100.aim + math.pi / 2) < 1e-12,
          "灵敏度 100%：aim 立即等于鼠标方向（与加设置之前逐位一致）")

    # ---- 蓄力速度 / 力度上限 ----
    gc = Game(seed=2, settings=Settings(power_cap=0.6, charge_rate=50.0))
    gc.begin_charge()
    for _ in range(60):
        gc.update(1 / 60)
    check(abs(gc.power - 0.5) < 0.02,
          f"50%/s：按住 1 秒到 {gc.power:.0%}（正好一半）")
    for _ in range(240):
        gc.update(1 / 60)
    check(abs(gc.power - 0.6) < 1e-9, f"顶在力度上限 {gc.power:.0%}，永远到不了 100%")

    # 速度翻倍 = 时间减半；逐帧积分与解析解的差不超过一帧
    for rate, want_s in ((50.0, 2.0), (100.0, 1.0), (200.0, 0.5)):
        gf = Game(seed=2, settings=Settings(charge_rate=rate))
        gf.begin_charge()
        frames = 0
        while gf.power < 1.0 and frames < 900:
            gf.update(1 / 60)
            frames += 1
        err = abs(frames / 60 - want_s)
        check(err <= 1 / 60 + 1e-9,
              f"{rate:.0f}%/s：{frames} 帧 = {frames / 60:.3f}s 满力（应为 {want_s:.2f}s）")

    gr = Game(seed=3, settings=Settings(power_cap=0.6))
    gr.aim = 0.0
    gr.begin_charge()
    gr.power = 1.0                 # 故意越过上限，验证 release 会夹回来
    gr.release()
    c = gr.world.cue
    speed = math.hypot(c.vx, c.vy)
    want = ((MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * 0.6)
            * SHOT_SPEED_COMP * math.cos(math.radians(gr.elev_deg())))
    check(abs(speed - want) / want < 1e-6,
          f"出杆速度按 60% 上限算（{speed:.1f} px/s，应为 {want:.1f}）")

    # ---- 默认设置 == 不带设置 ----
    w1 = World([Ball("cue", 400.0, 350.0, is_cue=True)])
    g1 = _bare_game(w1, 0.7, 0.1, 0.2)
    g1.release()
    w2 = World([Ball("cue", 400.0, 350.0, is_cue=True)])
    g2 = _bare_game(w2, 0.7, 0.1, 0.2)
    g2.settings = Settings()       # 显式挂一份默认设置
    g2.release()
    same = (abs(w1.cue.vx - w2.cue.vx) < 1e-12 and abs(w1.cue.vy - w2.cue.vy) < 1e-12
            and abs(w1.cue.usx - w2.cue.usx) < 1e-12 and w1.cue.wz == w2.cue.wz)
    check(same, "挂了默认设置之后，同一杆的初速/滑移/侧旋逐位不变")

    # ---- 赛制：改档即重开整场，并写回设置 ----
    gb = Game(seed=4, settings=Settings(best_of=3))
    gb.shots = 7
    gb.set_best_of(5)
    check(gb.best_of == 5 and gb.match.best_of == 5 and gb.match.frame_no == 1
          and gb.shots == 0,
          "改赛制 → 重开整场（局分/杆数清零）")
    check(gb.settings.best_of == 5, "赛制写回设置，下次启动还是 5 局")

    # ---- 面板布局：行、控件、按钮、页签都在面板里，且能命中 ----
    px, py, pw, ph = sui.panel_rect()
    check(TABLE_OX < px and px + pw < TABLE_OX + PW
          and TABLE_OY < py and py + ph < TABLE_OY + PH,
          "面板整块落在台面内（不会压到木框外的标题栏）")
    check({r.key for r in sui.ROWS} == set(FIELDS),
          f"每一行设置都对得上一个字段（{len(sui.ROWS)} 行）")
    bad = []
    for i, row in enumerate(sui.ROWS):
        y = sui.row_center_y(i)
        if sui.hit(px + 20, y) != ("row", row.key):
            bad.append(row.key)
        if sui.hit(px + sui.CTRL_X + 12, y) != ("row", row.key):
            bad.append(row.key + "@ctrl")
    check(not bad, f"行内任意位置都命中该行（异常 {bad}）")
    check(sui.hit(px - 6, py + 40) is None, "面板外返回 None（事件可以透传给球台）")
    check(sui.hit(sui.CLOSE_RECT[0] + 4, sui.CLOSE_RECT[1] + 4) == ("close", ""),
          "「关闭」按钮能命中")
    check(sui.hit(sui.RESET_RECT[0] + 4, sui.RESET_RECT[1] + 4) == ("reset", ""),
          "「恢复默认」按钮能命中")
    check(sui.hit(sui.RESTART_RECT[0] + 4, sui.RESTART_RECT[1] + 4) == ("restart", ""),
          "「重新开始」按钮能命中")
    btns = sorted((sui.RESTART_RECT, sui.RESET_RECT, sui.CLOSE_RECT),
                  key=lambda r: r[0])
    gap_ok = all(a[0] + a[2] <= b[0] for a, b in zip(btns, btns[1:]))
    check(gap_ok and btns[0][0] >= px + sui.PAD - 1e-9
          and btns[-1][0] + btns[-1][2] <= px + pw - sui.PAD + 1e-9,
          "三颗按钮不重叠、都在面板内（重新开始 / 恢复默认 / 关闭）")
    tr = sui.tab_rects()
    check(sui.hit(tr[1][0] + 4, tr[1][1] + 4) == ("tab", "@1"), "「键位」页签能命中")
    check(sui.hit_gear(sui.GEAR_X + 6, sui.GEAR_Y + 6) and not sui.hit_gear(10.0, 400.0),
          "顶栏「设置」按钮命中范围正确")
    check(sui.GEAR_X + sui.GEAR_W < WIN_W - 322
          and sui.GEAR_X > (sui.PANEL_X + pw), "设置按钮不与右侧比分框/中间信息重叠")

    row = sui.row_by_key("aim_sensitivity")
    lo = sui.value_at(row, px + sui.CTRL_X - 50)
    hi = sui.value_at(row, px + sui.CTRL_X + sui.CTRL_W + 50)
    mid = sui.value_at(row, px + sui.CTRL_X + sui.CTRL_W / 2)
    check(abs(lo - AIM_SENS_MIN) < 1e-9 and abs(hi - AIM_SENS_MAX) < 1e-9,
          f"滑杆两端正好是 {AIM_SENS_MIN:.0%}~{AIM_SENS_MAX:.0%}（超出范围夹住）")
    check(AIM_SENS_MIN < mid < AIM_SENS_MAX, f"拖到中间 → {mid:.0%}")

    s2 = Settings(aim_sensitivity=0.5)
    sui.step_value(s2, row, +1)
    check(abs(s2.aim_sensitivity - 0.55) < 1e-9, "→ 键按一格 0.05")
    for _ in range(20):
        sui.step_value(s2, row, +1)
    check(s2.aim_sensitivity == AIM_SENS_MAX, "连按不会越过上限")

    row_cap = sui.row_by_key("power_cap")
    s3 = Settings()
    for _ in range(20):
        sui.step_value(s3, row_cap, -1)
    check(s3.power_cap == POWER_CAP_MIN, f"力度上限最低夹在 {s3.power_cap:.0%}")

    row_bo = sui.row_by_key("best_of")
    s4 = Settings()
    sui.step_value(s4, row_bo, +1)
    check(s4.best_of == BEST_OF_CHOICES[BEST_OF_CHOICES.index(3) + 1],
          f"赛制分段按钮换一档 → {s4.best_of} 局")

    row_line = sui.row_by_key("aim_line")
    s5 = Settings()
    sui.step_value(s5, row_line, +1)
    check(s5.aim_line is False, "开关类项目 ←→ 直接翻转")

    # 箭头长度滑杆：两端是区间端点，100% 处正好 58px
    row_arr = sui.row_by_key("target_arrow_len")
    a_lo = sui.value_at(row_arr, px + sui.CTRL_X - 50)
    a_hi = sui.value_at(row_arr, px + sui.CTRL_X + sui.CTRL_W + 50)
    check(abs(a_lo - ARROW_LEN_MIN) < 1e-9 and abs(a_hi - ARROW_LEN_MAX) < 1e-9,
          f"箭头滑杆两端 {ARROW_LEN_MIN:.0%}~{ARROW_LEN_MAX:.0%}")
    s6 = Settings()
    for _ in range(40):
        sui.step_value(s6, row_arr, -1)
    check(s6.target_arrow_len == ARROW_LEN_MIN, "连按不会越过箭头下限")
    check(abs(s6.arrow_len_px() - 58.0 * ARROW_LEN_MIN) < 1e-9,
          f"下限时箭头 {s6.arrow_len_px():.0f}px，仍探出球沿")

    # 蓄力速度滑杆：步长 1%/s，读数带 %/s 单位
    row_rate = sui.row_by_key("charge_rate")
    s7 = Settings(charge_rate=90.0)
    sui.step_value(s7, row_rate, -1)
    check(s7.charge_rate == 89.0, "← 一格 1%/s")
    check(sui.format_value(row_rate, 87.0) == "87%/s",
          f"读数格式 {sui.format_value(row_rate, 87.0)}")
    r_lo = sui.value_at(row_rate, px + sui.CTRL_X - 50)
    r_hi = sui.value_at(row_rate, px + sui.CTRL_X + sui.CTRL_W + 50)
    check(r_lo == CHARGE_RATE_MIN and r_hi == CHARGE_RATE_MAX,
          f"蓄力滑杆两端 {CHARGE_RATE_MIN:.0f}~{CHARGE_RATE_MAX:.0f}%/s")

    check(len(sui.KEYS) >= 15 and any(k == "S" for k, _ in sui.KEYS),
          f"键位页收录 {len(sui.KEYS)} 条快捷键（含新加的 S）")
    rows_of_keys = (len(sui.KEYS) + sui.KEY_COLS - 1) // sui.KEY_COLS
    last = sui.key_cell_rect(sui.KEY_COLS - 1, rows_of_keys - 1)
    check(last[1] + last[3] < py + ph - sui.FOOTER_H,
          "键位表最后一格落在按钮区上方")


# ---------------------------------------------------------------- 母球路线预测
def test_cue_path() -> None:
    """母球撞球后的预测路线：方向对不对、杆法会不会弯、边界会不会越。

    最要紧的一条是「预测方向 == 真打一杆的方向」：两边用的是同一套冲量公式，
    只要有一边改了（法向符号、拨球切向、μ），这条就会红。
    """
    print("[母球路线预测]")

    def setup(aim_dy, sy=0.0, sx=0.0, power=0.6):
        cue = Ball("cue", 400.0, 350.0, is_cue=True)
        obj = Ball("red", 760.0, 350.0)
        w = World([cue, obj])
        g = Game(seed=7)
        g.world = w
        g.state = "aim"
        g.aim = math.atan2(aim_dy, obj.x - cue.x)
        g.spin_x, g.spin_y = sx, sy
        g.begin_charge()
        g.power = power
        return g, cue, obj

    def real_departure(g, cue, obj, limit=800):
        """真推一杆，返回撞球后白球的速度方向（弧度）。"""
        g.release()
        for _ in range(limit):
            g.world.step(PHYS_DT)
            if any(e[0] == "hit" for e in g.world.events):
                return math.atan2(cue.vy, cue.vx)
        return None

    # ---- 1. 定杆切球：预测方向 = 真实方向 ----
    for dy, label in ((-8.0, "切 8px"), (0.0, "正撞")):
        g, cue, obj = setup(dy)
        path = g.cue_path()
        check(len(path) > 2, f"{label}：有预测路线（{len(path)} 个点）")
        pred = math.atan2(path[1][1] - path[0][1], path[1][0] - path[0][0])
        real = real_departure(g, cue, obj)
        err = abs(math.degrees(pred - real))
        check(err < 1.5, f"{label}：预测与真打差 {err:.2f}°（预测 {math.degrees(pred):.1f}°）")

    # ---- 2. 定杆 90° 定则：母球沿球心连线的切线走 ----
    g, cue, obj = setup(-8.0)
    path = g.cue_path()
    nx, ny = obj.x - path[0][0], obj.y - path[0][1]
    ln = math.hypot(nx, ny)
    tx, ty = -ny / ln, nx / ln
    dx1, dy1 = path[1][0] - path[0][0], path[1][1] - path[0][1]
    l2 = math.hypot(dx1, dy1)
    cos_t = abs((dx1 * tx + dy1 * ty) / l2)
    ang = math.degrees(math.acos(min(1.0, cos_t)))
    check(ang < 8.0,
          f"定杆切球出射方向离切线 {ang:.1f}°（拨球摩擦只会把它拉偏一点）")

    # ---- 3. 缩杆回拉 / 高杆跟进 ----
    for sy, want_back, label in ((-0.5, True, "缩杆"), (0.5, False, "高杆")):
        g, cue, obj = setup(0.0, sy=sy)
        path = g.cue_path()
        # 白球在目标球左侧：缩杆撞完往回（−x），高杆继续往前（+x）
        back = path[-1][0] - path[0][0]
        check((back < -40) if want_back else (back > 40),
              f"{label}：路线{'向后回拉' if want_back else '继续前冲'} "
              f"{abs(back):.0f}px（sy={sy:+.1f}，合法击球点内）")

    # ---- 4. 正撞定杆：球几乎停住，路线很短 ----
    g, cue, obj = setup(0.0)
    path = g.cue_path()
    span = math.hypot(path[-1][0] - path[0][0], path[-1][1] - path[0][1])
    check(span < 80.0, f"正撞定杆母球只挪 {span:.0f}px（约 {span / BALL_R / 2:.1f} 个球径）")

    # ---- 5. 打空 / 路线不出台 ----
    g, cue, obj = setup(-8.0)
    cue.y = 150.0
    g.aim = -math.pi / 2          # 朝上打，前面没球
    check(g.cue_path() == [], "打空（前面没有球）→ 没有母球路线")
    g, cue, obj = setup(-8.0)
    path = g.cue_path()
    inside = all(BALL_R - 1e-6 <= x <= PW - BALL_R + 1e-6
                 and BALL_R - 1e-6 <= y <= PH - BALL_R + 1e-6 for x, y in path)
    check(inside, "路线始终在台面内（下一步撞库就截断）")

    # ---- 6. 路上有球就停 ----
    g, cue, obj = setup(-8.0)
    path = g.cue_path()
    dx1, dy1 = path[1][0] - path[0][0], path[1][1] - path[0][1]
    ln = math.hypot(dx1, dy1)
    blocker = Ball("blue", path[0][0] + dx1 / ln * 70.0,
                   path[0][1] + dy1 / ln * 70.0)
    g.world.balls.append(blocker)
    cut = g.cue_path()
    gap = min(math.hypot(x - blocker.x, y - blocker.y) for x, y in cut)
    check(len(cut) >= 1 and gap >= BALL_D - 2.0,
          f"路线上放一颗球 → 到它前面就断（最近 {gap:.0f}px ≥ 两球半径 {BALL_D:.0f}px）")

    # ---- 7. 缓存：同状态不重算，改了瞄准就重算 ----
    g, cue, obj = setup(-8.0)
    a = g.cue_path()
    b = g.cue_path()
    check(a is b, "同一状态连续调用走缓存（返回同一个对象）")
    g.aim += 0.01
    c = g.cue_path()
    check(c is not a and len(c) > 2, "改了瞄准角 → 重新推演")

    # ---- 8. 设置：默认开，面板里有一行 ----
    d = Settings()
    check(d.cue_path is True, "母球路线默认开启")
    check("cue_path" in FIELDS and sui.row_by_key("cue_path") is not None,
          "面板里有「母球分离路线」这一行")
    check(sui.row_index("cue_path") == sui.row_index("target_arrow_len") + 1,
          "这一行紧跟在「箭头长度」后面（都是瞄准辅助）")
    off = Settings(cue_path=False)
    check(off.cue_path is False and off.to_dict()["cue_path"] is False,
          "关掉之后能存进存档")


def main() -> int:
    t0 = time.perf_counter()
    test_layout()
    test_physics()
    test_phys_constants()
    test_ajp09_impact()
    test_cushion_impact()
    test_pocket_spec()
    test_perf()
    test_broadphase()
    test_spin()
    test_throw_swerve()
    test_throw_speed()
    test_miscue()
    test_squirt_jump()
    test_match()
    test_ai()
    test_audio()
    test_rules()
    test_respot()
    test_place()
    test_pot_fx()
    test_settings()
    test_cue_path()
    print()
    print(f"通过 {PASS} 项，失败 {len(FAILS)} 项，用时 {time.perf_counter()-t0:.2f}s")
    for m in FAILS:
        print("  ✗", m)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

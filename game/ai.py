"""简单 AI：枚举「目标球 × 袋口」算直线进球概率，挑最优一杆。

思路分三层，每层都能单独关掉：

1. **几何枚举**（纯解析、约 1ms）：对每颗合法目标球 × 6 个袋口，
   反推出幽灵球位置，检查三条——白球能不能直线走到幽灵球、目标球到袋口有没有球挡、
   切角是不是太薄；再乘一个经验概率模型。这一步顺便把拨球（throw）的偏角
   预先补偿掉，否则每一杆都会系统性打薄。
2. **物理复核**（真跑一遍物理，每杆 ~50ms）：把前几名候选真的打出去，
   看目标球到底进没进、白球有没有跟着落袋（犯规）、白球最后停在哪。
   几何再准也算不到球堆反弹，这一步能筛掉"看起来能进其实撞库"的球。
3. **走位评估**：用复核后的白球位置，再算一次"下一杆最好能有多少成功率"，
   于是 AI 会为了下一杆而放弃一点这一杆的成功率。

所有量都用真实单位：概率是 0~1，力度是 0~1，击球点是 b/R。
"""

from __future__ import annotations

import math

from .constants import (
    AI_AIM_JITTER,
    AI_MAX_SIM,
    AI_POT_MIN,
    AI_POWER_JITTER,
    AI_SAFE_POWER,
    BALL_D,
    BALL_R,
    BALL_RESTITUTION,
    BALL_VALUES,
    BAULK_X,
    CORNER_POCKET,
    D_R,
    ELEV_DEFAULT,
    ELEV_STEPS,
    FRICTION,
    JAWS,
    MAX_SHOT_SPEED,
    MIN_SHOT_SPEED,
    PH,
    PHYS_DT,
    POCKETS,
    PW,
    SEQUENCE,
    SHOT_SPEED_COMP,
    SIDE_SPIN_PER_BR,
    in_d,
    squirt_rad,
)
from .core import elev_speed_factor, miscue_chance
from .physics import Ball, World, contact_speed, dir_rot, tangential_impulse

POCKET_NAMES = ("左上角袋", "上中袋", "右上角袋", "左下角袋", "下中袋", "右下角袋")
CORNER = CORNER_POCKET

# 袋角有个斜面倒角，球心路径只要离袋角 92% 球半径以上，蹭一下也能掉进去
MOUTH_MARGIN = 0.92

# 每颗球允许的抬杆档位（AI 只在中杆/低杆之间挑，不为走位去冒险抬杆）
SPIN_CHOICES = ((0.0, 0.0), (0.0, -0.32), (0.0, 0.32))


class Shot:
    """AI 给出的一杆。aim 是弧度，spin 是真实 b/R，power 是 0~1。"""

    __slots__ = ("aim", "power", "spin_x", "spin_y", "elev_i", "prob",
                 "target_name", "pocket_i", "note", "safe")

    def __init__(self, aim, power, spin_x=0.0, spin_y=0.0, elev_i=ELEV_DEFAULT,
                 prob=0.0, target_name="", pocket_i=-1, note="", safe=False):
        self.aim = aim
        self.power = power
        self.spin_x = spin_x
        self.spin_y = spin_y
        self.elev_i = elev_i
        self.prob = prob
        self.target_name = target_name
        self.pocket_i = pocket_i
        self.note = note
        self.safe = safe

    @property
    def elev_deg(self) -> float:
        return ELEV_STEPS[self.elev_i]

    def label(self) -> str:
        from .constants import BALL_LABELS

        if self.safe:
            return f"安全球：{BALL_LABELS.get(self.target_name, self.target_name)}"
        return (f"{BALL_LABELS.get(self.target_name, self.target_name)} → "
                f"{POCKET_NAMES[self.pocket_i]}　成功率 {self.prob:.0%}")

    def __repr__(self) -> str:
        return (f"<Shot {self.label()} power={self.power:.2f} "
                f"spin=({self.spin_x:+.2f},{self.spin_y:+.2f}) elev={self.elev_deg:.0f}°>")


# ---------------------------------------------------------------- 几何工具
def _unit(dx: float, dy: float) -> tuple[float, float]:
    d = math.hypot(dx, dy)
    return (dx / d, dy / d) if d > 1e-9 else (1.0, 0.0)


def _seg_dist(ax, ay, bx, by, px, py) -> float:
    vx, vy = bx - ax, by - ay
    L2 = vx * vx + vy * vy
    if L2 < 1e-9:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * vx + (py - ay) * vy) / L2
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return math.hypot(px - (ax + vx * t), py - (ay + vy * t))


def path_blocked(world, ax, ay, bx, by, skip=(), radius: float = BALL_D - 0.6) -> bool:
    """线段 a→b 上有没有球挡路（球心到线段距离 < radius）。"""
    for b in world.balls:
        if not b.alive or b in skip:
            continue
        if _seg_dist(ax, ay, bx, by, b.x, b.y) < radius:
            return True
    return False


def legal_targets(world, rules) -> list[Ball]:
    t = rules.target()
    if t == "red":
        pred = lambda b: b.name == "red"          # noqa: E731
    elif t == "any_color":
        pred = lambda b: b.name in SEQUENCE       # noqa: E731
    else:
        pred = lambda b: b.name == t              # noqa: E731
    return [b for b in world.balls if b.alive and not b.is_cue and pred(b)]


def _jaws(pk_i: int):
    """袋口两颗"袋角"（库边端点）的坐标。球必须从这两点之间穿过。"""
    return JAWS[pk_i]


def _mouth_clear(pk_i: int, bx: float, by: float,
                 ux: float | None = None, uy: float | None = None) -> bool:
    """球从 (bx,by) 滚向袋口中心时，能不能真的从两颗袋角之间穿过去。

    判据是「袋角到球心路径的垂距 ≥ 球半径」——垂距不够就是蹭到袋角，那种球
    在真台上是"在袋口晃两下蹦出来"，不是进袋。只按方向算是不够的：
    贴着库边斜瞄角袋时方向看着不错，其实球早被袋角挡住了。

    (ux, uy) 可指定来球方向；不给就按"从 (bx,by) 直指袋心"算。
    """
    px, py = POCKETS[pk_i]
    if ux is None or uy is None:
        ux, uy = _unit(px - bx, py - by)
    need = BALL_R * MOUTH_MARGIN
    for jx, jy in _jaws(pk_i):
        dx, dy = jx - bx, jy - by
        if abs(dx * uy - dy * ux) < need:
            return False
    return True


def _pocket_ok(pk_i: int, ux: float, uy: float) -> float:
    """袋口对来球方向的接受度（0 = 进不去，1 = 正对袋口）。

    中袋最挑方向：来球与袋口中线的夹角超过 50° 基本会弹袋口；
    角袋宽容得多，但从库边平行的角度切进来也容易撞到袋角，给一点折扣。
    """
    if CORNER[pk_i]:
        # 角袋中线是 45° 斜向
        px, py = POCKETS[pk_i]
        gx, gy = (1.0 if px == 0 else -1.0), (1.0 if py == 0 else -1.0)
        diag = math.hypot(gx, gy)
        d = (ux * gx + uy * gy) / diag
        return 1.0 if d > 0.45 else (0.86 if d > 0.0 else 0.62)
    # 中袋：中线垂直于库边
    d = abs(uy)
    if d > 0.80:
        return 0.95
    if d > 0.62:
        return 0.6
    return 0.0


def _power_for(cue, gx, gy, ball, px, py, cos_cut: float,
               d_pot: float | None = None) -> float:
    """反解力度：让目标球刚好能滚到袋口，再留一点余量。

    目标球得到的速度约为 0.975·v_contact·cosθ（等质量、恢复系数 0.95），
    它自己还要滚 d_pot 才能进袋，所以先从需要的末速倒推接触速度、再倒推出杆速度。
    d_pot 可覆盖（翻袋要按"折线长度 + 库边损耗"折算，不能直接量直线距离）。
    """
    if d_pot is None:
        d_pot = math.hypot(px - ball.x, py - ball.y)
    d_cue = math.hypot(gx - cue.x, gy - cue.y)
    v_target = math.sqrt(2.0 * FRICTION * max(d_pot, 1.0)) * 1.30 + 90.0
    v_contact = v_target / max(0.24, 0.975 * cos_cut)
    # contact_speed 单调，二分反解
    lo, hi = 1.0, 3000.0
    for _ in range(26):
        mid = 0.5 * (lo + hi)
        if contact_speed(mid, d_cue) < v_contact:
            lo = mid
        else:
            hi = mid
    v0 = 0.5 * (lo + hi) / (SHOT_SPEED_COMP * elev_speed_factor(ELEV_STEPS[ELEV_DEFAULT]))
    power = (v0 - MIN_SHOT_SPEED) / (MAX_SHOT_SPEED - MIN_SHOT_SPEED)
    return max(0.07, min(1.0, power))


def _exit_angle(aim: float, cue, ball, v: float, spin_x: float) -> float:
    """瞄准角 aim 打出去，目标球的出射角（弧度，绝对角；NaN = 打空）。

    这里把"碰撞"写成闭式几何，而不是再跑一遍物理：

      冲击参数 b   = 白球行进线到目标球心的有符号垂距
      接触法线 θn  = aim + atan2(b, c)，c = √((2R)² − b²)
      切向滑移 ut  = v·sin(aim − θn) − R·wz
      出射角       = θn + atan2(jt, imp)

    注意 θn 对 aim 的灵敏度是 d/(2R)（几十倍）而且符号相反——所以**不能**拿
    "算出的拨球角直接去减 aim" 做不动点迭代，那样会在两个值之间来回震荡。
    """
    dx, dy = math.cos(aim), math.sin(aim)
    rx, ry = ball.x - cue.x, ball.y - cue.y
    b = -rx * dy + ry * dx                     # 有符号垂距
    if abs(b) >= BALL_D - 1e-6:
        return float("nan")
    c = math.sqrt(BALL_D * BALL_D - b * b)
    th_n = aim + math.atan2(b, c)
    rel = aim - th_n
    vn = v * math.cos(rel)
    if vn <= 1e-9:
        return float("nan")
    ut = v * math.sin(rel) - BALL_R * (-spin_x * SIDE_SPIN_PER_BR)
    imp = (1.0 + BALL_RESTITUTION) * vn * 0.5
    jt = tangential_impulse(ut, imp)
    return th_n + math.atan2(jt, imp)


def _aim_with_throw(cue, ball, px, py, spin_x: float, power: float) -> float:
    """反解瞄准角：让目标球（含拨球）真的朝 (px,py) 走。

    用牛顿法解 exit(aim) = 目标方向。导数取数值差分，灵敏度 ~d/(2R)，
    两三步就收敛到 1e-4 弧度以内；每步限幅 ±3°，避免贴着袋角时飞出定义域。
    """
    ux, uy = _unit(px - ball.x, py - ball.y)
    want = math.atan2(uy, ux)
    speed = ((MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power)
             * SHOT_SPEED_COMP * elev_speed_factor(ELEV_STEPS[ELEV_DEFAULT]))
    d_cue = math.hypot(ball.x - cue.x, ball.y - cue.y)
    v = contact_speed(speed, d_cue)
    aim = math.atan2(ball.y - BALL_D * uy - cue.y, ball.x - BALL_D * ux - cue.x)
    h = 1e-3
    for _ in range(6):
        e0 = _exit_angle(aim, cue, ball, v, spin_x) - want
        e1 = _exit_angle(aim + h, cue, ball, v, spin_x) - want
        if math.isnan(e0) or math.isnan(e1):
            break
        slope = (e1 - e0) / h
        if abs(slope) < 1e-6:
            break
        step = -e0 / slope
        step = max(-0.05, min(0.05, step))
        aim += step
        if abs(step) < 1e-6:
            break
    return aim


def _geom_prob(d_cue: float, d_pot: float, cos_cut: float, pocket_ok: float) -> float:
    """经验进球概率。形状是"三重指数衰减 × 切角惩罚"，量级对着真实命中率调过：

    300px 的半球直球 ≈ 0.8，900px 的半球直球 ≈ 0.35，45° 切角再打七折。
    """
    if pocket_ok <= 0.0:
        return 0.0
    p = (math.exp(-d_cue / 2100.0) * math.exp(-d_pot / 1300.0)
         * (max(0.0, cos_cut) ** 1.35) * pocket_ok * 1.18)
    return max(0.0, min(0.97, p))


def candidates(world, cue, ball, elev_i: int = ELEV_DEFAULT) -> list[Shot]:
    """这颗目标球 × 六个袋口的全部可行解（未排序）。"""
    out: list[Shot] = []
    for pk_i, (px, py) in enumerate(POCKETS):
        ux, uy = _unit(px - ball.x, py - ball.y)
        d_pot = math.hypot(px - ball.x, py - ball.y)
        gx, gy = ball.x - ux * BALL_D, ball.y - uy * BALL_D
        if not (BALL_R + 1 <= gx <= PW - BALL_R - 1
                and BALL_R + 1 <= gy <= PH - BALL_R - 1):
            continue
        d_cue = math.hypot(gx - cue.x, gy - cue.y)
        if d_cue < BALL_D * 0.75:
            continue
        wx, wy = _unit(gx - cue.x, gy - cue.y)
        cos_cut = wx * ux + wy * uy
        if cos_cut < 0.22:                 # 切角 > 77°，纯赌
            continue
        ok = _pocket_ok(pk_i, ux, uy)
        if ok <= 0.0:
            continue
        # 球能不能从这个袋口的两个袋角之间穿过去（纯方向判据看不出"蹭袋角"）
        if not _mouth_clear(pk_i, ball.x, ball.y):
            continue
        # 白球→幽灵球：不能被别的球挡住（终点也算，所以幽灵球位上已有球也会被判掉）
        if path_blocked(world, cue.x, cue.y, gx, gy, skip=(cue,)):
            continue
        # 目标球→袋口：同样不能有球挡
        if path_blocked(world, ball.x, ball.y, px, py, skip=(cue, ball)):
            continue
        p = _geom_prob(d_cue, d_pot, cos_cut, ok)
        if p <= 0.0:
            continue
        power = _power_for(cue, gx, gy, ball, px, py, cos_cut)
        aim = _aim_with_throw(cue, ball, px, py, 0.0, power)
        out.append(Shot(aim, power, 0.0, 0.0, elev_i, p, ball.name, pk_i))
    return out


# ---------------------------------------------------------------- 关于翻袋
# 试过给 AI 加翻袋（目标球先撞库再进袋），最后没上，原因有两个，都跟库边有关：
#
#   ① 课本的镜像法直接失效。镜像法假设出射角 = 入射角，而真实库边给的是
#      **出库角 > 入射角**（30° 入射 → 33.9°、45° → 52.4°），偏差也不是常数
#      （10° 时 +0.3°、30° 时 +3.9°、45° 时 +7.4°、60° 时 +8.7°）。差几度就够
#      让翻袋差一个球位。要算就得按真物理反解瞄准角。
#   ② 球出库时自转还停在入射方向，会先滑一段（0.13~0.6 s）才被台呢掰回来，
#      出库那一段实际是**弯的**，弯 4~13°（见 tools/cushion_probe.py 的表）。
#
# ⚠️ 2026-11 这两条被来回翻过，记清楚免得再绕：
#    · 先用一个闭式模型（鼻线力矩系数 κ = 1 − 2.5(h−R)/R = 1/14）算出 u/v ≈ 0.13、
#      以为②不成立了。**那是错的**：AJP 09 实测撞库后 u₀/v₀ ≈ 1.11，不是 0.13，
#      闭式模型把库边摩擦的力矩算过头了。
#    · 现在库边换成 IMechE 2010 的三维撞击算法（game/physics.py::cushion_impulse），
#      u/v = 1.26 与实测同一量级，②**确认成立**，而且比最早估的还大一点。
#    · ①从头到尾没变：出库角 > 入射角、偏差随入射角变，镜像法一直不成立。
#
# 实测：用闭式折点（解出库射线过袋心）打 6 个典型翻袋局面，0 进；改成按
# 真物理反解瞄准角，能收敛到 ±10px，但白球真正打出去时目标球速度略有差异，
# 停球点又偏出去几十像素，仍然进不了。要准就得让目标球每杆跑好几次完整
# 仿真，一颗球 4~6 次、15 颗球一局下来 AI 思考时间翻倍，不划算。
# 所以 AI 仍然只找直球，翻袋留给人打（玩家可以自己算）。


# ---------------------------------------------------------------- 物理复核
def clone_world(world) -> World:
    bs = []
    for b in world.balls:
        nb = Ball(b.name, b.x, b.y, b.is_cue)
        nb.alive = b.alive
        bs.append(nb)
    return World(bs)


def simulate(world, shot: Shot, max_steps: int = 9000) -> dict:
    """把一杆真的打出去，返回 {potted:[名字], cue_potted, cue:(x,y), steps, truncated}。

    max_steps 默认 22.5 秒（9000 × PHYS_DT）。台呢摩擦按 AJP 09 实测调小
    （μ_roll 0.0127）之后球滚得久；2026-11 又补上了**库边鼻线高度**那条力矩
    （鼻线 36mm 高，冲量作用在球心上方，出库后不再残留一大块滑移），
    球撞库之后能滚的距离比原来长了一截，最坏的一杆从 3238 步涨到 6176 步
    （15.4s，见 `tools/step_budget.py` 扫遍 11 档力度 × 18 个角度的结果），
    所以上限从 5000 抬到 9000，约 1.46 倍余量。

    截断是有代价的：被截断的仿真是个"球还在滚"的假局面，
    走位评估会拿错落点、进球判断也可能不准。所以返回值里带上
    `truncated` 标记，让调用方知道这次仿真不可信。
    """
    w = clone_world(world)
    cue = w.cue
    phi = math.radians(shot.elev_deg)
    speed = ((MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * shot.power)
             * SHOT_SPEED_COMP * elev_speed_factor(shot.elev_deg))
    dx, dy = dir_rot(math.cos(shot.aim), math.sin(shot.aim), squirt_rad(shot.spin_x))
    cue.vx, cue.vy = dx * speed, dy * speed
    u = speed * (1.0 - 2.5 * shot.spin_y * math.cos(phi))
    cue.usx, cue.usy = dx * u, dy * u
    cue.wz = -shot.spin_x * SIDE_SPIN_PER_BR
    cue.set_side_spin(cue.wz, math.sin(phi), dx, dy)

    potted: list[str] = []
    n = 0
    truncated = True
    while n < max_steps:
        w.step(PHYS_DT)
        n += 1
        for ev in w.events:
            if ev[0] == "pot":
                potted.append(ev[1].name)
        if not w.moving:
            truncated = False
            break
    return {
        "potted": potted,
        "cue_potted": "cue" in potted,
        "cue": (cue.x, cue.y),
        "steps": n,
        "truncated": truncated,
    }


def _next_targets(world, potted: str, skip: Ball) -> list[Ball]:
    """打进 potted 这颗球之后，下一杆的合法目标是谁。

    少了这一步，走位评估会把"停在红球堆后面"当成好走位——可刚打完红球时
    下一杆只能打彩球，停在红球堆里等于自己把自己做上了。规则：
    打完红球 → 下一杆任意彩球；打完彩球 → 红球还在就打红球，否则按顺序打彩球。
    """
    alive = [b for b in world.balls if b.alive and not b.is_cue and b is not skip]
    if potted == "red":
        return [b for b in alive if b.name in SEQUENCE]
    reds = [b for b in alive if b.name == "red"]
    if reds:
        return reds
    for nm in SEQUENCE:          # 红球清完了，彩球必须按分值顺序打
        for b in alive:
            if b.name == nm:
                return [b]
    return []


def _leave_value(name: str) -> float:
    """留在哪颗球上更值钱：黑球 7 分，红球 1 分，但别让红球权重掉到 0。"""
    return 0.5 + 0.5 * BALL_VALUES.get(name, 1) / 7.0


def _best_leave_prob(world, cx: float, cy: float, next_targets) -> float:
    """白球停在 (cx,cy) 时，下一杆最好能有多少收益（0~1）。

    这是一次真几何前瞻：把白球假设放在落点上，对**下一杆的合法目标**重新枚举
    「球 × 6 袋口」，逐条检查幽灵球是否在台内、两段路径是否被挡，再用同一套
    经验命中率算概率。最后乘上目标球的分值权重——停在黑球边上比停在红球边上值钱，
    这是真台球选手最重要的走位直觉之一。
    """
    cue = Ball("cue", cx, cy, is_cue=True)
    best = 0.0
    for b in next_targets:
        if not b.alive:
            continue
        worth = _leave_value(b.name)
        for pk_i, (px, py) in enumerate(POCKETS):
            ux, uy = _unit(px - b.x, py - b.y)
            gx, gy = b.x - ux * BALL_D, b.y - uy * BALL_D
            if not (BALL_R <= gx <= PW - BALL_R and BALL_R <= gy <= PH - BALL_R):
                continue
            d_cue = math.hypot(gx - cx, gy - cy)
            if d_cue < BALL_D:
                continue
            wx, wy = _unit(gx - cx, gy - cy)
            cos_cut = wx * ux + wy * uy
            if cos_cut < 0.3:
                continue
            ok = _pocket_ok(pk_i, ux, uy)
            if ok <= 0.0:
                continue
            if not _mouth_clear(pk_i, b.x, b.y):
                continue
            if path_blocked(world, cx, cy, gx, gy, skip=(cue,)):
                continue
            if path_blocked(world, b.x, b.y, px, py, skip=(cue, b)):
                continue
            p = _geom_prob(d_cue, math.hypot(px - b.x, py - b.y), cos_cut, ok)
            best = max(best, p * worth)
            if best > 0.9:
                return best
    return best


# ---------------------------------------------------------------- 对外接口
def plan(world, rules, rng=None) -> Shot | None:
    """给当前局面挑一杆。

    rng 给了就加一点出杆手感误差（方向和力度各几十分之一），
    这样同一个局面不会每次都打出一模一样的结果；不给就完全确定（测试用）。
    """
    cue = world.cue
    if not cue.alive:
        return None
    targets = legal_targets(world, rules)
    if not targets:
        return None

    cands: list[Shot] = []
    for b in targets:
        cands.extend(candidates(world, cue, b))
    if not cands:
        return _safety(world, cue, targets)
    cands.sort(key=lambda s: -s.prob)

    best: Shot | None = None
    best_score = -1.0
    best_leave = 0.0
    best_next: list[Ball] = []
    for shot in cands[:AI_MAX_SIM]:
        risk = miscue_chance(shot.spin_x, shot.spin_y, shot.elev_deg, shot.power)
        res = simulate(world, shot)
        potted_ok = shot.target_name in res["potted"]
        if res["cue_potted"]:
            # 白球跟着进袋 = 犯规，直接淘汰
            continue
        if res["truncated"]:
            # 仿真被步数上限截断 = 球还在滚，落点还没定。
            # 这种局面算出来的走位收益是假的（球会继续滚到别处），
            # 直接淘汰这一杆，别让假数据把真候选挤掉。
            continue
        target = next((b for b in targets if b.name == shot.target_name), None)
        nxt = _next_targets(world, shot.target_name, target) if target else []
        leave = _best_leave_prob(world, *res["cue"], nxt)
        if potted_ok:
            score = shot.prob * (1.0 - risk) * (0.55 + 0.45 * leave)
        else:
            # 仿真实测没进：几何算得再好也只能算"也许"，大幅降权
            score = shot.prob * 0.12 * (1.0 - risk) * (0.4 + 0.6 * leave)
        if score > best_score:
            best_score = score
            best = shot
            best_leave = leave
            best_next = nxt
            best.note = ("实测进袋" if potted_ok else "几何可行但仿真未进")
            best.prob = shot.prob * (1.0 - risk)

    if best is None or best_score < AI_POT_MIN:
        return _safety(world, cue, targets)

    # 走位微调：同一条线如果能加一点低杆/高杆把白球停得更好，就换掉。
    # 把上面已经算过的"下一杆收益"和下一杆目标传进去，省掉重复枚举。
    alt = _try_spin(world, best, best_leave, best_next)
    if alt is not None:
        best = alt
    if rng is not None:
        best.aim += rng.uniform(-AI_AIM_JITTER, AI_AIM_JITTER)
        best.power = max(0.05, min(1.0, best.power
                                  * (1.0 + rng.uniform(-AI_POWER_JITTER, AI_POWER_JITTER))))
    return best


def _try_spin(world, shot: Shot, base_leave: float, next_targets) -> Shot | None:
    """在同一瞄准线上试低杆/高杆，白球留得好就采用。

    白球已经停得不错（下一杆收益 50% 以上）就别折腾——加杆法本身有风险，
    收益却有限，还得多跑两次仿真。
    """
    if base_leave >= 0.5:
        return None
    best = None
    best_leave = base_leave
    for sx, sy in SPIN_CHOICES[1:]:
        risk = miscue_chance(sx, sy, shot.elev_deg, shot.power)
        if risk > 0.02:
            continue
        cand = Shot(shot.aim, shot.power, sx, sy, shot.elev_i,
                    shot.prob, shot.target_name, shot.pocket_i, shot.note)
        res = simulate(world, cand)
        if shot.target_name not in res["potted"] or res["cue_potted"]:
            continue
        if res["truncated"]:
            # 截断的仿真，落点是假的，不能拿来比走位
            continue
        leave = _best_leave_prob(world, *res["cue"], next_targets)
        if leave > best_leave + 0.12:
            best_leave = leave
            best = cand
            best.note = f"{shot.note}·加杆法走位"
    return best


def _safety(world, cue, targets) -> Shot:
    """没有球能进：轻轻碰一下合法球，尽量不犯规。

    不能简单地"打最近的合法球"——球堆里最近的球往往被别的球挡着（开球时红球
    堆前面正摆着粉球），朝着它打必然先碰到粉球，白送 4 分以上。
    幽灵球法在这里也没用：球堆内部那些红球的幽灵球心都在别人的身位上。

    所以改成扫视线：把 360° 分 0.5° 一格，对每一格做一次射线求交，看白球
    沿这条线**最先**碰到谁。只接受"最先碰到的是合法球"的线，再按接触厚度
    （越正越好）和距离（越近越安全）排序。这样打出来的就是人打球时的那杆
    "顺着缝滚进红球堆"。
    """
    legal = {id(b) for b in targets}
    best = None          # (score, aim, target)
    steps = 720
    for i in range(steps):
        ang = -math.pi + 2.0 * math.pi * i / steps
        dx, dy = math.cos(ang), math.sin(ang)
        ball, point, dist = world.raycast(cue.x, cue.y, dx, dy)
        if ball is None or id(ball) not in legal:
            continue
        # 接触厚度：法线与行进方向越接近 1 越正（0 = 擦边，容易打空）
        nx, ny = _unit(ball.x - point[0], ball.y - point[1])
        thick = dx * nx + dy * ny
        if thick < 0.12:
            continue
        # 越近越安全（留给对手的球越少），厚球优先
        score = thick * 2.0 - dist / PW
        if best is None or score > best[0]:
            best = (score, ang, ball)
    if best is not None:
        _, ang, ball = best
        return Shot(ang, AI_SAFE_POWER, 0.0, 0.0, ELEV_DEFAULT, 0.0,
                    ball.name, -1, "没有可进球，打安全球", safe=True)

    # 连一条干净的线都找不到：退回最近的那颗，至少把球打出去
    best_b = min(targets, key=lambda b: math.hypot(b.x - cue.x, b.y - cue.y))
    ux, uy = _unit(best_b.x - cue.x, best_b.y - cue.y)
    aim = math.atan2(best_b.y - uy * BALL_D - cue.y, best_b.x - ux * BALL_D - cue.x)
    return Shot(aim, AI_SAFE_POWER, 0.0, 0.0, ELEV_DEFAULT, 0.0, best_b.name, -1,
                "没有可进球，打安全球", safe=True)


def best_cue_spot(world, rules) -> tuple[float, float] | None:
    """白球在手时，在 D 区里挑一个"下一杆最好打"的位置。"""
    cue = world.cue
    targets = legal_targets(world, rules)
    if not targets:
        return None
    best_spot = None
    best_p = -1.0
    was_alive = cue.alive
    for ix in range(9):
        x = BALL_R + 3 + (BAULK_X - BALL_R - 6) * ix / 8.0
        for iy in range(9):
            y = PH / 2 - D_R + 2 + (D_R * 2 - 4) * iy / 8.0
            if not in_d(x, y):
                continue
            cue.alive = True
            if not world.free_spot(x, y, ignore=cue):
                continue
            cue.x, cue.y = x, y
            p = 0.0
            for b in targets:
                for s in candidates(world, cue, b):
                    p = max(p, s.prob)
            if p > best_p:
                best_p = p
                best_spot = (x, y)
    cue.alive = was_alive
    if best_spot is not None:
        cue.x, cue.y = best_spot
    return best_spot

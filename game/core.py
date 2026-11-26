"""游戏状态机：把物理、规则、交互粘在一起。

刻意不 import Qt——这样无头测试可以直接跑整局逻辑，不用起窗口。
状态：aim（瞄准）/ charge（蓄力）/ roll（球在滚）/ place（白球落袋后摆球）/ over（一局或整场结束）
"""

from __future__ import annotations

import math
import random

from .constants import (
    BALL_D,
    BALL_R,
    BAULK_X,
    CUE_PATH_MAX_PX,
    ELEV_DEFAULT,
    ELEV_JUMP_KEEP,
    ELEV_STEPS,
    MAX_SHOT_SPEED,
    MISCUE_ANGLE_MAX,
    MISCUE_CURVE,
    MISCUE_HARD,
    MISCUE_JITTER,
    MISCUE_KEEP,
    MISCUE_KEEP_JITTER,
    MISCUE_POWER_HI,
    MISCUE_POWER_LO,
    MISCUE_SIDE_BOOST,
    MISCUE_SOFT,
    MISCUE_SPIN_LOSS,
    MISCUE_SQUIRT,
    MIN_SHOT_SPEED,
    PH,
    PHYS_DT,
    POT_FX_TIME,
    PW,
    SHOT_SPEED_COMP,
    SIDE_SPIN_PER_BR,
    SPIN_EDGE,
    SPIN_LEVER,
    SPOTS,
    elev_aim_sigma,
    in_d,
    jump_chance,
    nearest_pocket_index,
    spin_axes,
    squirt_rad,
)
from .physics import (
    Ball,
    World,
    contact_speed,
    cue_after_contact,
    dir_rot,
    predict_roll,
    throw_offset,
)
from .rules import Match, Rules
from .settings import AIM_TAU_MAX, Settings

STATE_AIM = "aim"
STATE_CHARGE = "charge"
STATE_ROLL = "roll"
STATE_PLACE = "place"
STATE_OVER = "over"


def miscue_chance(sx: float, sy: float, elev_deg: float = 0.0,
                  power: float = 1.0) -> float:
    """击球点 (b_x/R, b_y/R) 在抬杆 φ 下的滑杆概率（0~1）。

    把击球点换算到"椭圆"里就能和几何对上：横半轴恒为摩擦锥极限 B_R_LIMIT，
    竖半轴被抬杆拉长到 B_R_LIMIT/cosφ（见 constants.spin_axes 的推导）。
    ρ = 1 是摩擦锥边界：ρ ≤ 1 位于锥内，杆头一定咬得住；ρ ≥ MISCUE_HARD
    时杆头已经压到球面外沿，轻推也救不回来（几何注定），所以概率恰好 100%。

    力度只"打折"：p = 1 − (1 − g)^k，k 随力度从 0.75 涨到 1.25。
    用这个写法而不是直接乘力度，是为了保证 ρ ≥ HARD 时永远等于 1。
    """
    bx, by = spin_axes(elev_deg)
    rho = math.hypot(sx / bx, sy / by)
    if rho <= MISCUE_SOFT:
        return 0.0
    t = min(1.0, (rho - MISCUE_SOFT) / (MISCUE_HARD - MISCUE_SOFT))
    g = t ** MISCUE_CURVE
    k = MISCUE_POWER_LO + MISCUE_POWER_HI * power
    return 1.0 - (1.0 - g) ** k


def elev_speed_factor(elev_deg: float) -> float:
    """抬杆后前冲只剩 cosφ：推力的竖直分量被台呢吃掉了，传不进球心。

    保留 0.55 的下界——再低就变成"打不出力"而不是"姿势不对"了。
    """
    return max(0.55, math.cos(math.radians(elev_deg)))


def build_world() -> World:
    """标准斯诺克开局布局：15 颗红球三角 + 6 颗彩球定位 + 白球在 D 区。"""
    balls: list[Ball] = []
    # 白球放在 D 区偏下，错开咖啡球所在的中线，开球视线才通
    balls.append(Ball("cue", BAULK_X - 62.0, PH / 2 + 64.0, is_cue=True))
    for name in ("yellow", "green", "brown", "blue", "pink", "black"):
        x, y = SPOTS[name]
        balls.append(Ball(name, x, y))

    # 红球：顶点贴着粉球，向黑球方向展开成 1+2+3+4+5
    gap = 0.5
    d = BALL_D + gap
    apex_x = SPOTS["pink"][0] + d
    col_dx = d * math.sqrt(3) / 2
    for col in range(5):
        for row in range(col + 1):
            x = apex_x + col * col_dx
            y = PH / 2 + (row - col / 2) * d
            balls.append(Ball("red", x, y))
    return World(balls)


class Game:
    def __init__(self, seed: int | None = None, best_of: int | None = None,
                 settings: Settings | None = None):
        self.on_event = None  # 音效回调：fn(kind, strength)
        # 滑杆是概率事件，必须可复现：测试里传 seed 就能拿到确定的序列
        self.rng = random.Random(seed)
        # 设置只在主程序里从磁盘读；测试默认拿一份全新的默认值，
        # 免得"我这台机器调过灵敏度"把回归结果带偏
        self.settings = settings if settings is not None else Settings()
        self.best_of = best_of if best_of is not None else self.settings.best_of
        self.match = Match(self.best_of)
        self.ai_mode = self.settings.ai_opponent
        # 设置面板的界面状态（开没开、哪一页、键盘停在哪一行）。
        # 放在 Game 上是为了让渲染层不必认识窗口类：render 只读这几个字段。
        self.settings_open = False
        self.settings_page = 0
        self.settings_focus = 0
        self.reset()

    def _rng(self) -> random.Random:
        """取随机源。测试会用 Game.__new__ 绕过 __init__，这里兜一下。"""
        rng = getattr(self, "rng", None)
        if rng is None:
            rng = self.rng = random.Random()
        return rng

    # ---------------- 赛制 ----------------
    def reset(self) -> None:
        """重开整场（局分、单杆最高分一起清零）。"""
        self.match = Match(self.best_of)
        self._reset_frame(keep_settings=False)

    def next_frame(self) -> bool:
        """开下一局：只换球局，局分/最高分留着。比赛已经打完就返回 False。"""
        if not self.match.can_start_next_frame():
            return False
        self.match.next_frame()
        self._reset_frame(keep_settings=True)
        return True

    def _reset_frame(self, keep_settings: bool = False) -> None:
        self.world = build_world()
        self.rules = Rules(self.world, self.match)
        self.state = STATE_AIM
        self.aim = 0.0
        self.aim_target = 0.0     # 鼠标指向的目标角；灵敏度 < 100% 时 aim 追着它走
        self.power = 0.0
        # 击球点：真实 b/R 坐标，范围 [-1, 1]（球面内）：
        #   spin_y > 0 打在白球上沿（高杆/跟杆），< 0 打在下沿（低杆/缩杆）
        #   spin_x > 0 打在右侧（右塞），< 0 打在左侧（左塞）
        if not keep_settings:
            self.spin_x = 0.0
            self.spin_y = 0.0
            self.elev_i = ELEV_DEFAULT
        # 上一杆是否滑杆、当时的方向偏差（度）、以及此刻的滑杆风险
        self.miscue = False
        self.jumped = False          # 上一杆打跳了
        self.miscue_dev = 0.0
        self.miscue_risk_now = 0.0
        # 落袋动画队列：[(球名, 起点 x, 起点 y, 袋口序号, 已过时间), ...]
        # 球在台面里侧就已经被判定进袋，这里补一段"往袋里掉"的位移+缩小，
        # 不然球会在台呢上凭空消失。
        self.pot_fx = []
        self.ai_hint = None          # AI 建议（ai.Shot），由主程序按需计算
        self.ai_mode = getattr(self, "ai_mode", False)   # 玩家 2 是否由 AI 接管
        # 初始瞄准红球堆下沿（中路被蓝球/粉球挡着），这个角度开球不会洗袋
        self.pointer = (SPOTS["pink"][0] + 90.0, PH / 2 + 45.0)
        self.set_pointer(*self.pointer)
        self.message = ("开球：目标红球，直接打向红球堆"
                        if self.match.frame_no == 1 else
                        f"第 {self.match.frame_no} 局开球")
        self.message_ttl = 4.0
        self.acc = 0.0
        self.shots = 0

    def cycle_best_of(self) -> int:
        """B 键：1 → 3 → 5 → 7 局，换完直接重开整场。"""
        from .constants import BEST_OF_CHOICES

        i = BEST_OF_CHOICES.index(self.best_of) if self.best_of in BEST_OF_CHOICES else 0
        return self.set_best_of(BEST_OF_CHOICES[(i + 1) % len(BEST_OF_CHOICES)])

    def set_best_of(self, n: int) -> int:
        """设置里选赛制：跟 B 键同一条路径——改了就重开整场，并写回设置。"""
        if n == self.best_of:
            return self.best_of
        self.best_of = n
        self.settings_of().best_of = n
        self.reset()
        self._say(f"赛制改为 {n} 局 {n // 2 + 1} 胜，重新开赛", 3.0)
        return n

    # ---------------- 查询 ----------------
    def settings_of(self) -> Settings:
        """取设置。测试里有绕开 __init__ 造的 Game，这里兜一份默认值。"""
        s = getattr(self, "settings", None)
        if s is None:
            s = self.settings = Settings()
        return s

    def aim_gain(self) -> float:
        return self.settings_of().aim_sensitivity

    def power_cap(self) -> float:
        return self.settings_of().power_cap

    def charge_rate(self) -> float:
        """每秒涨多少力度（%）。蓄力是线性的：power += dt × rate / 100。"""
        return self.settings_of().charge_rate

    def charge_time(self) -> float:
        """打到满力要几秒——速度的倒数，只为提示/探针，不参与计算。"""
        return 100.0 / max(1e-6, self.charge_rate())

    def aim_dir(self) -> tuple[float, float]:
        return math.cos(self.aim), math.sin(self.aim)

    def travel_dir(self) -> tuple[float, float]:
        """白球真正的出射方向 = 杆轴方向 + squirt 偏出。

        瞄准提示画的必须是这个方向，否则带塞时箭头会系统性地少偏 3°。
        """
        return dir_rot(*self.aim_dir(), squirt_rad(self.spin_x))

    def can_shoot(self) -> bool:
        return self.state == STATE_AIM and self.world.cue.alive and not self.world.moving

    def power_pct(self) -> int:
        return int(round(self.power * 100))

    def throw_offset(self, target) -> float:
        """预测这一杆会把目标球带偏多少弧度（给瞄准箭头用）。

        法线必须取「接触点（幽灵球心）→ 目标球心」，不能拿白球当前位置去连——
        远距离瞄同一颗球时两者差好几度，预测就废了。
        """
        cue = self.world.cue
        dx, dy = self.travel_dir()
        _, point, dist = self.world.raycast(cue.x, cue.y, dx, dy)
        if point is None:
            return 0.0
        power = self.power if self.state == STATE_CHARGE else 0.45
        speed = ((MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power)
                 * SHOT_SPEED_COMP * elev_speed_factor(self.elev_deg()))
        v = contact_speed(speed, dist)   # 用撞上那一刻的速度，中间要掉不少速
        return throw_offset(
            point[0], point[1], target.x, target.y,
            dx * v, dy * v,
            -self.spin_x * SIDE_SPIN_PER_BR,
        )

    def cue_path(self, max_len: float = CUE_PATH_MAX_PX) -> list[tuple[float, float]]:
        """母球撞上目标球之后的预测路线（台面坐标点列，含首点）。

        只预测"这一杆撞完"的一段：白球撞到第一颗球之后怎么走。
        撞前那一段由瞄准线负责，两条线共用同一次 raycast 与同一个接触速度，
        所以起点必然接得上，不会出现"线画到这儿、路线从别处开始"。

        撞后速度用 `cue_after_contact`（与真实碰撞同一套法向/切向冲量公式），
        缩杆回拉、高杆跟进、加塞弧线再按台呢摩擦单独推演（`predict_roll`）。
        没有目标球（打空）、白球已经停死、或势均力敌到几乎没有位移时返回空。
        """
        cue = self.world.cue
        if not cue.alive or self.state not in (STATE_AIM, STATE_CHARGE):
            return []
        power = self.power if self.state == STATE_CHARGE else 0.45

        # 每帧都会来问一次（渲染要画），但只在"瞄准/杆法/力度/球位"变了才真算：
        # 一次推演 0.3~1 ms，不缓存的话光是这条线就吃掉一帧的 5%。
        key = (cue.x, cue.y, self.aim, self.spin_x, self.spin_y, self.elev_i,
               power, self.state,
               tuple((b.x, b.y) for b in self.world.balls if b.alive))
        cache = getattr(self, "_cue_path_cache", None)
        if cache is not None and cache[0] == key:
            return cache[1]

        out = self._cue_path(power, max_len)
        self._cue_path_cache = (key, out)
        return out

    def _cue_path(self, power: float, max_len: float) -> list[tuple[float, float]]:
        cue = self.world.cue
        dx, dy = self.travel_dir()
        hit, point, dist = self.world.raycast(cue.x, cue.y, dx, dy)
        if hit is None or point is None:
            return []
        phi = math.radians(self.elev_deg())
        speed = ((MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power)
                 * SHOT_SPEED_COMP * elev_speed_factor(self.elev_deg()))
        v = contact_speed(speed, dist)   # 撞上那一刻的速度，途中要掉不少速
        vx, vy = dx * v, dy * v

        # 法向 = 目标球心 → 接触点（幽灵球心），与 _collide_balls 的 n = a − b 同向
        nx, ny = point[0] - hit.x, point[1] - hit.y
        ln = math.hypot(nx, ny)
        if ln < 1e-9:
            return []
        nx, ny = nx / ln, ny / ln

        wz = -self.spin_x * SIDE_SPIN_PER_BR
        vx2, vy2, ax, ay, jt = cue_after_contact(vx, vy, wz, nx, ny)
        # 撞后自转的滑移量：出杆时的 u 沿出射方向，再叠上法向冲量与切向冲量
        # （release() 里那套 u = v·(1 − 2.5·b⊤/R) 原样搬过来）
        u = v * (1.0 - SPIN_LEVER * self.spin_y * math.cos(phi))
        usx = dx * u + ax + jt * ny
        usy = dy * u + ay - jt * nx
        wz2 = wz + 2.5 * jt / BALL_R

        # 侧旋的转轴在出杆时就定死了（撞球不改变它），所以弧线方向仍按出射方向取
        tilt = min(1.0, max(0.0, math.sin(phi)))
        if wz2 and tilt > 0.0:
            sgn = 1.0 if wz2 < 0 else -1.0
            swx, swy = -dy * sgn, dx * sgn
        else:
            swx = swy = 0.0

        # 预览用 1/200 s 步长：走满 620px 时终点与 1/400 只差 0.3px，
        # 计算量却少一半
        pts = predict_roll(point[0], point[1], vx2, vy2, usx, usy,
                           wz2, tilt, swx, swy, max_len, dt=PHYS_DT * 2)
        if len(pts) < 3:
            return []

        # 路上撞到别的球就停：predict_roll 只推一颗球，不处理球球碰撞。
        # 每隔几个点查一次——点间距不到 1px，差这么几点在画面上看不出来。
        # **刚被撞的那颗要排除**：母球撞完本来就贴着它（间距正好 2R），
        # 跟杆往前一走就"进入 2R"了，那不算二次碰撞——那颗球其实已经飞走了。
        cutoff = len(pts)
        others = [b for b in self.world.balls
                  if b.alive and b is not cue and b is not hit]
        lim = (BALL_D - 2.0) ** 2
        for k in range(2, len(pts), 3):
            px, py = pts[k]
            for b in others:
                if (px - b.x) ** 2 + (py - b.y) ** 2 < lim:
                    cutoff = k
                    break
            if cutoff != len(pts):
                break
        pts = pts[:cutoff]
        out = pts[::3]
        if out[-1] != pts[-1]:
            out.append(pts[-1])
        return out

    # ---------------- 杆法 ----------------
    def elev_deg(self) -> float:
        return ELEV_STEPS[self.elev_i]

    def elev_label(self) -> str:
        from .constants import ELEV_LABELS

        return ELEV_LABELS[self.elev_i]

    def set_elev_index(self, i: int) -> None:
        i = max(0, min(len(ELEV_STEPS) - 1, i))
        if i == self.elev_i:
            return
        self.elev_i = i
        self._say(f"杆尾抬高 {ELEV_STEPS[i]:.0f}°（{self.elev_label()}）", 1.6)

    def cycle_elev(self, step: int = 1) -> int:
        self.set_elev_index(self.elev_i + step)
        return self.elev_i

    def set_spin(self, sx: float, sy: float) -> None:
        """设置击球点。超出球面就沿径向收回来（球是圆的，不是方块）。"""
        d = math.hypot(sx, sy)
        if d > SPIN_EDGE:
            k = SPIN_EDGE / d
            sx, sy = sx * k, sy * k
        if (sx, sy) != (self.spin_x, self.spin_y) and self.state in (STATE_AIM, STATE_CHARGE):
            self.spin_x, self.spin_y = sx, sy

    def nudge_spin(self, dsx: float, dsy: float) -> None:
        self.set_spin(self.spin_x + dsx, self.spin_y + dsy)

    def reset_spin(self) -> None:
        self.set_spin(0.0, 0.0)

    def spin_radius(self) -> float:
        return math.hypot(self.spin_x, self.spin_y)

    def b_mm(self) -> float:
        """接触点离球心的实际距离（毫米）——给玩家一个真实的量级参照。"""
        from .constants import B_D_MM

        return self.spin_radius() * B_D_MM

    def miscue_risk(self, power: float | None = None) -> float:
        """当前击球点（与力度、抬杆角）下的滑杆风险。

        瞄准阶段还不知道会蓄多少力，按满力算——宁可把最坏情况先告诉玩家。
        """
        if power is None:
            power = self.power if self.state == STATE_CHARGE else 1.0
        return miscue_chance(self.spin_x, self.spin_y, self.elev_deg(), power)

    def spin_label(self) -> str:
        """把击球点翻译成玩家看得懂的杆法名。"""
        if self.state not in (STATE_AIM, STATE_CHARGE):
            return ""
        if self.spin_y > 0.12:
            v = "高杆"
        elif self.spin_y < -0.12:
            v = "低杆"
        else:
            v = "中杆"
        if self.spin_x > 0.12:
            h = "右塞"
        elif self.spin_x < -0.12:
            h = "左塞"
        else:
            h = ""
        if not h and v != "中杆":
            return v
        if not h:
            return "定杆"
        return v + h

    # ---------------- 输入 ----------------
    def set_pointer(self, x: float, y: float) -> None:
        """鼠标位置 → 瞄准角。

        灵敏度 100%（默认）时 aim 直接等于鼠标方向，和改动前逐位一致；
        低于 100% 时只更新**目标角**，真正的 aim 在 update() 里带着惯性追过去
        （见 _follow_aim），于是手抖/高 DPI 鼠标不会把线一下甩过头。
        """
        self.pointer = (x, y)
        if self.state in (STATE_AIM, STATE_CHARGE):
            cue = self.world.cue
            dx, dy = x - cue.x, y - cue.y
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                self.aim_target = math.atan2(dy, dx)
                if self.aim_gain() >= 0.999:
                    self.aim = self.aim_target

    def _follow_aim(self, dt: float) -> None:
        """一阶惯性跟随：d(aim)/dt = (目标 − aim)/τ，τ = AIM_TAU_MAX·(1−k)。

        每帧走剩余角差的 `1 − e^(−dt/τ)`——用指数而不是"每帧转固定比例"，
        手感才与帧率无关：60fps 和 144fps 追得一样快。角度差按最短路取，
        否则从 +179° 追到 −179° 会绕一整圈。
        """
        tgt = getattr(self, "aim_target", None)
        if tgt is None:
            return
        k = self.aim_gain()
        if k >= 0.999:
            self.aim = tgt
            return
        if self.state not in (STATE_AIM, STATE_CHARGE):
            return
        d = math.atan2(math.sin(tgt - self.aim), math.cos(tgt - self.aim))
        if abs(d) < 1e-6:
            self.aim = tgt
            return
        tau = AIM_TAU_MAX * (1.0 - k)
        self.aim += d * (1.0 - math.exp(-dt / tau))

    def begin_charge(self) -> None:
        if self.can_shoot():
            self.state = STATE_CHARGE
            self.power = 0.0

    def cancel_charge(self) -> None:
        if self.state == STATE_CHARGE:
            self.state = STATE_AIM
            self.power = 0.0
            self._say("取消击球", 1.2)

    def release(self) -> None:
        if self.state != STATE_CHARGE:
            return
        # 力度上限：蓄力条本来就顶在 cap 上，这里再夹一次是为了防
        # 「AI 直接写 power」和「设置里临时调低了上限」这两条旁路
        power = min(self.power, self.power_cap())
        self.power = 0.0
        self.state = STATE_AIM
        self.miscue = False
        self.jumped = False
        self.miscue_dev = 0.0
        cue = self.world.cue
        if not cue.alive or power < 0.03:
            return
        dx, dy = self.aim_dir()
        elev = self.elev_deg()
        phi = math.radians(elev)
        speed = ((MIN_SHOT_SPEED + (MAX_SHOT_SPEED - MIN_SHOT_SPEED) * power)
                 * SHOT_SPEED_COMP * elev_speed_factor(elev))
        nominal = speed

        # squirt：杆头打在侧面时自己也弹开了，球会朝塞的反方向偏出几度（与力度无关）。
        # 这一下发生在出杆瞬间，所以放在"瞄准方向 → 出射方向"的转换里。
        dx, dy = dir_rot(dx, dy, squirt_rad(self.spin_x))
        # 抬杆还会放大出杆方向误差：站姿越立，杆送得越不直。
        sigma = elev_aim_sigma(elev)
        if sigma > 0.0:
            dx, dy = dir_rot(dx, dy, self._rng().gauss(0.0, math.radians(sigma)))

        # 滑杆：击球点越靠球面外沿、发力越猛，杆头越容易从球面上蹭开。
        risk = miscue_chance(self.spin_x, self.spin_y, elev, power)
        self.miscue_risk_now = risk
        spin_keep = 1.0
        if risk > 0.0 and self._rng().random() < risk:
            self.miscue = True
            speed, dx, dy = self._slip(speed)
            spin_keep = MISCUE_SPIN_LOSS
        elif self._rng().random() < jump_chance(elev, self.spin_y):
            # 打跳：立杆打下沿，杆头把球顶得跳起来，一部分能量跑到竖直方向去了
            self.jumped = True
            speed *= ELEV_JUMP_KEEP

        cue.vx = dx * speed
        cue.vy = dy * speed
        # 杆法：击球点偏离球心 → 球不只前进，还在原地打滑。
        # u = v·(1 − 2.5·b⊤/R)，2.5 = 1 + 5/2 来自实心球的转动惯量。
        # b⊤ 是"垂直于杆轴"的竖直偏移 = b_y·cosφ —— 抬杆会让杆法变钝，这在真台上
        # 是常识（立杆打不出缩杆），这里自然地从几何里掉出来。
        u = speed * (1.0 - SPIN_LEVER * self.spin_y * math.cos(phi) * spin_keep)
        cue.usx = dx * u
        cue.usy = dy * u
        # 右塞 = 球顺时针自转 = 从上方看角速度为负；滑杆时杆头擦过球面，塞反而更大
        boost = MISCUE_SIDE_BOOST if self.miscue else 1.0
        cue.set_side_spin(-self.spin_x * SIDE_SPIN_PER_BR * boost,
                          math.sin(phi), dx, dy)
        self.rules.begin_shot()
        self.state = STATE_ROLL
        self.acc = 0.0
        self.shots += 1
        self.ai_hint = None
        if self.miscue:
            self._say(
                f"滑杆！杆头从球面滑开了：方向偏 {self.miscue_dev:+.1f}°，"
                f"力量只剩 {speed / max(1.0, nominal):.0%}",
                3.2,
            )
            if self.on_event:
                self.on_event("miscue", power)
        elif self.jumped:
            self._say(
                f"打跳了！立杆压下沿把球顶了起来，前冲只剩 {ELEV_JUMP_KEEP:.0%}",
                3.0,
            )
        if self.on_event:
            self.on_event("cue", power)

    def _slip(self, speed: float) -> tuple[float, float, float]:
        """滑杆的那一下：杆头从球面上滑开，力量掉一大半、方向被甩偏。

        方向偏差以 squirt（出杆偏出）为主：右塞正常出杆就会偏左，滑杆只是把这个
        偏移放大好几倍；纯高杆/低杆没有横向分量，就只剩随机抖动。
        """
        rng = self._rng()
        if self.spin_x > 1e-6:
            side = -1.0     # 右塞 → 甩向左侧
        elif self.spin_x < -1e-6:
            side = 1.0
        else:
            side = 0.0
        dev = side * MISCUE_SQUIRT + rng.uniform(-MISCUE_JITTER, MISCUE_JITTER)
        dev = max(-MISCUE_ANGLE_MAX, min(MISCUE_ANGLE_MAX, dev))
        self.miscue_dev = dev
        ang = self.aim + math.radians(dev)
        keep = MISCUE_KEEP * (1.0 + rng.uniform(-MISCUE_KEEP_JITTER, MISCUE_KEEP_JITTER))
        return speed * keep, math.cos(ang), math.sin(ang)

    def try_place(self, x: float, y: float) -> bool:
        """白球落袋后摆球：只能在 D 区内、且不能压着别的球。"""
        if self.state != STATE_PLACE:
            return False
        cue = self.world.cue
        if not in_d(x, y):
            self._say("白球只能摆在左侧 D 区内", 1.6)
            return False
        cue.alive = True
        ok = self.world.free_spot(x, y, ignore=cue)
        if not ok:
            cue.alive = False
            self._say("这个位置已经有球了", 1.6)
            return False
        cue.x, cue.y = x, y
        cue.stop()
        self.state = STATE_AIM
        self.pointer = (x + 200.0, y)
        self._say("白球已摆好", 1.4)
        return True

    def place_default(self) -> bool:
        """空格：把白球放回默认开球点（压着球就沿着 D 区找空位）。"""
        if self.state != STATE_PLACE:
            return False
        cue = self.world.cue
        for k in range(0, 9):
            for x in (BAULK_X - 46.0 - k * 18.0, BAULK_X - 46.0 + k * 18.0):
                for y in (PH / 2, PH / 2 - 34, PH / 2 + 34, PH / 2 - 68, PH / 2 + 68):
                    if in_d(x, y):
                        cue.alive = True
                        if self.world.free_spot(x, y, ignore=cue):
                            cue.x, cue.y = x, y
                            cue.stop()
                            self.state = STATE_AIM
                            self.pointer = (x + 200.0, y)
                            self._say("白球已摆好", 1.4)
                            return True
                        cue.alive = False
        return False

    # ---------------- AI ----------------
    def ai_plan(self):
        """算一杆：返回 ai.Shot（含进球概率），没得打就返回安全球。"""
        from .ai import plan

        return plan(self.world, self.rules, self._rng())

    def ai_shoot(self) -> bool:
        """让 AI 替当前这一方出杆。返回是否真的出杆了。"""
        from .ai import best_cue_spot

        if self.state == STATE_PLACE:
            spot = best_cue_spot(self.world, self.rules)
            if spot is not None and self.try_place(*spot):
                pass
            elif not self.place_default():
                return False
        if not self.can_shoot():
            return False
        shot = self.ai_plan()
        if shot is None:
            return False
        self.elev_i = shot.elev_i
        self.set_spin(shot.spin_x, shot.spin_y)
        self.aim = shot.aim
        cue = self.world.cue
        self.pointer = (cue.x + math.cos(shot.aim) * 300.0,
                        cue.y + math.sin(shot.aim) * 300.0)
        self.ai_hint = shot
        self.begin_charge()
        self.power = shot.power
        self.release()
        return True

    # ---------------- 每帧 ----------------
    def update(self, dt: float) -> None:
        dt = min(max(dt, 0.0), 0.05)
        self._follow_aim(dt)
        if self.state == STATE_CHARGE:
            self.power = min(self.power_cap(),
                             self.power + dt * self.charge_rate() / 100.0)
        if self.message_ttl > 0.0:
            self.message_ttl = max(0.0, self.message_ttl - dt)

        fx = getattr(self, "pot_fx", None)
        if fx:
            for item in fx:
                item[4] += dt
            self.pot_fx = [item for item in fx if item[4] < POT_FX_TIME]

        if self.world.moving:
            self.acc += dt
            guard = 0
            while self.acc >= PHYS_DT and guard < 800:
                self.world.step(PHYS_DT)
                self.acc -= PHYS_DT
                guard += 1
                self._drain_events()
            if not self.world.moving:
                self.acc = 0.0

        if self.state == STATE_ROLL and not self.world.moving:
            self._settle()

    def _drain_events(self) -> None:
        for ev in self.world.events:
            kind = ev[0]
            if kind == "hit":
                self.rules.note_contact(ev[1], ev[2])
                if self.on_event:
                    self.on_event("hit", ev[3])
            elif kind == "pot":
                self.rules.note_pot(ev[1])
                self._start_pot_fx(ev[1])
                if self.on_event:
                    self.on_event("pot", 0.0)
            elif kind == "cushion":
                if self.on_event:
                    self.on_event("cushion", ev[2])

    def _start_pot_fx(self, ball) -> None:
        """记一条落袋动画。球这时已经 alive=False，只能把位置和球名抄下来。"""
        fx = getattr(self, "pot_fx", None)
        if fx is None:
            fx = self.pot_fx = []
        fx.append(
            [ball.name, ball.x, ball.y, nearest_pocket_index(ball.x, ball.y), 0.0]
        )

    def _settle(self) -> None:
        res = self.rules.end_shot()
        self.state = STATE_AIM
        self._say(res["message"], 3.2)
        if res["cue_in_hand"]:
            self.state = STATE_PLACE
            self.power = 0.0
            self._say("白球落袋：在 D 区内点击摆放白球（空格用默认位置）", 6.0)
        if res["frame_over"]:
            self.state = STATE_OVER
            m = self.match
            if m.over:
                who = "平局" if m.winner is None else f"玩家 {m.winner + 1}"
                self._say(f"{who}赢下比赛　局分 {m.frames_won[0]}:{m.frames_won[1]}", 6.0)
            else:
                who = "平局" if res["winner"] is None else f"玩家 {res['winner'] + 1}"
                self._say(
                    f"第 {m.frame_no} 局结束：{who}　局分 "
                    f"{m.frames_won[0]}:{m.frames_won[1]}　空格开下一局",
                    6.0,
                )

    def _say(self, text: str, ttl: float) -> None:
        self.message = text
        self.message_ttl = ttl

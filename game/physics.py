"""台球物理：纯 Python，不依赖任何渲染库。

设计取舍：
  · 等质量圆球，碰撞按法向冲量交换速度，恢复系数可调；
  · 摩擦用「恒定减速度」而不是速度阻尼——真实台球是近似匀减速停下，
    用 v *= 0.99 那种阻尼会导致远台球永远停不下来或突然刹死；
  · 库边当作线段做胶囊碰撞，角袋/中袋处留缺口，球才能进袋；
  · 物理子步固定 1/400 s，与帧率解耦，最高球速下单步位移也远小于球半径，不会穿透。

杆法（spin）模型——这次的关键扩展：
  除球心速度 v，每颗球还记「接触点滑动速度」u 和「侧旋角速度」wz。
  u 是球与台呢接触点相对台面的速度：u == 0 表示纯滚动，u != 0 表示球在"边滑边滚"。
  滑动相里摩擦力既作用于球心（改变 v）也产生力矩（改变自转），对实心球（I = 2/5 mR²）
  可以推出 du/dt = 3.5 * a_friction —— 于是不必真的存角速度向量，只迭代 u 就够，
  顶旋/底旋/定杆自然地从这一个量里冒出来：
    · 击球点在中心（u = v）：滑动到 u=0 时球心掉速 2/7，正好是台球理论的经典 5/7 定律；
    · 低杆（u > v）：摩擦持续向后拖着球，撞球后球心速度归零而底旋还在 → 球倒退（缩杆）；
    · 高杆（u < 0 沿运动方向）：摩擦一直补速，撞球后还能跟着走（跟杆）。
  侧旋 wz 有四个去处，全都由这一个量驱动：
    · 碰库：切平面内的库仑摩擦把侧旋"翻译"成切向速度 → 左右塞的出入库角不同；
    · 拨球（throw）：球与球接触点的摩擦冲量把目标球带偏几度，切球和侧塞各有贡献；
      摩擦系数随接触点滑移速度下降，所以慢球偏得多、快球偏得少（真台实测曲线）；
    · 弧线（swerve）：转轴被杆法带歪后，球底一直有横向滑移，台呢持续给横向力；
    · 被弹开的球也会分到一点反向侧旋（真实存在，量很小）。
库边（cushion）——用论文的撞击算法，不是两个经验系数：
  Mathavan / Jackson / Parkin, "A theoretical analysis of billiard ball dynamics
  under cushion impacts", Proc. IMechE Part C 224(9):1863-1873 (2010) 第 2~3 章。
  要点：
    · 鼻线在台呢以上 h = 36mm，球心只有 R = 26.25mm 高 → sinθ = (h−R)/R = 0.3714，
      接触点相对球心在 −R·cosθ·n̂ − (h−R)·ẑ_out；**公法线沿连心线**（m̂ = cosθ·n̂ +
      sinθ·ẑ_out），所以法向冲量对球心**无**力矩，竖直分量被台呢吸收。
    · 摩擦冲量（库仑，μw = 0.14）只作用在垂直于 m̂ 的**切平面**内，方向与接触点
      切向滑移相反；撞库时球同时压在台呢上，台呢摩擦（μs = 0.212）也参与。
    · 恢复用**能量判据**（Stronge）：沿公法线的功 W(Pf) = (1 − e²)W(Pc)，e = 0.98
      是库边**材料**恢复系数，Pc 是压缩终点。不是先验地乘一个 e。
    · 数值积分：以累积法向冲量为自变量分 64 步推进，每步按**当时的**滑移方向重算
      摩擦冲量（滑移方向在撞击中会转，论文 Fig.12）。
  结果：垂直纯滚动撞库反弹比 0.9204（论文 Fig.9 给 0.911、AJP 09 实测低速端 0.910）；
  速度损失最大在 40° 附近；出库角 > 入射角；侧旋能让出库速度超过入库（1.115）。
  撞库只翻转球心速度、不翻转自转，所以出库瞬间 u/v ≈ 1.26（AJP 09 实测 ≈ 1.11），
  球要滑 0.13~0.6 s 才回到纯滚动——出库那一段**是弯的**，这是真台行为。
  旧实现的两个问题：法向冲量被施加两次（反弹成 2.8 倍）；侧旋按固定比例转成切向
  速度却不扣角动量（库边凭空做功，深塞下出库比入库还快 9.2%）。
"""

from __future__ import annotations

import math

from .constants import (
    BALL_FRICTION_FAST,
    BALL_FRICTION_SLOW,
    BALL_FRICTION_VSCALE,
    BALL_R,
    BALL_RESTITUTION,
    CLAMP_SMOOTH,
    CUSHION_BOUNDS,
    CUSHION_COS_T,
    CUSHION_E_MATERIAL,
    CUSHION_IMPACT_STEPS,
    CUSHION_MU,
    CUSHION_MU_CLOTH,
    CUSHION_SIN_T,
    CUSHIONS,
    FRICTION,
    PHYS_DT,
    POCKET_CAPTURE,
    POCKETS,
    PW,
    PH,
    SIDE_SPIN_DECAY,
    SIDE_SPIN_MAX,
    SLIDE_FRICTION,
    SPIN_STOP,
    STOP_SPEED,
    SWERVE_ACC,
    past_mouth,
)

BALL_D = BALL_R * 2
SPIN_UNIT = 3.5          # du/dt = SPIN_UNIT * a_friction（实心球 1 + 5/2）

# 每段库边连同它的外扩包围盒预先算好。库边碰撞每帧都要对每颗球做一遍，
# 22 颗球 × 6 段库边 = 132 次投影计算；加上包围盒预筛之后，
# 绝大多数（球心离库边超过一个球半径）只花 4 次比较。
_CUSHION_SEGS = tuple(
    ((x1, y1), (x2, y2), bounds)
    for ((x1, y1), (x2, y2)), bounds in zip(CUSHIONS, CUSHION_BOUNDS)
)

# 袋口连同吃球半径预先合成一张表：_collect_pockets 每帧要对每颗球过一遍六个袋口，
# 把「查半径」这步从循环里提出来，能省掉每帧上百次的下标访问。
_POCKET_SPECS = tuple(
    (px, py, POCKET_CAPTURE[i]) for i, (px, py) in enumerate(POCKETS)
)


def dir_rot(dx: float, dy: float, ang: float) -> tuple[float, float]:
    """把方向向量转 ang 弧度（正 = 转向玩家右手边；屏幕坐标 y 向下）。

    右手边的垂直向量是 (-dy, dx)，所以转 +90° 时 (1, 0) → (0, 1)，也就是屏幕上往下。
    squirt、抬杆偏差、弧线方向都靠它，放在物理层避免 core / ai 互相 import。
    """
    c, s = math.cos(ang), math.sin(ang)
    return dx * c - dy * s, dy * c + dx * s


class Ball:
    """一颗球。位置/速度都用台面逻辑像素。

    usx/usy：接触点（球底与台呢的接触点）相对台面的滑动速度，0 表示纯滚动。
    wz：绕竖直轴的角速度（rad/s），取的是**屏幕坐标系 z 轴**（x 向右、y 向下，
          z = x × y 指向台面下方）的分量。所以 **wz < 0 = 右塞**（俯视逆时针）、
          wz > 0 = 左塞。与击球 `wz = −spin_x·SIDE_SPIN_PER_BR`、库边撞击里
          `θ̇z(向上) = −wz` 的换算一致。
    tilt：侧旋转轴相对竖直方向的倾斜程度 0~1。只有被杆打过的主球带倾角，
          它决定这颗球会不会走弧线（swerve）——被拨过的目标球是纯竖直自转，不弯。
    swx/swy：弧线横向力的单位方向。真实成因是**转轴**而不是"当前速度的侧向"，
          所以方向在出杆那一刻定死，之后只让大小随 |wz| 衰减（球走过弧线是抛物线，
          不是沿速度方向不断旋转的螺线）。
    """

    __slots__ = (
        "name", "x", "y", "vx", "vy",
        "usx", "usy", "wz", "tilt", "swx", "swy",
        "home_x", "home_y", "alive", "is_cue",
        "cush_at", "pot_at",
    )

    def __init__(self, name: str, x: float, y: float, is_cue: bool = False):
        self.name = name
        self.x = float(x)
        self.y = float(y)
        self.vx = 0.0
        self.vy = 0.0
        self.usx = 0.0
        self.usy = 0.0
        self.wz = 0.0
        self.tilt = 0.0
        self.swx = 0.0
        self.swy = 0.0
        self.home_x = float(x)
        self.home_y = float(y)
        self.alive = True
        self.is_cue = is_cue
        # 几何核验缓存：记录"上次做库边/袋口判定时球心的位置"。
        # 判定结果只跟位置有关（球停着的时候推库、落袋的结论都不会变），
        # 位置没动就直接复用上次的结论——这是下面那套性能优化的关键。
        self.cush_at: tuple[float, float] | None = None
        self.pot_at: tuple[float, float] | None = None

    @property
    def speed(self) -> float:
        return math.hypot(self.vx, self.vy)

    @property
    def spin(self) -> float:
        """接触点滑动速度大小：越大说明"杆法"越强。"""
        return math.hypot(self.usx, self.usy)

    def stop(self) -> None:
        self.vx = self.vy = 0.0
        self.usx = self.usy = 0.0
        self.wz = 0.0
        self.tilt = 0.0
        self.swx = self.swy = 0.0

    def set_side_spin(self, wz: float, tilt: float,
                      dx: float, dy: float) -> None:
        """设置侧旋 + 转轴倾角，并把弧线的受力方向一并定下来。

        方向由**转轴**决定、在出杆那一刻定死，所以必须知道出射方向 (dx, dy)：
        取它的右手边垂直向量，符号看塞的方向（右塞 wz<0 → 往右弯）。
        所有会走弧线的球都必须走这个入口，否则 swx/swy 为 0 就不会弯。
        """
        self.wz = wz
        self.tilt = tilt
        if abs(wz) > 1e-9 and tilt > 0.0:
            sgn = 1.0 if wz < 0 else -1.0
            self.swx, self.swy = -dy * sgn, dx * sgn
        else:
            self.swx = self.swy = 0.0

    def __repr__(self) -> str:  # 调试用
        return f"<Ball {self.name} ({self.x:.1f},{self.y:.1f}) v={self.speed:.0f}>"


def ball_friction(slip: float) -> float:
    """球球接触点的等效摩擦系数，自变量是**接触面相对滑移速度** ut。

    只用一个速度是不够物理的：决定"咬得住还是打滑"的是两球在接触点上相对滑动的
    快慢，不是球心接近的快慢。慢滑移时微观凸起咬得死（μ 高），滑得越快越接近
    动摩擦下限（μ 低）——真台球"慢球拨得多、快球几乎擦不动"就是这么来的。

    指数衰减是摩擦学里的标准形状（Stribeck 曲线的下降段），三个参数拟合真台实测。
    以前这里传的是法向接近速度 vn（切角一变就错，斜塞更是差得离谱），现在两处
    调用点都传真正的滑移速度 ut，同一个机制同时解释切球型和侧塞型两条曲线。
    """
    return BALL_FRICTION_FAST + (BALL_FRICTION_SLOW - BALL_FRICTION_FAST) * math.exp(
        -abs(slip) / BALL_FRICTION_VSCALE
    )


def tangential_impulse(ut: float, imp: float) -> float:
    """接触点切向冲量：咬住解 ut/7 与库仑上限 μ(ut)·imp 取小。

    硬 clamp 会在两者相等的那一点产生折角（实测表现为某个速度上偏角突然跳一下），
    这里用平滑 min 代替：相等处给 0.89 倍，两边各自很快收敛到正确的极限。
    """
    raw = ut / 7.0
    cap = ball_friction(ut) * imp
    if cap <= 0.0:
        return 0.0
    k = abs(raw) / cap
    if k < 1e-6:
        return raw
    return raw / (1.0 + k ** CLAMP_SMOOTH) ** (1.0 / CLAMP_SMOOTH)


def cushion_impulse(b: Ball, nx: float, ny: float) -> None:
    """库边撞击 —— IMechE 2010 的三维撞击算法（逐条实现论文第 2~3 章）。

    论文：Mathavan / Jackson / Parkin, "A theoretical analysis of billiard ball
    dynamics under cushion impacts", Proc. IMechE Part C 224(9):1863-1873 (2010)。

    论文标架（x 沿库边、y 指向库边、z 竖直向上）与本游戏的换算
    ------------------------------------------------------------
    本游戏用屏幕代数系：x̂ 右、ŷ 下、ẑ_out = x̂×ŷ 指向台面**下方**。
    物理上竖直向上的轴是 ẑ_up = −ẑ_out。设 n̂ 是从库边指向台心的水平法线、
    t̂ = (−n_y, n_x) 是切向，则论文的三个基矢在游戏里是

        X̂ = −t̂ = (n_y, −n_x)      Ŷ = −n̂ = (−n_x, −n_y)      Ẑ = ẑ_up

    这样 (X̂, Ŷ, Ẑ) 在物理上仍是右手系（det = +1），论文的方程可以原样照抄。
    向量与赝矢量（角速度）都按同一变换：(vx,vy,wx,wy,wz) → (−vy,−vx,−wy,−wx,−wz)。

    论文模型要点
    ------------
    1) 库边鼻线在球心上方：接触点 I 相对球心在 R(0, cosθ, sinθ)，
       公法线 Z' = (0, −cosθ, −sinθ)（沿连心线，指向球心并略向下），
       sinθ = (h−R)/R。**法向冲量沿连心线 → 对球心无力矩**。
    2) 台呢把球的竖直运动锁死（ż_G ≡ 0），竖直冲量由台呢法向反力吸收。
    3) 摩擦冲量（库仑 μw）只作用在**垂直于公法线**的切平面内，方向与
       接触点滑移相反；台呢的摩擦（μs）在滑动时同样参与。
    4) 恢复用**能量判据**（Stronge）：沿公法线的功
           W(Pf) = (1 − e²)·W(Pc)
       其中 Pc 是压缩终点（接触点法向相对速度归零）。
    5) 算法是数值法：以累积法向冲量 PI 为自变量逐步推进，
       每一步按当时的滑移方向重算摩擦冲量（滑移方向在撞击中会转，
       见论文 Fig.12）。

    数值实现
    --------
    推进用 Heun（梯形）格式；压缩终点与恢复终点都做**步长回缩**——
    最后一步按「恰好落在 ż'_I = 0 / 恰好做满 W(Pf)」的比例缩短，
    消掉整步跨过终点带来的 O(ΔPI) 截断误差。64 步下与 8 万步极限值
    的最大偏差 1.4e-3（论文读图精度是 5e-3），单次撞击 0.16 ms。

    论文自己的数值结果（Fig.8/9/10，V0 = 1 m/s、sinθ = 2/5）：
        入射角 α（从库边切线起算，0° 擦边、90° 垂直撞库）
          0°→1.000  20°→0.895  40°→0.848(最小)  60°→0.867  90°→0.911
    本实现用同一套算法，换成实际球台的鼻线高度 h = 36mm（sinθ = 0.3714），
    垂直撞库的反弹比是 0.9204，与论文的 0.911 差 1%（纯几何差异）。

    改这个函数等于改物理：tools/phys_ref.py 里有一份逐字相同的冻结基准，
    tools/phys_equiv.py 会逐位比对两边结果。
    """
    ct = CUSHION_COS_T
    st = CUSHION_SIN_T
    r = BALL_R
    e = CUSHION_E_MATERIAL
    mu_w = CUSHION_MU
    mu_s = CUSHION_MU_CLOTH

    # 论文标架的单位向量
    ex, ey = ny, -nx          # X̂ = −t̂，沿库边
    wx, wy = -nx, -ny         # Ŷ = −n̂，指向库边

    # ---- 状态换算到论文变量 ----
    vx_g = b.vx * ex + b.vy * ey       # ẋ_G：球心沿库边的速度
    vy_g = b.vx * wx + b.vy * wy       # ẏ_G：球心朝库边的速度
    if vy_g <= 0.0:
        return                        # 没有朝库边去
    vx_c = b.usx * ex + b.usy * ey     # ẋ_C：台呢接触点的滑动速度（沿库边）
    vy_c = b.usx * wx + b.usy * wy     # ẏ_C
    th_x = (vy_c - vy_g) / r          # θ̇x（绕库边切向轴）
    th_y = (vx_g - vx_c) / r          # θ̇y
    th_z = -b.wz                      # θ̇z = ωS0（论文的侧旋，ẑ 向上）

    def _rate(vx_g, vy_g, th_x, th_y, th_z, dpi):
        """推进 dpi 的累积法向冲量所对应的状态增量（论文 3/4/7/8 式）。"""
        # 接触点 I 的滑移（论文 12a/12b）
        xi = vx_g + r * th_y * st - r * th_z * ct
        yip = -vy_g * st + r * th_x
        # 台呢接触点 C 的滑移（论文 13a/13b）
        xc = vx_g - r * th_y
        yc = vy_g + r * th_x
        s_i = math.hypot(xi, yip)
        s_c = math.hypot(xc, yc)
        # 库边摩擦：库仑，方向与接触点滑移相反。
        # 滑移归零后按论文 §3.2 的做法把摩擦冲量置零（忽略粘着）。
        if s_i > 1e-12:
            jx = -mu_w * dpi * xi / s_i
            jy = -mu_w * dpi * yip / s_i
        else:
            jx = jy = 0.0
        # 台呢法向冲量（由 (3c) 「竖直速度不变」解出）与台呢摩擦
        jc = dpi * st - jy * ct
        if s_c > 1e-12:
            jcx = -mu_s * jc * xc / s_c
            jcy = -mu_s * jc * yc / s_c
        else:
            jcx = jcy = 0.0
        return (
            jx + jcx,                                   # Δẋ_G
            -dpi * ct - jy * st + jcy,                  # Δẏ_G
            2.5 * (jy + jcy) / r,                       # Δθ̇x
            2.5 * (jx * st - jcx) / r,                  # Δθ̇y
            -2.5 * jx * ct / r,                         # Δθ̇z
        )

    def _advance(s, dpi):
        """Heun 一步。_rate 返回的已是「推进 dpi 的增量」，不能再乘步长。"""
        v, y, tx, ty, tz = s
        d1 = _rate(v, y, tx, ty, tz, dpi)
        m1 = _rate(v + 0.5 * d1[0], y + 0.5 * d1[1],
                   tx + 0.5 * d1[2], ty + 0.5 * d1[3], tz + 0.5 * d1[4], dpi)
        return (v + 0.5 * (d1[0] + m1[0]), y + 0.5 * (d1[1] + m1[1]),
                tx + 0.5 * (d1[2] + m1[2]), ty + 0.5 * (d1[3] + m1[3]),
                tz + 0.5 * (d1[4] + m1[4]))

    # 步长：无摩擦时终值 ≈ (1+e)·V0·sinα（论文 Fig.6 的注）
    dpi0 = (1.0 + e) * vy_g / CUSHION_IMPACT_STEPS
    state = (vx_g, vy_g, th_x, th_y, th_z)
    w_sum = 0.0        # W_Z'I = ∫ ż'_I dPI
    w_c = None         # 压缩终点（ż'_I = 0）处的工作量
    target = None      # 恢复阶段的目标工作量

    for _ in range(8 * CUSHION_IMPACT_STEPS + 2000):
        z_old = -state[1] * ct          # ż'_I：接触点沿公法线的相对速度
        nxt = _advance(state, dpi0)
        z_new = -nxt[1] * ct
        dw = 0.5 * (z_old + z_new) * dpi0
        w_new = w_sum + dw

        # 末端回缩：整步会跨过终点时，按比例缩短这一步
        frac = 1.0
        if w_c is None:
            if z_new >= 0.0 > z_old:
                den = z_old - z_new
                frac = z_old / den if den > 1e-18 else 1.0
        elif w_new >= target and dw > 1e-18:
            frac = (target - w_sum) / dw

        if frac < 1.0:
            dpi = dpi0 * max(1e-9, frac)
            nxt = _advance(state, dpi)
            z_new = -nxt[1] * ct
            w_new = w_sum + 0.5 * (z_old + z_new) * dpi

        state = nxt
        w_sum = w_new

        if w_c is None:
            if z_new < 0.0:
                continue
            w_c = w_sum
            target = (1.0 - e * e) * w_c
        if w_sum >= target:
            break

    vx_g, vy_g, th_x, th_y, th_z = state

    # ---- 换算回游戏状态 ----
    b.vx = vx_g * ex + vy_g * wx
    b.vy = vx_g * ey + vy_g * wy
    vx_c = vx_g - r * th_y
    vy_c = vy_g + r * th_x
    b.usx = vx_c * ex + vy_c * wx
    b.usy = vx_c * ey + vy_c * wy
    b.wz = -th_z


def contact_speed(speed: float, dist: float) -> float:
    """估算白球走了 dist 之后、撞上目标球那一刻的速度。

    分两段：先按滑动摩擦掉速（滑动相 u 掉得比 v 快 3.5 倍），再按滚动摩擦。
    只给瞄准提示用，差个几十 px/s 无所谓。
    """
    if speed <= 0.0:
        return 0.0
    t_slide = speed / (SPIN_UNIT * SLIDE_FRICTION)
    travelled = speed * t_slide
    if dist <= travelled:
        return max(speed - SLIDE_FRICTION * (dist / speed), 1.0)
    v = speed - SLIDE_FRICTION * t_slide
    return max(math.sqrt(max(0.0, v * v - 2.0 * FRICTION * (dist - travelled))), 1.0)


def throw_offset(cx: float, cy: float, tx: float, ty: float,
                 vx: float, vy: float, wz: float) -> float:
    """预测目标球出射方向相对球心连线的偏角（弧度，正 = 偏左侧切线）。

    和 _collide_balls 里用的是同一套公式（含速度依赖的 μ），只是提前算一遍给瞄准提示用：
    主球速度 (vx,vy)、侧旋 wz，目标球在 (tx,ty)。真实偏转发生在撞球瞬间，
    这里用出杆速度近似（球在途中还会掉速，所以实际偏角通常比预测略大一点）。
    """
    nx, ny = tx - cx, ty - cy
    d = math.hypot(nx, ny)
    if d < 1e-9:
        return 0.0
    nx, ny = nx / d, ny / d
    tx_n, ty_n = -ny, nx
    vdotn = vx * nx + vy * ny
    if vdotn <= 0.0:
        return 0.0
    ut = (vx * tx_n + vy * ty_n) + wz * BALL_R
    imp = (1.0 + BALL_RESTITUTION) * vdotn * 0.5
    return math.atan2(tangential_impulse(ut, imp), imp)


def cue_after_contact(vx: float, vy: float, wz: float,
                      nx: float, ny: float, obj_wz: float = 0.0):
    """母球撞上目标球之后的球心速度与冲量——与 `_collide_balls` 同一套公式。

    (nx, ny) 是**目标球心 → 接触点（幽灵球心）**的单位向量，也就是碰撞法向，
    和 `_collide_balls` 里 `n = a - b` 的取法一致。

    返回 `(vx, vy, ax, ay, jt)`：
      · vx/vy：撞后球心速度（法向冲量 + 拨球的切向冲量都已计入）；
      · ax/ay：法向冲量。母球自转的滑移量 u 也要加上它（撞完球心速度骤变、
        自转没变，缩杆/高杆就是靠这个差值把球拽回去/推向前）；
      · jt：切向冲量，正负决定母球被"拖"的方向——和目标球受的拨球正好相反。

    只用于瞄准提示；真正撞球时仍走 `_collide_balls`（那边还处理子步内的接触
    时刻、重叠推出等），两边公式必须保持一致，否则预测线会骗人。
    """
    vn = vx * nx + vy * ny
    if vn >= 0.0:                      # 已经在分离，不会再有冲量
        return vx, vy, 0.0, 0.0, 0.0
    imp = -(1.0 + BALL_RESTITUTION) * vn * 0.5
    ax, ay = imp * nx, imp * ny
    tx, ty = -ny, nx
    ut = (vx * tx + vy * ty) - BALL_R * (wz + obj_wz)
    jt = tangential_impulse(ut, imp)
    return vx + ax - jt * tx, vy + ay - jt * ty, ax, ay, jt


def predict_roll(x: float, y: float, vx: float, vy: float,
                 usx: float, usy: float, wz: float = 0.0,
                 tilt: float = 0.0, swx: float = 0.0, swy: float = 0.0,
                 max_len: float = 620.0, max_t: float = 1.2,
                 dt: float = PHYS_DT) -> list[tuple[float, float]]:
    """单独推演**一颗球**在台呢上的路线（不含球/库/袋碰撞），返回点列。

    用的是真实推进里同一对函数（`World._apply_spin` / `_apply_swerve`），所以
    缩杆的回拉、高杆的跟进、加塞的弧线都会出现在预测里——如果这里另写一套
    简化公式，预测和实际早晚会各说各话。

    截断条件（任一）：
      · 走满 `max_len`；
      · 出界（下一帧就撞库，画到相切处为止）；
      · 球心速度与滑移都低于静止阈值（球停了）；
      · 超过 `max_t` 秒。
    """
    b = Ball("_pred", x, y)
    b.vx, b.vy = vx, vy
    b.usx, b.usy = usx, usy
    b.wz = wz
    b.tilt, b.swx, b.swy = tilt, swx, swy
    # 只借 World 的两个摩擦函数：预测与真实推进共用同一份代码
    w = World([b])
    lo_x, hi_x = BALL_R, PW - BALL_R
    lo_y, hi_y = BALL_R, PH - BALL_R
    pts = [(x, y)]
    travel = 0.0
    t = 0.0
    while t < max_t and travel < max_len:
        if (b.speed < STOP_SPEED and b.wz == 0.0
                and math.hypot(b.usx, b.usy) < SPIN_STOP):
            break
        px, py = b.x, b.y
        b.x += b.vx * dt
        b.y += b.vy * dt
        w._apply_spin(b, dt)
        w._apply_swerve(b, dt)
        travel += math.hypot(b.x - px, b.y - py)
        t += dt
        if not (lo_x <= b.x <= hi_x and lo_y <= b.y <= hi_y):
            break                      # 下一步就撞库：画到相切处为止
        pts.append((b.x, b.y))
    return pts


def _closest_point(px, py, x1, y1, x2, y2) -> tuple[float, float]:
    """线段上离点最近的位置。"""
    dx, dy = x2 - x1, y2 - y1
    seg2 = dx * dx + dy * dy
    if seg2 <= 1e-12:
        return x1, y1
    t = ((px - x1) * dx + (py - y1) * dy) / seg2
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return x1 + t * dx, y1 + t * dy


class World:
    """球桌世界：持有所有球，按固定步长推进。"""

    def __init__(self, balls: list[Ball]):
        self.balls = balls
        # 每个子步产生的事件：("hit", a, b, 相对速度) / ("cushion", b, 速度)
        #               ("pot", ball)
        self.events: list[tuple] = []

    # ---------- 查询 ----------
    @property
    def cue(self) -> Ball:
        for b in self.balls:
            if b.is_cue:
                return b
        raise RuntimeError("没有白球")

    def alive(self) -> list[Ball]:
        return [b for b in self.balls if b.alive]

    @property
    def moving(self) -> bool:
        # 注意要把自转算进来：缩杆球可以球心速度归零但仍在倒转，接着会自己往回走
        # （写成显式循环而不是 any(生成器)：每帧都要问一次，省掉生成器帧的开销）
        for b in self.balls:
            if b.alive and (b.vx or b.vy or b.usx or b.usy):
                return True
        return False

    def max_speed(self) -> float:
        return max((b.speed for b in self.balls if b.alive), default=0.0)

    def free_spot(self, x: float, y: float, ignore: Ball | None = None,
                  margin: float = 0.8) -> bool:
        """该位置是否可放球（不压其他球、在台面内）。"""
        if x < BALL_R or x > PW - BALL_R or y < BALL_R or y > PH - BALL_R:
            return False
        for b in self.balls:
            if b is ignore or not b.alive:
                continue
            if math.hypot(b.x - x, b.y - y) < BALL_D + margin:
                return False
        return True

    # ---------- 推进 ----------
    def step(self, dt: float = PHYS_DT) -> None:
        self.events.clear()
        for b in self.balls:
            if not b.alive:
                continue
            # 冻结球（v、u、wz 全为 0）在本帧里什么都不会变：
            # 位移是 0，_apply_spin 三种改写全是 no-op，_apply_swerve 直接 return。
            # 台上一局球里绝大多数球早就停了，这些检查纯属白跑。
            # 注意 wz 不能漏：停着的球自转照样在衰减，它会影响后面被撞时的"拨球"。
            if b.vx or b.vy or b.usx or b.usy or b.wz:
                b.x += b.vx * dt
                b.y += b.vy * dt
                self._apply_spin(b, dt)
                self._apply_swerve(b, dt)
        self._collide_cushions()
        self._collect_pockets()
        self._collide_balls(dt)

    def _apply_spin(self, b: Ball, dt: float) -> None:
        """杆法的核心：接触点滑动 → 摩擦同时改变球心速度与自转。"""
        umag = math.hypot(b.usx, b.usy)
        if umag > SPIN_STOP:
            # 滑动相：摩擦力方向与接触点滑动方向相反
            nx, ny = b.usx / umag, b.usy / umag
            a = SLIDE_FRICTION * dt
            b.vx -= nx * a
            b.vy -= ny * a
            # 球心速度变 a，接触点速度变 3.5a（力矩让自转向纯滚动靠拢）
            du = SPIN_UNIT * a
            if du >= umag:
                b.usx = b.usy = 0.0     # 本步内建立纯滚动
            else:
                b.usx -= nx * du
                b.usy -= ny * du
            b.wz *= max(0.0, 1.0 - SIDE_SPIN_DECAY * dt)
            return

        # 纯滚动：自转与球心速度同步，只剩滚动摩擦
        b.usx = b.usy = 0.0
        sp = math.hypot(b.vx, b.vy)
        if sp:
            ns = sp - FRICTION * dt
            if ns <= STOP_SPEED:
                b.vx = b.vy = 0.0
            else:
                k = ns / sp
                b.vx *= k
                b.vy *= k
        if b.wz:
            b.wz *= max(0.0, 1.0 - SIDE_SPIN_DECAY * dt)
            if abs(b.wz) < 0.4:
                b.wz = 0.0

    def _apply_swerve(self, b: Ball, dt: float) -> None:
        """侧旋让球走弧线（swerve）。

        真实成因：杆尾抬起来才使得上侧旋，而抬杆就让侧旋转轴不再竖直；转轴一歪，
        球底接触点相对台呢一直有横向滑移，摩擦于是持续给出一个横向力——球越走越偏，
        侧旋衰减（或球快停下）时弧线自然消失。球的左右塞只会拐，不会弯，因为它的
        自转是纯竖直的（tilt = 0）。

        力的**方向**由转轴决定（出杆时定死，见 Ball.swx/swy），只有大小随 |wz| 衰减。
        以前每帧按"当前前进方向的右手边"取方向，球一拐弯力的方向就跟着转，画出来是
        螺线；真实的弧线更接近抛物线。
        """
        if not b.wz or b.tilt <= 0.0:
            return
        if not b.swx and not b.swy:
            return
        if b.speed < STOP_SPEED:
            return
        k = SWERVE_ACC * b.tilt * (abs(b.wz) / SIDE_SPIN_MAX) * dt
        b.vx += b.swx * k
        b.vy += b.swy * k

    def _collide_cushions(self) -> None:
        for b in self.balls:
            if not b.alive:
                continue
            # 位置没变就不用重算：库边判定只跟球心位置有关，球停着的时候
            # 第一次判定就已经把它推到"恰好相切"了，再算一遍只是 1e-15 量级的
            # 数值抖动，物理上毫无意义。位置一变（球动了 / 被复位了）缓存自动失效。
            if b.cush_at is not None and b.cush_at[0] == b.x and b.cush_at[1] == b.y:
                continue
            bx, by = b.x, b.y
            for (x1, y1), (x2, y2), (lo_x, lo_y, hi_x, hi_y) in _CUSHION_SEGS:
                # 保守预筛：球心落在库边包围盒外 → 离这段库边必然超过一个球半径，
                # 不可能发生碰撞，直接跳过（省掉一次点到线段的投影计算）。
                if bx < lo_x or bx > hi_x or by < lo_y or by > hi_y:
                    continue
                cx, cy = _closest_point(bx, by, x1, y1, x2, y2)
                nx, ny = bx - cx, by - cy
                dist = math.hypot(nx, ny)
                if dist >= BALL_R:
                    continue
                if dist < 1e-9:
                    # 正好压在库边上：沿最近方向推开
                    nx, ny, dist = 0.0, -1.0, 0.0
                else:
                    nx /= dist
                    ny /= dist
                b.x += nx * (BALL_R - dist)
                b.y += ny * (BALL_R - dist)
                vn = b.vx * nx + b.vy * ny
                if vn >= 0:
                    continue
                # 库边冲量（IMechE 2010 的三维带摩擦冲量模型）
                cushion_impulse(b, nx, ny)
                if abs(vn) > 30:
                    self.events.append(("cushion", b, abs(vn)))
            # 记下"这个位置已经核验过"。推出修正可能挪动了球心，所以取最终位置。
            b.cush_at = (b.x, b.y)

    def _collect_pockets(self) -> None:
        for b in self.balls:
            if not b.alive:
                continue
            # 同上：袋口判定也只跟球心位置有关。位置没变、球也完全静止 →
            # 结论必然不变（缓速的球每帧都在挪位置，位置没变就说明它已经彻底停稳）。
            # 这一步是热路径：台上一局球里绝大多数球早就停了，能在这里一次
            # return 就省掉一次开根号 + 六次袋口距离比较。
            pa = b.pot_at
            if pa is not None and pa[0] == b.x and pa[1] == b.y \
                    and b.vx == 0.0 and b.vy == 0.0:
                continue
            bx, by = b.x, b.y
            for i, (px, py, cap) in enumerate(_POCKET_SPECS):
                dx, dy = bx - px, by - py
                # 平方距离比较，避免开方；判定结果与 hypot 完全一致
                if dx * dx + dy * dy >= cap * cap:
                    continue
                # 角袋还要求真的越过袋口线；已经停下来的球例外——它就挂在袋口里，
                # 不放行的话会永远卡在袋角的三角空档里，谁都打不到。
                # 速度到这一步才算：只有真的贴着袋口的球才需要知道它慢没慢。
                if past_mouth(i, bx, by) or math.hypot(b.vx, b.vy) < STOP_SPEED:
                    self._pot(b)
                    break
            else:
                # 兜底：万一从袋口缺口飞出去，落进最近的袋
                if bx < -BALL_D or bx > PW + BALL_D or by < -BALL_D or by > PH + BALL_D:
                    self._pot(b)
            # 记下"这个位置已经核验过没进袋"。这里不挑快慢：位置一变缓存自动失效，
            # 位置没变又静止 → 结论稳定；位置没变但还在动 → 上面的快速判定也不会命中。
            if b.alive:
                b.pot_at = (b.x, b.y)

    def _pot(self, b: Ball) -> None:
        b.alive = False
        b.vx = b.vy = 0.0
        b.usx = b.usy = 0.0
        b.wz = 0.0
        b.tilt = 0.0
        self.events.append(("pot", b))

    def _collide_balls(self, dt: float = PHYS_DT) -> None:
        # 广相剔除：**两颗都已经停住**的球不可能在这一帧里碰到对方——
        # 单帧相对位移上限 = 最高球速 × PHYS_DT ≈ 7px，而球直径是 36px，
        # 既不会有冲量也不会有事件，整对跳过是安全的。开球后十几秒里，
        # 台面上绝大多数配对都属于这一类（22 颗球 231 对，真正动着的往往只有一两对）。
        # 只要一对里有一颗在动就必须算，所以这里不会漏掉"动球撞静球"。
        # wz 不参与判定：停着的球自转照样在衰减，被撞时"拨球"要用到它。
        #
        # 三张表一次扫出来：活着的球 / 各自是否在动 / 在动的球的下标。
        # 用推导式而不是显式循环 + append：省掉每帧几十次 list.append 的
        # 方法调用开销（这是本函数的第一大开销）。
        bs = [b for b in self.balls if b.alive]
        # live[i] 只要求"是不是真值"：0.0/None 都是假，非零速度都是真。
        live = [b.vx or b.vy or b.usx or b.usy for b in bs]
        live_idx = [i for i, f in enumerate(live) if f]
        n = len(bs)
        nlive = len(live_idx)
        pos = 0
        for i in range(n):
            a = bs[i]
            # 处理顺序必须和"全量两两遍历"完全一致（i 升序、j 升序）：
            # 同一帧里多个球同时参与碰撞时，求解顺序变了结果就会变。
            if live[i]:
                js = range(i + 1, n)
            else:
                # 静止的球只需要跟"在动的那几颗"配对。
                # live_idx 是升序的，i 也单调递增，所以这个指针只往前挪。
                while pos < nlive and live_idx[pos] <= i:
                    pos += 1
                if pos >= nlive:
                    # 后面已经没有会动的球了，这颗不用再配对。
                    # （原来这里会切出一个空列表，等于每帧白分配几十个空 list。）
                    continue
                js = live_idx[pos:]
            for j in js:
                b = bs[j]
                dx = a.x - b.x
                dy = a.y - b.y
                d2 = dx * dx + dy * dy
                if d2 >= BALL_D * BALL_D or d2 <= 1e-12:
                    continue
                d = math.sqrt(d2)
                nx, ny = dx / d, dy / d
                # 高速时一子步能走 5px，球会"冲过"真正的接触点。直接拿步末的球心
                # 连线当法线，切球就会有最多几度的几何误差（满力球莫名其妙偏一点，
                # 而且同一个球不同相位差得还不一样）。这里用子步内的相对运动反推
                # 接触时刻，法线取那一刻的球心连线。
                rvx, rvy = a.vx - b.vx, a.vy - b.vy
                uu = dx * rvx + dy * rvy
                vv = rvx * rvx + rvy * rvy
                if uu < 0.0 and vv > 1e-9:
                    disc = uu * uu - vv * (d2 - BALL_D * BALL_D)
                    if disc > 0.0:
                        # tau = 本步之内"刚好接触"那一刻往回数的时间；正好在本步起点
                        # 接触时 tau ≈ dt，所以上界要留一点浮点余量。
                        tau = (uu + math.sqrt(disc)) / vv
                        if 0.0 < tau <= dt * 1.02:
                            tau = min(tau, dt)
                            cx_, cy_ = dx - rvx * tau, dy - rvy * tau
                            cl = math.hypot(cx_, cy_)
                            if cl > 1e-9:
                                nx, ny = cx_ / cl, cy_ / cl
                overlap = BALL_D - d
                a.x += nx * overlap * 0.5
                a.y += ny * overlap * 0.5
                b.x -= nx * overlap * 0.5
                b.y -= ny * overlap * 0.5
                rvn = (a.vx - b.vx) * nx + (a.vy - b.vy) * ny
                if rvn >= 0:
                    continue
                imp = -(1.0 + BALL_RESTITUTION) * rvn * 0.5
                ax, ay = imp * nx, imp * ny
                a.vx += ax
                a.vy += ay
                b.vx -= ax
                b.vy -= ay
                # 碰撞不改变自转，所以接触点滑动速度随球心速度一起平移——
                # 白球撞完速度几乎全给对手，自转还留着，之后就被摩擦拽回去（缩杆）
                a.usx += ax
                a.usy += ay
                b.usx -= ax
                b.usy -= ay

                # ---- 拨球（throw）：切向摩擦冲量把目标球带偏几度 ----
                # 接触点两球的相对表面速度 = 球心相对速度的切向分量 + 两球自转的贡献。
                # 摩擦方向沿这个相对速度，大小受库仑上限 μ·N 限制（打滑就取上限）。
                # 自转项的符号：右塞（wz<0）时主球在自己接触点上朝"玩家左手边"擦过，
                # 目标球于是被带向左侧——这正是"右塞厚球，目标球走薄"的成因。
                # μ 随接近速度下降，所以慢球带得更多、快球几乎擦不动（真台实测曲线）。
                tx, ty = -ny, nx
                ut = ((a.vx - b.vx) * tx + (a.vy - b.vy) * ty
                      - BALL_R * (a.wz + b.wz))
                # 让表面速度归零（"咬住"）所需冲量：两边球心各 1 份 + 两球自转各 2.5 份
                jt = tangential_impulse(ut, imp)
                if jt:
                    a.vx -= jt * tx
                    a.vy -= jt * ty
                    b.vx += jt * tx
                    b.vy += jt * ty
                    # 摩擦对两球自转的作用同号（都是被同一股切向摩擦带动）
                    spin = 2.5 * jt / BALL_R
                    a.wz += spin
                    b.wz += spin
                    a.usx -= jt * tx
                    a.usy -= jt * ty
                    b.usx += jt * tx
                    b.usy += jt * ty
                self.events.append(("hit", a, b, abs(rvn)))
                # 撞完之后两颗都在动，本步剩下的配对不能再按"静止"剔掉
                live[i] = live[j] = True

    # ---------- 瞄准辅助 ----------
    def raycast(self, ox: float, oy: float, dx: float, dy: float):
        """从 (ox,oy) 沿单位方向发射，返回 (球 or None, 交点, 距离)。

        球命中优先于库边；库边按内缩一个球半径的矩形近似（袋口忽略，够提示用）。
        """
        best_t = float("inf")
        best_ball = None
        for b in self.balls:
            if not b.alive or b.is_cue:
                continue
            # |o + t*d - c| = 2R
            fx, fy = ox - b.x, oy - b.y
            bq = fx * dx + fy * dy
            cq = fx * fx + fy * fy - BALL_D * BALL_D
            disc = bq * bq - cq
            if disc < 0:
                continue
            t = -bq - math.sqrt(disc)
            if 1e-6 < t < best_t:
                best_t = t
                best_ball = b

        # 库边：与四条内缩线求交
        for t in self._wall_hits(ox, oy, dx, dy):
            if 1e-6 < t < best_t:
                best_t = t
                best_ball = None

        if best_t == float("inf"):
            return None, None, None
        return best_ball, (ox + dx * best_t, oy + dy * best_t), best_t

    @staticmethod
    def _wall_hits(ox: float, oy: float, dx: float, dy: float) -> list[float]:
        lo_x, hi_x = BALL_R, PW - BALL_R
        lo_y, hi_y = BALL_R, PH - BALL_R
        out = []
        if abs(dx) > 1e-9:
            for wall in (lo_x, hi_x):
                t = (wall - ox) / dx
                if t > 0:
                    y = oy + dy * t
                    if lo_y - 0.5 <= y <= hi_y + 0.5:
                        out.append(t)
        if abs(dy) > 1e-9:
            for wall in (lo_y, hi_y):
                t = (wall - oy) / dy
                if t > 0:
                    x = ox + dx * t
                    if lo_x - 0.5 <= x <= hi_x + 0.5:
                        out.append(t)
        return out

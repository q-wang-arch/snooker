"""几何与物理常量。

尺寸全部以真实斯诺克球台为基准换算：台面 3569×1778 mm、球径 52.5 mm、
开球线距底库 737 mm、D 区半径 292 mm、黑球点距顶库 324 mm。
逻辑宽度固定 1400px，物理一律在逻辑像素里算，绘制时再乘屏幕缩放系数。
"""

from __future__ import annotations

import math

# ---------------- 真实尺寸（毫米） ----------------
TABLE_L_MM = 3569.0
TABLE_W_MM = 1778.0
BALL_D_MM = 52.5
BAULK_MM = 737.0
D_R_MM = 292.0
BLACK_FROM_END_MM = 324.0

# ---------------- 台面（逻辑像素） ----------------
PW = 1400.0          # 台面宽（库边到库边）
PH = 700.0           # 台面高
PX_PER_MM = PW / TABLE_L_MM
PX_PER_M = PX_PER_MM * 1000.0   # 每米多少逻辑像素（≈392.27），换算 m/s 用

BALL_R = BALL_D_MM / 2 * PX_PER_MM     # ≈ 10.30
BALL_D = BALL_R * 2

# ---------------- 袋口（WPBSA 官方模板） ----------------
# 袋口净宽按 WPBSA 竞赛规则 Section 1 的官方模板取值：
#   角袋 85 mm、中袋 101 mm（球径 52.5 mm → 角袋 ≈1.62 球宽、中袋 ≈1.92 球宽，
#   也就是职业赛台常说的"1.6 原则"——比值越大袋口越松、进球越容易）。
#
# 袋角坐标由"净宽"反推，两种袋口里"净宽"的含义不一样，得分开算：
#   角袋：袋口线是斜跨在角上的一条**弦**，弦长 = GAP_CORNER·√2
#         → GAP_CORNER = 净宽 / √2
#   中袋：袋口线压在库边线上，弦长 = 2·GAP_MIDDLE
#         → GAP_MIDDLE = 净宽 / 2
#
# 注意这里换算的是**弦长**，不是"球心要能过去的宽度"。球心能不能过去，
# 由下面 POCKET_CAPTURE 与 past_mouth 一起管，两条线共用同一组袋角坐标。
CORNER_MOUTH_MM = 85.0
MIDDLE_MOUTH_MM = 101.0
GAP_CORNER = CORNER_MOUTH_MM * PX_PER_MM / math.sqrt(2.0)   # ≈ 23.57
GAP_MIDDLE = MIDDLE_MOUTH_MM * PX_PER_MM / 2.0              # ≈ 19.81

BAULK_X = BAULK_MM * PX_PER_MM         # 开球线 ≈ 289
D_R = D_R_MM * PX_PER_MM               # D 区半径 ≈ 114.5
BLACK_X = PW - BLACK_FROM_END_MM * PX_PER_MM

# ---------------- 窗口布局 ----------------
FRAME_W = 84.0       # 木质外框宽度
SCORE_H = 110.0      # 顶部记分板高度（两行：比分/杆法盘/抬杆条 + 中间信息）
WIN_W = PW + FRAME_W * 2
WIN_H = PH + FRAME_W * 2 + SCORE_H
TABLE_OX = FRAME_W                  # 台面左上角在窗口里的偏移
TABLE_OY = SCORE_H + FRAME_W

# ---------------- 击球点：真实 b/R 刻度 ----------------
# b = 皮头接触点离球心的距离，R = 球半径（26.25mm）。刻度就直接用 b/R：
#     0.0  球心（中杆）
#     0.5  真实台球的滑杆极限——老球手说的"半颗球"
#     1.0  球面边缘，杆头已经顶不住
# 滑杆极限不是随手取的 0.5，而是摩擦锥的几何结论：
#   杆轴与接触点法线的夹角 θ 满足 b/R = sinθ，而 θ ≤ atan(μ) 才咬得住，
#   于是 (b/R)max = μ/√(1+μ²)。μ=0.60 → 0.514，正好落在"半颗球"上。
TIP_MU = 0.60
B_R_LIMIT = TIP_MU / math.sqrt(1.0 + TIP_MU ** 2)   # ≈ 0.514，摩擦锥极限
B_D_MM = BALL_D_MM / 2.0                            # R = 26.25mm，用于显示

# 击球点圆盘（顶部记分板左侧，夹在比分框和抬杆条之间）
SPIN_CX = 368.0
SPIN_CY = 44.0
SPIN_R = 32.0            # 圆盘半径 = b/R 1.0（盘边就是球面边缘，不再是压缩刻度）
SPIN_EDGE = 1.0

# 杆尾抬角（度）。抬杆是弧线的唯一成因，也把"干净击球区"在竖直方向拉长：
# 杆轴一斜，同样的接触点对应的「垂直于杆轴的偏移」b⊥ 只有 R·(b/R)·cosφ，
# 而滑杆判据恰恰是 b⊥ —— 所以抬得越高，越能往球的上/下沿打而不滑。
# 代价有两笔：前冲只剩 cos φ，弧线按 sin φ 长出来。
ELEV_STEPS = (0.0, 10.0, 20.0, 30.0, 45.0)
ELEV_LABELS = ("平杆", "常规", "抬高", "高杆尾", "几乎立杆")
ELEV_DEFAULT = 1                                  # 默认 10°，常规出杆姿势

# 杆法强度：由 I = 2/5·mR² 推出 u = v·(1 − 2.5·b_y·cosφ/R)，
# 那个 2.5 = 1 + 5/2 是实心球的老账，不是拟合参数。
SPIN_LEVER = 2.5
SIDE_SPIN_MAX = 26.0                     # b/R = 0.5 时的侧旋角速度（rad/s），沿用原手感
SIDE_SPIN_PER_BR = SIDE_SPIN_MAX * 2.0   # wz = −(b_x/R)·52，0.5R 正好 26 rad/s

# 滑杆（miscue）：杆头没咬住球，从球面上滑开。
# 判据用归一化半径 ρ = √((b_x/Bx)² + (b_y/By)²)，Bx/By 是抬杆后的安全半轴。
MISCUE_SOFT = 1.00       # ρ ≤ 1 位于摩擦锥内，干净
MISCUE_HARD = 1.25       # ρ ≥ 1.25 必滑（相当于 b⊥ 超过极限 25%，纯靠运气）
MISCUE_CURVE = 1.8       # 风险随越界程度的超线性增长指数
MISCUE_POWER_LO = 0.75   # 轻轻一碰，滑掉的概率打折……
MISCUE_POWER_HI = 0.50   # ……发力猛击按全额算（杆头要传的力越大越容易蹭开）
MISCUE_KEEP = 0.34       # 滑杆后只剩这么多球速（杆头没把力传进去）
MISCUE_KEEP_JITTER = 0.25
MISCUE_SQUIRT = 2.4      # 甩偏的固定分量（度），方向与所打的塞相反
MISCUE_JITTER = 1.5      # 甩偏的随机分量（度）
MISCUE_ANGLE_MAX = 5.5   # 甩偏上限（度）
MISCUE_SPIN_LOSS = 0.45  # 上下旋只剩这么多——杆头擦过去了，没吃住球
MISCUE_SIDE_BOOST = 1.25 # 侧塞反而被擦得更大

# ---------------- 物理参数（逻辑像素 / 秒） ----------------
# 全部由实测的摩擦系数反推，不再靠手感：a = μ·g，g = 9.81 m/s²，1 米 = 392.27 px。
#
# 滚动阻力（纯滚动阶段）
#   高速摄影实测（单相机跟踪到 1mm 精度，42fps）：斯诺克台呢上滚动相减速
#   0.124~0.126 m/s²（Mathavan / Jackson / Parkin, AJP 09），折算 μ_roll = 0.0127~0.0129。
#   取中值 0.125 m/s²：0.125 × 392.27 ≈ 49 px/s²。
#
#   ⚠️ 之前取 μ = 0.020（= 77 px/s²）偏大 57%，理由是"斯诺克是厚绒、比台球慢，
#   所以取 Marlow 台球区间上沿"。这个推理方向反了：AJP 09 的 0.0128 **本身就是在
#   斯诺克台上实测的**，比"台球上沿 + 绒毛更厚"的推断更可信。
#   后果很直观：1 m/s 的球只滚 2.55 m（0.71 台长），真台是 3.98 m（1.12 台长），
#   只有 64% —— 肉眼就是"球停得太早"。末段（10% 初速→停）也短了 36%。
#
#   交叉验证：同一篇实测滑动摩擦 1.75~2.40 m/s²，并指出"滑动摩擦比滚动摩擦大
#   15~20 倍"。取 μ_slide = 0.2 与 μ_roll = 0.0127，比值 15.7 倍，正好落在该区间；
#   而旧的 0.020 只能给出 10 倍，落在区间外 —— 这条独立证据也支持新值。
FRICTION = 49.0
# 滑动摩擦（球还在打滑、没进入纯滚动）：AJP 09 实测 1.75~2.40 m/s²（μ 0.178~0.245），
#       取中值 μ = 0.2：0.2 × 9.81 × 392.27 ≈ 769 px/s²（原值 2200 = μ 0.57，高了 3 倍）
# 原值把滑移相压得太短：中杆 0.13s 就转纯滚动，真台是 0.3s 量级。
SLIDE_FRICTION = 769.0
STOP_SPEED = 4.0       # 低于此速度直接停住，避免抖动（摩擦小了，阈值也要跟着小）
BALL_RESTITUTION = 0.945   # 球球实测 0.92~0.98；正撞传递比 (1+e)/2 ≈ 0.97
MAX_SHOT_SPEED = 2300.0
MIN_SHOT_SPEED = 140.0
# 瞄准辅助：母球撞球后的路线预测最多画多长（设计像素）。真撞到球/库边会更早停，
# 这个只是"前面什么都没有"时的兜底——0.44 个台长，够看清回拉/跟进的走势。
CUE_PATH_MAX_PX = 620.0
PHYS_DT = 1.0 / 400.0  # 物理子步（每帧跑多次，防止高速穿透；加了杆法后球速上限略升）


# ---------------- 库边恢复系数：AJP 09 实测拟合（**校验基准**，不是仿真用的值） ----------------
# 论文对 **31 次垂直撞库**（无侧旋、碰前纯滚动、入射速度 0.28~3.5 m/s）做了
# 高速摄影跟踪（1 mm 精度），拟合出反弹速度与入射速度的关系：
#
#     y = -0.0877 x² + 1.131 x - 0.0953      （x 入射速度，y 反弹速度，m/s）
#
# 即恢复系数 e = y/x = -0.0877x + 1.131 - 0.0953/x。
# 同一批数据的最佳拟合**直线**是 y = 0.8178x + 0.0864，斜率即论文给的
# 「等效恢复系数 0.818」。论文自己的物理解读是：理想情况下（刚性库）e 应当是常数
# （实测低速端梯度约 0.910），高速端 e 往下掉是因为橡胶库受压变形、能量损失比例变大。
#
# ⚠️ 这条曲线是**整体**（法向 + 切向摩擦 + 三维鼻线几何全部算在一起）的实测结果，
#    论文自己声明"不适用于一般的球-库冲量"。
#    所以它现在只当**校验基准**用：仿真走的是下面 IMechE 2010 的分解模型，
#    而这个函数用来检查「垂直纯滚动撞库的反弹速度比」有没有对上实测。
#    （库里不再直接拿它当法向恢复系数——那样会把摩擦损失算两遍。）
#
# 区间外的处理：
#   * 低速端 x < 0.28：多项式外推会给出负值（荒谬），改用论文给的
#     "刚性梯度 0.910" 直线，从 x = 0.28 处与多项式连续相接。
#   * 高速端 x > 3.5：论文没有数据，但"高速趋于平缓"的定性结论成立，
#     继续用多项式并夹住下限，避免极端高速下 e 掉到不合理的值。
CUSHION_E_QUAD = -0.0877   # 二次项系数
CUSHION_E_LIN = 1.131      # 一次项系数
CUSHION_E_CONST = -0.0953  # 常数项
CUSHION_E_X_MIN = 0.28     # 实测区间下端（m/s）
CUSHION_E_X_MAX = 3.5      # 实测区间上端（m/s）
CUSHION_E_SLOPE = 0.910    # 论文原文：低速端梯度（刚性库极限）
CUSHION_E_FLOOR = 0.55     # 高速外推的下限
# 论文的最佳拟合直线（斜率 = 等效恢复系数 0.818）
CUSHION_E_LINE_SLOPE = 0.8178
CUSHION_E_LINE_ICCEPT = 0.0864


def cushion_restitution(vn: float) -> float:
    """库边**实测等效**恢复系数，随撞击速度变化（AJP 09 的 31 次实测拟合）。

    对照实测（论文 Fig.9 的拟合式）：

        vn (m/s)      0.28    0.5     1.0     2.0     3.5
        e (本函数)    0.766   0.897   0.948   0.908   0.797
        e (实测直线)  1.126   0.991   0.904   0.861   0.842

    最后一行是 y/x（y = 0.8178x + 0.0864）；低速端比值 > 1 是截距撑起来的，
    不代表低速撞库真会变快。所以「等效恢复系数」要按坡度读（0.818），
    不能拿单点比值当系数。

    ⚠️ 这是「整体」实测值（含摩擦与三维鼻线效应），只用于校验；
       仿真本身走 IMechE 2010 的分解模型（材料恢复系数 + 库仑摩擦冲量），
       见下面 CUSHION_E_MATERIAL / CUSHION_MU。

    vn 是法向撞击速度（px/s），取绝对值。
    """
    x = abs(vn) / PX_PER_M
    if x <= CUSHION_E_X_MIN:
        e0 = (CUSHION_E_QUAD * CUSHION_E_X_MIN + CUSHION_E_LIN
              + CUSHION_E_CONST / CUSHION_E_X_MIN)
        return e0 + CUSHION_E_SLOPE * (x - CUSHION_E_X_MIN)
    e = CUSHION_E_QUAD * x + CUSHION_E_LIN + CUSHION_E_CONST / x
    return max(e, CUSHION_E_FLOOR)


# ---------------- 库边鼻线高度与三维接触几何 ----------------
# AJP 09 原文：「The cushion height for snooker is 36 mm, with the ball radius
# equal to 26 mm」。库边鼻线在台呢以上 36mm，而球心只有 26.25mm 高。
#
# 刚体点接触的几何：库边鼻线在球心**上方** (h−R) 处，接触点相对球心在
#     p = -R·cosθ·n̂ - (h-R)·ẑ_out
# 其中 n̂ 是水平公法线（从库边指向球心）、ẑ_out 指向台面下方，
#     R_eff = √(R² - (h-R)²) = R·cosθ,   sinθ = (h-R)/R
# 也就是**公法线与水平面夹角 θ**。
#
# ⚠️ 关键：公法线是**连心线**，方向 m̂ = cosθ·n̂ + sinθ·ẑ_out。
#   所以**法向冲量对球心无力矩**（力臂为零），它的竖直分量被台呢的反力吸收。
#   有力矩的是**摩擦冲量**：它落在垂直于 m̂ 的切平面内、过接触点，
#   力臂 = R，于是改变滚动自转与侧旋。2026-11-25 之前这里写的是「法向冲量
#   水平作用在鼻线高度」，那个写法会让球凭空多出自旋能量，已废弃。
#
# 鼻线高度决定三件事（这三条在 cushion_impulse 里都以 CUSHION_SIN_T /
# CUSHION_COS_T 的形式出现）：
#   · 公法线倾角 θ 与接触点有效半径 R_eff
#   · 接触点竖直「俯冲」滑移（球滚动时鼻线往台呢方向沉）
#   · 摩擦冲量对球心的力矩（因为接触点在球心上方，法向与切向分量都会被杠杆放大）
CUSHION_NOSE_H_MM = 36.0


# ---------------- 库边撞击：IMechE 2010 的三维撞击算法 ----------------
# 库边冲量不只是法向的，还带切向摩擦。这一段以前是用两个经验系数糊过去的：
#   · CUSHION_FRICTION = 0.92（"切向保留 92%"，等价于切向速度固定损 8%）
#   · CUSHION_SPIN_GAIN = 0.55（侧旋按固定比例转成切向速度）+ SPIN_KEEP = 0.60
# 这两个系数凑不出物理：侧旋转成切向速度时**不带走对应的角动量**，
# 于是库边给球做了功 —— 侧旋一深，出库速度比入射还快（实测快 9.2%，
# 动能凭空多 19%）。库边不可能给球做功，这是硬伤。
#
# 现在实现 Mathavan / Jackson / Parkin, "A theoretical analysis of billiard
# ball dynamics under cushion impacts", Proc. IMechE Part C 224(9):1863-1873
# (2010) 第 2~3 章的**撞击算法本身**（不是简化版），见
# game/physics.py::cushion_impulse。模型要点：
#
#   1) 库边鼻线在球心上方 h 处：接触点相对球心在 R(0, cosθ, sinθ)，
#      公法线沿连心线、带一个向下的分量，sinθ = (h−R)/R（斯诺克 h = 36mm
#      → sinθ = 0.3714；论文取 h = 7R/5 → sinθ = 2/5 = 0.4）。
#      **法向冲量沿连心线 → 对球心无力矩**，竖直分量被台呢吸收。
#   2) 台呢把球的竖直运动锁死（ż_G ≡ 0），法向反力由台呢提供。
#   3) 摩擦冲量（库仑）只作用在**垂直于公法线**的切平面内，
#      方向与接触点滑移相反；球在台呢上滑时台呢摩擦（μs）也参与。
#   4) 恢复用**能量判据**（Stronge）：沿公法线做的功 W(Pf) = (1−e²)·W(Pc)，
#      Pc 是压缩终点（接触点法向相对速度归零）。
#   5) 算法是数值法：以累积法向冲量 PI 为自变量逐步推进，每一步按当时的
#      滑移方向重算摩擦冲量（滑移方向在撞击过程中会转，见论文 Fig.12）。
#
# 论文实测取值（§3.5 对 AJP 09 同一批数据拟合）：
#   球-库滑动摩擦系数 μw = 0.14；刚性库材料恢复系数 ee = 0.98。
#
# 论文自己的数值结果（Fig.8/9/10，V0 = 1 m/s、sinθ = 2/5）逐点对照：
#   入射角 α（**从库边切向量起算**：0° = 擦边、90° = 垂直撞库）
#     0°→1.000  20°→0.895  40°→0.848（速度损失最大）  60°→0.867  90°→0.911
#   带右塞（ωS0 = +2·V0/R）时 40° 附近出库速度 > 1.0（侧旋能量转成平动）；
#   带左塞且 α→90° 时球会**弹回原来那一侧**（反弹角 > 90°）。
#
CUSHION_E_MATERIAL = 0.98    # 库边材料恢复系数（IMechE 2010 对 AJP 09 实测拟合）
CUSHION_MU = 0.14            # 球-库滑动摩擦系数（IMechE 2010 实测）
CUSHION_MU_CLOTH = 0.212     # 球-台呢滑动摩擦系数（IMechE 2010 §2.2，取 [16] 实测 0.178~0.245 的均值）
CUSHION_IMPACT_STEPS = 64    # 撞击积分步数（论文用数值法逐步累加 PI，摩擦方向会转）

_CUSHION_H_PX = CUSHION_NOSE_H_MM * PX_PER_MM
CUSHION_R_EFF = math.sqrt(BALL_R * BALL_R - (_CUSHION_H_PX - BALL_R) ** 2)  # px
CUSHION_SIN_T = (_CUSHION_H_PX - BALL_R) / BALL_R              # sinθ = (h-R)/R
CUSHION_COS_T = CUSHION_R_EFF / BALL_R                         # cosθ

CHARGE_TIME = 1.15     # 按住左键蓄满力所需秒数

# ---------------- 杆法（spin） ----------------
# 球的状态除球心速度 v 外，再记「接触点滑动速度」u（球与台呢接触点相对台面的速度）
# 和「侧旋角速度」wz。u=0 表示纯滚动；u≠0 表示球一边滑一边滚。
# SLIDE_FRICTION 已在上面的物理参数区按实测 μ_slide = 0.2 定义，这里不再重复定义
# （重复定义会静默覆盖，改一处不生效就是这么来的）。
SPIN_STOP = 2.0          # u 低于此值当作纯滚动，避免无谓计算
SIDE_SPIN_DECAY = 0.55   # 侧旋在台呢上的每秒衰减比例
# 碰库时侧旋怎么变、怎么转成切向速度：由上面 IMechE 2010 的冲量模型算，
# 不再用"固定比例增益 + 固定比例保留"的经验系数（那两个系数会让库边给球做功）。

# 拨球（throw）：两球接触点的摩擦冲量把目标球带偏。
#
# 真球的等效摩擦系数是「速度依赖」的：接触点滑移得越慢，表面越咬得住（μ 高），
# 滑移越快就越接近动摩擦下限（μ 低）。这条曲线正是真台球拨球"慢球偏得多、
# 快球偏得少"的成因——不是接触时间变短，而是 μ 本身掉了。
# 下面的三参数指数衰减拟合了实测形状：μ(v) = FAST + (SLOW−FAST)·e^(−v/SCALE)
BALL_FRICTION_SLOW = 0.098   # 滑移极慢时的上限（对应最大拨球角 atan(μ) ≈ 5.6°）
BALL_FRICTION_FAST = 0.028   # 高速滑移的动摩擦下限（偏角渐近 1.6°）
BALL_FRICTION_VSCALE = 430.0 # 衰减的滑移速度尺度（px/s）
CLAMP_SMOOTH = 6.0           # 库仑上限用平滑 min 代替硬 clamp，避免"咬住/打滑"切换点跳变

# 弧线（swerve）：杆尾抬高 → 侧旋转轴偏离竖直 → 球底持续横向滑移 → 台呢给横向力。
# 倾角 sinφ 直接取抬杆档位：平杆（φ=0）在物理上不该走任何弧线，这是抬杆唯一不可替代的作用。
SWERVE_ACC = 253.0       # 满塞、sinφ 满量程时的横向加速度（px/s²）
                         # 校准点：φ=10°、b_x/R=0.5（wz=26）走 1000px 偏约 40px
SHOT_SPEED_COMP = 1.42   # 初速补偿：打中心会因滑动损失约 2/7 速度，补回来保持原有手感

# squirt（出杆偏出 / cue ball deflection）：杆头打在球面侧面时，球不是沿杆轴走，
# 而是被推离杆轴，方向与所打的塞**相反**。成因是杆头端质量有限，撞击瞬间杆头自己
# 也被弹开了（动量守恒），所以这个角度由「杆头端质量 : 球质量」决定——与力度无关，
# 只与偏移量成正比。真杆大约满塞 2~4°，这里取 3.2°。
SQUIRT_DEG_FULL = 3.2    # b/R 达到摩擦锥极限（0.514）时的偏出角


def squirt_rad(bx: float) -> float:
    """击球点 b_x/R → 出杆偏出角（弧度，正 = 往右偏）。

    右塞（b_x > 0）把球推向左边，所以整体取负号。线性于偏移量，不随力度变。
    """
    t = max(-1.0, min(1.0, bx / B_R_LIMIT))
    return -math.radians(SQUIRT_DEG_FULL) * t


# 抬杆的两笔额外代价（真台常识：立杆又难瞄又容易把球打跳）。
# 都以「常规 10°」为基准，10° 及以下不加罚，越往上越明显。
ELEV_AIM_SCALE = 1.6     # 45° 时的出杆方向标准差（度）
ELEV_AIM_KNEE = 10.0     # 这个角度以内视为稳定站姿
ELEV_JUMP_MAX = 0.30     # 45° 立杆打满低杆时的打跳概率
ELEV_JUMP_KEEP = 0.72    # 打跳后水平方向只剩这么多速度（其余变成竖直弹跳）


def elev_aim_sigma(elev_deg: float) -> float:
    """抬杆带来的出杆方向标准差（度）：10° 以内为 0，之后按 1.4 次幂增长。"""
    t = max(0.0, (elev_deg - ELEV_AIM_KNEE) / (ELEV_STEPS[-1] - ELEV_AIM_KNEE))
    return ELEV_AIM_SCALE * t ** 1.4


def jump_chance(elev_deg: float, by: float) -> float:
    """打跳概率：立杆 + 打下沿（b_y < 0）时杆头容易把球顶得跳起来。"""
    t = max(0.0, (elev_deg - ELEV_AIM_KNEE) / (ELEV_STEPS[-1] - ELEV_AIM_KNEE))
    low = max(0.0, -by) / B_R_LIMIT           # 打下沿的程度 0~1
    return min(0.35, ELEV_JUMP_MAX * t * low)

# ---------------- 球 ----------------
SEQUENCE = ("yellow", "green", "brown", "blue", "pink", "black")

BALL_VALUES = {
    "red": 1, "yellow": 2, "green": 3, "brown": 4,
    "blue": 5, "pink": 6, "black": 7, "cue": 0,
}

BALL_COLORS = {
    "red": (198, 36, 36),
    "yellow": (243, 199, 28),
    "green": (22, 122, 56),
    "brown": (110, 68, 36),
    "blue": (32, 78, 196),
    "pink": (240, 146, 172),
    "black": (22, 22, 24),
    "cue": (248, 246, 238),
}

BALL_LABELS = {
    "red": "红球", "yellow": "黄球", "green": "绿球", "brown": "咖啡球",
    "blue": "蓝球", "pink": "粉球", "black": "黑球", "cue": "白球",
}

# 主球/彩球固定点（红球另行排三角）
SPOTS = {
    "yellow": (BAULK_X, PH / 2 - D_R),
    "green": (BAULK_X, PH / 2 + D_R),
    "brown": (BAULK_X, PH / 2),
    "blue": (PW / 2, PH / 2),
    "pink": (PW * 0.75, PH / 2),
    "black": (BLACK_X, PH / 2),
}

POCKETS = (
    (0.0, 0.0), (PW / 2, 0.0), (PW, 0.0),
    (0.0, PH), (PW / 2, PH), (PW, PH),
)

# 库边：角袋/中袋处留出缺口，球才能进袋
CUSHIONS = (
    ((GAP_CORNER, 0.0), (PW / 2 - GAP_MIDDLE, 0.0)),
    ((PW / 2 + GAP_MIDDLE, 0.0), (PW - GAP_CORNER, 0.0)),
    ((GAP_CORNER, PH), (PW / 2 - GAP_MIDDLE, PH)),
    ((PW / 2 + GAP_MIDDLE, PH), (PW - GAP_CORNER, PH)),
    ((0.0, GAP_CORNER), (0.0, PH - GAP_CORNER)),
    ((PW, GAP_CORNER), (PW, PH - GAP_CORNER)),
)


# 每颗袋口的两颗袋角坐标（就是库边的两个断头）。顺序与 POCKETS 一致。
# 它同时是「袋口线」的两个端点，物理层和 AI 都往这里取，避免各写一套。
JAWS = (
    ((GAP_CORNER, 0.0), (0.0, GAP_CORNER)),                     # 0 左上
    ((PW / 2 - GAP_MIDDLE, 0.0), (PW / 2 + GAP_MIDDLE, 0.0)),   # 1 上中
    ((PW - GAP_CORNER, 0.0), (PW, GAP_CORNER)),                 # 2 右上
    ((GAP_CORNER, PH), (0.0, PH - GAP_CORNER)),                 # 3 左下
    ((PW / 2 - GAP_MIDDLE, PH), (PW / 2 + GAP_MIDDLE, PH)),     # 4 下中
    ((PW - GAP_CORNER, PH), (PW, PH - GAP_CORNER)),             # 5 右下
)

# 角袋 / 中袋。角袋的袋口线斜跨在角上，中袋的袋口线压在库边线上。
CORNER_POCKET = (True, False, True, True, False, True)

# 落袋动画时长：球心已经进了袋口判定，但视觉上还要往袋里"掉"一下，
# 否则球会在台呢上凭空消失（判定半径比袋口大，球是在台面里侧就被吃掉的）。
POT_FX_TIME = 0.24


def nearest_pocket_index(x: float, y: float) -> int:
    """离 (x, y) 最近的袋口序号。落袋动画和统计都往这里取。"""
    best, best_d2 = 0, float("inf")
    for i, (px, py) in enumerate(POCKETS):
        d2 = (px - x) ** 2 + (py - y) ** 2
        if d2 < best_d2:
            best, best_d2 = i, d2
    return best


# 每段库边的外扩包围盒（向外扩一个球半径）。
#
# 库边全是与台边平行的直线段，落在包围盒外的球心离库边一定超过一个球半径，
# 碰撞判定必然不成立 —— 可以直接跳过，省掉每帧 22 颗球 × 6 段库边的距离计算。
# 这是保守预筛：只跳过"必然不碰"的情况，判定结果与原来逐位一致。
CUSHION_BOUNDS = tuple(
    (min(x1, x2) - BALL_R, min(y1, y2) - BALL_R,
     max(x1, x2) + BALL_R, max(y1, y2) + BALL_R)
    for (x1, y1), (x2, y2) in CUSHIONS
)

# 每颗袋口的吃球半径 = 袋口洞的半径（球心进到洞沿就判进袋）。
#
# 关键设计：渲染层画的那个**正圆黑洞**用的半径，就是这里的数值——
# 于是"看得见的洞"和"判得进的洞"是同一个圆。球是滚到洞沿上才消失的，
# 不会出现"洞还没到球先没了"，也不会出现"球压在洞边上却没掉"。
#
# 角袋取 GAP_CORNER：这个圆正好**穿过两颗袋角**（袋角在圆上），
# 台呢沿袋口弦剪开以后，露出来的就是弦外的那个圆缺，和真球台一致。
#
# 预计算成元组是性能需要：物理每帧对每颗球检查 6 个袋口，一局下来是上百万次
# 函数调用，而这里只是取一个常量。改公式时改这一处即可。
POCKET_CAPTURE = tuple(
    GAP_CORNER if i in (0, 2, 3, 5) else GAP_MIDDLE
    for i in range(6)
)


def pocket_capture(name_index: int) -> float:
    """吃球半径：球心进入这个半径就判进袋；角袋即洞半径，中袋同理。"""
    return POCKET_CAPTURE[name_index]


def past_mouth(name_index: int, x: float, y: float) -> bool:
    """球心是否已经走到袋口线的**袋口一侧**。

    光看「离袋心多近」是不够的：角袋的洞半径 23.6，而袋口弦离袋心只有 16.7，
    于是球心还在袋口外面几像素（整颗球都还在台面上滚）就会被吞掉，看着像被
    口袋吸进去。加上这一条之后，球必须真的从两颗袋角之间走进去。

    中袋的袋口线正好压在库边线上（y = 0 或 y = PH），球心永远在台面这一侧，
    所以中袋直接放行——它的开口在库边上，本来就不存在"越线"这回事。
    """
    if not CORNER_POCKET[name_index]:
        return True
    (ax, ay), (bx, by) = JAWS[name_index]
    px, py = POCKETS[name_index]
    side_pocket = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    side_ball = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
    return side_ball * side_pocket >= 0.0


def spin_axes(elev_deg: float) -> tuple[float, float]:
    """抬杆 φ 后，击球点"不滑"区域的半轴（b/R 单位）。

    滑杆的真正判据是**垂直于杆轴**的偏移 b⊥：杆头沿杆轴推球，只有 b⊥ 才让
    推力与接触点法线错开 θ = asin(b⊥/R)，超过摩擦角 atan(μ) 就打滑。
    击球点圆盘画的是「球面外观」（竖直方向 = 台面竖直方向），而抬杆后杆轴倾斜 φ，
    所以盘上的竖直偏移 b_y 折算成 b⊥ 只乘了 cos φ —— 同一个 b_y 变得更"正对球心"，
    于是竖直方向可以打得更开：

        Bx = B_R_LIMIT
        By = B_R_LIMIT / cos φ      （φ→90° 时不封顶，所以再截到 1.0）

    横向偏移垂直于杆轴，不受抬杆影响。
    """
    c = math.cos(math.radians(elev_deg))
    c = max(c, 0.15)          # 防止极端角度除零；45° 以内都离这个下限很远
    return B_R_LIMIT, min(1.0, B_R_LIMIT / c)


def in_d(x: float, y: float, margin: float = BALL_R) -> bool:
    """是否落在 D 区（开球区）内，可用于摆放白球。"""
    if x > BAULK_X - BALL_R * 0.2 or x < BALL_R:
        return False
    return math.hypot(x - BAULK_X, y - PH / 2) <= D_R - margin + BALL_R


# ---------------- 赛制 ----------------
# 几局几胜：先赢 ceil(n/2) 局的一方拿下比赛。1 局 = 单局快打。
BEST_OF_CHOICES = (1, 3, 5, 7)
BEST_OF_DEFAULT = 3
FRAME_BREAK_PAUSE = 0.6     # 一局结束后停多久再允许开下一局（秒），防止手滑连开

# ---------------- AI ----------------
# 物理复核要真跑一遍整场，单次 ~50ms，所以候选数直接决定"想一杆卡多久"。
# 4 个候选 + 走位微调：实测中位 130ms、最坏 400ms，仍在"点一下 A 就能等得住"的范围。
AI_MAX_SIM = 4              # 几何预筛之后真正进物理仿真的候选数（每个 ~50ms）
AI_POT_MIN = 0.04           # 进球概率低于这个就不算"有机会"，改打安全球
AI_SAFE_POWER = 0.34        # 没有球可打时的安全球力度
# 出杆手感误差：完全确定的 AI 每一局都打成一模一样，看着像录像。
# 这一点抖动大约是 0.09° 方向 / 5% 力量，比真人小得多，但足够让每局不同。
AI_AIM_JITTER = 0.0016      # 弧度
AI_POWER_JITTER = 0.05      # 相对力度

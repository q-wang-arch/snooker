"""球球碰撞 vs AJP 09 (Mathavan, Jackson & Parkin 2009) 的 Table I 实测数据。

论文 Table I 给了 5 组「纯滚动白球撞静止目标球」的碰后速度：

    V (m/s)   α (°)   实测 Vc   实测 Vo   理论 Vc   理论 Vo
    1.539     33.83   0.816    0.836    0.932     0.913
    1.032     26.36   0.520    0.629    0.529     0.660
    1.364     40.52   0.925    0.700    0.934     0.740
    1.731     46.50   1.275    0.787    1.301     0.851
    0.942     18.05   0.365    0.581    0.388     0.640

  V  = 碰前的白球速度（纯滚动，ω = V/R）
  α  = 切角（连心线与白球速度方向的夹角；α=0 是正撞）
  Vc = 碰后白球速度    Vo = 碰后目标球速度
  「碰后」= **滑动相结束、恢复纯滚动**那一刻的速度（论文用速度-时间图的
  梯度判读这个时刻，Fig.13）。

实验条件（论文明确）：
  * 白球碰前**纯滚动**；目标球静止
  * 球球接触有摩擦 → 实测值系统性低于理论值（1.7%~12.4%）

理论值（Wallace & Schroeder 1988）可以反解出来：
    Vo = (5/7)·V·cos α
    Vc = (5/7)·V·sqrt(9/5·sin²α + 4/25)
两者都精确对上论文的 "Theoretical" 列（误差 < 0.002 m/s）。

为什么是这个公式：正撞（α=0）时白球把全部法向动量给了目标球，
自己球心速度归零、但自转（ω=V/R）还在 —— 于是接触点相对台呢向后滑 V，
台呢摩擦把它**往前推**，白球因此重新加速到 2/7·V；目标球则因多出向前的
接触滑移被摩擦减速到 5/7·V。这就是经典的「5/7、2/7」。
所以物理上是两段：①碰撞冲量（瞬时）②台呢摩擦把滑动收敛回纯滚动。

本探针测四件事：
  1. 碰后（滑动相结束、回到纯滚动）的速度，对比实测与理论
  2. 分离角 —— 论文指出 90° 法则只在 e=1 时严格成立；
     Bayes & Scott 实测的分离角"约 67°"就是滚动白球的典型值
  3. 碰后白球**加速**（论文 Fig.13 的 over-spinning 现象）
  4. 两个可调参数（球球恢复系数 e、球间摩擦 μ）对结果的敏感度 ——
     用来回答"要不要把参数硬掰到论文实测值上"

用法：.venv\\Scripts\\python.exe tools\\ball_impact_probe.py
"""
import math
import sys

sys.path.insert(0, ".")

from game import physics as physics_mod
from game.constants import BALL_D, BALL_R, PHYS_DT, PX_PER_M
from game.physics import Ball, World

# AJP 09, Table I
TABLE_I = [
    (1.539, 33.83, 0.816, 0.836, 0.932, 0.913),
    (1.032, 26.36, 0.520, 0.629, 0.529, 0.660),
    (1.364, 40.52, 0.925, 0.700, 0.934, 0.740),
    (1.731, 46.50, 1.275, 0.787, 1.301, 0.851),
    (0.942, 18.05, 0.365, 0.581, 0.388, 0.640),
]


class _InfTable:
    """把库边/袋口摘掉、PW/PH 放大 → 无限长台呢，排除干扰。

    注意：袋口虽然摘了，但 `_collect_pockets` 的"出界兜底"（x < -BALL_D 之类）
    还在，球必须摆在台面**内部**，否则会被当成掉出台面判进袋。
    """

    def __enter__(self):
        self.seg = physics_mod._CUSHION_SEGS
        self.pkt = physics_mod._POCKET_SPECS
        self.pw = physics_mod.PW
        self.ph = physics_mod.PH
        physics_mod._CUSHION_SEGS = ()
        physics_mod._POCKET_SPECS = ()
        physics_mod.PW = physics_mod.PH = 1e7
        return self

    def __exit__(self, *a):
        physics_mod._CUSHION_SEGS = self.seg
        physics_mod._POCKET_SPECS = self.pkt
        physics_mod.PW, physics_mod.PH = self.pw, self.ph
        return False


def run(v_mps: float, alpha_deg: float) -> dict:
    """跑一次碰撞，返回全过程数据。

    读数时机很关键：论文测的是**滑动相结束、恢复纯滚动那一刻**的速度
    （正撞时白球保留 2/7·V、目标球拿到 5/7·V 就是这个时刻的值）。
    如果一直等到球完全停住，读到的当然是 0。
    """
    v = v_mps * PX_PER_M
    a = math.radians(alpha_deg)
    ox = oy = 5e6                      # 台面正中，避开"出界兜底"
    cue = Ball("cue", ox, oy, is_cue=True)
    obj = Ball("red", ox + (BALL_D + 1.0) * math.cos(a),
               oy + (BALL_D + 1.0) * math.sin(a))
    w = World([cue, obj])
    # 纯滚动：接触点滑移速度 u = 0（等价于 ω = V/R）
    cue.vx, cue.vy = v, 0.0
    cue.usx, cue.usy = 0.0, 0.0

    hit_step = -1
    cue_roll = 0.0        # 白球恢复纯滚动时的速度
    obj_roll = 0.0        # 目标球恢复纯滚动时的速度
    cue_dir = 0.0
    obj_dir = 0.0
    cue_sliding = False   # 每颗球单独跟踪：谁恢复纯滚动就记谁
    obj_sliding = False
    trace: list[float] = []      # 碰后到恢复纯滚动之间的逐帧速度
    slide_min = 1e9              # 滑动相期间的最低速度（不含最终停球那一帧）
    for i in range(4000):
        w.step(PHYS_DT)
        if hit_step < 0 and any(e[0] == "hit" for e in w.events):
            hit_step = i
        if hit_step >= 0:
            if cue_roll and obj_roll:
                break             # 两颗球都恢复纯滚动了，后面的数据没意义
            trace.append(cue.speed)
            slide_min = min(slide_min, cue.speed)
        # 滑动相结束（u 归零）= 恢复纯滚动 = 论文的读数时刻
        c_sl = bool(cue.usx or cue.usy)
        o_sl = bool(obj.usx or obj.usy)
        if cue_sliding and not c_sl and not cue_roll:
            cue_roll = cue.speed
            cue_dir = math.degrees(math.atan2(cue.vy, cue.vx))
        if obj_sliding and not o_sl and not obj_roll:
            obj_roll = obj.speed
            obj_dir = math.degrees(math.atan2(obj.vy, obj.vx))
        cue_sliding, obj_sliding = c_sl, o_sl
        if not w.moving:
            break
    return {
        "cue_final": cue_roll or cue.speed,
        "obj_final": obj_roll or obj.speed,
        "cue_min_slide": slide_min,
        "cue_final_dir": cue_dir,
        "obj_final_dir": obj_dir,
        "trace": trace,
    }


def theory(v: float, alpha_deg: float) -> tuple[float, float]:
    a = math.radians(alpha_deg)
    vo = (5.0 / 7.0) * v * math.cos(a)
    vc = (5.0 / 7.0) * v * math.sqrt(1.8 * math.sin(a) ** 2 + 0.16)
    return vc, vo


def _errors() -> tuple[list[float], list[float]]:
    """相对论文实测值的偏差（%）。"""
    ec: list[float] = []
    eo: list[float] = []
    for v, al, mv_c, mv_o, _tc, _to in TABLE_I:
        r = run(v, al)
        vc = r["cue_final"] / PX_PER_M
        vo = r["obj_final"] / PX_PER_M
        ec.append((vc - mv_c) / mv_c * 100.0)
        eo.append((vo - mv_o) / mv_o * 100.0)
    return ec, eo


def main() -> int:
    print("=" * 84)
    print("球球碰撞 vs AJP 09 Table I（白球纯滚动，目标球静止，无侧旋）")
    print(f"{'V m/s':>7} {'α°':>6} | {'Vc实测':>7} {'Vc本工程':>9} {'差':>7} | "
          f"{'Vo实测':>7} {'Vo本工程':>9} {'差':>7} | {'Vc理论':>7} {'Vo理论':>7}")
    print("-" * 84)
    e_c: list[float] = []
    e_o: list[float] = []
    with _InfTable():
        for v, al, mv_c, mv_o, th_c, th_o in TABLE_I:
            r = run(v, al)
            vc = r["cue_final"] / PX_PER_M
            vo = r["obj_final"] / PX_PER_M
            dc = (vc - mv_c) / mv_c * 100.0
            do = (vo - mv_o) / mv_o * 100.0
            e_c.append(dc)
            e_o.append(do)
            print(f"{v:7.3f} {al:6.2f} | {mv_c:7.3f} {vc:9.3f} {dc:+6.1f}% | "
                  f"{mv_o:7.3f} {vo:9.3f} {do:+6.1f}% | {th_c:7.3f} {th_o:7.3f}")
    print("-" * 84)
    print(f"相对实测：白球平均 {sum(e_c) / len(e_c):+.1f}%（最大 {max(abs(e) for e in e_c):.1f}%），"
          f"目标球平均 {sum(e_o) / len(e_o):+.1f}%（最大 {max(abs(e) for e in e_o):.1f}%）")
    print("（论文自己的「理论 vs 实测」误差：白球 0.96%~12.4%，目标球 4.7%~9.2%）")

    print()
    print("理论公式反解校验（Wallace & Schroeder 1988）：")
    with _InfTable():
        for v, al, mv_c, mv_o, th_c, th_o in TABLE_I:
            vc_t, vo_t = theory(v, al)
            print(f"  V={v:.3f} α={al:5.2f}°  →  Vc={vc_t:.3f}(论文 {th_c})  "
                  f"Vo={vo_t:.3f}(论文 {th_o})")

    print()
    print("分离角（论文：90° 法则只在 e=1 时严格成立；Bayes&Scott 实测约 67°）")
    seps = []
    with _InfTable():
        for v, al, *_ in TABLE_I:
            r = run(v, al)
            sep = abs(r["cue_final_dir"] - r["obj_final_dir"])
            sep = min(sep, 360.0 - sep)
            seps.append(sep)
            print(f"  α={al:5.2f}°  白球 {r['cue_final_dir']:+7.2f}°  "
                  f"目标球 {r['obj_final_dir']:+7.2f}°  分离角 {sep:6.2f}°")
    print(f"  平均 {sum(seps) / len(seps):.1f}°（台呢实测约 67°，刚性体才是 90°）")

    print()
    print("碰后白球的速度变化（论文 Fig.13：碰撞后白球被过剩的上旋推着**加速**）")
    with _InfTable():
        for v, al, *_ in TABLE_I[:3]:
            r = run(v, al)
            tr = r["trace"]
            if not tr:
                continue
            print(f"  V={v:.3f} α={al:5.2f}°：碰后第1帧 {tr[0] / PX_PER_M:.4f} → "
                  f"滑动相最低 {r['cue_min_slide'] / PX_PER_M:.4f} → "
                  f"恢复纯滚动 {r['cue_final'] / PX_PER_M:.4f} m/s"
                  f"（{'加速 ✓' if tr[-1] > tr[0] else '减速 ✗'}）")

    # ---- 参数敏感度：为什么不去把参数硬掰到论文实测值上 ----
    print()
    print("=" * 84)
    print("参数敏感度（这决定了要不要为了凑实测而改参数）")
    print("  球球恢复系数 e（BALL_RESTITUTION）和球间摩擦 μ（BALL_FRICTION_SLOW）")
    print("  是两个方向相反的杠杆：")
    print("    · 降 e → 目标球慢下来，但白球保留的法向分量变大 → 白球更快")
    print("    · 升 μ → 白球被咬住减速，但目标球多拿到 throw 分量 → 目标球更快")
    print("  所以不存在「两个同时贴住实测」的解。下面是实测的扫描结果：")
    print("-" * 84)
    print(f"{'参数':>34} | {'白球平均':>9} {'白球最大':>9} | "
          f"{'目标平均':>9} {'目标最大':>9}")
    print("-" * 84)
    base_e = physics_mod.BALL_RESTITUTION
    base_mu = physics_mod.BALL_FRICTION_SLOW
    base_fast = physics_mod.BALL_FRICTION_FAST
    try:
        for label, e, mu, fast in (
            ("当前值 (e=0.945, μ=0.098)", base_e, base_mu, base_fast),
            ("e=0.920", 0.920, base_mu, base_fast),
            ("e=0.900", 0.900, base_mu, base_fast),
            ("e=0.975", 0.975, base_mu, base_fast),
            ("μ=0.150", base_e, 0.150, 0.150 * 0.28),
            ("μ=0.240", base_e, 0.240, 0.240 * 0.28),
            ("e=0.975, μ=0.240（扫描最优）", 0.975, 0.240, 0.240 * 0.28),
        ):
            physics_mod.BALL_RESTITUTION = e
            physics_mod.BALL_FRICTION_SLOW = mu
            physics_mod.BALL_FRICTION_FAST = fast
            with _InfTable():
                ec, eo = _errors()
            print(f"{label:>34} | {sum(ec)/5:+8.2f}% {max(abs(x) for x in ec):8.2f}% | "
                  f"{sum(eo)/5:+8.2f}% {max(abs(x) for x in eo):8.2f}%")
    finally:
        physics_mod.BALL_RESTITUTION = base_e
        physics_mod.BALL_FRICTION_SLOW = base_mu
        physics_mod.BALL_FRICTION_FAST = base_fast

    print("-" * 84)
    print("结论：")
    print("  1) 本工程的结果与论文实测的差距（白球 +5.1%、目标球 +1.8%）比论文自己")
    print("     「理论 vs 实测」的差距（最大 12.4%）还小 —— 模型本身是站得住的。")
    print("  2) 要压到最小残差，最优点落在扫描区间的**边界**上（e=0.975、μ=0.240），")
    print("     残差仍有 8.8%，而且全部来自白球第一组 —— 恰恰是论文自己误差最大")
    print("     （12.4%）、并自陈可能混有侧旋的那一组。")
    print("  3) e 有独立的第三方来源（球球实测 0.92~0.98），μ 有独立的手感实测来源。")
    print("     为了一篇论文的单台实验去改这两个数，等于用一份数据覆盖另一份，")
    print("     所以保留原值，改用守护测试把偏差钉在 ±15% 以内。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

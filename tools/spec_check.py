"""球台规格对照：把工程里的几何换算成毫米，跟 WPBSA 官方规范逐项比。

跑法：python tools/spec_check.py

官方规范（WPBSA 竞赛规则 Section 1 Equipment）：
  · 台面（库边到库边）        3569 × 1778 mm，容差 ±13 mm
  · 球径                      52.5 mm（±0.05 mm）
  · 袋口宽度                   按 WPBSA 官方模板；角袋约 85 mm、中袋约 101 mm
  · 开球线距底库               737 mm
  · D 区半径                  292 mm
  · 黑球点距顶库               324 mm
  · 蓝球点                    台面正中
  · 粉球点                    蓝球点与顶库的中点

"1.6 原则"：职业赛台的角袋袋口 ≈ 1.6 × 球径（52.5 → 84~85 mm），
比值越大袋口越松、进球越容易，是判断一台子"紧不紧"最直接的指标。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.constants import (  # noqa: E402
    BAULK_MM,
    BALL_D_MM,
    BLACK_FROM_END_MM,
    D_R_MM,
    GAP_CORNER,
    GAP_MIDDLE,
    POCKET_CAPTURE,
    PW,
    PH,
    PX_PER_MM,
    SPOTS,
    TABLE_L_MM,
    TABLE_W_MM,
)

# 官方规范
SPEC_TABLE_L = 3569.0
SPEC_TABLE_W = 1778.0
SPEC_TABLE_TOL = 13.0
SPEC_BALL_D = 52.5
SPEC_CORNER_POCKET = 85.0      # 角袋袋口（落点处），WPBSA 模板
SPEC_MIDDLE_POCKET = 101.0     # 中袋袋口（落点处），WPBSA 模板
SPEC_BAULK = 737.0
SPEC_D_R = 292.0
SPEC_BLACK = 324.0

OK, BAD = "  ok  ", " FAIL "


def px2mm(px: float) -> float:
    return px / PX_PER_MM


def mm2px(mm: float) -> float:
    return mm * PX_PER_MM


def main() -> int:
    rows: list[tuple] = []

    def row(name, actual, spec, unit="mm", tol=None, note=""):
        if tol is None:
            dev = actual - spec
            ok = abs(dev) <= tol
        else:
            dev = actual - spec
            ok = abs(dev) <= tol
        rows.append((OK if ok else BAD, name, actual, spec, dev, tol, unit, note))
        return ok

    # ---------- 台面 ----------
    row("台面长度（库边到库边）", px2mm(PW), SPEC_TABLE_L, tol=SPEC_TABLE_TOL,
        note=f"比例 {PX_PER_MM:.6f} px/mm")
    row("台面宽度（库边到库边）", px2mm(PH), SPEC_TABLE_W, tol=SPEC_TABLE_TOL,
        note=f"长宽比 {PW / PH:.4f}（官方 {SPEC_TABLE_L / SPEC_TABLE_W:.4f}）")
    row("球径", px2mm(2 * (BALL_D_MM / 2 * PX_PER_MM)), SPEC_BALL_D, tol=0.5)

    # ---------- 置球点 / 开球区 ----------
    row("开球线（距底库）", px2mm(SPOTS["brown"][0]), SPEC_BAULK, tol=1.0)
    row("D 区半径", px2mm(SPOTS["green"][1] - PH / 2), SPEC_D_R, tol=1.0)
    row("黑球点（距顶库）", px2mm(PW - SPOTS["black"][0]), SPEC_BLACK, tol=1.0)
    row("蓝球点（距底库）", px2mm(SPOTS["blue"][0]), SPEC_TABLE_L / 2, tol=1.0)
    # 粉球点：官方是"蓝球点与顶库的中点"
    spec_pink = (SPEC_TABLE_L / 2 + SPEC_TABLE_L) / 2
    row("粉球点（距底库）", px2mm(SPOTS["pink"][0]), spec_pink, tol=1.0,
        note="官方=蓝球点与顶库中点")

    # ---------- 袋口 ----------
    # 角袋：两颗袋角坐标之距 = 袋口净宽（落点处）
    # 角袋袋角在 (GAP_CORNER,0) 与 (0,GAP_CORNER)，弦长 = GAP_CORNER·√2
    corner_mouth = math.hypot(GAP_CORNER, GAP_CORNER)
    middle_mouth = 2 * GAP_MIDDLE

    row("角袋袋口净宽（落点）", px2mm(corner_mouth), SPEC_CORNER_POCKET, tol=1.0,
        note=f"≈{corner_mouth / (2 * BALL_D_MM / 2 * PX_PER_MM):.2f} 球宽")
    row("中袋袋口净宽（落点）", px2mm(middle_mouth), SPEC_MIDDLE_POCKET, tol=1.0,
        note=f"≈{middle_mouth / (2 * BALL_D_MM / 2 * PX_PER_MM):.2f} 球宽")

    # 1.6 原则（职业赛台角袋 ≈ 1.6 × 球径）
    ratio = corner_mouth / (2 * BALL_D_MM / 2 * PX_PER_MM)
    rows.append((OK if ratio <= 1.68 else BAD,
                 "角袋/球径 比值（1.6 原则）", ratio, 1.60, ratio - 1.60, 0.08, "",
                 "比值越大袋口越松"))

    # 单边余隙：球心离袋角还能差多少
    for label, mouth, spec in (("角袋", corner_mouth, SPEC_CORNER_POCKET),
                               ("中袋", middle_mouth, SPEC_MIDDLE_POCKET)):
        clear_game = (px2mm(mouth) - SPEC_BALL_D) / 2
        clear_spec = (spec - SPEC_BALL_D) / 2
        rows.append((OK if abs(clear_game - clear_spec) <= 1.0 else BAD,
                     f"{label}单边余隙（球贴袋角时）", clear_game, clear_spec,
                     clear_game - clear_spec, 1.0, "mm", "越大越好进"))

    # ---------- 吃球半径（必须与渲染画的洞同半径） ----------
    for label, cap, gap in (("角袋", POCKET_CAPTURE[0], GAP_CORNER),
                            ("中袋", POCKET_CAPTURE[1], GAP_MIDDLE)):
        rows.append((OK if abs(cap - gap) < 1e-9 else BAD,
                     f"{label}吃球半径 vs 洞半径", px2mm(cap), px2mm(gap),
                     px2mm(cap) - px2mm(gap), 0.01, "mm",
                     "同源：球滚到洞沿才消失"))

    # ---------- 输出 ----------
    print(f"{'项目':<26}{'本工程':>12}{'官方':>12}{'偏差':>11}   备注")
    print("-" * 86)
    for ok, name, act, spec, dev, tol, unit, note in rows:
        if isinstance(spec, float):
            s_spec = f"{spec:.2f}{unit}"
            s_act = f"{act:.2f}{unit}"
            s_dev = f"{dev:+.2f}{unit}"
            if tol:
                s_dev += f" (容差 ±{tol:g})"
        else:
            s_spec, s_act, s_dev = str(spec), f"{act:.2f}", "—"
        print(f"{ok} {name:<24}{s_act:>12}{s_spec:>12}{s_dev:>11}   {note}")

    bad = sum(1 for r in rows if r[0] == BAD)
    print()
    if bad:
        print(f"{bad} 项偏离官方规范（详见上面 FAIL 行）")
    else:
        print("全部符合官方规范")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""画出这两条新曲线：拨球的速度依赖 + 滑杆风险。

跑法：python tools/speed_miscue.py [输出路径]
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from game.constants import (  # noqa: E402
    BALL_D,
    BALL_FRICTION_FAST,
    BALL_FRICTION_SLOW,
    BALL_FRICTION_VSCALE,
    ELEV_LABELS,
    ELEV_STEPS,
    PHYS_DT,
    SIDE_SPIN_MAX,
    spin_axes,
)
from game.core import miscue_chance  # noqa: E402
from game.physics import Ball, World  # noqa: E402

W, H = 1180, 588
C_BG = QColor("#101315")
C_TEXT = QColor("#E9ECEF")
C_MUTED = QColor("#98A0A6")
C_ACCENT = QColor("#E8B23A")
C_GRID = QColor(255, 255, 255, 20)


def throw(cut_deg: float, sx: float, speed: float) -> float:
    """两球贴合起手，返回目标球相对球心连线的偏差（度）。"""
    cut = math.radians(cut_deg)
    obx, oby = 560.0, 350.0
    cue = Ball("cue", obx - BALL_D * math.cos(cut), oby - BALL_D * math.sin(cut),
               is_cue=True)
    ob = Ball("red", obx, oby)
    w = World([cue, ob])
    cue.vx = cue.usx = speed
    cue.wz = -sx * SIDE_SPIN_MAX
    cue.tilt = 0.0
    n = 0
    while not ob.speed and n < 400:
        w.step(PHYS_DT)
        n += 1
    if not ob.speed:
        return float("nan")
    return abs(math.degrees(math.atan2(ob.vy, ob.vx)) - cut_deg)


def mu(v: float) -> float:
    return BALL_FRICTION_FAST + (BALL_FRICTION_SLOW - BALL_FRICTION_FAST) * math.exp(
        -v / BALL_FRICTION_VSCALE
    )


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_shots" / "8_speed_miscue.png"
    app = QApplication([])
    _ = app

    pm = QPixmap(W, H)
    pm.fill(C_BG)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    # ---------------- 标题 ----------------
    p.setPen(C_TEXT)
    p.setFont(QFont("Microsoft YaHei UI", 15, QFont.Bold))
    p.drawText(QRectF(24, 14, W - 48, 26), Qt.AlignLeft,
               "两条被补上的曲线：拨球看速度，杆法看风险")
    p.setPen(C_MUTED)
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(24, 40, W - 48, 20), Qt.AlignLeft,
               "左边：同一个切角，撞球越快目标球越不被带偏　·　右边：击球点越出摩擦锥，滑杆概率越高")

    # ---------------- 面板① 拨球 vs 速度 ----------------
    ax0, ay0, aw, ah = 46, 92, 520, 392
    panel(p, ax0, ay0, aw, ah, "① 拨球 throw × 撞球速度（切角固定）")

    x_lo, x_hi = 300.0, 2400.0
    y_lo, y_hi = 0.0, 5.0
    plot = QRectF(ax0 + 62, ay0 + 46, aw - 92, ah - 112)

    def px(v: float) -> float:
        return plot.left() + (v - x_lo) / (x_hi - x_lo) * plot.width()

    def py(v: float) -> float:
        return plot.bottom() - (v - y_lo) / (y_hi - y_lo) * plot.height()

    # 网格 + 轴标签
    p.setFont(QFont("Microsoft YaHei UI", 9))
    for deg in (0, 1, 2, 3, 4, 5):
        y = py(deg)
        p.setPen(QPen(C_GRID, 1))
        p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        p.setPen(QColor(140, 148, 152))
        p.drawText(QRectF(ax0 + 16, y - 9, 34, 18), Qt.AlignRight, f"{deg}°")
    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
    p.drawLine(plot.bottomLeft(), plot.bottomRight())
    p.setPen(QColor(140, 148, 152))
    for v in (500, 1000, 1500, 2000):
        p.drawText(QRectF(px(v) - 30, plot.bottom() + 6, 60, 16), Qt.AlignCenter,
                   f"{v}")
    p.drawText(QRectF(plot.left(), plot.bottom() + 24, plot.width(), 16),
               Qt.AlignCenter, "撞球瞬间速度 px/s")
    p.save()
    p.translate(ax0 + 14, plot.center().y())
    p.rotate(-90)
    p.drawText(QRectF(-70, -8, 140, 16), Qt.AlignCenter, "目标球被带偏的角度")
    p.restore()

    # 真台典型区间（30° 切角、无塞）：三个速度节点线性插值
    nodes = ((300.0, 4.00, 4.60), (1100.0, 2.40, 3.00), (2300.0, 1.60, 2.00))

    def band_at(v: float, k: int) -> float:
        for i in range(len(nodes) - 1):
            v0, lo0, hi0 = nodes[i]
            v1, lo1, hi1 = nodes[i + 1]
            if v <= v1 or i == len(nodes) - 2:
                t = min(1.0, max(0.0, (v - v0) / (v1 - v0)))
                a, b = (lo0, lo1) if k == 0 else (hi0, hi1)
                return a + (b - a) * t
        return nodes[-1][k + 1]

    xs = [300 + i * 100 for i in range(22)]
    band = QPainterPath()
    for i, v in enumerate(xs):
        pt = QPointF(px(v), py(band_at(v, 1)))
        band.moveTo(pt) if i == 0 else band.lineTo(pt)
    for v in reversed(xs):
        band.lineTo(px(v), py(band_at(v, 0)))
    band.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 22))
    p.drawPath(band)
    p.setPen(QColor(160, 166, 170))
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(px(1080), py(3.55), 200, 34), Qt.TextWordWrap,
               "灰带 = 真台 30° 切角无塞的\n实测量级（文献典型区间）")

    curves = (
        ("60° 切角 · 无塞", 60.0, 0.0, QColor("#5AC08A")),
        ("30° 切角 · 无塞", 30.0, 0.0, QColor("#E8B23A")),
        ("0° 对心 · 满右塞", 0.0, 1.0, QColor("#E06C5A")),
    )
    for name, cut, sx, col in curves:
        path = QPainterPath()
        first = True
        last = None
        for v in range(300, 2310, 60):
            val = throw(cut, sx, float(v))
            if math.isnan(val):
                continue
            pt = QPointF(px(v), py(val))
            if first:
                path.moveTo(pt)
                first = False
            else:
                path.lineTo(pt)
            last = (v, val)
        p.setPen(QPen(col, 2.4, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        v, val = last
        p.setBrush(col)
        p.setPen(QPen(QColor(0, 0, 0, 130), 1.0))
        p.drawEllipse(QPointF(px(v), py(val)), 4.2, 4.2)
        tag(p, px(2316), py(val) - 13, f"{name} {val:.1f}°", col)

    p.setPen(QColor(130, 138, 142))
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(ax0 + 16, ay0 + ah - 30, aw - 32, 20), Qt.AlignLeft,
               "μ(v) = 0.030 + 0.075·e^(−v/520)：滑得越快，等效摩擦越低")

    # ---------------- 面板② 滑杆风险（二维摩擦锥） ----------------
    bx0, by0, bw, bh = 604, ay0, 530, ah
    panel(p, bx0, by0, bw, bh, "② 滑杆 miscue × 击球点 b/R（抬杆撑大安全区）")

    disc_r = 70.0
    cy = by0 + 190.0
    p.setPen(C_MUTED)
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(bx0 + 16, by0 + 74, bw - 32, 18), Qt.AlignLeft,
               "圆盘 = 球面投影（半径 1.0 b/R）；白虚线 = 摩擦锥 ρ=1，锥内必不滑")

    for k, ei in enumerate((0, 2, 4)):          # 平杆 / 抬高 / 几乎立杆
        phi = ELEV_STEPS[ei]
        bx_ax, by_ax = spin_axes(phi)
        cx = bx0 + 100.0 + k * 165.0

        # 风险热力：每 2px 采一次 b/R 网格，用圆形裁剪把采样块的毛边切掉
        clip = QPainterPath()
        clip.addEllipse(QPointF(cx, cy), disc_r, disc_r)
        p.save()
        p.setClipPath(clip)
        p.setPen(Qt.NoPen)
        step = 2
        gy = -disc_r
        while gy <= disc_r:
            gx = -disc_r
            while gx <= disc_r:
                if gx * gx + gy * gy <= (disc_r + step) ** 2:
                    risk = miscue_chance(gx / disc_r, -gy / disc_r, phi, 1.0)
                    p.setBrush(QColor(round(90 + 136 * risk), round(192 - 118 * risk),
                                      round(138 - 100 * risk), round(26 + 198 * risk)))
                    p.drawRect(QRectF(cx + gx, cy + gy, step, step))
                gx += step
            gy += step
        p.restore()

        # 球面轮廓 + 十字轴
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.2))
        p.drawEllipse(QPointF(cx, cy), disc_r, disc_r)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1.0, Qt.DotLine))
        p.drawLine(QPointF(cx - disc_r, cy), QPointF(cx + disc_r, cy))
        p.drawLine(QPointF(cx, cy - disc_r), QPointF(cx, cy + disc_r))

        # 摩擦锥：横半轴恒 0.514，竖半轴 = 0.514/cosφ
        p.setPen(QPen(QColor(255, 255, 255, 175), 1.3, Qt.DashLine))
        p.drawEllipse(QPointF(cx, cy), bx_ax * disc_r, by_ax * disc_r)

        p.setPen(C_TEXT)
        p.setFont(QFont("Microsoft YaHei UI", 9, QFont.Bold))
        p.drawText(QRectF(cx - disc_r, cy + disc_r + 8, disc_r * 2, 16),
                   Qt.AlignCenter, f"{ELEV_LABELS[ei]} {phi:.0f}°")
        p.setPen(QColor(140, 148, 152))
        p.setFont(QFont("Microsoft YaHei UI", 8))
        p.drawText(QRectF(cx - disc_r, cy + disc_r + 24, disc_r * 2, 15),
                   Qt.AlignCenter, f"竖轴到 {by_ax:.2f} b/R")

    # 颜色图例
    lx, ly2 = bx0 + 16, by0 + bh - 66
    grad = QLinearGradient(QPointF(lx, 0), QPointF(lx + 130, 0))
    grad.setColorAt(0.0, QColor(90, 192, 138, 70))
    grad.setColorAt(1.0, QColor(226, 74, 58, 240))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(lx, ly2, 130, 10), 3, 3)
    p.setPen(QColor(150, 158, 162))
    p.setFont(QFont("Microsoft YaHei UI", 8))
    p.drawText(QRectF(lx + 136, ly2 - 4, 170, 16), Qt.AlignLeft,
               "满力滑杆概率　0% → 100%")

    p.setPen(QColor(130, 138, 142))
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(lx, by0 + bh - 40, bw - 32, 20), Qt.AlignLeft,
               "p = 1 − (1 − t^1.8)^k，t = (ρ−1)/0.25，k = 0.75 + 0.50·力度")

    p.setPen(QColor(120, 128, 132))
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(0, H - 34, W, 24), Qt.AlignCenter,
               "左边解释「为什么长台薄球敢用塞」，右边说明「为什么带塞下极限杆法要付代价」")
    p.end()
    out.parent.mkdir(exist_ok=True)
    pm.save(str(out))
    print("saved", out)
    return 0


def tag(p: QPainter, x: float, y: float, text: str, col: QColor) -> None:
    """右对齐的小标签，带深色底片，压在曲线上也读得清。"""
    p.setFont(QFont("Microsoft YaHei UI", 9, QFont.Bold))
    tw = p.fontMetrics().horizontalAdvance(text) + 12
    rect = QRectF(x - tw, y - 9, tw, 18)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(16, 19, 21, 220))
    p.drawRoundedRect(rect, 4, 4)
    p.setPen(col.lighter(118))
    p.drawText(rect, Qt.AlignRight | Qt.AlignVCenter, text)


def panel(p: QPainter, x: float, y: float, w: float, h: float, title: str) -> None:
    p.setPen(QPen(QColor(255, 255, 255, 18), 1.2))
    p.setBrush(QColor(255, 255, 255, 8))
    p.drawRoundedRect(QRectF(x, y, w, h), 10, 10)
    p.setBrush(Qt.NoBrush)
    p.setPen(C_ACCENT)
    p.setFont(QFont("Microsoft YaHei UI", 12, QFont.Bold))
    p.drawText(QRectF(x + 16, y + 14, w - 32, 22), Qt.AlignLeft, title)


if __name__ == "__main__":
    raise SystemExit(main())

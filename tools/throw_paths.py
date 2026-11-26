"""侧塞的两个副作用示意图：拨球（throw）+ 弧线（swerve）。

数据全部来自真实模拟，只是把角度/偏移放大以便肉眼看得见（图上有标注放大倍数）。
跑法：python tools/throw_paths.py [输出路径]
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
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from game.constants import BALL_D, PHYS_DT, SIDE_SPIN_MAX  # noqa: E402
from game.physics import Ball, World  # noqa: E402

# 弧线（swerve）的唯一成因是杆尾抬高：tilt = sinφ。
# 这里固定用 10°（游戏里的默认"常规"档），SWERVE_ACC 就是按这个角度校准的。
ELEV_DEG = 10.0
TILT = math.sin(math.radians(ELEV_DEG))

W, H = 1180, 566
C_BG = QColor("#101315")
C_TEXT = QColor("#E9ECEF")
C_MUTED = QColor("#98A0A6")
C_ACCENT = QColor("#E8B23A")

CASE = [
    ("右塞", 1.0, QColor("#E06C5A")),
    ("无塞", 0.0, QColor("#B8BEC1")),
    ("左塞", -1.0, QColor("#5AC08A")),
]
EXAG_T = 6.0      # 拨球角放大倍数
EXAG_S = 2.2      # 弧线横向放大倍数


def throw_deg(cut_deg: float, sx: float, speed: float = 900.0) -> float:
    """两球贴合起手，返回目标球相对球心连线的偏差（度）。speed = 撞球瞬间速度。"""
    cut = math.radians(cut_deg)
    obx, oby = 560.0, 350.0
    cue = Ball("cue", obx - BALL_D * math.cos(cut), oby - BALL_D * math.sin(cut),
               is_cue=True)
    ob = Ball("red", obx, oby)
    w = World([cue, ob])
    cue.vx, cue.usx = speed, speed
    cue.wz, cue.tilt = -sx * SIDE_SPIN_MAX, 0.0
    n = 0
    while not ob.speed and n < 400:
        w.step(PHYS_DT)
        n += 1
    if not ob.speed:
        return float("nan")
    return math.degrees(math.atan2(ob.vy, ob.vx)) - cut_deg


def swerve_path(sx: float, dist: float = 1000.0, speed: float = 1100.0):
    cue = Ball("cue", 200.0, 350.0, is_cue=True)
    w = World([cue])
    cue.vx, cue.usx = speed, speed
    # 弧线的受力方向由转轴在出杆那一刻定死，必须走 set_side_spin 这个入口
    cue.set_side_spin(-sx * SIDE_SPIN_MAX, TILT, 1.0, 0.0)
    pts = [(cue.x - 200.0, 0.0)]
    n = 0
    while n < 4000 and cue.x - 200.0 < dist:
        w.step(PHYS_DT)
        n += 1
        pts.append((cue.x - 200.0, cue.y - 350.0))
    return pts


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_shots" / "7_throw_swerve.png"
    app = QApplication([])
    _ = app

    pm = QPixmap(W, H)
    pm.fill(C_BG)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    p.setPen(C_TEXT)
    p.setFont(QFont("Microsoft YaHei UI", 15, QFont.Bold))
    p.drawText(QRectF(24, 14, W - 48, 26), Qt.AlignLeft,
               "侧塞的两个副作用：撞球时带偏目标球，行进中把球走弯")
    p.setPen(C_MUTED)
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(24, 40, W - 48, 20), Qt.AlignLeft,
               "两边的角度都做了放大（标注见下），否则真实量级只有几个像素，看不出来")

    # ---------------- 面板 ① 拨球 ----------------
    ax0, ay0, aw = 34, 78, 540
    p.setPen(QPen(QColor(255, 255, 255, 18), 1.2))
    p.setBrush(QColor(255, 255, 255, 8))
    p.drawRoundedRect(QRectF(ax0, ay0, aw, 402), 10, 10)
    p.setBrush(Qt.NoBrush)

    p.setPen(C_ACCENT)
    p.setFont(QFont("Microsoft YaHei UI", 12, QFont.Bold))
    p.drawText(QRectF(ax0 + 16, ay0 + 12, aw - 32, 22), Qt.AlignLeft,
               "① 拨球 throw —— 两球接触点的摩擦把目标球拖偏")

    ox, oy = ax0 + 118.0, ay0 + 214.0          # 目标球圆心
    cue_c = QPointF(ax0 + 58.0, oy)
    r_ball = 17.0

    # 球心连线（几何方向）
    p.setPen(QPen(QColor(232, 178, 58, 150), 1.4, Qt.DashLine))
    p.drawLine(QPointF(ox, oy), QPointF(ox + 330, oy))
    p.setPen(QColor(150, 130, 80))
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(ox + 176, oy + 6, 130, 18), Qt.AlignLeft, "几何线（球心连线）")

    # 白球 + 目标球
    for c, col in ((cue_c, None), (QPointF(ox, oy), QColor("#C62424"))):
        g = QRadialGradient(QPointF(c.x() - 5, c.y() - 6), r_ball * 1.5)
        if col is None:
            g.setColorAt(0.0, QColor("#FFFFFF"))
            g.setColorAt(1.0, QColor("#B9BDB4"))
        else:
            g.setColorAt(0.0, QColor("#E4553F"))
            g.setColorAt(1.0, col)
        p.setBrush(g)
        p.setPen(QPen(QColor(0, 0, 0, 120), 1.0))
        p.drawEllipse(c, r_ball, r_ball)
    p.setPen(QColor(140, 148, 152))
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(cue_c.x() - 26, oy + r_ball + 6, 60, 16), Qt.AlignCenter, "白球")
    p.drawText(QRectF(ox - 24, oy + r_ball + 6, 60, 16), Qt.AlignCenter, "目标球")

    degs = {}
    for name, sx, col in CASE:
        d = throw_deg(0.0, sx)
        degs[name] = d
        ang = math.radians(d * EXAG_T)
        end = QPointF(ox + math.cos(ang) * 232, oy + math.sin(ang) * 232)
        p.setPen(QPen(col, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(ox + r_ball + 1, oy), end)
        # 箭头
        nx, ny = math.cos(ang), math.sin(ang)
        tipp = QPointF(end.x() + nx * 8, end.y() + ny * 8)
        l = QPointF(tipp.x() - nx * 12 - ny * 6, tipp.y() - ny * 12 + nx * 6)
        r = QPointF(tipp.x() - nx * 12 + ny * 6, tipp.y() - ny * 12 - nx * 6)
        p.setBrush(col)
        p.setPen(Qt.NoPen)
        p.drawPolygon([tipp, l, r])
        p.setPen(col.lighter(115))
        p.setFont(QFont("Microsoft YaHei UI", 10, QFont.Bold))
        ly = end.y() - 10 if sx else end.y() - 32   # 无塞那条压着几何线，标签抬高
        p.drawText(QRectF(end.x() + 12, ly, 118, 20),
                   Qt.AlignLeft | Qt.AlignVCenter, f"{name} {d:+.1f}°")

    p.setPen(C_MUTED)
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(ax0 + 16, ay0 + 336, aw - 32, 66), Qt.TextWordWrap,
               f"正面对心、撞球速度 900px/s 时满塞可带偏 {abs(degs['右塞']):.1f}°；"
               f"30° 切球即使不加塞也会被带薄 {abs(throw_deg(30.0, 0.0)):.1f}°"
               "（cut-induced throw）。箭头角度已放大 6 倍。")

    # ---------------- 面板 ② 弧线 ----------------
    bx0, by0, bw = 606, ay0, 540
    p.setPen(QPen(QColor(255, 255, 255, 18), 1.2))
    p.setBrush(QColor(255, 255, 255, 8))
    p.drawRoundedRect(QRectF(bx0, by0, bw, 402), 10, 10)
    p.setBrush(Qt.NoBrush)

    p.setPen(C_ACCENT)
    p.setFont(QFont("Microsoft YaHei UI", 12, QFont.Bold))
    p.drawText(QRectF(bx0 + 16, by0 + 12, bw - 32, 22), Qt.AlignLeft,
               "② 弧线 swerve —— 转轴歪了，台呢把球一直往塞侧推")

    sx0, sy0 = bx0 + 40.0, by0 + 150.0
    scale_x, scale_y = 0.42, EXAG_S
    # 基准直线
    p.setPen(QPen(QColor(232, 178, 58, 110), 1.2, Qt.DashLine))
    p.drawLine(QPointF(sx0, sy0), QPointF(sx0 + 1000 * scale_x, sy0))

    for name, sx, col in CASE:
        pts = swerve_path(sx)
        path = QPainterPath()
        for i, (dx, dy) in enumerate(pts):
            pt = QPointF(sx0 + dx * scale_x, sy0 + dy * scale_y)
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        p.setPen(QPen(col, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        last = pts[-1]
        ex, ey = sx0 + last[0] * scale_x, sy0 + last[1] * scale_y
        p.setBrush(col)
        p.setPen(QPen(QColor(0, 0, 0, 130), 1.0))
        p.drawEllipse(QPointF(ex, ey), 5.0, 5.0)
        p.setPen(col.lighter(115))
        p.setFont(QFont("Microsoft YaHei UI", 10, QFont.Bold))
        ly = ey + 8 if sx > 0 else (ey - 22 if sx < 0 else ey + 8)
        p.drawText(QRectF(ex - 96, ly, 92, 18), Qt.AlignRight, f"{name} {last[1]:+.0f}px")

    p.setPen(QColor(140, 148, 152))
    p.setFont(QFont("Microsoft YaHei UI", 9))
    p.drawText(QRectF(sx0 + 4, sy0 + 96, 240, 16), Qt.AlignLeft, "走 1000px（约半张球台）")
    p.setPen(C_MUTED)
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(bx0 + 16, by0 + 336, bw - 32, 66), Qt.TextWordWrap,
               f"满塞走完半台会偏出 {abs(swerve_path(1.0)[-1][1]):.0f}px"
               "（约两个球），慢球弯得更多、快球更直。横向偏移已放大 3 倍。")

    p.setPen(QColor(120, 128, 132))
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(0, H - 34, W, 24), Qt.AlignCenter,
               "两者方向相反：右塞把目标球带向左边，却让白球自己往右弯——"
               "所以「瞄得准」和「打得进」在带塞时是两件事")
    p.end()
    out.parent.mkdir(exist_ok=True)
    pm.save(str(out))
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

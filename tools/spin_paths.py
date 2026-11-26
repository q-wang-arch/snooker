"""杆法效果对比图：同一力度下，不同击球点让白球撞完后走多远。

横轴 = 白球撞完后相对"接触点"的位移：0 就是定住不动，右边是跟杆，左边是缩杆。
跑法：python tools/spin_paths.py [输出路径]
"""

from __future__ import annotations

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
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from game.constants import BALL_D  # noqa: E402
from game.core import Game  # noqa: E402
from game.physics import Ball, World  # noqa: E402
from game.rules import Rules  # noqa: E402

W, H = 1000, 476
LABEL_W = 210
PLOT_X0 = LABEL_W
PLOT_X1 = W - 96
V_MIN, V_MAX = -220.0, 560.0          # 横轴范围（相对位移 px）

C_BG = QColor("#101315")
C_TEXT = QColor("#E9ECEF")
C_MUTED = QColor("#98A0A6")
C_GRID = QColor(255, 255, 255, 22)
C_ACCENT = QColor("#E8B23A")


def simulate(power: float, sy: float, dist: float):
    cue = Ball("cue", 400.0, 350.0, is_cue=True)
    red = Ball("red", 400.0 + dist, 350.0)
    w = World([cue, red])
    g = Game.__new__(Game)
    g.world, g.on_event, g.state = w, None, "charge"
    g.power, g.spin_x, g.spin_y, g.aim, g.shots = power, 0.0, sy, 0.0, 0
    g.rules = Rules(w)
    g.release()
    n = 0
    while w.moving and n < 4000:
        w.step(1 / 400)
        n += 1
    return cue.x - (400.0 + dist - BALL_D)


def xmap(v: float) -> float:
    return PLOT_X0 + (v - V_MIN) / (V_MAX - V_MIN) * (PLOT_X1 - PLOT_X0)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_shots" / "6_spin_compare.png"
    app = QApplication([])
    _ = app

    groups = [
        (240.0, "近距离（白球距目标球 240px）"),
        (460.0, "远距离（白球距目标球 460px）"),
    ]
    cases = [(-1.0, "低杆", QColor("#D9534F")), (0.0, "中杆", QColor("#B8BEC1")),
             (1.0, "高杆", QColor("#5AC08A"))]

    pm = QPixmap(W, H)
    pm.fill(C_BG)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    p.setPen(C_TEXT)
    p.setFont(QFont("Microsoft YaHei UI", 15, QFont.Bold))
    p.drawText(QRectF(24, 14, W - 48, 26), Qt.AlignLeft, "杆法对比：击球点决定球撞完之后往哪走")
    p.setPen(C_MUTED)
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(
        QRectF(24, 40, W - 48, 20),
        Qt.AlignLeft,
        "力度固定 50%，正面对心撞击。横轴 0 = 撞完定住，正值跟杆，负值缩杆",
    )

    # 竖向刻度
    p.setFont(QFont("Microsoft YaHei UI", 9))
    for v in (-200, -100, 0, 100, 200, 300, 400, 500):
        x = xmap(float(v))
        p.setPen(QPen(C_GRID, 1.0))
        p.drawLine(QPointF(x, 76), QPointF(x, H - 66))
        p.setPen(QColor(110, 118, 122))
        p.drawText(QRectF(x - 34, H - 60, 68, 18), Qt.AlignCenter, f"{v:+d}" if v else "0")

    # 0 线（接触点）
    x0 = xmap(0.0)
    p.setPen(QPen(QColor(232, 178, 58, 90), 1.4, Qt.DashLine))
    p.drawLine(QPointF(x0, 70), QPointF(x0, H - 68))

    y = 96.0
    for dist, gtitle in groups:
        p.setPen(C_ACCENT)
        p.setFont(QFont("Microsoft YaHei UI", 11, QFont.Bold))
        p.drawText(QRectF(24, y, W - 48, 20), Qt.AlignLeft, gtitle)
        y += 28

        for sy, name, col in cases:
            rel = simulate(0.5, sy, dist)
            bar_h = 24.0
            p.setPen(C_TEXT if sy else C_MUTED)
            p.setFont(QFont("Microsoft YaHei UI", 12, QFont.Bold if sy else QFont.Normal))
            p.drawText(QRectF(28, y - 2, LABEL_W - 40, bar_h + 4),
                       Qt.AlignLeft | Qt.AlignVCenter, name)

            xa, xb = x0, xmap(rel)
            left, right = min(xa, xb), max(xa, xb)
            grad = QLinearGradient(left, 0, right if right > left + 1 else left + 1, 0)
            grad.setColorAt(0.0, col.darker(120))
            grad.setColorAt(1.0, col)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(left, y, max(2.0, right - left), bar_h), 5, 5)

            # 末端小球 + 数值
            grad2 = QRadialGradient(QPointF(xb - 2, y + bar_h / 2 - 3), 11)
            grad2.setColorAt(0.0, QColor("#FFFFFF"))
            grad2.setColorAt(1.0, QColor("#C3C9C7"))
            p.setBrush(grad2)
            p.drawEllipse(QPointF(xb, y + bar_h / 2), 7.5, 7.5)

            p.setPen(col.lighter(125))
            p.setFont(QFont("Microsoft YaHei UI", 10, QFont.Bold))
            tx = xb + 14 if rel >= 0 else xb - 74
            p.drawText(QRectF(tx, y + 1, 60, bar_h), Qt.AlignVCenter | Qt.AlignLeft,
                       f"{rel:+.0f}px")
            y += bar_h + 12
        y += 16

    p.setPen(QColor(120, 128, 132))
    p.setFont(QFont("Microsoft YaHei UI", 10))
    p.drawText(QRectF(0, H - 26, W, 22), Qt.AlignCenter,
               "远台杆法会被摩擦消耗掉——这也是真实台球里「长台不敢下塞」的原因")
    p.end()
    out.parent.mkdir(exist_ok=True)
    pm.save(str(out))
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

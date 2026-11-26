"""渲染层：QPainter 绘制。换渲染库只需重写本文件。

做法要点：
  · 台面（木框/台呢/库边/袋口/标记线）只画一次，缓存成 QPixmap，每帧一次 blit；
  · 每颗球按颜色预渲染成带高光的球体贴图，画两遍——先全部阴影，再全部球，
    避免聚在一起的球互相把阴影盖在别人身上；
  · 所有尺寸以「设计坐标」书写（1568×972），实际绘制时乘 layout_scale，
    贴图按 layout_scale×devicePixelRatio 出图，所以 125%/150% 缩放下依然锐利。
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)

from .constants import (
    BALL_COLORS,
    BALL_D,
    BALL_R,
    BALL_LABELS,
    B_D_MM,
    B_R_LIMIT,
    CORNER_POCKET,
    CUSHIONS,
    D_R,
    ELEV_STEPS,
    GAP_CORNER,
    GAP_MIDDLE,
    JAWS,
    PW,
    PH,
    POCKETS,
    POT_FX_TIME,
    SCORE_H,
    SEQUENCE,
    SPIN_CX,
    SPIN_CY,
    SPIN_R,
    TABLE_OX,
    TABLE_OY,
    WIN_H,
    WIN_W,
    BAULK_X,
    SPOTS,
    spin_axes,
    squirt_rad,
)
from .physics import dir_rot
from .settings import ARROW_LEN_BASE_PX
from . import settings_ui as sui

# ---------------- 配色 ----------------
C_BG = QColor("#141517")
C_WOOD = QColor("#6A4128")
C_WOOD_HI = QColor("#8A5A38")
C_WOOD_LO = QColor("#43270F")
C_CLOTH = QColor("#0D6740")
C_CLOTH_HI = QColor("#128452")
C_CUSHION = QColor("#0B5F3A")
C_PANEL = QColor("#1C1E21")
C_PANEL_HI = QColor("#26292D")
C_TEXT = QColor("#E9ECEF")
C_MUTED = QColor("#98A0A6")
C_ACCENT = QColor("#E8B23A")
C_LINE = QColor(226, 240, 232, 60)
C_POCKET = QColor("#0A0A0B")
# 袋口铜板（真球台角袋/中袋镶的那圈黄铜）
C_BRASS_HI = QColor("#D9C6A0")
C_BRASS = QColor("#B79B71")
C_BRASS_LO = QColor("#7C6340")

CUSHION_W = 20.0      # 库边（在台面外侧）
CUSHION_DEPTH = 60.0  # 木框剩余宽度
RAIL_INNER = 28.0     # 木框开口（从正上方能看见的袋喉）离台边线的距离
PLATE_W = 5.6         # 袋口铜板的宽度（从洞口往外量）
POCKET_MOUTH_DIP = 2.0  # 中袋袋口在库边线上往台面里剪的深度

# 顶部面板里的几块区域（设计坐标）
BOX_W, BOX_H = 300.0, 66.0
BOX_Y = 14.0
ELEV_X, ELEV_W = 412.0, 196.0
ELEV_Y, ELEV_H = 14.0, 64.0
# 中间状态块不放在窗口正中，而是放在"抬杆条右缘 → 右侧比分框左缘"这段空档的正中，
# 否则左边挤了三个控件、右边空一大块，整条面板看着是歪的。
INFO_CX = (ELEV_X + ELEV_W + (WIN_W - 22.0 - BOX_W)) / 2.0


def _shade(c: QColor, f: float) -> QColor:
    """f>0 提亮，f<0 压暗。"""
    if f >= 0:
        return QColor(
            int(c.red() + (255 - c.red()) * f),
            int(c.green() + (255 - c.green()) * f),
            int(c.blue() + (255 - c.blue()) * f),
        )
    k = 1.0 + f
    return QColor(int(c.red() * k), int(c.green() * k), int(c.blue() * k))


class Renderer:
    def __init__(self, layout_scale: float, dpr: float = 1.0):
        self.s = layout_scale
        self.dpr = max(1.0, dpr)
        self._table: QPixmap | None = None
        self._balls: dict[str, QPixmap] = {}
        self._shadow: QPixmap | None = None
        self._cloth_tex: QPixmap | None = None
        self._fonts: dict[tuple[int, bool], QFont] = {}

    # ---------------- 基础工具 ----------------
    def px(self, v: float) -> float:
        return v * self.s

    def _pixmap(self, w: float, h: float) -> QPixmap:
        """按 设计尺寸×缩放×DPR 出像素，再把 DPR 标回去，
        这样贴图的「逻辑尺寸」就等于设计尺寸，可以和其他图元混着写坐标。"""
        k = self.s * self.dpr
        pm = QPixmap(max(1, round(w * k)), max(1, round(h * k)))
        pm.setDevicePixelRatio(k)
        pm.fill(Qt.transparent)
        return pm

    def _painter(self, pm: QPixmap) -> QPainter:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        return p

    def font(self, size: int, bold: bool = False) -> QFont:
        key = (size, bold)
        f = self._fonts.get(key)
        if f is None:
            f = QFont("Microsoft YaHei UI")
            f.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"])
            f.setPixelSize(max(9, int(size)))
            f.setBold(bold)
            self._fonts[key] = f
        return f

    # ---------------- 静态台面 ----------------
    def build_table(self) -> None:
        pm = self._pixmap(WIN_W, WIN_H)
        p = self._painter(pm)
        p.fillRect(QRectF(0, 0, WIN_W, WIN_H), C_BG)

        # 木框
        frame = QRectF(
            TABLE_OX - CUSHION_DEPTH - CUSHION_W,
            TABLE_OY - CUSHION_DEPTH - CUSHION_W,
            PW + (CUSHION_DEPTH + CUSHION_W) * 2,
            PH + (CUSHION_DEPTH + CUSHION_W) * 2,
        )
        wood = QLinearGradient(frame.topLeft(), frame.bottomLeft())
        wood.setColorAt(0.0, C_WOOD_HI)
        wood.setColorAt(0.45, C_WOOD)
        wood.setColorAt(1.0, C_WOOD_LO)
        p.setPen(Qt.NoPen)
        p.setBrush(wood)
        p.drawRoundedRect(frame, 10, 10)

        # 木框内斜面：一圈亮一圈暗，假装有厚度
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 90), 2))
        p.drawRoundedRect(frame.adjusted(1.5, 1.5, -1.5, -1.5), 9, 9)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawRoundedRect(frame.adjusted(3, 3, -3, -3), 8, 8)

        # 木框纹理：几条淡淡的横向木纹，避免大片纯色
        rnd = random.Random(3)
        p.save()
        p.setClipRect(frame)
        for _ in range(80):
            gy = frame.top() + rnd.random() * frame.height()
            p.setPen(QPen(QColor(0, 0, 0, rnd.randint(5, 15)), rnd.uniform(0.8, 2.4)))
            p.drawLine(QPointF(frame.left(), gy), QPointF(frame.right(), gy))
        p.restore()
        p.setPen(Qt.NoPen)

        # 袋底：先铺在木框/库边上，等一下台呢按袋口缺口切出来，只露该露的部分
        self._draw_pockets(p)

        # 库边（在台面外沿，紧贴台呢）。不再往袋口里多画几像素——
        # 袋口两侧的缺口本来就是袋口，木框被洞口盖住了，不需要补。
        for (x1, y1), (x2, y2) in CUSHIONS:
            if y1 == y2:  # 上下库
                top = y1 == 0
                y0 = -CUSHION_W if top else PH
                rect = QRectF(
                    TABLE_OX + min(x1, x2), TABLE_OY + y0, abs(x2 - x1), CUSHION_W
                )
                g = QLinearGradient(
                    QPointF(0, rect.bottom()), QPointF(0, rect.top())
                )
            else:  # 左右库
                left = x1 == 0
                x0 = -CUSHION_W if left else PW
                rect = QRectF(
                    TABLE_OX + x0, TABLE_OY + min(y1, y2), CUSHION_W, abs(y2 - y1)
                )
                g = QLinearGradient(
                    QPointF(rect.right() if left else rect.left(), 0),
                    QPointF(rect.left() if left else rect.right(), 0),
                )
            # 靠近台呢的一侧亮，靠近木框的一侧暗
            g.setColorAt(0.0, _shade(C_CUSHION, 0.08))
            g.setColorAt(1.0, _shade(C_CUSHION, -0.22))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            # 圆角大一点：库边在袋口那头是收圆的"袋角"，不是齐头切一刀
            p.drawRoundedRect(rect, 4.5, 4.5)
            # 库边"鼻子"高光
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(58, 186, 124, 120), 1.2))
            if rect.height() > rect.width():      # 左右库
                px0 = rect.right() if left else rect.left()
                p.drawLine(QPointF(px0, rect.top()), QPointF(px0, rect.bottom()))
            else:                                  # 上下库
                py0 = rect.bottom() if top else rect.top()
                p.drawLine(QPointF(rect.left(), py0), QPointF(rect.right(), py0))

        # 台呢：按袋口缺口切出来的形状（台面不是矩形，袋口那几处是挖掉的）
        curves, wedges = self._mouths()
        bed = self._bed_path(wedges)
        cloth = QRectF(TABLE_OX, TABLE_OY, PW, PH)
        p.save()
        p.setClipPath(bed)
        p.setPen(Qt.NoPen)
        p.setBrush(C_CLOTH)
        p.drawRect(cloth)
        # 台呢明暗：中间微亮、四周压暗，避免大片纯色发平
        vig = QRadialGradient(
            QPointF(TABLE_OX + PW / 2, TABLE_OY + PH / 2), PW * 0.62
        )
        vig.setColorAt(0.0, QColor(255, 255, 255, 14))
        vig.setColorAt(0.62, QColor(255, 255, 255, 0))
        vig.setColorAt(1.0, QColor(0, 0, 0, 78))
        p.setBrush(vig)
        p.drawRect(cloth)

        # 台呢颗粒：低分辨率噪点放大，柔和不抢眼
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        grain = self._cloth_texture()
        p.drawPixmap(
            cloth,
            grain,
            QRectF(0, 0, grain.width(), grain.height()),
        )
        p.restore()

        # 袋口边：只沿开口曲线压一道暗线（台呢的剪边），库边上那条亮线不动
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 96), 1.5))
        for curve in curves:
            p.drawPath(curve)
        p.setPen(Qt.NoPen)

        # 标记线：开球线 + D 区 + 球点
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(C_LINE, 1.4))
        p.drawLine(
            QPointF(TABLE_OX + BAULK_X, TABLE_OY + 0.5),
            QPointF(TABLE_OX + BAULK_X, TABLE_OY + PH - 0.5),
        )
        p.drawArc(
            QRectF(TABLE_OX + BAULK_X - D_R, TABLE_OY + PH / 2 - D_R, D_R * 2, D_R * 2),
            90 * 16,
            180 * 16,
        )
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(226, 240, 232, 120))
        for name, (sx, sy) in SPOTS.items():
            p.drawEllipse(QPointF(TABLE_OX + sx, TABLE_OY + sy), 2.4, 2.4)

        # 顶栏背景（内容每帧再画）
        p.fillRect(QRectF(0, 0, WIN_W, SCORE_H - 8), C_PANEL)
        p.setPen(QPen(QColor(255, 255, 255, 16), 1))
        p.drawLine(QPointF(0, SCORE_H - 8), QPointF(WIN_W, SCORE_H - 8))

        p.end()
        self._table = pm

    # ---------------- 袋口 ----------------
    def _mouths(self) -> tuple[list[QPainterPath], list[QPainterPath]]:
        """每个袋口的开口曲线，以及它围出来的缺口（用来把台呢切开）。

        角袋的开口就是两颗袋角之间的直线——它同时是物理层用的「袋口线」，
        画出来的台呢剪边和判定进袋用的是同一条线；中袋的口子压在库边线上，
        弧顶往台面里压 POCKET_MOUTH_DIP（真台中袋的绒布在口上有一点点弧度）。
        """
        curves: list[QPainterPath] = []
        wedges: list[QPainterPath] = []
        for i, (cx, cy) in enumerate(POCKETS):
            (ax, ay), (bx, by) = JAWS[i]
            a = QPointF(TABLE_OX + ax, TABLE_OY + ay)
            b = QPointF(TABLE_OX + bx, TABLE_OY + by)
            curve = QPainterPath(a)
            if CORNER_POCKET[i]:
                curve.lineTo(b)
                tip = QPointF(TABLE_OX + cx, TABLE_OY + cy)
            else:
                ctrl = QPointF(
                    TABLE_OX + cx, TABLE_OY + cy + POCKET_MOUTH_DIP * 2.0
                )
                curve.quadTo(ctrl, b)
                tip = b
            wedge = QPainterPath(curve)
            wedge.lineTo(tip)
            wedge.closeSubpath()
            curves.append(curve)
            wedges.append(wedge)
        return curves, wedges

    def _bed_path(self, wedges: list[QPainterPath]) -> QPainterPath:
        """台呢的形状 = 台面矩形 − 六个袋口缺口。

        真实球台的台呢是沿着袋口剪开的：角袋在角上剪一个弧形口子，中袋在库边
        上剪一个浅弧。袋口不是"压在台面上的一摊黑"，而是台面上少掉的一块。
        所以这里把台呢本身切成带缺口的路径，洞只从缺口里露出来——几何上就不
        可能出现"黑圆探到台呢上"。
        """
        bed = QPainterPath()
        bed.addRect(QRectF(TABLE_OX, TABLE_OY, PW, PH))
        for wedge in wedges:
            bed = bed.subtracted(wedge)
        return bed

    def _rail_cut(self, grow: float = 0.0) -> QPainterPath:
        """木框开口的内边界：台面矩形往外膨 RAIL_INNER，四角跟着收圆。

        袋洞只在这个形状里可见——这就是"从上方看得到的袋喉"。
        """
        r = RAIL_INNER + grow
        box = QRectF(TABLE_OX - r, TABLE_OY - r, PW + r * 2, PH + r * 2)
        path = QPainterPath()
        path.addRoundedRect(box, r, r)
        return path

    def _pocket_hole(self, i: int, grow: float = 0.0) -> QPainterPath:
        """袋口的洞形：一个正圆，直径正好等于两侧库边的开口。

        这样画有个好处——圆正好穿过两颗袋角，台呢沿袋口线（也就是物理判定用的
        那条线）切过去，露出来的就是半个圆；从正上方看，和真球台"洞口被库边
        啃掉一半"的样子一致。grow < 0 用来画洞里更暗的核心。
        """
        cx, cy = POCKETS[i]
        r = (GAP_CORNER if CORNER_POCKET[i] else GAP_MIDDLE) + grow
        path = QPainterPath()
        path.addEllipse(QPointF(TABLE_OX + cx, TABLE_OY + cy), r, r)
        return path.intersected(self._rail_cut(grow))

    def _draw_pockets(self, p: QPainter) -> None:
        """袋口：铜板 + 黑洞，画在库边和台呢之前。

        真球台的袋口不是直接在木框上钻个洞——角袋/中袋都镶一圈黄铜袋口板（pocket
        plate），铜板比洞口大一圈，压在库边和木框上，库边的端头就顶在铜板边上。
        所以这里画三层：铜环 → 洞里全黑 → 铜环上一道压边。台面和库边随后盖上，
        露出来的只剩"铜板围着的那个洞"，跟俯拍的照片一致。
        """
        p.setPen(Qt.NoPen)
        for i, (cx, cy) in enumerate(POCKETS):
            c = QPointF(TABLE_OX + cx, TABLE_OY + cy)
            r = GAP_CORNER if CORNER_POCKET[i] else GAP_MIDDLE
            hole = self._pocket_hole(i)
            # 铜环：洞里那半圈会被台呢/库边盖掉，留下的是朝向木框的半圈
            ring = QPainterPath()
            ring.addEllipse(c, r + PLATE_W, r + PLATE_W)
            inner = QPainterPath()
            inner.addEllipse(c, r - 0.6, r - 0.6)
            ring = ring.subtracted(inner).intersected(self._rail_cut(PLATE_W))
            # 铜板受光：上方亮、下方暗，中间偏亮一点点反光
            brass = QLinearGradient(
                QPointF(c.x(), c.y() - r - PLATE_W),
                QPointF(c.x(), c.y() + r + PLATE_W),
            )
            brass.setColorAt(0.00, C_BRASS_HI)
            brass.setColorAt(0.42, C_BRASS)
            brass.setColorAt(1.00, C_BRASS_LO)
            p.setBrush(brass)
            p.drawPath(ring)
            # 铜板外沿压一道暗线（铜板是凸起的，外沿落影）
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(46, 32, 16, 150), 1.2))
            p.drawPath(ring)
            # 洞外一圈软影：铜板围着的洞，沿口有一圈黑
            for w, a in ((6.0, 20), (3.4, 28)):
                p.setPen(QPen(QColor(0, 0, 0, a), w))
                p.drawPath(hole)
            p.setPen(Qt.NoPen)
            # 洞里就是黑的：正上方看一个洞，看不到什么"袋壁受光"，画亮带反而像球面反光
            p.setBrush(QColor(4, 5, 7))
            p.drawPath(hole)
        p.setPen(Qt.NoPen)

    # ---------------- 球的贴图 ----------------
    def _ball_pixmap(self, name: str) -> QPixmap:
        pm = self._balls.get(name)
        if pm is not None:
            return pm
        base = QColor(*BALL_COLORS[name])
        d = BALL_D + 2
        pm = self._pixmap(d, d)
        p = self._painter(pm)
        r = d / 2
        c = QPointF(r, r)

        grad = QRadialGradient(QPointF(r * 0.62, r * 0.56), r * 1.55)
        grad.setColorAt(0.0, _shade(base, 0.62))
        grad.setColorAt(0.42, base)
        grad.setColorAt(1.0, _shade(base, -0.52))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(c, r - 0.4, r - 0.4)

        # 主高光
        p.setBrush(QColor(255, 255, 255, 200))
        p.drawEllipse(QPointF(r * 0.63, r * 0.57), r * 0.2, r * 0.16)
        # 底部反光
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawEllipse(QPointF(r * 1.16, r * 1.22), r * 0.34, r * 0.2)
        # 轮廓，让白球也能从台呢上分出来
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 55), 0.9))
        p.drawEllipse(c, r - 0.4, r - 0.4)
        p.end()
        self._balls[name] = pm
        return pm

    def _cloth_texture(self) -> QPixmap:
        """台呢绒面颗粒。用低分辨率噪点放大，比逐像素铺满快得多。"""
        if self._cloth_tex is None:
            w, h = 700, 350
            tex = QPixmap(w, h)
            tex.fill(Qt.transparent)
            p = QPainter(tex)
            rnd = random.Random(11)
            for _ in range(w * h // 7):
                light = rnd.random() < 0.5
                a = rnd.choice((4, 6, 8, 10))
                p.setPen(QColor(255, 255, 255, a) if light else QColor(0, 0, 0, a))
                p.drawPoint(rnd.randrange(w), rnd.randrange(h))
            p.end()
            self._cloth_tex = tex
        return self._cloth_tex

    def _shadow_pixmap(self) -> QPixmap:
        if self._shadow is None:
            d = BALL_D + 6
            pm = self._pixmap(d, d * 0.8)
            p = self._painter(pm)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 78))
            p.drawEllipse(QPointF(d / 2, d * 0.4), BALL_R * 0.98, BALL_R * 0.66)
            p.end()
            self._shadow = pm
        return self._shadow

    # ---------------- 每帧 ----------------
    def draw(self, painter: QPainter, game) -> None:
        if self._table is None:
            self.build_table()
        painter.save()
        painter.scale(self.s, self.s)  # 之后一律用设计坐标
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.drawPixmap(QPointF(0, 0), self._table)

        self._draw_scoreboard(painter, game)
        self._draw_elev_control(painter, game)
        self._draw_spin_control(painter, game)
        self._draw_aim(painter, game)
        self._draw_balls(painter, game)
        self._draw_ai_hint(painter, game)
        self._draw_hint(painter, game)
        if game.state == "over":
            self._draw_gameover(painter, game)
        if getattr(game, "settings_open", False):
            self._draw_settings(painter, game)
        painter.restore()

    # -- 球 --
    def _ball_pos(self, b) -> QPointF:
        return QPointF(TABLE_OX + b.x, TABLE_OY + b.y)

    def _draw_balls(self, painter: QPainter, game) -> None:
        shadow = self._shadow_pixmap()
        alive = [b for b in game.world.balls if b.alive]
        painter.setPen(Qt.NoPen)
        for b in alive:
            c = self._ball_pos(b)
            painter.drawPixmap(
                QPointF(c.x() - BALL_R - 3 + 2.0, c.y() - BALL_R - 3 + 3.2), shadow
            )
        for b in alive:
            pm = self._ball_pixmap(b.name)
            c = self._ball_pos(b)
            painter.drawPixmap(QPointF(c.x() - BALL_R - 1, c.y() - BALL_R - 1), pm)

        # 落袋动画：判定进袋时球心还在台面里侧几像素，这里补一段"被袋口吸进去"
        # 的位移 + 缩小 + 淡出，球就不会在台呢上凭空消失
        for name, x0, y0, pi, t in getattr(game, "pot_fx", ()):
            k = min(1.0, t / POT_FX_TIME)
            e = k * k
            px, py = POCKETS[pi]
            cx = TABLE_OX + x0 + (px - x0) * e
            cy = TABLE_OY + y0 + (py - y0) * e
            r = BALL_R * (1.0 - 0.55 * e)
            pm = self._ball_pixmap(name)
            painter.setOpacity(1.0 - 0.85 * k)
            painter.drawPixmap(
                QRectF(cx - r, cy - r, r * 2, r * 2),
                pm,
                QRectF(0, 0, pm.width(), pm.height()),
            )
        painter.setOpacity(1.0)

        # 摆球状态：D 区高亮 + 跟着鼠标的幽灵球
        if game.state == "place":
            zone = QPainterPath()
            zone.moveTo(TABLE_OX + BAULK_X, TABLE_OY + PH / 2 - D_R)
            zone.arcTo(
                QRectF(
                    TABLE_OX + BAULK_X - D_R,
                    TABLE_OY + PH / 2 - D_R,
                    D_R * 2,
                    D_R * 2,
                ),
                90,
                180,
            )
            zone.closeSubpath()
            painter.setBrush(QColor(255, 255, 255, 24))
            painter.setPen(QPen(QColor(255, 255, 255, 110), 1.3, Qt.DashLine))
            painter.drawPath(zone)

            gx, gy = game.pointer
            p = QPainterPath()
            p.addEllipse(QPointF(TABLE_OX + gx, TABLE_OY + gy), BALL_R, BALL_R)
            painter.setBrush(QColor(255, 255, 255, 70))
            painter.setPen(Qt.NoPen)
            painter.drawPath(p)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 190), 1.3, Qt.DashLine))
            painter.drawPath(p)
            painter.setPen(Qt.NoPen)

    # -- 瞄准 --
    def _draw_aim(self, painter: QPainter, game) -> None:
        if game.state not in ("aim", "charge"):
            return
        cue = game.world.cue
        if not cue.alive:
            return
        # 设置的读取一律走 getattr：无头测试里有绕开 __init__ 造的 Game
        st = getattr(game, "settings", None)
        show_line = True if st is None else st.aim_line
        show_arrow = True if st is None else st.target_arrow
        show_cue_path = True if st is None else getattr(st, "cue_path", True)
        # 箭头长度只影响"画多长"，不影响目标球真实受力，所以放大到 2 倍也不会骗人
        arrow_len = (ARROW_LEN_BASE_PX if st is None else st.arrow_len_px())

        # 画的是白球**真实**出射方向（含 squirt 偏出），不是杆轴方向——
        # 带塞时这两者差 3°，画杆轴会让玩家每一杆都系统性打偏。
        dx, dy = game.travel_dir()
        hit_ball, point, _ = game.world.raycast(cue.x, cue.y, dx, dy)
        c = self._ball_pos(cue)
        start = QPointF(c.x() + dx * BALL_R, c.y() + dy * BALL_R)
        contact = (None if point is None
                   else QPointF(TABLE_OX + point[0], TABLE_OY + point[1]))

        # 瞄准线一律画到"第一颗球或库边"为止：它的用处就是告诉你白球会撞哪，
        # 截断在半路只剩装饰性，玩家真要短宁可关掉（设置里只剩开关）。
        if show_line and contact is not None:
            pen = QPen(QColor(255, 255, 255, 165), 1.5, Qt.DashLine)
            pen.setDashPattern([7, 6])
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawLine(start, contact)

            # 幽灵球（白球撞上去时的位置）
            ghost = QRectF(
                contact.x() - BALL_R, contact.y() - BALL_R, BALL_R * 2, BALL_R * 2
            )
            painter.setPen(QPen(QColor(255, 255, 255, 110), 1.2, Qt.DashLine))
            painter.drawEllipse(ghost)

        # 目标球受力方向（含拨球带来的偏角，否则箭头会骗人）
        if show_arrow and hit_ball is not None and contact is not None:
            ox = TABLE_OX + hit_ball.x - contact.x()
            oy = TABLE_OY + hit_ball.y - contact.y()
            ln = math.hypot(ox, oy) or 1.0
            ox, oy = ox / ln, oy / ln
            th = game.throw_offset(hit_ball)
            if th:
                ca, sa = math.cos(th), math.sin(th)
                ox, oy = ox * ca - oy * sa, ox * sa + oy * ca
            tip = QPointF(
                TABLE_OX + hit_ball.x + ox * arrow_len,
                TABLE_OY + hit_ball.y + oy * arrow_len,
            )
            base = QPointF(
                TABLE_OX + hit_ball.x + ox * BALL_R, TABLE_OY + hit_ball.y + oy * BALL_R
            )
            col = QColor(*BALL_COLORS[hit_ball.name])
            col.setAlpha(210)
            painter.setPen(QPen(col, 2.0))
            painter.drawLine(base, tip)
            self._arrow_head(painter, tip, ox, oy, col)

        # 母球撞球后的路线（青色虚线，与白色瞄准线区分开）
        if show_cue_path and hit_ball is not None and contact is not None:
            self._draw_cue_path(painter, game)

        if game.state == "charge":
            self._draw_stick(painter, game, dx, dy)

    def _draw_cue_path(self, painter: QPainter, game) -> None:
        """母球撞球后的预测路线。

        点列由 `Game.cue_path()` 算（撞后速度与真实碰撞同一套冲量公式，
        之后按台呢摩擦推演），这里只负责画。线到"撞上别的球/库边"就断，
        所以末端那个箭头是**真会走到的地方**，不是随手截的长度。
        """
        path = getattr(game, "cue_path", None)
        pts = path() if path else []
        if len(pts) < 2:
            return
        poly = QPolygonF([QPointF(TABLE_OX + x, TABLE_OY + y) for x, y in pts])
        col = QColor(126, 211, 255, 200)
        # 起点点一个小圆：关掉瞄准线时幽灵球也没了，路线从半空开始会像画错了
        painter.setPen(Qt.NoPen)
        painter.setBrush(col)
        painter.drawEllipse(poly[0], 3.0, 3.0)
        painter.setBrush(Qt.NoBrush)
        pen = QPen(col, 1.6, Qt.DashLine)
        pen.setDashPattern([4, 5])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(poly)

        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        ln = math.hypot(x1 - x0, y1 - y0) or 1.0
        self._arrow_head(painter, QPointF(TABLE_OX + x1, TABLE_OY + y1),
                         (x1 - x0) / ln, (y1 - y0) / ln, QColor(126, 211, 255, 215))

    def _arrow_head(self, painter: QPainter, tip: QPointF, dx: float, dy: float, col: QColor) -> None:
        size = 9.0
        left = QPointF(
            tip.x() - dx * size - dy * size * 0.55,
            tip.y() - dy * size + dx * size * 0.55,
        )
        right = QPointF(
            tip.x() - dx * size + dy * size * 0.55,
            tip.y() - dy * size - dx * size * 0.55,
        )
        painter.setBrush(col)
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([tip, left, right]))

    def _draw_stick(self, painter: QPainter, game, dx: float, dy: float) -> None:
        cue = game.world.cue
        c = self._ball_pos(cue)
        # 后拉距离随力度变化，但别拉太远，否则看着像脱手
        back = BALL_R + 6 + 34 * game.power
        near = QPointF(c.x() - dx * back, c.y() - dy * back)
        length = 205.0
        far = QPointF(near.x() - dx * length, near.y() - dy * length)
        nx, ny = -dy, dx
        w1, w2 = 2.2, 6.0  # 皮头端细、杆尾粗（≈12mm → 29mm，接近真杆）

        # 只在台呢范围内画，避免球杆跑到木框上变成一条怪线
        painter.save()
        painter.setClipRect(QRectF(TABLE_OX, TABLE_OY, PW, PH))

        body = QPolygonF([
            QPointF(near.x() + nx * w1, near.y() + ny * w1),
            QPointF(near.x() - nx * w1, near.y() - ny * w1),
            QPointF(far.x() - nx * w2, far.y() - ny * w2),
            QPointF(far.x() + nx * w2, far.y() + ny * w2),
        ])
        grad = QLinearGradient(near, far)
        grad.setColorAt(0.0, QColor("#DCC08A"))
        grad.setColorAt(0.12, QColor("#C49A5C"))
        grad.setColorAt(0.45, QColor("#9A642F"))
        grad.setColorAt(1.0, QColor("#4A2C15"))
        painter.setPen(QPen(QColor(0, 0, 0, 80), 0.9))
        painter.setBrush(grad)
        painter.drawPolygon(body)

        def band(offset: float, width: float, color: str) -> None:
            a = QPointF(near.x() - dx * offset, near.y() - dy * offset)
            b = QPointF(
                near.x() - dx * (offset + width), near.y() - dy * (offset + width)
            )
            painter.setBrush(QColor(color))
            painter.setPen(Qt.NoPen)
            painter.drawPolygon(QPolygonF([
                QPointF(a.x() + nx * w1, a.y() + ny * w1),
                QPointF(a.x() - nx * w1, a.y() - ny * w1),
                QPointF(b.x() - nx * w1, b.y() - ny * w1),
                QPointF(b.x() + nx * w1, b.y() + ny * w1),
            ]))

        band(0.0, 4.5, "#2E3944")     # 皮头
        band(4.5, 5.5, "#F2EFE6")     # 先角（白色套管）
        painter.restore()

    # -- 记分板 --
    def _draw_scoreboard(self, painter: QPainter, game) -> None:
        r = game.rules
        m = game.match
        for i in (0, 1):
            x = 22.0 if i == 0 else WIN_W - 22.0 - BOX_W
            y = BOX_Y
            rect = QRectF(x, y, BOX_W, BOX_H)
            active = (r.turn == i) and not r.over
            painter.setBrush(QColor("#2B3035") if active else C_PANEL_HI)
            painter.setPen(
                QPen(C_ACCENT, 1.8) if active else QPen(QColor(255, 255, 255, 14), 1)
            )
            painter.drawRoundedRect(rect, 9, 9)

            painter.setPen(C_TEXT if active else C_MUTED)
            painter.setFont(self.font(15, True))
            painter.drawText(
                QRectF(x + 16, y + 4, 150, 20),
                Qt.AlignLeft | Qt.AlignVCenter,
                f"玩家 {i + 1}",
            )
            # AI 接管的角标
            if i == 1 and getattr(game, "ai_mode", False):
                pill = QRectF(x + 92, y + 5, 34, 18)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(90, 192, 138, 210))
                painter.drawRoundedRect(pill, 9, 9)
                painter.setPen(QColor("#0E2A1E"))
                painter.setFont(self.font(9, True))
                painter.drawText(pill, Qt.AlignCenter, "AI")

            # 单杆（本杆连续得分）与全场最高单杆
            painter.setFont(self.font(11))
            painter.setPen(C_MUTED)
            painter.drawText(
                QRectF(x + 16, y + 24, 200, 16),
                Qt.AlignLeft | Qt.AlignVCenter,
                f"单杆 {r.breaks[i]}　最高 {m.high_breaks[i]}",
            )

            # 局分：赢一局亮一颗
            for k in range(m.frames_needed):
                dx = x + BOX_W - 20 - k * 13
                dy = y + BOX_H - 12
                won = k < m.frames_won[i]
                painter.setPen(Qt.NoPen)
                painter.setBrush(C_ACCENT if won else QColor(255, 255, 255, 34))
                painter.drawEllipse(QPointF(dx, dy), 4.2, 4.2)
            painter.setFont(self.font(9))
            painter.setPen(QColor(255, 255, 255, 85))
            painter.drawText(
                QRectF(x + BOX_W - 24 - m.frames_needed * 13 - 34, y + BOX_H - 20, 36, 14),
                Qt.AlignRight | Qt.AlignVCenter,
                "局分",
            )

            painter.setFont(self.font(28, True))
            painter.setPen(C_TEXT if active else QColor("#C7CDD2"))
            painter.drawText(
                QRectF(x + BOX_W - 122, y + 2, 106, 44),
                Qt.AlignRight | Qt.AlignVCenter,
                str(r.scores[i]),
            )

        # 中间信息（圆盘和抬杆条右侧那块）
        cx = INFO_CX
        target = r.target()
        color = QColor(*BALL_COLORS[target]) if target != "any_color" else C_ACCENT
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(cx - 86, 25), 7, 7)
        painter.setPen(C_TEXT)
        painter.setFont(self.font(14, True))
        painter.drawText(
            QRectF(cx - 72, 13, 170, 22),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"目标：{r.target_label()}",
        )

        painter.setFont(self.font(11))
        painter.setPen(C_MUTED)
        painter.drawText(
            QRectF(cx - 136, 36, 272, 15), Qt.AlignCenter,
            f"红球 {r.reds_left()} 颗　剩余 {r.points_remaining()} 分",
        )

        # 力度条
        bar_w, bar_h = 232.0, 8.0
        bx, by = cx - bar_w / 2, 55.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 22))
        painter.drawRoundedRect(QRectF(bx, by, bar_w, bar_h), bar_h / 2, bar_h / 2)
        if game.power > 0.01:
            grad = QLinearGradient(bx, 0, bx + bar_w, 0)
            grad.setColorAt(0.0, QColor("#3FB27F"))
            grad.setColorAt(0.55, QColor("#E8B23A"))
            grad.setColorAt(1.0, QColor("#D9534F"))
            painter.setBrush(grad)
            painter.drawRoundedRect(
                QRectF(bx, by, bar_w * game.power, bar_h), bar_h / 2, bar_h / 2
            )

        # 力度上限：在条上刻一道白线。设了 60% 之后蓄力条涨到那儿就顶住，
        # 不给这道线的话玩家会以为"鼠标坏了，怎么按都不满"。
        cap = game.power_cap() if hasattr(game, "power_cap") else 1.0
        if cap < 0.999:
            cx_cap = bx + bar_w * cap
            painter.setPen(QPen(QColor(255, 255, 255, 150), 1.6))
            painter.drawLine(QPointF(cx_cap, by - 2.5), QPointF(cx_cap, by + bar_h + 2.5))
            painter.setPen(Qt.NoPen)

        # 赛制 / 局分
        painter.setFont(self.font(10))
        painter.setPen(QColor(255, 255, 255, 115))
        painter.drawText(
            QRectF(cx - 150, 72, 300, 16), Qt.AlignCenter,
            f"第 {m.frame_no} 局 · {m.best_of} 局 {m.frames_needed} 胜"
            f"　局分 {m.frames_won[0]} : {m.frames_won[1]}",
        )

        self._draw_gear(painter, game)

    # -- 杆尾抬角 --
    def _draw_elev_control(self, painter: QPainter, game) -> None:
        """五档抬杆：既是真实的姿势参数，也是"把安全区往竖直方向撑开"的工具。"""
        x, y, w, h = ELEV_X, ELEV_Y, ELEV_W, ELEV_H
        live = game.state in ("aim", "charge")
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 10))
        painter.drawRoundedRect(QRectF(x, y, w, h), 8, 8)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 20), 1))
        painter.drawRoundedRect(QRectF(x, y, w, h), 8, 8)

        painter.setFont(self.font(9, True))
        painter.setPen(C_MUTED)
        painter.drawText(QRectF(x + 12, y + 3, w - 24, 14),
                         Qt.AlignLeft | Qt.AlignVCenter, "杆尾抬高")

        n = len(ELEV_STEPS)
        gap = 4.0
        cell_w = (w - 24 - gap * (n - 1)) / n
        for i in range(n):
            rect = QRectF(x + 12 + i * (cell_w + gap), y + 18, cell_w, 19.0)
            on = (i == game.elev_i)
            painter.setPen(Qt.NoPen)
            painter.setBrush(C_ACCENT if on else QColor(255, 255, 255, 18))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setFont(self.font(9, on))
            painter.setPen(QColor("#1B1D1F") if on else QColor("#A8B0B5"))
            painter.drawText(rect, Qt.AlignCenter, f"{ELEV_STEPS[i]:.0f}°")

        # 当前档位能打到多高/多低（竖直半轴），以及切换键
        _bx, by = spin_axes(game.elev_deg())
        painter.setFont(self.font(9))
        painter.setPen(C_MUTED)
        painter.drawText(
            QRectF(x + 12, y + 41, w - 24, 16), Qt.AlignLeft | Qt.AlignVCenter,
            f"{game.elev_label()}　竖直安全 ±{by:.2f}R",
        )
        if live:
            painter.setPen(QColor(255, 255, 255, 80))
            painter.drawText(
                QRectF(x + 12, y + 41, w - 24, 16), Qt.AlignRight | Qt.AlignVCenter,
                "Z/X",
            )

    # -- 击球点圆盘（杆法） --
    def _draw_spin_control(self, painter: QPainter, game) -> None:
        """顶部那颗"白球面"，刻度就是真实的 b/R。

        盘边 = b/R 1.0（球面边缘），0.5 那道圈是真球的滑杆极限。
        红色虚线椭圆是抬杆后的摩擦锥边界：里面杆头一定咬得住，外面越靠边越容易滑；
        抬杆把这个椭圆在竖直方向拉长——这就是"抬杆扩大安全区"的直观样子。
        """
        cx, cy, r = SPIN_CX, SPIN_CY, SPIN_R
        live = game.state in ("aim", "charge")
        center = QPointF(cx, cy)
        bx_lim, by_lim = spin_axes(game.elev_deg())

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 80))
        painter.drawEllipse(center, r + 4.0, r + 4.0)

        grad = QRadialGradient(QPointF(cx - r * 0.32, cy - r * 0.38), r * 1.3)
        if live:
            grad.setColorAt(0.0, QColor("#FFFFFF"))
            grad.setColorAt(0.5, QColor("#E9ECE9"))
            grad.setColorAt(1.0, QColor("#9DA4A8"))
        else:
            grad.setColorAt(0.0, QColor("#9AA0A2"))
            grad.setColorAt(1.0, QColor("#6A7073"))
        painter.setBrush(grad)
        painter.drawEllipse(center, r, r)

        # 危险区：安全椭圆之外、盘面之内
        outer = QPainterPath()
        outer.addEllipse(center, r - 0.5, r - 0.5)
        safe = QPainterPath()
        safe.addEllipse(center, bx_lim * r, by_lim * r)
        painter.setBrush(QColor(226, 74, 58, 54 if live else 18))
        painter.setPen(Qt.NoPen)
        painter.drawPath(outer.subtracted(safe))

        # b/R 刻度环：0.25 / 0.75 淡，0.5 就是真球的滑杆极限
        for f, alpha, dotted in ((0.25, 24, True), (0.5, 66, False), (0.75, 24, True)):
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, alpha), 1.0,
                                Qt.DashLine if dotted else Qt.SolidLine))
            painter.drawEllipse(center, r * f, r * f)

        # 十字准线
        painter.setPen(QPen(QColor(0, 0, 0, 40), 1.0))
        painter.drawLine(QPointF(cx - r + 4, cy), QPointF(cx + r - 4, cy))
        painter.drawLine(QPointF(cx, cy - r + 4), QPointF(cx, cy + r - 4))

        # 摩擦锥边界（安全椭圆）
        pen = QPen(QColor(226, 74, 58, 175 if live else 80), 1.2, Qt.DashLine)
        pen.setDashPattern([3.5, 3.0])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(center, bx_lim * r, by_lim * r)

        # 击球点
        risk = game.miscue_risk() if live else 0.0
        kx = cx + game.spin_x * r
        ky = cy - game.spin_y * r
        painter.setPen(QPen(QColor(255, 255, 255, 90), 1.0))
        if not live:
            painter.setBrush(QColor("#7E8487"))
        elif risk > 0.005:
            painter.setBrush(QColor("#FF5A48"))
        else:
            painter.setBrush(QColor("#D9534F"))
        painter.drawEllipse(QPointF(kx, ky), 4.6, 4.6)
        if live:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 120))
            painter.drawEllipse(QPointF(kx - 1.2, ky - 1.4), 1.4, 1.1)
            if risk > 0.005:
                halo = 5.5 + 7.0 * risk
                painter.setBrush(QColor(255, 90, 72, 40))
                painter.drawEllipse(QPointF(kx, ky), halo, halo)

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1.2))
        painter.drawEllipse(center, r, r)

        # 读数：真实 b/R（附毫米），滑杆风险
        label = game.spin_label()
        b = game.spin_radius()
        painter.setFont(self.font(9, True))
        if risk > 0.005:
            painter.setPen(QColor("#FF7A66"))
            txt = f"b/R {b:.2f}　{label or '中杆'}　滑杆 {risk:.0%}"
        else:
            painter.setPen(C_MUTED if (not label or label == "定杆") else C_ACCENT)
            txt = f"b/R {b:.2f}（{game.b_mm():.1f}mm）　{label or '中杆'}"
        painter.drawText(QRectF(cx - 100, cy + r + 6, 200, 15), Qt.AlignCenter, txt)

    # -- 设置：顶栏按钮 + 面板（两页：设置 / 键位） --
    def _draw_gear(self, painter: QPainter, game) -> None:
        """顶栏右上角的「设置」按钮。开着的时候描金边，一眼能看出状态。"""
        rect = QRectF(sui.GEAR_X, sui.GEAR_Y, sui.GEAR_W, sui.GEAR_H)
        open_ = bool(getattr(game, "settings_open", False))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(232, 178, 58, 52) if open_ else QColor(255, 255, 255, 18))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(C_ACCENT if open_ else QColor(255, 255, 255, 40), 1.2))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setFont(self.font(11, True))
        painter.setPen(C_ACCENT if open_ else C_MUTED)
        painter.drawText(rect, Qt.AlignCenter, "设置 · S")

    def _draw_settings(self, painter: QPainter, game) -> None:
        st = getattr(game, "settings", None)
        if st is None:
            return
        page = int(getattr(game, "settings_page", 0))
        focus = int(getattr(game, "settings_focus", 0))

        # 台面压暗：面板是模态的，鼠标事件也被主程序截住了，
        # 画面上得让玩家看出来"现在点球台没用"
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(6, 8, 10, 172))
        painter.drawRect(QRectF(TABLE_OX, TABLE_OY, PW, PH))

        px, py, pw, ph = sui.panel_rect()
        panel = QRectF(px, py, pw, ph)
        painter.setBrush(QColor(0, 0, 0, 110))
        painter.drawRoundedRect(panel.adjusted(3, 6, 3, 10), 16, 16)
        body = QLinearGradient(QPointF(0, py), QPointF(0, py + ph))
        body.setColorAt(0.0, QColor("#252A2E"))
        body.setColorAt(1.0, QColor("#191C1F"))
        painter.setBrush(body)
        painter.setPen(QPen(QColor(255, 255, 255, 32), 1.2))
        painter.drawRoundedRect(panel, 16, 16)

        # 标题 + 页签
        painter.setPen(C_TEXT)
        painter.setFont(self.font(17, True))
        painter.drawText(QRectF(px + sui.PAD, py + 16, 90, 26),
                         Qt.AlignLeft | Qt.AlignVCenter, "设置")
        for k, name in enumerate(sui.TAB_NAMES):
            rect = QRectF(*sui.tab_rects()[k])
            on = (k == page)
            painter.setPen(Qt.NoPen)
            painter.setBrush(C_ACCENT if on else QColor(255, 255, 255, 16))
            painter.drawRoundedRect(rect, 8, 8)
            painter.setFont(self.font(11, True))
            painter.setPen(QColor("#1B1D1F") if on else C_MUTED)
            painter.drawText(rect, Qt.AlignCenter, name)

        # 右上角键盘说明（面板本身也能用键盘操作，这条得写出来）
        painter.setFont(self.font(9))
        painter.setPen(QColor(255, 255, 255, 92))
        painter.drawText(
            QRectF(px + pw - sui.PAD - 260, py + 19, 260, 20),
            Qt.AlignRight | Qt.AlignVCenter,
            ("↑↓ 选行　←→ 调值　Enter 切换　Tab 换页" if page == sui.PAGE_SETTINGS
             else "Tab 回选项页　Esc 关闭面板"),
        )

        painter.setPen(QPen(QColor(255, 255, 255, 22), 1))
        painter.drawLine(QPointF(px + sui.PAD, py + sui.HEADER_H - 6),
                         QPointF(px + pw - sui.PAD, py + sui.HEADER_H - 6))

        if page == sui.PAGE_KEYS:
            self._draw_keys_page(painter)
        else:
            for i, row in enumerate(sui.ROWS):
                self._draw_setting_row(painter, st, i, row, i == focus)

        self._draw_settings_footer(painter)

    def _draw_setting_row(self, painter: QPainter, st, i: int, row, focused: bool) -> None:
        y = sui.row_center_y(i)
        px = sui.PANEL_X
        if focused:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 14))
            painter.drawRoundedRect(
                QRectF(px + sui.PAD - 10, y - sui.ROW_H / 2 + 3,
                       sui.PANEL_W - sui.PAD * 2 + 20, sui.ROW_H - 6), 8, 8)
            painter.setBrush(C_ACCENT)
            painter.drawRoundedRect(QRectF(px + sui.PAD - 10, y - 11, 3.2, 22), 1.6, 1.6)

        painter.setPen(C_TEXT if focused else QColor("#D2D8DC"))
        painter.setFont(self.font(12, True))
        painter.drawText(QRectF(px + sui.PAD, y - 19, 250, 18),
                         Qt.AlignLeft | Qt.AlignVCenter, row.label)
        if row.hint:
            painter.setPen(QColor(255, 255, 255, 100))
            painter.setFont(self.font(9))
            painter.drawText(QRectF(px + sui.PAD, y + 2, 258, 16),
                             Qt.AlignLeft | Qt.AlignVCenter, row.hint)

        v = getattr(st, row.key)
        if row.kind == "slider":
            self._draw_row_slider(painter, row, v, i)
        elif row.kind == "toggle":
            self._draw_row_toggle(painter, i, bool(v))
        else:
            self._draw_row_choice(painter, row, v, i)

    def _draw_row_slider(self, painter: QPainter, row, v, i: int) -> None:
        tx, ty, tw, th = sui.track_rect(i)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 30))
        painter.drawRoundedRect(QRectF(tx, ty, tw, th), th / 2, th / 2)
        f = sui.fraction(row, v)
        if f > 1e-3:
            painter.setBrush(C_ACCENT)
            painter.drawRoundedRect(QRectF(tx, ty, tw * f, th), th / 2, th / 2)
        painter.setBrush(QColor("#F4F6F7"))
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
        painter.drawEllipse(QPointF(sui.knob_x(row, v), ty + th / 2),
                            sui.KNOB_R, sui.KNOB_R)
        painter.setPen(C_ACCENT)
        painter.setFont(self.font(11, True))
        painter.drawText(QRectF(*sui.value_rect(i)), Qt.AlignRight | Qt.AlignVCenter,
                         sui.format_value(row, v))

    def _draw_row_toggle(self, painter: QPainter, i: int, on: bool) -> None:
        """开关只画一个滑块，开/关两个字放到右侧数值位——

        写在滑块里面试过：58px 宽的胶囊要同时塞下两个字和一个 18px 的圆钮，
        字会被圆钮压掉半边，缩到 9px 又糊成一团。
        """
        rect = QRectF(*sui.toggle_rect(i))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(90, 192, 138, 232) if on else QColor(255, 255, 255, 26))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        knob = rect.height() - 6.0
        kx = rect.right() - 3.0 - knob / 2 if on else rect.left() + 3.0 + knob / 2
        painter.setBrush(QColor("#F4F6F7") if on else QColor(196, 202, 206, 225))
        painter.setPen(QPen(QColor(0, 0, 0, 70), 1))
        painter.drawEllipse(QPointF(kx, rect.center().y()), knob / 2, knob / 2)
        painter.setPen(C_ACCENT if on else C_MUTED)
        painter.setFont(self.font(11, True))
        painter.drawText(QRectF(*sui.value_rect(i)), Qt.AlignRight | Qt.AlignVCenter,
                         "开" if on else "关")

    def _draw_row_choice(self, painter: QPainter, row, v, i: int) -> None:
        for val, rect in zip(row.options, sui.segment_rects(i, len(row.options))):
            on = (val == v)
            painter.setPen(Qt.NoPen)
            painter.setBrush(C_ACCENT if on else QColor(255, 255, 255, 18))
            painter.drawRoundedRect(QRectF(*rect), 6, 6)
            painter.setFont(self.font(10, True))
            painter.setPen(QColor("#1B1D1F") if on else QColor("#9BA3A8"))
            painter.drawText(QRectF(*rect), Qt.AlignCenter, f"{val} 局")

    def _draw_keys_page(self, painter: QPainter) -> None:
        for idx, (key, desc) in enumerate(sui.KEYS):
            col, r = sui.key_cell_of(idx)
            x, y, w, h = sui.key_cell_rect(col, r)
            painter.setFont(self.font(10, True))
            kw = max(58.0, painter.fontMetrics().horizontalAdvance(key) + 18.0)
            cap = QRectF(x, y + h / 2 - 12, kw, 24)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 26))
            painter.drawRoundedRect(cap, 6, 6)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 48), 1))
            painter.drawRoundedRect(cap, 6, 6)
            painter.setPen(QColor("#EAEFF2"))
            painter.drawText(cap, Qt.AlignCenter, key)
            painter.setFont(self.font(10))
            painter.setPen(QColor(255, 255, 255, 172))
            painter.drawText(QRectF(x + kw + 10, y, w - kw - 10, h),
                             Qt.AlignLeft | Qt.AlignVCenter, desc)

    def _draw_settings_footer(self, painter: QPainter) -> None:
        px, py, pw, ph = sui.panel_rect()
        # 重新开始画成描边按钮：它是"会丢进度"的动作，不该和「关闭」抢同一个高亮
        for rect, label, style in ((sui.RESTART_RECT, "重新开始", "outline"),
                                   (sui.RESET_RECT, "恢复默认", "plain"),
                                   (sui.CLOSE_RECT, "关闭", "accent")):
            r = QRectF(*rect)
            painter.setPen(Qt.NoPen)
            if style == "accent":
                painter.setBrush(QColor(232, 178, 58, 226))
            elif style == "outline":
                painter.setBrush(QColor(255, 255, 255, 14))
            else:
                painter.setBrush(QColor(255, 255, 255, 20))
            painter.drawRoundedRect(r, 8, 8)
            if style == "outline":
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(232, 178, 58, 170), 1.2))
                painter.drawRoundedRect(r, 8, 8)
            painter.setFont(self.font(11, True))
            if style == "accent":
                painter.setPen(QColor("#1B1D1F"))
            elif style == "outline":
                painter.setPen(QColor("#E8B23A"))
            else:
                painter.setPen(QColor("#C9D0D4"))
            painter.drawText(r, Qt.AlignCenter, label)
        # 按钮之间的空档塞提示：三颗按钮吃掉 304px，剩下 ~290px 够写一行小字
        gap_x = sui.RESET_RECT[0] + sui.RESET_RECT[2] + 12.0
        painter.setFont(self.font(9))
        painter.setPen(QColor(255, 255, 255, 88))
        painter.drawText(
            QRectF(gap_x, py + ph - sui.FOOTER_H + 16,
                   sui.CLOSE_RECT[0] - gap_x - 12.0, 32),
            Qt.AlignCenter, "改动即时生效，自动存到本机",
        )

    # -- 提示 --
    def _draw_hint(self, painter: QPainter, game) -> None:
        if game.message and game.message_ttl > 0:
            alpha = int(230 * min(1.0, game.message_ttl / 0.6))
            painter.setFont(self.font(15, True))
            fm = painter.fontMetrics()
            w = fm.horizontalAdvance(game.message) + 40
            h = 34.0
            box = QRectF(TABLE_OX + PW / 2 - w / 2, TABLE_OY + PH - 62, w, h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(8, 20, 14, alpha))
            painter.drawRoundedRect(box, h / 2, h / 2)
            painter.setPen(QColor(240, 245, 242, alpha))
            painter.drawText(box, Qt.AlignCenter, game.message)

        # 底部操作提示可以被设置关掉（老玩家嫌它挡视线）
        st = getattr(game, "settings", None)
        if st is not None and not st.hints:
            return
        painter.setFont(self.font(11))
        painter.setPen(QColor(255, 238, 214, 178))
        tip = ("鼠标瞄准 · 按住左键蓄力 · 拖圆盘/↑↓←→ 调杆法 · Z/X 抬杆 · "
               "H 建议 · A 让 AI 打 · Tab AI 对战 · B 赛制 · M 静音 · "
               "S 设置 · R 重开")
        if game.state == "place":
            tip = "点击摆放白球（限 D 区）· 空格回到默认位置 · A 让 AI 代摆并出杆"
        elif game.state == "over":
            tip = ("空格开始下一局 · R 重新开赛" if not game.match.over
                   else "比赛结束　·　R 重新开赛 · B 换赛制")
        elif game.state in ("aim", "charge") and game.miscue_risk() > 0.005:
            tip = "击球点越过摩擦锥，这一杆有滑杆风险 · 0 复位中杆 · Z/X 抬高杆尾"
        elif abs(game.spin_x) > 0.08 and game.state in ("aim", "charge"):
            tip += "　|　侧塞会把目标球带偏几度，箭头已计入"
        painter.drawText(
            QRectF(TABLE_OX, TABLE_OY + PH + 14, PW, 22), Qt.AlignCenter, tip
        )

    # -- AI 建议 --
    def _draw_ai_hint(self, painter: QPainter, game) -> None:
        shot = getattr(game, "ai_hint", None)
        if shot is None or game.state not in ("aim", "charge") or shot.safe:
            return
        cue = game.world.cue
        if not cue.alive:
            return
        # 同样是"真实出射方向"（AI 的 aim 是杆轴角，带塞时要补上 squirt）
        dx, dy = dir_rot(math.cos(shot.aim), math.sin(shot.aim), squirt_rad(shot.spin_x))
        c = self._ball_pos(cue)
        hit, point, dist = game.world.raycast(cue.x, cue.y, dx, dy)
        end = QPointF(c.x() + dx * 600.0, c.y() + dy * 600.0)
        if point is not None:
            end = QPointF(TABLE_OX + point[0], TABLE_OY + point[1])

        pen = QPen(QColor(120, 220, 170, 190), 2.0, Qt.DashLine)
        pen.setDashPattern([10, 7])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawLine(QPointF(c.x() + dx * BALL_R, c.y() + dy * BALL_R), end)

        if shot.pocket_i >= 0:
            px, py = POCKETS[shot.pocket_i]
            painter.setPen(QPen(QColor(120, 220, 170, 200), 2.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(TABLE_OX + px, TABLE_OY + py), 16, 16)

        # 文字块：目标 + 力度 + 杆法
        txt = f"AI 建议：{shot.label()}　力度 {shot.power:.0%}　{shot.elev_deg:.0f}° 抬杆"
        if shot.spin_y:
            txt += "　" + ("低杆" if shot.spin_y < 0 else "高杆")
        painter.setFont(self.font(12, True))
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(txt) + 36
        box = QRectF(TABLE_OX + PW / 2 - w / 2, TABLE_OY + 14, w, 30)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(8, 26, 20, 220))
        painter.drawRoundedRect(box, 15, 15)
        painter.setPen(QColor(150, 235, 190))
        painter.drawText(box, Qt.AlignCenter, txt)

    def _draw_gameover(self, painter: QPainter, game) -> None:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 168))
        painter.drawRect(QRectF(TABLE_OX, TABLE_OY, PW, PH))
        r = game.rules
        m = game.match
        match_over = m.over
        if match_over:
            head = "平局" if m.winner is None else f"玩家 {m.winner + 1} 赢得比赛"
            sub = f"局分 {m.frames_won[0]} : {m.frames_won[1]}"
            foot = "按 R 重新开赛　·　B 换赛制"
        else:
            head = (f"第 {m.frame_no} 局：平局" if r.winner is None
                    else f"第 {m.frame_no} 局：玩家 {r.winner + 1} 拿下")
            sub = f"{r.scores[0]} : {r.scores[1]}　·　局分 {m.frames_won[0]} : {m.frames_won[1]}"
            foot = "按空格开下一局　·　R 重新开赛"

        painter.setPen(C_ACCENT)
        painter.setFont(self.font(38, True))
        painter.drawText(
            QRectF(TABLE_OX, TABLE_OY + PH / 2 - 74, PW, 54),
            Qt.AlignCenter,
            head,
        )
        painter.setPen(C_TEXT)
        painter.setFont(self.font(18))
        painter.drawText(
            QRectF(TABLE_OX, TABLE_OY + PH / 2 - 14, PW, 28),
            Qt.AlignCenter,
            sub,
        )
        painter.setPen(C_MUTED)
        painter.setFont(self.font(12))
        painter.drawText(
            QRectF(TABLE_OX, TABLE_OY + PH / 2 + 22, PW, 20),
            Qt.AlignCenter,
            f"最高单杆　玩家1 {m.high_breaks[0]}　·　玩家2 {m.high_breaks[1]}",
        )
        painter.setPen(QColor(255, 238, 214, 190))
        painter.setFont(self.font(13))
        painter.drawText(
            QRectF(TABLE_OX, TABLE_OY + PH / 2 + 50, PW, 24),
            Qt.AlignCenter,
            foot,
        )

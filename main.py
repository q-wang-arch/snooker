"""斯诺克 2D 入口。

运行：python main.py
操作：移动鼠标瞄准 → 按住左键蓄力 → 松开击球；
      击球点（杆法）用顶部圆盘或 ↑↓←→ 调，Z/X 抬杆，H 求建议，A 让 AI 代打，
      R 重开，Esc 退出。
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import QElapsedTimer, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget

from game.audio import SoundBoard
from game.constants import (
    ELEV_STEPS,
    SPIN_CX,
    SPIN_CY,
    SPIN_EDGE,
    SPIN_R,
    TABLE_OX,
    TABLE_OY,
    WIN_H,
    WIN_W,
)
from game.core import STATE_AIM, STATE_OVER, STATE_PLACE, Game
from game.render import ELEV_H, ELEV_W, ELEV_X, ELEV_Y, Renderer
from game.settings import Settings
from game import settings_ui as sui

SPIN_HIT_R = SPIN_R * 1.18   # 圆盘的可点击半径（比视觉略大，好点中）
AI_DELAY = 0.85              # AI 接手后停多久再出杆，让人看清它瞄哪


class TableView(QWidget):
    def __init__(self, scale: float, sound: bool = True,
                 settings: Settings | None = None,
                 settings_path=None):
        super().__init__()
        self.s = scale
        self.setFixedSize(round(WIN_W * scale), round(WIN_H * scale))
        self.setWindowTitle("斯诺克 · Snooker")
        self.setAutoFillBackground(False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

        # 设置：主程序从磁盘读；live_check 之类传一份默认值进来，免得
        # 「我这台机器调过灵敏度」把自检结果带偏
        self.settings_path = settings_path
        self.settings = settings if settings is not None else Settings.load(settings_path)
        if not sound:
            self.settings.sound = False

        self.game = Game(settings=self.settings)
        self.renderer = Renderer(scale, self.devicePixelRatioF())
        self.spin_drag = False
        self.settings_drag: str | None = None   # 正在拖的滑杆字段名

        self.sfx = SoundBoard(enabled=self.settings.sound, volume=self.settings.volume)
        self.game.on_event = self._on_event

        # 音量防抖：拖滑杆时前端只改数值，松手 300ms 后才重建一次音效库
        self._audio_timer = QTimer(self)
        self._audio_timer.setSingleShot(True)
        self._audio_timer.setInterval(300)
        self._audio_timer.timeout.connect(self._rebuild_audio)

        self.ai_plays = self.settings.ai_opponent   # Tab：让 AI 接管玩家 2
        self.ai_wait = 0.0       # AI 出杆前的倒计时
        self.hint_busy = False

        self.clock = QElapsedTimer()
        self.clock.start()
        self.last = 0.0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)

    # ---------- 音效 ----------
    def _on_event(self, kind: str, strength: float) -> None:
        self.sfx.play(kind, strength)

    # ---------- 帧循环 ----------
    def _tick(self) -> None:
        now = self.clock.elapsed() / 1000.0
        dt = now - self.last
        self.last = now
        self.sfx.tick(dt)
        self.game.update(dt)
        if self.ai_plays:
            self._ai_turn(dt)
        self.update()

    def _ai_turn(self, dt: float) -> None:
        """AI 接管玩家 2：轮到它就自己摆球、自己出杆。"""
        g = self.game
        if g.state not in (STATE_AIM, STATE_PLACE) or g.world.moving:
            self.ai_wait = 0.0
            return
        if g.rules.turn != 1 or g.rules.over:
            self.ai_wait = 0.0
            return
        self.ai_wait += dt
        if self.ai_wait < AI_DELAY:
            return
        self.ai_wait = 0.0
        g.ai_shoot()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        dpr = self.devicePixelRatioF()
        if abs(dpr - self.renderer.dpr) > 0.01:
            # 窗口被拖到另一块缩放比例不同的屏上：重建贴图，避免变糊
            self.renderer = Renderer(self.s, dpr)
        painter = QPainter(self)
        self.renderer.draw(painter, self.game)
        painter.end()

    # ---------- 坐标换算 ----------
    def _to_table(self, pos) -> tuple[float, float]:
        return (pos.x() / self.s - TABLE_OX, pos.y() / self.s - TABLE_OY)

    # ---------- 击球点圆盘 ----------
    def _over_spin_dial(self, pos) -> bool:
        x, y = pos.x() / self.s, pos.y() / self.s
        return math.hypot(x - SPIN_CX, y - SPIN_CY) <= SPIN_HIT_R

    def _set_spin_from_pos(self, pos) -> None:
        """把鼠标位置换算成击球点。

        圆盘半径就是 b/R 1.0（球面边缘），所以这里直接除 SPIN_R 就行——
        刻度不再压缩，玩家拖到哪儿，盘上读数就是多少。
        """
        sx = (pos.x() / self.s - SPIN_CX) / SPIN_R
        sy = -(pos.y() / self.s - SPIN_CY) / SPIN_R
        d = math.hypot(sx, sy)
        if d > SPIN_EDGE:
            sx, sy = sx / d * SPIN_EDGE, sy / d * SPIN_EDGE
        self.game.set_spin(sx, sy)

    # ---------- 抬杆档位条 ----------
    def _elev_cell_at(self, pos) -> int:
        """点在哪个抬杆档位上；不在条里返回 -1。布局与 render 里保持一致。"""
        x, y = pos.x() / self.s, pos.y() / self.s
        if not (ELEV_X + 8 <= x <= ELEV_X + ELEV_W - 8):
            return -1
        if not (ELEV_Y + 16 <= y <= ELEV_Y + 39):
            return -1
        n = len(ELEV_STEPS)
        gap = 4.0
        cell_w = (ELEV_W - 24 - gap * (n - 1)) / n
        i = int((x - (ELEV_X + 12)) // (cell_w + gap))
        return max(0, min(n - 1, i))

    # ---------- 设置面板 ----------
    def open_settings(self) -> None:
        g = self.game
        g.cancel_charge()
        g.settings_open = True
        self.settings_drag = None
        self.setCursor(Qt.ArrowCursor)

    def close_settings(self) -> None:
        g = self.game
        if not g.settings_open:
            return
        g.settings_open = False
        self.settings_drag = None
        self.setCursor(Qt.CrossCursor)
        self._save_settings()

    def _save_settings(self) -> None:
        self.settings.save(self.settings_path)

    def _rebuild_audio(self) -> None:
        """音量是烘进波形里的（MCI 没有 setaudio volume，见 game/audio.py），
        改音量只能重建音效库——这一步要开 60 多个 MCI voice，实测约 1.1s。
        所以：拖动滑杆时**不**重建，松手后由 300ms 防抖统一重建一次，
        免得拖一下卡几十次。"""
        self.sfx.close()
        self.sfx = SoundBoard(enabled=self.settings.sound, volume=self.settings.volume)

    def _apply_setting(self, key: str) -> None:
        """设置项改完之后的副作用。纯读值的那几项（灵敏度/线长/力度）不用管，
        物理层每次读取都拿最新的。"""
        g = self.game
        if key == "volume":
            if self.settings.sound:
                self._audio_timer.start()      # 防抖：连续调整只重建一次
        elif key == "sound":
            # 关掉要立刻生效：`muted` 是播放时的闸门，不用重建就能消音；
            # 打开时再重建（顺便把静音期间改过的音量带进去）
            self.sfx.muted = not self.settings.sound
            if self.settings.sound:
                self._audio_timer.start()
        elif key == "ai_opponent":
            self.ai_plays = self.settings.ai_opponent
            g.ai_mode = self.ai_plays
            self.ai_wait = 0.0
        elif key == "best_of":
            g.set_best_of(self.settings.best_of)

    def _settings_press(self, x: float, y: float, button) -> bool:
        """面板开着时吃掉所有鼠标事件，返回 True 表示"别再管球台了"。"""
        g = self.game
        if not g.settings_open:
            return False
        if button == Qt.RightButton:
            self.close_settings()
            return True
        if button != Qt.LeftButton:
            return True
        if sui.hit_gear(x, y):
            self.close_settings()          # 再点一次顶栏按钮 = 关闭
            return True
        hit = sui.hit(x, y)
        if hit is None:
            return True                       # 点面板外：吞掉，别误触球台
        kind, val = hit
        if kind == "close":
            self.close_settings()
        elif kind == "restart":
            self.restart_match()
        elif kind == "reset":
            self.reset_settings()
        elif kind == "tab":
            g.settings_page = max(0, int(val[1:]))
            g.settings_focus = 0
        else:
            row = sui.row_by_key(val)
            if row is None:
                return True
            g.settings_focus = sui.row_index(val)
            if row.kind == "slider":
                self.settings_drag = row.key
                sui.set_value(self.settings, row, sui.value_at(row, x))
            elif row.kind == "toggle":
                sui.toggle_value(self.settings, row)
                self._save_settings()
                self._apply_setting(row.key)
            else:
                seg = sui.segment_at(row, x)
                rect = sui.segment_rects(g.settings_focus, len(row.options))[seg]
                if rect[0] <= x <= rect[0] + rect[2]:
                    sui.set_value(self.settings, row, row.options[seg])
                else:
                    sui.cycle_choice(self.settings, row)
                self._save_settings()
                self._apply_setting(row.key)
        return True

    def _settings_key(self, key) -> bool:
        """面板里的键盘操作：↑↓ 选行、←→ 调值、Enter 开关、Backspace 复位。"""
        g = self.game
        n = len(sui.ROWS)
        if key == Qt.Key_Up:
            g.settings_focus = (g.settings_focus - 1) % n
            return True
        if key == Qt.Key_Down:
            g.settings_focus = (g.settings_focus + 1) % n
            return True
        if key == Qt.Key_Backspace:
            self.reset_settings()
            return True
        if key not in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Return,
                       Qt.Key_Enter, Qt.Key_Space):
            return False
        row = sui.ROWS[g.settings_focus]
        if key in (Qt.Key_Left, Qt.Key_Right):
            sui.step_value(self.settings, row, -1 if key == Qt.Key_Left else 1)
        elif row.kind == "toggle":
            sui.toggle_value(self.settings, row)
        else:
            sui.cycle_choice(self.settings, row)
        self._save_settings()
        self._apply_setting(row.key)
        return True

    def reset_settings(self) -> None:
        """恢复默认：把每一项都写回默认值，并同步副作用（音效、AI、赛制）。"""
        d = Settings()
        for k in d.to_dict():
            setattr(self.settings, k, getattr(d, k))
        self.game.ai_mode = self.settings.ai_opponent
        self.ai_plays = self.settings.ai_opponent
        self._audio_timer.start()
        self.game.set_best_of(self.settings.best_of)
        self.game._say("设置已恢复默认", 2.0)
        self._save_settings()

    def restart_match(self) -> None:
        """面板里的「重新开始」：与 R 键同一条路径，重开整场（设置不动）。

        刻意不复用 `reset_settings()`：一个是"比赛重来"，一个是"偏好重来"，
        混在一起会让玩家调完设置顺手点重新开始，把灵敏度也一起弄丢。
        """
        self.game.reset()
        self.last = self.clock.elapsed() / 1000.0
        self.ai_wait = 0.0
        self.game._say("已重新开始", 2.0)
        self.close_settings()

    # ---------- 交互 ----------
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if self.game.settings_open:
            if self.settings_drag:
                row = sui.row_by_key(self.settings_drag)
                if row is not None:
                    sui.set_value(self.settings, row,
                                  sui.value_at(row, pos.x() / self.s))
            return
        if self.spin_drag:
            self._set_spin_from_pos(pos)
            return
        if self._over_spin_dial(pos):
            # 鼠标划过圆盘时别去甩瞄准线
            self.setCursor(Qt.PointingHandCursor)
            return
        self.setCursor(Qt.CrossCursor)
        x, y = self._to_table(pos)
        self.game.set_pointer(x, y)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        sx, sy = event.position().x() / self.s, event.position().y() / self.s
        if self._settings_press(sx, sy, event.button()):
            return
        if event.button() == Qt.RightButton:
            self.game.cancel_charge()
            return
        if event.button() != Qt.LeftButton:
            return
        if sui.hit_gear(sx, sy):
            self.open_settings()
            return
        if self._over_spin_dial(event.position()):
            self.spin_drag = True
            self._set_spin_from_pos(event.position())
            return
        cell = self._elev_cell_at(event.position())
        if cell >= 0:
            self.game.set_elev_index(cell)
            return
        x, y = self._to_table(event.position())
        self.game.set_pointer(x, y)
        if self.game.state == STATE_PLACE:
            self.game.try_place(x, y)
        else:
            self.game.begin_charge()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.game.settings_open:
            if self.settings_drag:
                key = self.settings_drag
                self.settings_drag = None
                self._save_settings()
                self._apply_setting(key)
            return
        if event.button() == Qt.LeftButton:
            if self.spin_drag:
                self.spin_drag = False
                return
            self.game.release()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        g = self.game
        if g.settings_open:
            if key in (Qt.Key_S, Qt.Key_Escape):
                self.close_settings()
            elif key == Qt.Key_Tab:
                g.settings_page = (sui.PAGE_KEYS if g.settings_page == sui.PAGE_SETTINGS
                                   else sui.PAGE_SETTINGS)
                g.settings_focus = 0
            elif g.settings_page == sui.PAGE_KEYS:
                pass                        # 键位页只读，方向键没有可操作项
            elif not self._settings_key(key):
                super().keyPressEvent(event)
            return
        if key == Qt.Key_S:
            self.open_settings()
            return
        step = 0.12
        if key == Qt.Key_Escape:
            self.close()
        elif key == Qt.Key_R:
            g.reset()
            self.last = self.clock.elapsed() / 1000.0
            self.ai_wait = 0.0
        elif key == Qt.Key_Up:
            g.nudge_spin(0.0, step)
        elif key == Qt.Key_Down:
            g.nudge_spin(0.0, -step)
        elif key == Qt.Key_Left:
            g.nudge_spin(-step, 0.0)
        elif key == Qt.Key_Right:
            g.nudge_spin(step, 0.0)
        elif key in (Qt.Key_0, Qt.Key_Backspace):
            g.reset_spin()
        elif key == Qt.Key_Z:
            g.cycle_elev(1)          # 抬得更高：安全区变长，弧线变多
        elif key == Qt.Key_X:
            g.cycle_elev(-1)         # 放平
        elif key == Qt.Key_H:
            self._ask_hint()
        elif key == Qt.Key_A:
            g.ai_shoot()
        elif key == Qt.Key_Tab:
            self.ai_plays = not self.ai_plays
            g.ai_mode = self.ai_plays
            self.settings.ai_opponent = self.ai_plays
            self._save_settings()
            g._say(f"AI {'接管玩家 2' if self.ai_plays else '已退出'}"
                   f"（Tab 切换，A 单杆代打）", 3.0)
        elif key == Qt.Key_B:
            g.cycle_best_of()
            self._save_settings()
        elif key == Qt.Key_M:
            self.settings.sound = not self.settings.sound
            self._apply_setting("sound")
            self._save_settings()
            g._say(f"音效已{'静音' if not self.settings.sound else '开启'}", 1.6)
        elif key in (Qt.Key_Space, Qt.Key_Return):
            # 摆球时放回默认点；一局打完时开下一局；瞄准状态不响应，否则会进入"永远蓄力"的怪状态
            if g.state == STATE_PLACE:
                g.place_default()
            elif g.state == STATE_OVER:
                if g.next_frame():
                    self.ai_wait = 0.0
                else:
                    g._say("比赛已经结束，按 R 重新开赛", 2.4)
        else:
            super().keyPressEvent(event)

    def _ask_hint(self) -> None:
        """H：让 AI 算一杆，只画出来，不真的打。"""
        g = self.game
        if g.state != STATE_AIM or g.world.moving:
            return
        shot = g.ai_plan()
        if shot is None:
            g._say("这一杆没什么可打的", 1.8)
            return
        g.ai_hint = shot
        g._say(f"建议：{shot.label()}", 3.0)


def make_icon() -> QIcon:
    """用一颗球的径向渐变当窗口图标。"""
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    grad = QRadialGradient(QPointF(26, 24), 40)
    grad.setColorAt(0.0, QColor("#E24B4A"))
    grad.setColorAt(0.6, QColor("#C12424"))
    grad.setColorAt(1.0, QColor("#6B1414"))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawEllipse(QPointF(32, 32), 27, 27)
    p.setBrush(QColor(255, 255, 255, 190))
    p.drawEllipse(QPointF(24, 22), 7, 5.5)
    p.end()
    return QIcon(pm)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Snooker")

    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"])
    app.setFont(font)

    geo = app.primaryScreen().availableGeometry()
    scale = min(
        (geo.width() - 60.0) / WIN_W,
        (geo.height() - 50.0) / WIN_H,
        1.25,
    )
    scale = max(0.55, scale)

    view = TableView(scale, sound="--mute" not in sys.argv)
    view.setWindowIcon(make_icon())
    view.move(
        geo.x() + (geo.width() - view.width()) // 2,
        geo.y() + (geo.height() - view.height()) // 2,
    )
    view.show()
    code = app.exec()
    view.sfx.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())

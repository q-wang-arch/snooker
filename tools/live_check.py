"""真实窗口自检：起一个真窗口，模拟点球盘/键盘，抓窗口自身内容出图。

跑法：python tools/live_check.py
不依赖系统截屏（抓的是 widget 自己），所以窗口被别的窗口挡住也能用。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from game.constants import (  # noqa: E402
    B_R_LIMIT,
    ELEV_STEPS,
    SPIN_CX,
    SPIN_CY,
    SPIN_EDGE,
    SPIN_R,
    spin_axes,
)
from game import settings_ui as sui  # noqa: E402
from game.render import ELEV_H, ELEV_W, ELEV_X, ELEV_Y  # noqa: E402
from game.settings import Settings  # noqa: E402
from main import TableView, make_icon  # noqa: E402

OUT = ROOT / "_shots" / "0_live.png"
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class _Key:
    def __init__(self, key):
        self._k = key

    def key(self):
        return self._k

    def accept(self):
        pass


class _FakeMove:
    """伪造一个只带 position() 的鼠标移动事件。"""

    def __init__(self, pos: QPointF):
        self._p = pos

    def position(self) -> QPointF:
        return self._p


class _FakeBtn(_FakeMove):
    def __init__(self, pos: QPointF, button):
        super().__init__(pos)
        self._b = button

    def button(self):
        return self._b


def main() -> int:
    app = QApplication([])
    # 显式传默认设置 + 临时存档：自检不能受"这台机器调过灵敏度"影响，
    # 也不该把用户真实的 %APPDATA% 设置改掉
    settings_file = OUT.parent / "_live_settings.json"
    settings_file.unlink(missing_ok=True)
    view = TableView(1.0, settings=Settings(), settings_path=settings_file)
    view.setWindowIcon(make_icon())
    view.show()

    s = view.s
    g = view.game

    def stage1() -> None:
        print("[球盘交互]")
        k = SPIN_R          # 盘半径就是 b/R 1.0，刻度不再压缩

        # 点在球面正上方 → 高杆，且刻度就是真实 b/R
        view._set_spin_from_pos(QPointF(SPIN_CX * s, (SPIN_CY - k) * s))
        check(g.spin_y > 0.9 and abs(g.spin_x) < 0.05,
              f"点球面上沿 → 高杆（{g.spin_y:+.2f}, {g.spin_x:+.2f}）")

        # 点在右下角外侧 → 收到球面边缘 b/R = 1
        view._set_spin_from_pos(QPointF((SPIN_CX + k * 3) * s, (SPIN_CY + k * 3) * s))
        mag = g.spin_radius()
        check(abs(mag - SPIN_EDGE) < 0.02 and g.spin_x > 0 and g.spin_y < 0,
              f"点出球外 → 收到球面边缘「右塞低杆」，b/R = {mag:.2f}")
        check(g.miscue_risk() > 0.95, f"球面边缘必滑（风险 {g.miscue_risk():.0%}）")

        # 摩擦锥边界：b/R = 0.5 是真实极限，用横向偏移来验
        view._set_spin_from_pos(QPointF((SPIN_CX + k * B_R_LIMIT * 0.98) * s, SPIN_CY * s))
        check(g.miscue_risk() == 0.0,
              f"摩擦锥内（b/R {g.spin_radius():.2f}）零风险")
        view._set_spin_from_pos(QPointF((SPIN_CX + k * 0.62) * s, SPIN_CY * s))
        check(0.1 < g.miscue_risk() < 0.98,
              f"越过摩擦锥开始有风险（b/R {g.spin_radius():.2f} → {g.miscue_risk():.0%}）")

        # 键盘微调
        g.reset_spin()
        g.nudge_spin(0.0, -0.12)
        check(g.spin_y < 0, "↓ 键降低击球点")
        for _ in range(20):
            g.nudge_spin(0.0, -0.12)
        check(g.spin_y >= -SPIN_EDGE - 1e-6, f"连按不会超出球面（{g.spin_y:.2f}）")
        check("低杆" in g.spin_label(), f"杆法标签跟着变（{g.spin_label()}）")

        # 鼠标在球盘上拖动不能改瞄准角
        g.set_pointer(900.0, 350.0)
        aim0 = g.aim
        view.spin_drag = True
        view.mouseMoveEvent(_FakeMove(QPointF((SPIN_CX + 20) * s, (SPIN_CY - 20) * s)))
        check(abs(g.aim - aim0) < 1e-9, "拖球盘时瞄准线不会跟着甩")
        view.spin_drag = False
        view.mouseMoveEvent(_FakeMove(QPointF(SPIN_CX * s, SPIN_CY * s)))
        check(abs(g.aim - aim0) < 1e-9, "鼠标划过球盘时瞄准线不动")

        view.mousePressEvent(_FakeBtn(QPointF(SPIN_CX * s, SPIN_CY * s), Qt.LeftButton))
        check(g.state == "aim" and view.spin_drag, "点球盘不会误触发蓄力")
        view.mouseReleaseEvent(_FakeBtn(QPointF(SPIN_CX * s, SPIN_CY * s), Qt.LeftButton))
        check(not view.spin_drag, "松开后结束拖拽")

        print("[抬杆档位]")
        n = len(ELEV_STEPS)
        cell_w = (ELEV_W - 24 - 4.0 * (n - 1)) / n
        for i in range(n):
            x = ELEV_X + 12 + i * (cell_w + 4.0) + cell_w / 2
            cell = view._elev_cell_at(QPointF(x * s, (ELEV_Y + 28) * s))
            check(cell == i, f"点第 {i + 1} 格命中档位 {cell}（{ELEV_STEPS[i]:.0f}°）")
        check(view._elev_cell_at(QPointF((ELEV_X - 20) * s, (ELEV_Y + 28) * s)) == -1,
              "档位条外面点不到")
        view.mousePressEvent(_FakeBtn(
            QPointF((ELEV_X + 12 + 4 * (cell_w + 4.0) + cell_w / 2) * s,
                    (ELEV_Y + 28) * s), Qt.LeftButton))
        check(g.elev_deg() == ELEV_STEPS[4], f"点最后一格 → {g.elev_deg():.0f}° 抬杆")
        check(g.state == "aim", "点抬杆条不会误触发蓄力")

        # 同一个击球点，抬杆能把它从"必滑"救回"干净"——这是抬杆最实际的用处
        g.reset_spin()
        g.set_spin(0.0, 0.65)
        check(g.miscue_risk() == 0.0, "45° 抬杆打 b_y=0.65 是干净的")
        view.keyPressEvent(_Key(Qt.Key_X))
        check(g.elev_i == 3, f"X 键把杆尾放平一档（→ {g.elev_deg():.0f}°）")
        g.set_elev_index(0)
        check(g.miscue_risk() == 1.0, "同样击球点，平杆必滑（超出摩擦锥 26%）")
        view.keyPressEvent(_Key(Qt.Key_Z))
        check(g.elev_i == 1, f"Z 键抬高一档（→ {g.elev_deg():.0f}°）")

        print("[AI 与音效]")
        check(g.on_event is not None, "音效回调已挂上")
        check(view.sfx.kind in ("mci", "winsound", "off"),
              f"音效后端：{view.sfx.kind}")
        g.reset_spin()
        g.set_pointer(960.0, 350.0)
        view._ask_hint()
        check(g.ai_hint is not None, f"按 H 能算出建议：{g.ai_hint.label() if g.ai_hint else None}")
        ok = g.ai_shoot()
        check(ok and g.state in ("roll", "aim", "place"), f"按 A 让 AI 真出杆（{g.state}）")

        # 等球停下（直接喂固定 dt，别依赖时钟——这里循环跑得比真实时间快得多）
        for _ in range(900):
            g.update(1 / 60)
            if not g.world.moving and g.state != "roll":
                break
        check(not g.world.moving, "AI 那一杆跑完并结算")
        check(g.state in ("aim", "place"), f"结算后回到可打状态（{g.state}）")
        check(bool(g.message), f"有结算提示：{g.message}")
        view.keyPressEvent(_Key(Qt.Key_B))
        check(g.match.best_of == 5, f"B 键换赛制（{g.match.best_of} 局）")
        check(not view.spin_drag, "状态干净")

        print("[设置面板]")
        view.mousePressEvent(_FakeBtn(
            QPointF((sui.GEAR_X + 8) * s, (sui.GEAR_Y + 8) * s), Qt.LeftButton))
        check(g.settings_open, "点顶栏「设置」能打开面板")
        check(g.state == "aim", "打开面板不会误触发蓄力")

        aim_before = g.aim
        view.mousePressEvent(_FakeBtn(QPointF(700 * s, 500 * s), Qt.LeftButton))
        view.mouseReleaseEvent(_FakeBtn(QPointF(700 * s, 500 * s), Qt.LeftButton))
        check(g.state == "aim" and abs(g.aim - aim_before) < 1e-9,
              "面板开着时点球台不生效（不蓄力、不甩线）")

        # 拖「箭头长度」滑杆：按下落到最小值，拖到中间，松手存档
        i = sui.row_index("target_arrow_len")
        rx, ry, rw, rh = sui.row_rect(i)
        ymid = (ry + rh / 2) * s
        view.mousePressEvent(_FakeBtn(QPointF((sui.PANEL_X + sui.CTRL_X + 2) * s, ymid),
                                      Qt.LeftButton))
        check(view.settings_drag == "target_arrow_len", "按住滑杆进入拖动状态")
        check(abs(view.settings.target_arrow_len - sui.ARROW_LEN_MIN) < 0.051,
              f"拖到最左 → {view.settings.target_arrow_len:.0%}")
        view.mouseMoveEvent(_FakeMove(
            QPointF((sui.PANEL_X + sui.CTRL_X + sui.CTRL_W * 0.5) * s, ymid)))
        mid = view.settings.target_arrow_len
        check(0.9 < mid < 1.7, f"拖到中间 → {mid:.0%}")
        view.mouseReleaseEvent(_FakeBtn(
            QPointF((sui.PANEL_X + sui.CTRL_X + sui.CTRL_W * 0.5) * s, ymid), Qt.LeftButton))
        check(view.settings_drag is None, "松手结束拖动")
        check(settings_file.exists(), f"松手后自动存档（{settings_file.name}）")

        # 拖「蓄力速度」滑杆：读数按 %/s 走，不在 0~1 区间
        j = sui.row_index("charge_rate")
        _, ry2, _, rh2 = sui.row_rect(j)
        ymid2 = (ry2 + rh2 / 2) * s
        view.mousePressEvent(_FakeBtn(QPointF((sui.PANEL_X + sui.CTRL_X + 2) * s, ymid2),
                                      Qt.LeftButton))
        check(view.settings_drag == "charge_rate", "蓄力速度是可拖滑杆")
        check(abs(view.settings.charge_rate - 25.0) < 2.0,
              f"拖到最左 → {view.settings.charge_rate:.0f}%/s（最慢）")
        view.mouseReleaseEvent(_FakeBtn(
            QPointF((sui.PANEL_X + sui.CTRL_X + 2) * s, ymid2), Qt.LeftButton))

        # 键盘操作：↓ 换行、← 调值、Enter 切开关
        g.settings_focus = sui.row_index("target_arrow_len")
        view.keyPressEvent(_Key(Qt.Key_Right))
        check(view.settings.target_arrow_len > mid,
              f"→ 调大（{view.settings.target_arrow_len:.0%}）")
        view.keyPressEvent(_Key(Qt.Key_Down))
        check(g.settings_focus == sui.row_index("cue_path"),
              "↓ 换到「母球分离路线」")
        before_path = view.settings.cue_path
        view.keyPressEvent(_Key(Qt.Key_Return))
        check(view.settings.cue_path != before_path, "Enter 切换母球路线开关")
        view.keyPressEvent(_Key(Qt.Key_Return))
        g.settings_focus = sui.row_index("aim_line")
        before_line = view.settings.aim_line
        view.keyPressEvent(_Key(Qt.Key_Return))
        check(view.settings.aim_line != before_line, "Enter 切换开关")

        # 页签
        view.keyPressEvent(_Key(Qt.Key_Tab))
        check(g.settings_page == sui.PAGE_KEYS, "Tab 切到「键位」页")
        view.keyPressEvent(_Key(Qt.Key_Tab))
        check(g.settings_page == sui.PAGE_SETTINGS, "再按 Tab 切回「设置」页")

        # 恢复默认
        view.keyPressEvent(_Key(Qt.Key_Backspace))
        check(abs(view.settings.target_arrow_len - 1.0) < 1e-9
              and abs(view.settings.charge_rate - 87.0) < 1e-9
              and view.settings.aim_line,
              "Backspace 把箭头长度/蓄力速度/开关一起恢复默认")

        # 「重新开始」：重开整场但保留设置
        sens = view.settings.aim_sensitivity
        view.settings.aim_sensitivity = 0.5
        g.shots = 5
        view.mousePressEvent(_FakeBtn(
            QPointF((sui.RESTART_RECT[0] + 8) * s, (sui.RESTART_RECT[1] + 8) * s),
            Qt.LeftButton))
        check(g.shots == 0 and g.state == "aim", "点「重新开始」→ 杆数清零、回到瞄准")
        check(not g.settings_open, "重新开始后面板自动收起")
        check(view.settings.aim_sensitivity == 0.5, "重新开始不动设置（只重开比赛）")
        view.settings.aim_sensitivity = sens
        view._save_settings()          # 内存改回去，磁盘也跟着回去，好让下面的对账成立

        view.open_settings()
        view.keyPressEvent(_Key(Qt.Key_Escape))
        check(not g.settings_open, "Esc 只关面板，不退出程序")

        # 存档能被读回来（写的是同一份 JSON）
        reloaded = Settings.load(settings_file)
        check(reloaded.to_dict() == view.settings.to_dict(), "存档写入即可读回")

        print("[出图]")
        g.reset()
        g.set_elev_index(2)
        g.set_spin(2.0 * B_R_LIMIT, 0.0)      # 越过摩擦锥，右侧红色危险环可见
        view.mousePressEvent(_FakeBtn(QPointF(700 * s, 500 * s), Qt.LeftButton))
        g.power = 0.72
        view.repaint()
        pm = view.grab()
        OUT.parent.mkdir(exist_ok=True)
        pm.save(str(OUT))
        check(pm.width() > 1000 and pm.height() > 600, f"窗口抓图 {pm.width()}x{pm.height()}")
        print("  saved", OUT.name)
        app.quit()

    QTimer.singleShot(700, stage1)
    app.exec()
    print()
    print(f"失败 {len(FAILS)} 项")
    for m in FAILS:
        print("  ✗", m)
    view.sfx.close()
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

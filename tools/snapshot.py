"""离屏出图：把几个关键画面渲染成 PNG，用来检查观感（不弹窗口）。

用法：python tools/snapshot.py [输出目录]
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from game.constants import PH, PW, SPOTS, WIN_H, WIN_W  # noqa: E402
from game.core import STATE_CHARGE, STATE_PLACE, Game  # noqa: E402
from game.render import Renderer  # noqa: E402


def render(game: Game, path: Path, scale: float = 1.0, dpr: float = 1.0) -> None:
    rd = Renderer(scale, dpr)
    rd.build_table()
    pm = QPixmap(round(WIN_W * scale * dpr), round(WIN_H * scale * dpr))
    pm.fill()
    p = QPainter(pm)
    rd.draw(p, game)
    p.end()
    pm.save(str(path))
    print("saved", path.name, pm.size())


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_shots"
    out_dir.mkdir(exist_ok=True)
    QApplication([])

    # 1) 开局瞄准（用游戏自身的默认瞄准点）
    g = Game()
    render(g, out_dir / "1_aim.png")

    # 2) 蓄力中（能看到球杆和力度条）
    g2 = Game()
    g2.set_pointer(SPOTS["pink"][0] + 19.0, PH / 2 + 45.0)
    g2.begin_charge()
    g2.power = 0.68
    render(g2, out_dir / "2_charge.png")

    # 3) 开球后（散球 + 记分板变化）
    g3 = Game()
    g3.begin_charge()
    g3.power = 1.0
    g3.release()
    for _ in range(2400):
        g3.update(1 / 60)
        if not g3.world.moving and g3.state != "roll":
            break
    render(g3, out_dir / "3_break.png")

    # 4) 白球落袋后的摆球状态
    g4 = Game()
    cue = g4.world.cue
    cue.x, cue.y = 60.0, 60.0
    cue.vx, cue.vy = -260.0, -220.0
    g4.rules.begin_shot()
    g4.state = "roll"
    for _ in range(2400):
        g4.update(1 / 60)
        if not g4.world.moving and g4.state != "roll":
            break
    print("state after scratch:", g4.state, "| msg:", g4.message)
    if g4.state != STATE_PLACE:
        # 没进袋就把白球挪进袋口再跑一次
        cue.alive = True
        cue.x, cue.y = 20.0, 20.0
        cue.vx, cue.vy = -80.0, -80.0
        g4.rules.begin_shot()
        g4.state = "roll"
        for _ in range(2400):
            g4.update(1 / 60)
            if not g4.world.moving and g4.state != "roll":
                break
    g4.set_pointer(230.0, 300.0)
    render(g4, out_dir / "4_place.png")

    # 5) 杆法：低杆蓄力，顶部圆盘上击球点偏下
    g5 = Game()
    g5.set_pointer(SPOTS["pink"][0] + 19.0, PH / 2 + 45.0)
    g5.set_spin(0.0, -0.85)
    g5.begin_charge()
    g5.power = 0.72
    render(g5, out_dir / "5_spin.png")

    # 6) 滑杆：击球点推进危险区，圆盘上出现红色环带和风险读数
    g6 = Game()
    g6.set_pointer(SPOTS["pink"][0] + 19.0, PH / 2 + 45.0)
    g6.set_spin(1.16, -0.40)
    g6.begin_charge()
    g6.power = 0.9
    render(g6, out_dir / "9_miscue_ui.png")

    # 7) AI 建议：按 H 之后台面上的虚线瞄准 + 顶部说明
    g7 = Game()
    g7.world = _simple_table()
    g7.rules = __import__("game.rules", fromlist=["Rules"]).Rules(g7.world)
    g7.set_pointer(1000.0, 350.0)
    g7.ai_hint = g7.ai_plan()
    g7.message, g7.message_ttl = f"建议：{g7.ai_hint.label()}", 9.0
    g7.ai_mode = True
    render(g7, out_dir / "10_ai_hint.png")

    # 8) 比赛结束：决赛局打完的结算画面（3 局 2 胜，2:1，所以是第 3 局）
    g8 = Game(best_of=3)
    g8.match.frames_won = [2, 1]
    g8.match.frame_no = 3
    g8.match.over = True
    g8.match.winner = 0
    g8.match.high_breaks = [42, 18]
    g8.rules.scores = [70, 35]
    g8.rules.over = True
    g8.rules.winner = 0
    g8.state = "over"
    g8.message, g8.message_ttl = "", 0.0
    render(g8, out_dir / "11_match_over.png")
    return 0


def _simple_table():
    """摆一个干净的"半台两颗球"局面，给 AI 建议图用。"""
    from game.physics import Ball, World

    return World([
        Ball("cue", 400.0, 350.0, is_cue=True),
        Ball("red", 1000.0, 350.0),
        Ball("blue", SPOTS["blue"][0], SPOTS["blue"][1] - 120.0),
        Ball("black", SPOTS["black"][0], SPOTS["black"][1] + 150.0),
    ])


if __name__ == "__main__":
    raise SystemExit(main())

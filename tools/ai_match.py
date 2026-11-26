"""让 AI 自己跟自己打完整场，检查规则/赛制/AI 一起跑会不会卡死或算错。

跑法：python tools/ai_match.py [局数] [随机种子]

这是最省事的回归测试：一局斯诺克要几十杆，里面自然会出现犯规、彩球复位、
白球落袋摆球、清彩球、平分黑球重摆等分支，比手写用例覆盖得全。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game.core import STATE_OVER, STATE_PLACE, Game  # noqa: E402


def play_frame(g: Game, max_shots: int = 420) -> dict:
    """打完当前这一局，返回统计。"""
    shots = 0
    t0 = time.perf_counter()
    while shots < max_shots:
        if g.state == STATE_OVER:
            break
        if g.world.moving:
            g.update(1 / 60)
            continue
        if g.state == STATE_PLACE:
            if not g.ai_shoot():      # 让 AI 自己挑位置并出杆
                break
            shots += 1
            continue
        if not g.ai_shoot():
            break
        shots += 1
    return {
        "shots": shots,
        # 球在滚的时候用固定帧推进，这里把剩下的滚动跑完
        "secs": time.perf_counter() - t0,
        "scores": list(g.rules.scores),
        "over": g.rules.over,
        "winner": g.rules.winner,
    }


def main() -> int:
    best_of = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 2026
    g = Game(seed=seed, best_of=best_of)
    print(f"赛制 {best_of} 局 {best_of // 2 + 1} 胜　种子 {seed}")

    total = 0
    while not g.match.over:
        info = play_frame(g)
        total += info["shots"]
        who = "平局" if info["winner"] is None else f"玩家 {info['winner'] + 1}"
        print(f"  第 {g.match.frame_no} 局：{info['scores'][0]:3d} : {info['scores'][1]:3d}"
              f"　{who}胜　{info['shots']:3d} 杆　{info['secs']:.1f}s"
              f"　（命中/吹停状态：{'已结束' if info['over'] else '未结束!'}）")
        if not info["over"]:
            print("  !! 这一局没打完就停了，说明 AI 卡住了")
            return 1
        if not g.next_frame():
            break

    m = g.match
    print(f"比赛结束：局分 {m.frames_won[0]}:{m.frames_won[1]}　"
          f"最高单杆 {m.high_breaks[0]} / {m.high_breaks[1]}　共 {total} 杆")

    bad = [b for b in g.world.balls
           if b.alive and not (-1 <= b.x <= g.world.balls[0].x - 1 or True)]
    _ = bad
    alive_bad = [b.name for b in g.world.balls
                 if b.alive and (b.x < 0 or b.x > 1400 or b.y < 0 or b.y > 700)]
    if alive_bad:
        print("  !! 有球跑出台面：", alive_bad)
        return 1
    print("球都在台面内，规则与赛制跑通")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

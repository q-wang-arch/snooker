"""AI 决策耗时基准。

跑法：python tools/ai_timing.py [次数]

台呢摩擦按实测调小之后球滚得久（仿真中位 1600 步），AI 的"枚举候选 → 真打一遍"
策略一度慢到 457ms。这脚本盯的就是这条线：改了物理参数、改了 AI 搜索，
都得回来重跑一次，看看决策耗时有没有退化。
"""

from __future__ import annotations

import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game import ai  # noqa: E402
from game.constants import BALL_R, PHYS_DT, PH, PW  # noqa: E402
from game.core import Game  # noqa: E402


def scatter(rng: random.Random) -> Game:
    """随机打散一桌球，制造"到处都有候选"的最坏局面。"""
    g = Game(seed=1000)
    for b in g.world.balls:
        if not b.is_cue:
            b.x = min(max(b.x + rng.uniform(-200, 200), BALL_R + 2), PW - BALL_R - 2)
            b.y = min(max(b.y + rng.uniform(-120, 120), BALL_R + 2), PH - BALL_R - 2)
    return g


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    rng = random.Random(4242)
    plan_ms: list[float] = []
    sim_ms: list[float] = []
    steps: list[int] = []

    for _ in range(n):
        g = scatter(rng)
        t0 = time.perf_counter()
        ai.plan(g.world, g.rules, rng)
        plan_ms.append((time.perf_counter() - t0) * 1000.0)

        # 单次 simulate 的耗时与步数
        cue = g.world.cue
        targets = ai.legal_targets(g.world, g.rules)
        if not targets:
            continue
        cands = ai.candidates(g.world, cue, targets[0])
        if not cands:
            continue
        t1 = time.perf_counter()
        res = ai.simulate(g.world, cands[0])
        sim_ms.append((time.perf_counter() - t1) * 1000.0)
        steps.append(res["steps"])

    def stat(v: list[float]) -> str:
        return (f"中位 {statistics.median(v):7.1f} ms   均值 {statistics.fmean(v):7.1f} ms"
                f"   最坏 {max(v):7.1f} ms   最快 {min(v):6.1f} ms")

    print(f"AI plan() 耗时（{len(plan_ms)} 次）\n  {stat(plan_ms)}")
    if sim_ms:
        print(f"单次 simulate() 耗时：{stat(sim_ms)}")
    if steps:
        cap = ai.simulate.__defaults__[0]
        print(f"simulate 步数：中位 {int(statistics.median(steps))} / "
              f"最大 {max(steps)}（上限 {cap} = {cap * PHYS_DT:.1f}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

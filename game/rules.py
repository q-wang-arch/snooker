"""斯诺克规则与计分。

覆盖：目标球顺序（红→彩→红…，红球清完后按黄绿棕蓝粉黑）、进球得分、
犯规判定与罚分、犯规打进彩球复位、白球落袋后自由摆球（限 D 区）、平分加赛黑球；
以及跨局的赛制（几局几胜）、每方单杆最高分。

刻意简化（不影响可玩性，README 里有说明）：
  · 不做 free ball / miss 判罚 / 连续三次未击中目标球的判负；
  · 不做自由球与"做斯诺克"相关的选球限制。
"""

from __future__ import annotations

from .constants import BALL_D, BALL_LABELS, BALL_R, BALL_VALUES, PW, PH, SEQUENCE, SPOTS
from .physics import Ball, World


class Match:
    """一场比赛的跨局状态：局分、单杆最高分、当前第几局。

    一局内部的分数在 Rules 里（每局重开一个 Rules），这里只留跨局的东西。
    """

    def __init__(self, best_of: int = 1):
        self.best_of = max(1, int(best_of))
        self.frames_won = [0, 0]
        self.high_breaks = [0, 0]   # 全场最高单杆（每方一条）
        self.frame_no = 1
        self.frame_winner: int | None = None
        self.over = False
        self.winner: int | None = None

    @property
    def frames_needed(self) -> int:
        return self.best_of // 2 + 1

    @property
    def breaker(self) -> int:
        """本局开球的人：每局轮换（不搞"赢家连开"那套，省得优势滚雪球）。"""
        return (self.frame_no - 1) % 2

    def record_frame(self, winner: int | None) -> None:
        self.frame_winner = winner
        if winner is None:
            return
        self.frames_won[winner] += 1
        if self.frames_won[winner] >= self.frames_needed:
            self.over = True
            self.winner = winner

    def can_start_next_frame(self) -> bool:
        return not self.over

    def next_frame(self) -> None:
        self.frame_no += 1
        self.frame_winner = None


class Rules:
    def __init__(self, world: World, match: Match | None = None):
        self.world = world
        self.match = match if match is not None else Match(1)
        self.scores = [0, 0]
        self.breaks = [0, 0]      # 当前这一杆（visit）的连续得分
        self.turn = self.match.breaker
        self.expect_red = True    # 红球阶段：红 → 彩 → 红
        self.seq_i = 0            # 红球清完后按 SEQUENCE 依次打
        self.hit_first: Ball | None = None
        self.potted: list[Ball] = []
        self.ball_on = "red"      # 本杆开始时认定的目标球，结算时不能重算
        self.over = False         # 本局是否结束
        self.winner: int | None = None

    # ---------------- 查询 ----------------
    def reds_left(self) -> int:
        return sum(1 for b in self.world.balls if b.alive and b.name == "red")

    def target(self) -> str:
        """当前目标：'red' / 'any_color' / 具体彩球名。"""
        if self.reds_left() > 0:
            return "red" if self.expect_red else "any_color"
        if not self.expect_red:
            # 最后一颗红球刚进袋，还欠一次任意彩球
            return "any_color"
        return SEQUENCE[self.seq_i] if self.seq_i < len(SEQUENCE) else "black"

    def target_label(self) -> str:
        t = self.target()
        return "任意彩球" if t == "any_color" else BALL_LABELS[t]

    def points_remaining(self) -> int:
        reds = self.reds_left()
        if reds:
            return reds * 8 + 27
        return sum(BALL_VALUES[n] for n in SEQUENCE[self.seq_i:])

    # ---------------- 一杆的生命周期 ----------------
    def begin_shot(self) -> None:
        self.hit_first = None
        self.potted = []
        # 关键：目标球在本杆开始时定格。结算时球已经落袋，再算一次会算错。
        self.ball_on = self.target()

    def note_contact(self, a: Ball, b: Ball) -> None:
        if self.hit_first is not None:
            return
        if a.is_cue:
            self.hit_first = b
        elif b.is_cue:
            self.hit_first = a

    def note_pot(self, ball: Ball) -> None:
        self.potted.append(ball)

    def end_shot(self) -> dict:
        target = self.ball_on
        first = self.hit_first
        cue_potted = any(b.is_cue for b in self.potted)
        potted = [b for b in self.potted if not b.is_cue]
        reds = [b for b in potted if b.name == "red"]
        colors = [b for b in potted if b.name in SEQUENCE]

        target_val = 4 if target in ("red", "any_color") else BALL_VALUES[target]
        fouls: list[tuple[str, int]] = []

        def foul(desc: str, pen: float) -> None:
            fouls.append((desc, max(4, int(pen))))

        if first is None:
            foul("空杆，白球没碰到任何球", target_val)
        elif not self._legal_first(first):
            foul(f"白球先碰到{BALL_LABELS[first.name]}",
                 max(target_val, BALL_VALUES[first.name]))
        if cue_potted:
            foul("白球落袋", target_val)

        if target == "red":
            if colors:
                foul(f"打进{BALL_LABELS[colors[0].name]}",
                     max(target_val, max(BALL_VALUES[c.name] for c in colors)))
        elif target == "any_color":
            if reds:
                foul("该打彩球却打进红球", max(target_val, 1))
            if len(colors) > 1:
                foul("一杆打进多颗彩球",
                     max(target_val, max(BALL_VALUES[c.name] for c in colors)))
        else:
            if reds:
                foul("红球已经打完，不能再打红球", 7)
            wrong = [c for c in colors if c.name != target]
            if wrong:
                foul(f"打错球，进的是{BALL_LABELS[wrong[0].name]}",
                     max(target_val, max(BALL_VALUES[c.name] for c in wrong)))

        if fouls:
            return self._apply_foul(fouls, colors, cue_potted)
        return self._apply_legal(target, reds, colors, cue_potted)

    # ---------------- 分支 ----------------
    def _result(self, msg: str, cue_in_hand: bool, foul: bool = False,
                penalty: int = 0) -> dict:
        return {
            "foul": foul,
            "penalty": penalty,
            "message": msg,
            "cue_in_hand": cue_in_hand,
            "over": self.over,              # 兼容旧字段：本局是否结束
            "frame_over": self.over,
            "match_over": self.match.over,
            "winner": self.winner,
        }

    def _apply_foul(self, fouls, colors, cue_potted: bool) -> dict:
        desc, penalty = max(fouls, key=lambda x: x[1])
        striker = self.turn
        self.breaks[striker] = 0
        self.turn = 1 - striker
        self.breaks[self.turn] = 0
        self.scores[self.turn] += penalty
        # 犯规时打进的彩球全部回位；红球不回位
        for c in sorted(colors, key=lambda b: -BALL_VALUES[b.name]):
            self.respot(c)
        if self.reds_left() > 0:
            self.expect_red = True
        return self._result(f"犯规：{desc}　对手 +{penalty}", cue_potted,
                            foul=True, penalty=penalty)

    def _apply_legal(self, target: str, reds, colors, cue_potted: bool) -> dict:
        me = self.turn
        points = 0
        msg = ""

        if target == "red":
            if reds:
                points = len(reds)
                self.expect_red = False
                msg = f"进红球 +{points}"
            else:
                msg = "没进球，换人"
                self._switch()
        elif target == "any_color":
            if colors:
                points = BALL_VALUES[colors[0].name]
                self.expect_red = True
                # 红球阶段打进的彩球要摆回原位
                for c in colors:
                    self.respot(c)
                msg = f"进{BALL_LABELS[colors[0].name]} +{points}"
            else:
                self.expect_red = True
                msg = "没进球，换人"
                self._switch()
        else:
            if colors:
                points = BALL_VALUES[target]
                self.seq_i += 1
                msg = f"进{BALL_LABELS[target]} +{points}"
                if self.seq_i >= len(SEQUENCE) and not self._tie_break_black():
                    self._finish()
            else:
                msg = "没进球，换人"
                self._switch()

        if points:
            self.scores[me] += points
            self.breaks[me] += points
            # 单杆最高分：每一分都顺手冲一下纪录，不用等这一杆结束
            if self.breaks[me] > self.match.high_breaks[me]:
                self.match.high_breaks[me] = self.breaks[me]

        return self._result(msg, cue_potted)

    def _switch(self) -> None:
        self.turn = 1 - self.turn
        self.breaks[self.turn] = 0

    def _tie_break_black(self) -> bool:
        """黑球进完但比分相同：黑球重摆，继续打（正式规则做法）。"""
        if self.scores[0] != self.scores[1]:
            return False
        black = next((b for b in self.world.balls if b.name == "black"), None)
        if black is None:
            return False
        self.seq_i -= 1
        self.respot(black)
        return True

    def _finish(self) -> None:
        self.over = True
        if self.scores[0] == self.scores[1]:
            self.winner = None
        else:
            self.winner = 0 if self.scores[0] > self.scores[1] else 1
        self.match.record_frame(self.winner)

    def _legal_first(self, ball: Ball) -> bool:
        t = self.ball_on
        if t == "red":
            return ball.name == "red"
        if t == "any_color":
            return ball.name in SEQUENCE
        return ball.name == t

    # ---------------- 摆球 ----------------
    def respot(self, ball: Ball) -> None:
        """彩球回位，按 WPBSA 规则三步走：

        ① 放回自己的点；
        ② 自己的点被占 → 放到"分值最高且空着"的彩球点；
        ③ 所有点都被占 → 放在「自己的点 ↔ 顶库」这条直线上，尽可能靠近自己的点。

        （旧版错在 ② 挂了个规则里没有的"台面中心"候选，③ 又跑到粉球点的中线上去了。）
        """
        ball.alive = True
        ball.stop()
        own = SPOTS[ball.name]
        if self.world.free_spot(own[0], own[1], ignore=ball):
            ball.x, ball.y = own
            return
        for name in reversed(SEQUENCE):          # 黑 → 粉 → 蓝 → 棕 → 绿 → 黄
            if name == ball.name:
                continue
            x, y = SPOTS[name]
            if self.world.free_spot(x, y, ignore=ball):
                ball.x, ball.y = x, y
                return
        # ③ 先朝顶库（+x）方向找，全堵死了才退一步往反方向找。
        # 步长必须略大于 free_spot 的间隙要求（BALL_D + 0.8），否则每次都会白跳一格。
        step = BALL_D + 0.9
        for sign in (1.0, -1.0):
            for k in range(1, 260):
                x = own[0] + sign * k * step
                if not BALL_R <= x <= PW - BALL_R:
                    break
                if self.world.free_spot(x, own[1], ignore=ball):
                    ball.x, ball.y = x, own[1]
                    return
        ball.x, ball.y = own

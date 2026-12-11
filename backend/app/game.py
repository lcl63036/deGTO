"""GTO策略学习内核：手牌流程、投入校验、积分池、亮牌、淘汰与名次。"""
import asyncio
import random
import time

from . import cards as C
from . import bots
from .config import (
    ACTION_TIMEOUT, BOT_THINK_MIN, BOT_THINK_MAX, DEAL_GAP,
    HAND_GAP, NO_HUMAN_GRACE, SETTLE_GAP, SHOWDOWN_GAP, MAX_SEATS, points_for,
    ENTERTAINMENT_END_BB, BONUS_FLAT, BONUS_BOMB_CAP, BONUS_LUCKY_CAP,
)

STREET_CN = {
    "preflop": "翻前",
    "flop": "翻牌",
    "turn": "转牌",
    "river": "河牌",
    "showdown": "亮牌",
    "settle": "结算",
}


class GameEngine:
    def __init__(self, room):
        self.room = room
        self.participants = 0
        self.hand_no = 0
        self.hand_uids = []
        self.deck = []
        self.community = []
        self.street = "preflop"
        self.current_bet = 0
        self.min_raise = 0
        self.street_raised = False   # 当前街是否已有人加注（用于区分 Open / Raise）
        self.button_seat = None
        self.sb_seat = None
        self.bb_seat = None
        self.acting_uid = None
        self.actor_deadline = None
        self.revealed = False
        self.reveal_window = False
        self.reveal_deadline = None
        self.showdown_winners = []
        self.action_log = []
        self.winners = []
        self._action_event = None
        self._pending = None
        self._force_fold = set()
        self._no_human_deadline = None
        self._auto_end_requested = False
        self._watchdog_task = None
        # 娱乐模式：幸运手牌 / 炸弹位 / 炸弹池
        self.entertainment = bool(room.config.get("entertainment", False))
        self.lucky_cards = []
        self.bomb_seat = None
        self.bomb_pot = False
        self.bomb_active = True

    # ---------------- 基础查询 ----------------
    def _hp(self):
        return [self.room.players[u] for u in self.hand_uids if u in self.room.players]

    def _live(self):
        return [p for p in self._hp() if not p.folded]

    def _actionable(self):
        return [p for p in self._live() if not p.all_in and p.chips > 0]

    def _player(self, uid):
        return self.room.players.get(uid)

    # ---------------- 主循环 ----------------
    async def run(self):
        self._watchdog_task = asyncio.create_task(self._human_watchdog())
        try:
            while self.room.phase == "playing":
                alive = [p for p in self.room.seated_players() if not p.eliminated and p.chips > 0]
                if len(alive) <= 1 or self._auto_end_requested:
                    await self._finish_game(alive)
                    break
                await self._play_hand()
                if self.room.phase != "playing":
                    break
                if self._auto_end_requested:
                    alive = [p for p in self.room.seated_players() if not p.eliminated and p.chips > 0]
                    await self._finish_game(alive)
                    break
                if self.room.blind.after_hand():
                    await self.room.emit("blind_update", self.room.blind_payload())
                    # 娱乐模式：升到 1 万级别后只停止炸弹玩法，比赛继续
                    if self.entertainment and self.bomb_active and self.room.blind.bb >= ENTERTAINMENT_END_BB:
                        self.bomb_active = False
                        self.bomb_seat = None
                        self.bomb_pot = False
                        await self.room.emit("toast", {
                            "level": "info",
                            "msg": "已升至 1 万级别，炸弹玩法结束（幸运手牌等奖励继续）",
                        })
                        await self.room.broadcast_state()
                await asyncio.sleep(HAND_GAP)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - 防御性日志
            import logging
            logging.getLogger("card").exception("游戏循环异常: %s", exc)
            self.room.phase = "waiting"
            await self.room.broadcast_state()
        finally:
            if self._watchdog_task is not None:
                self._watchdog_task.cancel()
                self._watchdog_task = None

    def _active_humans(self):
        return [
            p for p in self.room.players.values()
            if not p.is_bot and not p.eliminated and not p.left
        ]

    def has_active_humans(self):
        return bool(self._active_humans())

    async def stop_no_humans(self):
        """牌桌上已无真人玩家：立即结束比赛，按当前积分结算。"""
        if self.room.phase != "playing" or self._active_humans():
            return
        self._auto_end_requested = True
        self._no_human_deadline = None
        # 本手已投入退回，避免弃局结算影响名次
        for p in self._hp():
            if p.left:
                p.total_bet = 0
                p.street_bet = 0
                continue
            p.chips += p.total_bet
            p.total_bet = 0
            p.street_bet = 0
        self._force_fold.clear()
        if self._action_event is not None:
            self._pending = {"action": "fold"}
            self._action_event.set()
        await self._finish_game([])

    async def _human_watchdog(self):
        """兜底：无真人玩家且 60 秒内无人回来时直接结束比赛。"""
        try:
            while self.room.phase == "playing":
                if self._active_humans():
                    if self._no_human_deadline is not None:
                        self._no_human_deadline = None
                        self._auto_end_requested = False
                        await self.room.emit("toast", {
                            "level": "success",
                            "msg": "真人玩家已回到牌桌，比赛继续",
                        })
                        await self.room.broadcast_state()
                else:
                    if self._no_human_deadline is None:
                        self._no_human_deadline = time.time() + NO_HUMAN_GRACE
                        await self.room.emit("toast", {
                            "level": "info",
                            "msg": f"已无真人玩家，{NO_HUMAN_GRACE} 秒后自动结束比赛",
                        })
                        await self.room.broadcast_state()
                    elif time.time() >= self._no_human_deadline:
                        await self.room.emit("toast", {
                            "level": "info",
                            "msg": "已无真人玩家，比赛自动结束",
                        })
                        await self.stop_no_humans()
                        return
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise

    # ---------------- 单手牌 ----------------
    async def _play_hand(self):
        # 新一手开始：关闭上一手的弃牌展示窗口
        self.reveal_window = False
        self.reveal_deadline = None
        self.showdown_winners = []
        for p in self.room.players.values():
            p.fold_reveal = False
            if p.eliminated:
                p.cards = []

        self.hand_no += 1
        self.deck = C.shuffled_deck()
        self.community = []
        self.street = "preflop"
        self.revealed = False
        self.action_log = []
        self.winners = []
        self.current_bet = 0
        self.min_raise = self.room.blind.bb

        players = [p for p in self.room.seated_players() if not p.eliminated and p.chips > 0]
        players.sort(key=lambda p: p.seat)
        if len(players) < 2:
            return
        self.hand_uids = [p.uid for p in players]
        for p in players:
            p.reset_hand_state()
            p.chips_before = p.chips

        # 娱乐模式：开局抽取幸运手牌与炸弹位，并全程公示
        self.entertainment = bool(self.room.config.get("entertainment", False))
        self._draw_entertainment(players)

        self._move_button(players)
        self.bomb_pot = bool(self.entertainment and self.button_seat == self.bomb_seat)
        if self.bomb_pot:
            self._post_bomb_ante(players)
        else:
            self._post_blinds(players)
        for p in players:
            p.cards = [self.deck.pop(), self.deck.pop()]

        await self.room.emit("hand_start", {
            "hand_no": self.hand_no,
            "button_seat": self.button_seat,
            "sb_seat": self.sb_seat,
            "bb_seat": self.bb_seat,
            "players": len(players),
            "blinds": {"sb": self.room.blind.sb, "bb": self.room.blind.bb},
            "bomb_pot": self.bomb_pot,
            "bomb_seat": self.bomb_seat,
            "lucky_cards": list(self.lucky_cards),
        })
        for p in players:
            if not p.is_bot:
                await self.room.manager.send(p.uid, {
                    "type": "deal_hole",
                    "hand_no": self.hand_no,
                    "cards": p.cards,
                })
                # 幸运手牌只私下提示持牌者本人，其他人不可见
                if self.entertainment and self._lucky_hit(p.cards):
                    await self.room.manager.send(p.uid, {
                        "type": "lucky_hand",
                        "hand_no": self.hand_no,
                    })
        await self.room.broadcast_state()
        await asyncio.sleep(DEAL_GAP)

        if self.bomb_pot:
            # 炸弹池：跳过翻前，直接发翻牌进入正常下注
            await self._deal_street("flop", 3)
            if self.room.phase != "playing":
                return
            if len(self._live()) >= 2:
                await self.betting_round("flop")
            if self.room.phase != "playing":
                return
            rest_streets = (("turn", 1), ("river", 1))
        else:
            await self.betting_round("preflop")
            if self.room.phase != "playing":
                return
            rest_streets = (("flop", 3), ("turn", 1), ("river", 1))

        for name, count in rest_streets:
            if self.room.phase != "playing":
                return
            if len(self._live()) <= 1:
                break
            await self._deal_street(name, count)
            if len(self._actionable()) <= 1:
                await asyncio.sleep(DEAL_GAP)
                continue
            await self.betting_round(name)
            if self.room.phase != "playing":
                return

        if self.room.phase != "playing":
            return
        if len(self._live()) >= 2:
            await self._showdown()
        if self.room.phase != "playing":
            return
        await self._settle()
        await asyncio.sleep(2.0)

    # ---------------- 底分 / 按钮 ----------------
    def _next_seat(self, seat, players):
        seats = sorted(p.seat for p in players)
        if seat is None:
            return seats[0]
        for s in seats:
            if s > seat:
                return s
        return seats[0]

    def _move_button(self, players):
        self.button_seat = self._next_seat(self.button_seat, players)
        if len(players) == 2:
            self.sb_seat = self.button_seat
            self.bb_seat = self._next_seat(self.button_seat, players)
        else:
            self.sb_seat = self._next_seat(self.button_seat, players)
            self.bb_seat = self._next_seat(self.sb_seat, players)

    def _post_blinds(self, players):
        by_seat = {p.seat: p for p in players}
        sb = by_seat.get(self.sb_seat)
        bb = by_seat.get(self.bb_seat)
        if sb:
            self._put_in(sb, self.room.blind.sb)
            sb.last_action = "小底分"
        if bb:
            self._put_in(bb, self.room.blind.bb)
            bb.last_action = "大底分"
        self.current_bet = max((p.street_bet for p in players), default=0)
        self.min_raise = self.room.blind.bb

    def _lucky_hit(self, cards):
        """底牌是否为幸运手牌：只比点数，同花色不算。"""
        if not self.lucky_cards or len(cards or []) != 2:
            return False
        ranks = sorted(C.card_rank(c) for c in cards)
        lucky_ranks = sorted(C.card_rank(c) for c in self.lucky_cards)
        suits = {C.card_suit(c) for c in cards}
        return ranks == lucky_ranks and len(suits) == 2

    def _draw_entertainment(self, players):
        """娱乐模式：抽取幸运手牌（精确两张底牌）与炸弹位，炸弹位玩家离桌/淘汰后下一手重抽。"""
        if not self.entertainment:
            self.lucky_cards = []
            self.bomb_seat = None
            return
        if len(self.lucky_cards) != 2:
            self.lucky_cards = random.sample(C.new_deck(), 2)
        if not self.bomb_active or self.room.blind.bb >= ENTERTAINMENT_END_BB:
            self.bomb_active = False
            self.bomb_seat = None
            return
        seats = sorted(p.seat for p in players)
        if self.bomb_seat not in seats:
            self.bomb_seat = random.choice(seats)

    def _post_bomb_ante(self, players):
        """炸弹池：每人只投入 1 个 BB，跳过翻前直接发翻牌。"""
        ante = self.room.blind.bb
        for p in players:
            pay = min(ante, p.chips)
            if pay <= 0:
                continue
            p.chips -= pay
            p.total_bet += pay
            if p.chips == 0:
                p.all_in = True
            p.last_action = "炸弹"
        self.current_bet = 0
        self.min_raise = ante
        # 炸弹池没有大小底分，避免 UI 显示 SB/BB 标识
        self.sb_seat = None
        self.bb_seat = None

    @staticmethod
    def _put_in(p, amount):
        pay = min(amount, p.chips)
        p.chips -= pay
        p.street_bet += pay
        p.total_bet += pay
        if p.chips == 0:
            p.all_in = True

    # ---------------- 投入轮 ----------------
    def _first_actor(self, street):
        hp = self._hp()
        if street == "preflop":
            if len([p for p in hp if not p.folded]) == 2:
                return self._find_actor(self.button_seat, inclusive=True)
            return self._find_actor(self.bb_seat, inclusive=False)
        return self._find_actor(self.button_seat, inclusive=False)

    def _find_actor(self, start_seat, inclusive=False):
        by_seat = {p.seat: p for p in self._hp() if not p.folded and not p.all_in and p.chips > 0}
        if start_seat is None:
            start_seat = -1
        start = 0 if inclusive else 1
        for offset in range(start, MAX_SEATS + start):
            seat = (start_seat + offset) % MAX_SEATS
            p = by_seat.get(seat)
            if p and (not p.acted or p.street_bet < self.current_bet):
                return p
        return None

    async def betting_round(self, street):
        self.street = street
        self.street_raised = False
        if street != "preflop":
            for p in self._hp():
                p.street_bet = 0
                p.acted = False
                p.last_action = None
            self.current_bet = 0
            self.min_raise = self.room.blind.bb

        actionable = self._actionable()
        if not actionable:
            return
        if len(actionable) == 1 and actionable[0].street_bet >= self.current_bet:
            return

        actor = self._first_actor(street)
        guard = 0
        while actor is not None and guard < 200:
            guard += 1
            if len(self._live()) <= 1:
                break
            await self._request_action(actor)
            if self.room.phase != "playing":
                return
            actor = self._find_actor(actor.seat, inclusive=False)
        self.acting_uid = None
        self.actor_deadline = None

    async def _request_action(self, p):
        self.acting_uid = p.uid
        self.actor_deadline = time.time() + ACTION_TIMEOUT
        await self.room.broadcast_state()

        if p.is_bot:
            await asyncio.sleep(random.uniform(BOT_THINK_MIN, BOT_THINK_MAX))
            if self.room.phase != "playing":
                return
            decision = bots.decide(p.bot_type, self._bot_ctx(p))
            ok, act, _ = self._validate(p, decision.get("action"), decision.get("amount"))
            if not ok:
                act = {"action": "check"} if self.current_bet <= p.street_bet else {"action": "call"}
            self._apply_action(p, act)
        else:
            act = None
            if p.uid in self._force_fold:
                self._force_fold.discard(p.uid)
                act = {"action": "fold"}
            else:
                self._action_event = asyncio.Event()
                self._pending = None
                try:
                    await asyncio.wait_for(self._action_event.wait(), timeout=ACTION_TIMEOUT)
                    act = self._pending
                except asyncio.TimeoutError:
                    await self.room.emit("timeout_notice", {"uid": p.uid, "name": p.nickname})
                    act = {"action": "fold"}
                self._action_event = None
                self._pending = None
            if act:
                self._apply_action(p, act)

        self.acting_uid = None
        self.actor_deadline = None
        await self.room.broadcast_state()

    def _validate(self, p, action, amount):
        action = (action or "").lower()
        to_call = max(0, self.current_bet - p.street_bet)
        if action == "fold":
            return True, {"action": "fold"}, ""
        if action == "check":
            if to_call > 0:
                return False, None, "当前需要 Call 或 Fold"
            return True, {"action": "check"}, ""
        if action == "call":
            if to_call == 0:
                return True, {"action": "check"}, ""
            return True, {"action": "call"}, ""
        if action == "allin":
            return True, {"action": "allin"}, ""
        if action == "raise":
            max_target = p.street_bet + p.chips
            if max_target <= self.current_bet:
                return False, None, "积分不足，无法 Raise"
            try:
                target = int(amount)
            except (TypeError, ValueError):
                return False, None, "投入金额无效"
            target = min(target, max_target)
            if target <= self.current_bet:
                return False, None, "投入需高于当前投入"
            if target < self.current_bet + self.min_raise and target < max_target:
                return False, None, f"最少 Raise 到 {self.current_bet + self.min_raise}"
            return True, {"action": "raise", "amount": target}, ""
        return False, None, "未知操作"

    def submit_action(self, uid, action, amount):
        if self.room.phase != "playing" or self._action_event is None:
            return False, "当前不能行动"
        p = self._player(uid)
        if p is None or uid != self.acting_uid:
            return False, "还没轮到你行动"
        ok, act, msg = self._validate(p, action, amount)
        if not ok:
            return False, msg
        self._pending = act
        self._action_event.set()
        return True, ""

    def notify_leave(self, p):
        """玩家离桌：若正在等待其行动，立即按放弃处理。"""
        if self.acting_uid == p.uid:
            self._force_fold.add(p.uid)
            if self._action_event is not None:
                self._pending = {"action": "fold"}
                self._action_event.set()

    def _apply_action(self, p, act):
        kind = act["action"]
        old_bet = p.street_bet
        to_call = max(0, self.current_bet - p.street_bet)
        pay = 0
        label = ""

        if kind == "fold":
            p.folded = True
            p.acted = True
            label = "Fold"
        elif kind == "check":
            p.acted = True
            label = "Check"
        else:
            if kind == "call":
                target = old_bet + min(to_call, p.chips)
            elif kind == "allin":
                target = old_bet + p.chips
            else:
                target = min(int(act.get("amount", 0)), old_bet + p.chips)
            pay = target - old_bet
            if pay > 0:
                p.chips -= pay
                p.street_bet = target
                p.total_bet += pay
            if p.chips == 0:
                p.all_in = True
            if p.street_bet > self.current_bet:
                inc = p.street_bet - self.current_bet
                self.current_bet = p.street_bet
                if inc >= self.min_raise:
                    self.min_raise = inc
                    for q in self._hp():
                        if q is not p and not q.folded and not q.all_in:
                            q.acted = False
                if p.all_in:
                    label = "全下"
                elif self.street == "preflop" and not self.street_raised:
                    label = "Open"
                else:
                    label = "Raise"
                self.street_raised = True
            else:
                label = "全下" if p.all_in else ("Call" if pay > 0 else "Check")
            p.acted = True

        p.last_action = label
        self.action_log.append({
            "street": STREET_CN.get(self.street, self.street),
            "uid": p.uid,
            "name": p.nickname,
            "action": label,
            "amount": pay,
        })

    def _bot_ctx(self, p):
        hp = self._hp()
        return {
            "street": self.street,
            "cards": list(p.cards),
            "community": list(self.community),
            "chips": p.chips,
            "street_bet": p.street_bet,
            "current_bet": self.current_bet,
            "min_raise": self.min_raise,
            "pot": sum(q.total_bet for q in hp),
            "big_blind": self.room.blind.bb,
            "to_call": max(0, self.current_bet - p.street_bet),
            "active_count": len([q for q in hp if not q.folded]),
        }

    # ---------------- 发牌 / 亮牌 ----------------
    async def _deal_street(self, street, count):
        new_cards = [self.deck.pop() for _ in range(count)]
        self.community += new_cards
        self.street = street
        for p in self._hp():
            p.street_bet = 0
            p.acted = False
            p.last_action = None
        self.current_bet = 0
        self.min_raise = self.room.blind.bb
        await self.room.emit("deal_public", {
            "street": street,
            "new": new_cards,
            "community": list(self.community),
        })
        await self.room.broadcast_state()
        await asyncio.sleep(DEAL_GAP)

    async def _showdown(self):
        live = self._live()
        self.revealed = True
        results = []
        for p in live:
            ev = C.evaluate_best(p.cards + self.community)
            p.eval = ev
            results.append({
                "uid": p.uid,
                "name": p.nickname,
                "seat": p.seat,
                "cards": p.cards,
                "hand": ev["name"],
                "cat": ev["cat"],
            })
        await self.room.emit("showdown_result", {
            "community": list(self.community),
            "results": results,
        })
        await self.room.broadcast_state()
        await asyncio.sleep(SHOWDOWN_GAP)

    # ---------------- 结算 ----------------
    def _build_pots(self):
        hp = self._hp()
        levels = sorted({p.total_bet for p in hp if p.total_bet > 0})
        pots = []
        prev = 0
        for lv in levels:
            amount = sum(max(0, min(p.total_bet, lv) - prev) for p in hp)
            eligible = [p for p in hp if p.total_bet >= lv and not p.folded]
            if amount > 0:
                if pots and [x.uid for x in pots[-1]["eligible"]] == [x.uid for x in eligible]:
                    pots[-1]["amount"] += amount
                else:
                    pots.append({"amount": amount, "eligible": eligible})
            prev = lv
        return pots

    def live_pots(self):
        hp = self._hp()
        levels = sorted({p.total_bet for p in hp if p.total_bet > 0})
        out = []
        prev = 0
        for lv in levels:
            amount = sum(max(0, min(p.total_bet, lv) - prev) for p in hp)
            eligible = sum(1 for p in hp if p.total_bet >= lv and not p.folded)
            if amount > 0:
                out.append({"amount": amount, "eligible": eligible})
            prev = lv
        return out

    def _winner_order(self, winners):
        return sorted(winners, key=lambda p: (p.seat - (self.button_seat or 0) - 1) % MAX_SEATS)

    def _best_winners(self, eligible):
        best = None
        winners = []
        for p in eligible:
            ev = p.eval or C.evaluate_best(p.cards + self.community)
            p.eval = ev
            if best is None or ev["cat"] > best["cat"] or (
                ev["cat"] == best["cat"] and tuple(ev["tb"]) > tuple(best["tb"])
            ):
                best = ev
                winners = [p]
            elif ev["cat"] == best["cat"] and tuple(ev["tb"]) == tuple(best["tb"]):
                winners.append(p)
        return winners

    def _bonus_hits(self, main_uids):
        """娱乐模式奖励判定：四条 / 同花顺 / 幸运手牌 / 27 / 炸弹局，命中只奖励一次。"""
        if not self.entertainment or not main_uids:
            return [], 0, []
        winners = [self.room.players[u] for u in main_uids if u in self.room.players]
        if not winners:
            return [], 0, []
        labels = []
        # 其余玩家全部 Fold、未到摊牌时，用当前公共牌评估赢家牌型，
        # 保证提前成型的同花顺 / 四条同样计入奖励
        for w in winners:
            if w.eval is None and len(w.cards or []) == 2 and self.community:
                w.eval = C.evaluate_best(list(w.cards) + list(self.community))
        cats = {w.eval["cat"] for w in winners if w.eval}
        if 8 in cats:
            labels.append("同花顺")
        if 7 in cats:
            labels.append("四条")
        for w in winners:
            cards = list(w.cards or [])
            if len(cards) != 2:
                continue
            ranks = sorted(C.card_rank(c) for c in cards)
            suits = {C.card_suit(c) for c in cards}
            # 幸运手牌只看点数；赢家两张底牌同花色时不算
            if self._lucky_hit(cards) and "幸运手牌" not in labels:
                labels.append("幸运手牌")
            # 27o：点数 2+7，且两张底牌必须杂色（同花色不算）
            if ranks == [2, 7] and len(suits) == 2 and "27" not in labels:
                labels.append("27")
        if self.bomb_pot:
            labels.insert(0, "炸弹局")
        if not labels:
            return [], 0, []
        # 奖励规则（多项命中不叠加，只发一次）：
        # 炸弹局：参与人数 × 1 个大盲，上限 1 万
        # 幸运手牌：额外奖励一个底池，上限 3 万
        # 27 / 同花顺 / 四条：固定奖励 1 万
        if self.bomb_pot:
            participants = len([p for p in self._hp() if not p.left])
            amount = min(participants * self.room.blind.bb, BONUS_BOMB_CAP)
        elif "幸运手牌" in labels:
            # 底池只算对手投入，自己的下注在无人跟注时会被退回，不计入底池
            won_uids = set(main_uids)
            others = sum(p.total_bet for p in self._hp() if p.uid not in won_uids)
            amount = min(others, BONUS_LUCKY_CAP)
        else:
            amount = BONUS_FLAT
        return labels, amount, list(main_uids)

    async def _settle(self):
        if self.room.phase != "playing":
            return
        hp = self._hp()
        live = [p for p in hp if not p.folded]
        before = {p.uid: p.chips for p in hp}
        pots = self._build_pots()
        pot_records = []
        self.winners = []
        win_uids = set()
        main_uids = []

        for pot in pots:
            eligible = pot["eligible"] or live
            if not eligible:
                continue
            if len(live) == 1:
                winners = [live[0]]
            else:
                winners = self._best_winners(eligible)
            winners = self._winner_order(winners)
            if not main_uids:
                main_uids = [w.uid for w in winners]
            share = pot["amount"] // len(winners)
            remainder = pot["amount"] - share * len(winners)
            for i, w in enumerate(winners):
                gain = share + (1 if i < remainder else 0)
                w.chips += gain
                win_uids.add(w.uid)
                if w.uid not in self.winners:
                    self.winners.append(w.uid)
            pot_records.append({
                "amount": pot["amount"],
                "winners": [w.nickname for w in winners],
                "hand": (winners[0].eval["name"] if len(live) > 1 and winners[0].eval else "其余玩家 Fold"),
            })

        # 娱乐模式额外奖励：命中时按一个底池平均发给主池赢家（只发一次）
        bonus_labels, bonus_amount, bonus_uids = self._bonus_hits(main_uids)
        if bonus_labels and bonus_amount > 0 and bonus_uids:
            share = bonus_amount // len(bonus_uids)
            remainder = bonus_amount - share * len(bonus_uids)
            for i, u in enumerate(bonus_uids):
                w = self.room.players.get(u)
                if w:
                    w.chips += share + (1 if i < remainder else 0)

        # 命中娱乐奖励的赢家必须摊牌：无论摊牌还是其余玩家全部 Fold，
        # 同花顺 / 四条 / 幸运手牌 / 27 / 炸弹局 收池都要亮出底牌
        if bonus_labels:
            for u in main_uids:
                w = self.room.players.get(u)
                if w and w.cards:
                    w.bonus_reveal = True

        for p in hp:
            p.is_winner = p.uid in win_uids

        # 摊牌比牌分出胜负时，记录展示所需的牌型与最佳五张
        self.showdown_winners = []
        if self.revealed:
            for uid in main_uids:
                w = self.room.players.get(uid)
                if not w or not w.eval:
                    continue
                self.showdown_winners.append({
                    "uid": w.uid,
                    "name": w.nickname,
                    "seat": w.seat,
                    "hand": w.eval["name"],
                    "cards": list(w.eval["best"]),
                })

        record = {
            "hand_no": self.hand_no,
            "time": int(time.time()),
            "street": STREET_CN.get(self.street, self.street),
            "community": list(self.community),
            "pots": pot_records,
            "total_pot": sum(pot["amount"] for pot in pots),
            "players": [],
            "actions": list(self.action_log),
            "winner_names": [self.room.players[u].nickname for u in self.winners if u in self.room.players],
        }
        for p in hp:
            record["players"].append({
                "uid": p.uid,
                "name": p.nickname,
                "seat": p.seat,
                "is_bot": p.is_bot,
                "cards": list(p.cards) if not p.folded else [],
                "hand": (p.eval["name"] if p.eval and not p.folded else ("Fold" if p.folded else "")),
                "folded": p.folded,
                "all_in": p.all_in,
                "chips_before": before[p.uid],
                "chips_after": p.chips,
                "delta": p.chips - before[p.uid],
            })
        self.room.last_hand = record

        # 结算完成后的展示窗口：本手弃牌玩家可选择亮出底牌（不影响积分分配）
        fold_win = not self.revealed
        self.reveal_window = True
        # 弃牌玩家自愿亮牌窗口固定 3 秒
        self.reveal_deadline = time.time() + 3.0
        self._schedule_reveal_close()
        prob = max(0, min(100, int(self.room.config.get("bot_fold_reveal", 0)))) / 100
        for p in hp:
            if p.folded and p.is_bot and p.cards:
                p.fold_reveal = random.random() < prob

        await self.room.emit("settle_result", {
            "community": list(self.community),
            "pots": pot_records,
            "winners": [self.room.players[u].nickname for u in self.winners if u in self.room.players],
            "uids": [u for u in self.winners if u in self.room.players],
            "amount": sum(pot["amount"] for pot in pots),
            "hand": pot_records[0]["hand"] if pot_records else "",
        })
        if bonus_labels:
            hand_name = ""
            if self.revealed:
                for u in main_uids:
                    w = self.room.players.get(u)
                    if w and w.eval:
                        hand_name = w.eval["name"]
                        break
            await self.room.emit("bonus_result", {
                "labels": bonus_labels,
                "amount": bonus_amount,
                "uids": bonus_uids,
                "hand_name": hand_name,
            })
        await self.room.broadcast_state()
        await asyncio.sleep(0 if fold_win else SETTLE_GAP)
        await self._eliminate(before)
        await self.room.broadcast_state()

    def _schedule_reveal_close(self):
        """亮牌展示窗口固定 3 秒，到时自动关闭并同步前端。"""
        hand_no = self.hand_no

        async def closer():
            await asyncio.sleep(3.0)
            if self.hand_no != hand_no or not self.reveal_window:
                return
            self.reveal_window = False
            self.reveal_deadline = None
            try:
                await self.room.broadcast_state()
            except Exception:
                pass

        asyncio.create_task(closer())

    def reveal_fold(self, uid):
        """结算窗口内主动展示底牌（纯展示，不影响结果）。

        允许两类玩家：
        1. 本手已弃牌的玩家；
        2. 其余玩家全部弃牌、自己直接收池（未摊牌）的赢家。
        """
        if self.room.phase != "playing" or not self.reveal_window:
            return False, "当前不可展示底牌"
        if not self.reveal_deadline or time.time() > self.reveal_deadline:
            return False, "展示时间已结束"
        p = self._player(uid)
        if p is None or not p.cards:
            return False, "底牌已不可展示"
        fold_winner = (not self.revealed) and uid in self.winners
        if not p.folded and not fold_winner:
            return False, "当前不可展示底牌"
        p.fold_reveal = True
        return True, ""

    async def _eliminate(self, before):
        eliminated = [p for p in self._hp() if p.chips <= 0 and not p.eliminated]
        if not eliminated:
            return
        remaining = len([p for p in self.room.players.values() if not p.eliminated])
        eliminated.sort(key=lambda p: before.get(p.uid, 0), reverse=True)
        for i, p in enumerate(eliminated):
            p.eliminated = True
            p.rank = remaining - i
            # 房主被淘汰时，顺位转让给下一位真人房主
            if self.room.owner_uid == p.uid:
                self.room.owner_uid = self.room._pick_owner(exclude=p.uid)
            if not p.fold_reveal:
                p.cards = []
            await self.room.emit("player_eliminate", {
                "uid": p.uid,
                "name": p.nickname,
                "seat": p.seat,
                "rank": p.rank,
                "is_bot": p.is_bot,
            })
        # 所有真人都被淘汰后立即结束比赛
        if not self.has_active_humans():
            await self.stop_no_humans()

    async def _finish_game(self, alive):
        participants = max(1, self.participants or len(self.room.players))
        alive = [p for p in self.room.players.values() if not p.eliminated]
        if alive:
            winner = sorted(alive, key=lambda p: -p.chips)[0]
            winner.rank = 1
        for p in self.room.players.values():
            if p.rank is None:
                p.rank = len(self.room.players)
        ranking = []
        for p in sorted(self.room.players.values(), key=lambda x: x.rank or 99):
            ranking.append({
                "uid": p.uid,
                "name": p.nickname,
                "seat": p.seat,
                "is_bot": p.is_bot,
                "rank": p.rank,
                "chips": p.chips,
                "points": points_for(participants, p.rank),
            })
        self.room.phase = "over"
        self.room.result = {
            "participants": participants,
            "ranking": ranking,
            "champion": ranking[0]["name"] if ranking else "",
        }
        self.acting_uid = None
        self.actor_deadline = None
        await self.room.emit("match_end", self.room.result)
        await self.room.broadcast_state()

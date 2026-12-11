"""全局唯一房间：座位、入座审批、赛前配置、状态快照。"""
import asyncio
import time
import uuid

from .config import (
    MIN_PLAYERS, MAX_SEATS, DEFAULT_CHIPS, CHIPS_MIN, CHIPS_MAX,
    DEFAULT_BLIND_MODE, DEFAULT_BLIND_SPEED,
    DEFAULT_BOT_FOLD_REVEAL, DEFAULT_ENTERTAINMENT,
    BLIND_LEVELS, BOT_TYPES, BOT_NAMES, KICK_VOTE_SECONDS,
    ENTERTAINMENT_CHIPS, FIXED_MODE_CHIPS,
)
from .game import GameEngine, STREET_CN

# 被动断线（刷新/网络波动）保留座位的宽限时间，超时未重连才按离桌处理
RECONNECT_GRACE_SECONDS = 120


class Player:
    def __init__(self, uid, nickname, seat, chips, is_bot=False, bot_type=None):
        self.uid = uid
        self.nickname = nickname
        self.seat = seat
        self.chips = chips
        self.is_bot = is_bot
        self.bot_type = bot_type
        self.ready = is_bot
        self.connected = True
        self.eliminated = False
        self.rank = None
        self.left = False
        self.chips_before = chips
        self.reset_hand_state()

    def reset_hand_state(self):
        self.cards = []
        self.folded = False
        self.all_in = False
        self.street_bet = 0
        self.total_bet = 0
        self.acted = False
        self.last_action = None
        self.revealed = False
        self.eval = None
        self.is_winner = False
        self.fold_reveal = False
        # 娱乐奖励赢家获胜后强制亮牌
        self.bonus_reveal = False


class BlindController:
    def __init__(self, room):
        self.room = room
        self.level = 0
        self.started_at = None

    def _value(self, key):
        """第 9 级之后继续加倍升级（用于仍有真人对抗的长局）。"""
        n = len(BLIND_LEVELS)
        if self.level < n:
            return BLIND_LEVELS[self.level][key]
        extra = self.level - (n - 1)
        return BLIND_LEVELS[-1][key] * (2 ** extra)

    @property
    def sb(self):
        return self._value("sb")

    @property
    def bb(self):
        return self._value("bb")

    @property
    def minutes(self):
        fast = self.room.config.get("blind_speed") == "fast" or self.room.config.get("entertainment")
        n = len(BLIND_LEVELS)
        if fast:
            # 第 5 级之后固定 2 分钟一级
            return 2 if self.level >= 5 else max(3, 6 - self.level)
        if self.level >= n:
            return BLIND_LEVELS[-1]["minutes"]
        return BLIND_LEVELS[self.level]["minutes"]

    def reset(self):
        self.level = 0
        self.started_at = None

    def start(self):
        self.started_at = time.time()

    def after_hand(self) -> bool:
        if self.room.config["blind_mode"] != "timed" or self.started_at is None:
            return False
        if time.time() - self.started_at >= self.minutes * 60:
            # 不设上限：全部级别打完后继续按级别加倍，直到牌局结束
            self.level += 1
            self.started_at = time.time()
            return True
        return False

    def next_in(self):
        if self.room.config["blind_mode"] != "timed" or self.started_at is None:
            return None
        total = self.minutes * 60
        return max(0, int(total - (time.time() - self.started_at)))


class Room:
    def __init__(self, manager):
        self.manager = manager
        self.seats = [None] * MAX_SEATS
        self.players: dict[str, Player] = {}
        self.owner_uid = None
        self.phase = "waiting"
        self.config = {
            "chips": DEFAULT_CHIPS,
            "blind_mode": DEFAULT_BLIND_MODE,
            "blind_speed": DEFAULT_BLIND_SPEED,
            "bot_fold_reveal": DEFAULT_BOT_FOLD_REVEAL,
            "entertainment": DEFAULT_ENTERTAINMENT,
        }
        self.applications = []
        self.game: GameEngine | None = None
        self.last_hand = None
        self.result = None
        self.blind = BlindController(self)
        self.created_at = time.time()
        self._lock = asyncio.Lock()
        self._task = None
        self._reconnect_tasks: dict[str, asyncio.Task] = {}
        self.kick_vote = None
        self._kick_task = None
        self._interaction_seq = 0
        self._vote_seq = 0

    # ---------------- 基础 ----------------
    def seated_players(self):
        return sorted([self.players[u] for u in self.seats if u], key=lambda p: p.seat)

    def _first_empty(self):
        for i, uid in enumerate(self.seats):
            if uid is None:
                return i
        return None

    def _is_seated(self, uid):
        p = self.players.get(uid)
        if not p or p.seat is None or not (0 <= p.seat < MAX_SEATS):
            return False
        return self.seats[p.seat] == uid

    def _pick_owner(self, exclude=None):
        candidates = [
            p for p in self.players.values()
            if not p.is_bot and p.uid != exclude and self._is_seated(p.uid)
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda p: (not p.connected, p.seat))
        return candidates[0].uid

    def owner_online(self):
        owner = self.players.get(self.owner_uid)
        return bool(owner and owner.connected)

    def _sanitize(self, nickname):
        name = "".join(ch for ch in str(nickname or "") if ch.isprintable()).strip()
        return name[:10] or "玩家"

    async def notify(self, uid, msg, level="error"):
        await self.manager.send(uid, {"type": "toast", "level": level, "msg": msg})

    async def emit(self, mtype, payload=None, uid=None):
        msg = {"type": mtype}
        if payload:
            msg.update(payload)
        if uid:
            await self.manager.send(uid, msg)
        else:
            await self.manager.broadcast(msg)

    async def broadcast_state(self):
        async with self._lock:
            for uid in self.manager.uids():
                await self.manager.send(uid, self.snapshot(uid))

    async def send_state(self, uid):
        await self.manager.send(uid, self.snapshot(uid))

    # ---------------- 快照 ----------------
    def blind_payload(self):
        return {
            "mode": self.config["blind_mode"],
            "speed": self.config["blind_speed"],
            "level": self.blind.level,
            "level_name": f"第 {self.blind.level + 1} 级",
            "sb": self.blind.sb,
            "bb": self.blind.bb,
            "level_minutes": self.blind.minutes,
            "next_level_in": self.blind.next_in(),
            "is_max": self.blind.level >= len(BLIND_LEVELS) - 1,
        }

    def _entertainment_payload(self):
        g = self.game
        if g is None or not getattr(g, "entertainment", False):
            return {"active": False, "lucky_cards": [], "bomb_seat": None}
        return {
            "active": True,
            "lucky_cards": list(getattr(g, "lucky_cards", []) or []),
            "bomb_seat": getattr(g, "bomb_seat", None),
        }

    def _kick_vote_payload(self, uid):
        v = self.kick_vote
        if not v:
            return None
        return {
            "id": v["id"],
            "target_uid": v["target_uid"],
            "target_seat": v["target_seat"],
            "yes": sorted(v["yes"]),
            "eligible": sorted(v["eligible"]),
            "deadline": v["deadline"],
        }

    def _me_can_vote(self, uid):
        v = self.kick_vote
        return bool(v and uid in v["eligible"] and uid not in v["yes"])

    def _seat_payload(self, p, uid, g):
        revealed = bool(g and g.revealed)
        showdown_uids = {w["uid"] for w in g.showdown_winners} if g else set()
        if not p.cards:
            shown = []
        elif p.uid == uid or p.fold_reveal or p.bonus_reveal or (revealed and not p.folded):
            shown = list(p.cards)
        else:
            shown = ["??"] * len(p.cards)
        return {
            "seat": p.seat,
            "uid": p.uid,
            "nickname": p.nickname,
            "chips": p.chips,
            "ready": p.ready,
            "connected": p.connected,
            "is_bot": p.is_bot,
            "bot_type": p.bot_type,
            "bot_label": BOT_TYPES.get(p.bot_type, ""),
            "eliminated": p.eliminated,
            "rank": p.rank,
            "folded": p.folded,
            "fold_reveal": bool(p.fold_reveal),
            "best_cards": list(p.eval["best"]) if (p.uid in showdown_uids and p.eval) else [],
            "all_in": p.all_in,
            "bet": p.street_bet,
            "last_action": p.last_action,
            "cards": shown,
            "is_dealer": bool(g and g.button_seat == p.seat),
            "is_sb": bool(g and g.sb_seat == p.seat),
            "is_bb": bool(g and g.bb_seat == p.seat),
            "is_actor": bool(g and g.acting_uid == p.uid),
            "is_winner": bool(p.is_winner and self.phase == "playing"),
            "hand": p.eval["name"] if ((revealed or p.bonus_reveal) and p.eval and not p.folded) else "",
            "chips_before": p.chips_before,
            "in_hand": bool(g and p.uid in g.hand_uids),
        }

    def snapshot(self, uid):
        g = self.game
        me = self.players.get(uid)
        seats = []
        for idx, suid in enumerate(self.seats):
            if not suid or suid not in self.players:
                seats.append({"seat": idx, "uid": None, "occupied": False})
            else:
                payload = self._seat_payload(self.players[suid], uid, g)
                payload["occupied"] = True
                seats.append(payload)

        hand = None
        if g is not None:
            pot = sum(p.total_bet for p in g._hp())
            auto_end_in = None
            if g._no_human_deadline is not None:
                auto_end_in = max(0, int(round(g._no_human_deadline - time.time())))
            hand = {
                "no": g.hand_no,
                "street": g.street,
                "street_cn": STREET_CN.get(g.street, g.street),
                "community": list(g.community),
                "pot": pot,
                "pots": g.live_pots(),
                "current_bet": g.current_bet,
                "min_raise": g.min_raise,
                "raised": bool(getattr(g, "street_raised", False)),
                "actor_uid": g.acting_uid,
                "deadline": g.actor_deadline,
                "auto_end_in": auto_end_in,
                "button_seat": g.button_seat,
                "sb_seat": g.sb_seat,
                "bb_seat": g.bb_seat,
                "revealed": g.revealed,
                "reveal_window": bool(g.reveal_window),
                "reveal_deadline": g.reveal_deadline,
                "showdown_winners": list(g.showdown_winners),
                "winners": list(g.winners),
                "bomb_pot": bool(getattr(g, "bomb_pot", False)),
            }

        seated = self.seated_players()
        me_seated = self._is_seated(uid)
        return {
            "type": "state",
            "phase": self.phase,
            "owner_uid": self.owner_uid,
            "owner_online": self.owner_online(),
            "config": dict(self.config),
            "blinds": self.blind_payload(),
            "seats": seats,
            "applications": [dict(a) for a in self.applications] if uid == self.owner_uid else [],
            "counts": {
                "seated": len(seated),
                "ready": len([p for p in seated if p.ready and not p.eliminated]),
                "bots": len([p for p in seated if p.is_bot]),
                "max": MAX_SEATS,
                "min": MIN_PLAYERS,
            },
            "hand": hand,
            "entertainment": self._entertainment_payload(),
            "kick_vote": self._kick_vote_payload(uid),
            "last_hand": self.last_hand,
            "result": self.result,
            "me": {
                "uid": uid,
                "nickname": me.nickname if me else "",
                "seated": me_seated,
                "seat": me.seat if me_seated else None,
                "chips": me.chips if me else 0,
                "ready": me.ready if me else False,
                "is_owner": uid == self.owner_uid,
                "eliminated": me.eliminated if me else False,
                "rank": me.rank if me else None,
                "left": bool(me and me.left),
                "pending": any(a["uid"] == uid for a in self.applications),
            },
            "me_can_vote": self._me_can_vote(uid),
            "server_time": int(time.time() * 1000),
        }

    # ---------------- 连接 ----------------
    async def mark_connected(self, uid):
        task = self._reconnect_tasks.pop(uid, None)
        if task and not task.done():
            task.cancel()
        p = self.players.get(uid)
        if p and not p.connected and not p.left:
            p.connected = True
            await self.broadcast_state()

    async def mark_disconnected(self, uid):
        # 同 uid 已有新连接（重连/顶号）时不视为离开
        if self.manager.has(uid):
            return
        p = self.players.get(uid)
        if p and self._is_seated(uid) and not p.left:
            # 被动断线（刷新/网络）：保留座位，宽限期内重连即可恢复
            if p.connected:
                p.connected = False
                await self.broadcast_state()
            self._schedule_disconnect_cleanup(uid)
            return
        # 非在座玩家断线：清理其待审批申请
        before = len(self.applications)
        self.applications = [a for a in self.applications if a["uid"] != uid]
        if len(self.applications) != before:
            await self.broadcast_state()
            return
        await self.broadcast_state()

    def _schedule_disconnect_cleanup(self, uid):
        old = self._reconnect_tasks.pop(uid, None)
        if old and not old.done():
            old.cancel()

        async def waiter():
            try:
                await asyncio.sleep(RECONNECT_GRACE_SECONDS)
            except asyncio.CancelledError:
                return
            p = self.players.get(uid)
            if p and self._is_seated(uid) and not p.connected and not p.left:
                await self.leave_table(uid, "disconnect")

        self._reconnect_tasks[uid] = asyncio.create_task(waiter())

    # ---------------- 离开牌桌 ----------------
    async def leave_table(self, uid, reason="manual"):
        task = self._reconnect_tasks.pop(uid, None)
        if task and not task.done():
            task.cancel()
        self._clear_vote_for(uid)
        p = self.players.get(uid)
        if p is None or not self._is_seated(uid):
            self.applications = [a for a in self.applications if a["uid"] != uid]
            return
        seat = p.seat
        if self.phase in ("waiting", "over"):
            self.seats[seat] = None
            del self.players[uid]
            self.applications = [a for a in self.applications if a["uid"] != uid]
            if self.owner_uid == uid:
                self.owner_uid = self._pick_owner(exclude=uid)
            await self.broadcast_state()
            return
        if self.phase != "playing":
            return

        # 对局中离开 = 弃赛：本手放弃、按淘汰生成名次、释放座位
        p.left = True
        p.connected = False
        p.folded = True
        p.all_in = False
        p.chips = 0
        p.cards = []
        p.last_action = "离桌"
        self.seats[seat] = None
        self.applications = [a for a in self.applications if a["uid"] != uid]
        if self.owner_uid == uid:
            self.owner_uid = self._pick_owner(exclude=uid)
        if self.game:
            self.game.notify_leave(p)
        await self._mark_left_ranked(p)
        # 最后一名真人离开后立即结束对局，不再让机器人空转
        if self.game and not self.game.has_active_humans():
            await self.game.stop_no_humans()
        await self.broadcast_state()

    async def _mark_left_ranked(self, p):
        if p.eliminated:
            return
        alive_count = len([x for x in self.players.values() if not x.eliminated])
        p.eliminated = True
        p.rank = max(1, alive_count)
        p.cards = []
        await self.emit("player_eliminate", {
            "uid": p.uid,
            "name": p.nickname,
            "seat": p.seat,
            "rank": p.rank,
            "is_bot": p.is_bot,
            "left": True,
        })

    # ---------------- 消息分发 ----------------
    async def handle_message(self, uid, msg):
        mtype = msg.get("type")
        if mtype == "apply_join":
            await self.apply_join(uid, msg.get("nickname"))
        elif mtype == "join_approve":
            await self.approve_join(uid, msg.get("apply_uid") or msg.get("target_uid"))
        elif mtype == "join_reject":
            await self.reject_join(uid, msg.get("apply_uid") or msg.get("target_uid"))
        elif mtype == "config_update":
            await self.update_config(uid, msg)
        elif mtype == "add_bot":
            await self.add_bot(uid, msg.get("seat"), msg.get("bot_type"))
        elif mtype == "remove_bot":
            await self.remove_bot(uid, msg.get("seat"))
        elif mtype == "take_seat":
            await self.take_seat(uid, msg.get("seat"))
        elif mtype == "set_ready":
            await self.set_ready(uid, msg.get("ready", True))
        elif mtype == "transfer_owner":
            await self.transfer_owner(uid, msg.get("target_uid"))
        elif mtype == "remind_ready":
            await self.remind_ready(uid)
        elif mtype == "start_game":
            await self.start_game(uid)
        elif mtype == "reset_room":
            await self.reset_room(uid)
        elif mtype == "action":
            await self.player_action(uid, msg)
        elif mtype == "reveal_fold":
            await self.reveal_fold(uid)
        elif mtype == "chat":
            await self.send_chat(uid, msg.get("text"))
        elif mtype == "interaction":
            await self.interact(uid, msg.get("target_uid"), msg.get("kind"))
        elif mtype == "kick_vote":
            await self.cast_kick_vote(uid, bool(msg.get("yes", True)))
        elif mtype == "get_last_hand":
            await self.send_last_hand(uid)
        elif mtype == "leave":
            await self.leave_table(uid)
        elif mtype == "sync_state":
            await self.send_state(uid)
        else:
            await self.notify(uid, f"未知指令: {mtype}")

    # ---------------- 入座审批 ----------------
    async def send_chat(self, uid, text):
        if not isinstance(text, str):
            return
        text = text.strip()
        if not text or len(text) > 40:
            return
        p = self.players.get(uid)
        if not p:
            return
        self._chat_seq = getattr(self, "_chat_seq", 0) + 1
        await self.emit("chat", {
            "uid": uid,
            "seat": p.seat,
            "text": text,
            "id": self._chat_seq,
        })

    # ---------------- 点击互动 / 踢人 ----------------
    async def interact(self, uid, target_uid, kind):
        actor = self.players.get(uid)
        target = self.players.get(target_uid) if target_uid else None
        if not actor or not self._is_seated(uid) or not target or not self._is_seated(target_uid):
            await self.notify(uid, "互动目标无效")
            return
        if uid == target_uid:
            return
        if kind in ("like", "explode", "flower"):
            self._interaction_seq += 1
            await self.emit("interaction", {
                "id": self._interaction_seq,
                "from_uid": uid,
                "from_seat": actor.seat,
                "to_uid": target_uid,
                "to_seat": target.seat,
                "kind": kind,
            })
            return
        if kind != "kick":
            return
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以踢人")
            return
        if target.is_bot:
            await self.leave_table(target_uid, "kicked")
            await self.notify(uid, "已踢出机器人", "success")
        else:
            await self.start_kick_vote(uid, target_uid)

    async def start_kick_vote(self, owner_uid, target_uid):
        if owner_uid != self.owner_uid:
            await self.notify(owner_uid, "只有房主可以发起投票")
            return
        target = self.players.get(target_uid)
        if not target or not self._is_seated(target_uid) or target.is_bot:
            await self.notify(owner_uid, "该玩家不可被投票踢出")
            return
        if self.kick_vote:
            await self.notify(owner_uid, "已有进行中的投票")
            return
        eligible = {
            p.uid for p in self.seated_players()
            if not p.is_bot and p.uid != target_uid
        }
        if not eligible:
            await self.notify(owner_uid, "没有可参与投票的玩家")
            return
        self._vote_seq += 1
        vote = {
            "id": self._vote_seq,
            "target_uid": target_uid,
            "target_seat": target.seat,
            "eligible": eligible,
            "yes": set(),
            "deadline": time.time() + KICK_VOTE_SECONDS,
        }
        self.kick_vote = vote
        await self.broadcast_state()
        self._schedule_kick_expire(vote["id"])

    def _schedule_kick_expire(self, vote_id):
        old = self._kick_task
        if old and not old.done():
            old.cancel()

        async def waiter():
            try:
                await asyncio.sleep(KICK_VOTE_SECONDS)
            except asyncio.CancelledError:
                return
            v = self.kick_vote
            if not v or v["id"] != vote_id:
                return
            target_uid = v["target_uid"]
            self.kick_vote = None
            await self.emit("kick_vote_result", {
                "target_uid": target_uid, "kicked": False, "reason": "投票超时，未通过",
            })
            await self.broadcast_state()

        self._kick_task = asyncio.create_task(waiter())

    async def cast_kick_vote(self, uid, yes):
        v = self.kick_vote
        if not v or uid not in v["eligible"]:
            return
        if yes:
            v["yes"].add(uid)
        else:
            v["yes"].discard(uid)
        if len(v["yes"]) * 2 > len(v["eligible"]):
            target_uid = v["target_uid"]
            self.kick_vote = None
            if self._kick_task and not self._kick_task.done():
                self._kick_task.cancel()
            await self.emit("kick_vote_result", {
                "target_uid": target_uid, "kicked": True, "reason": "投票通过，已踢出",
            })
            await self.leave_table(target_uid, "voted")
            await self.broadcast_state()
            return
        await self.broadcast_state()

    def _clear_vote_for(self, uid):
        v = self.kick_vote
        if not v:
            return
        if v["target_uid"] == uid:
            self.kick_vote = None
            if self._kick_task and not self._kick_task.done():
                self._kick_task.cancel()
            return
        if uid in v["eligible"]:
            v["eligible"].discard(uid)
        if uid in v["yes"]:
            v["yes"].discard(uid)

    async def apply_join(self, uid, nickname):
        nickname = self._sanitize(nickname)
        if self._is_seated(uid):
            await self.send_state(uid)
            return
        if uid in self.players and self.phase == "playing":
            await self.manager.send(uid, {"type": "join_reject", "reason": "你已离开本局比赛，请等待下一局"})
            return
        if self.phase == "over":
            # 本局结束：已离桌玩家也可重新入座等待下一局；无可用房主时由入座者接管
            if uid in self.players:
                p = self.players[uid]
                if p.seat is not None and 0 <= p.seat < MAX_SEATS:
                    self.seats[p.seat] = None
                seat = self._first_empty()
                if seat is None:
                    await self.manager.send(uid, {"type": "join_reject", "reason": "座位已满"})
                    return
                p.nickname = nickname
                p.seat = seat
                p.chips = self.config["chips"]
                p.chips_before = p.chips
                p.ready = False
                p.connected = self.manager.has(uid)
                p.eliminated = False
                p.rank = None
                p.left = False
                p.reset_hand_state()
                self.seats[seat] = uid
                self.applications = [a for a in self.applications if a["uid"] != uid]
                if not self.owner_uid or not self.owner_online():
                    self.owner_uid = uid
                await self.manager.send(uid, {"type": "join_approved", "seat": seat})
                await self.notify(uid, "已重新入座，等待下一局", "success")
                await self.broadcast_state()
                return
            # 新玩家：可先入座等待下一局
            if len(self.seated_players()) >= MAX_SEATS:
                await self.manager.send(uid, {"type": "join_reject", "reason": "座位已满（最多 9 人）"})
                return
            seat = self._first_empty()
            if seat is None:
                await self.manager.send(uid, {"type": "join_reject", "reason": "座位已满"})
                return
            p = Player(uid, nickname, seat, self.config["chips"])
            p.connected = self.manager.has(uid)
            self.players[uid] = p
            self.seats[seat] = uid
            if not self.owner_uid or not self.owner_online():
                self.owner_uid = uid
            await self.manager.send(uid, {"type": "join_approved", "seat": seat})
            await self.notify(uid, "本局已结束，已入座等待下一局", "success")
            await self.broadcast_state()
            return
        if self.phase == "playing":
            # 对局中申请入座：需房主审核，通过后本手旁观，下一手起参战
            if len(self.seated_players()) >= MAX_SEATS:
                await self.manager.send(uid, {"type": "join_reject", "reason": "座位已满（最多 9 人）"})
                return
            app = next((a for a in self.applications if a["uid"] == uid), None)
            if app:
                app["nickname"] = nickname
            else:
                app = {"uid": uid, "nickname": nickname, "time": int(time.time())}
                self.applications.append(app)
            await self.manager.send(uid, {"type": "apply_pending"})
            await self.emit("join_apply_notify", {"application": dict(app)}, uid=self.owner_uid)
            await self.broadcast_state()
            return
        if self.phase != "waiting":
            await self.manager.send(uid, {"type": "join_reject", "reason": "本局已开始，暂不接受新的入座申请"})
            return
        if len(self.seated_players()) >= MAX_SEATS:
            await self.manager.send(uid, {"type": "join_reject", "reason": "座位已满（最多 9 人）"})
            return
        if self.owner_uid and not self.owner_online():
            await self.manager.send(uid, {"type": "join_reject", "reason": "房主暂时离开，请稍后再试"})
            return

        if not self.owner_uid:
            seat = self._first_empty()
            p = Player(uid, nickname, seat, self.config["chips"])
            p.connected = True
            self.players[uid] = p
            self.seats[seat] = uid
            self.owner_uid = uid
            self.applications = [a for a in self.applications if a["uid"] != uid]
            await self.manager.send(uid, {"type": "join_approved", "seat": seat, "as_owner": True})
            await self.broadcast_state()
            return

        app = next((a for a in self.applications if a["uid"] == uid), None)
        if app:
            app["nickname"] = nickname
        else:
            app = {"uid": uid, "nickname": nickname, "time": int(time.time())}
            self.applications.append(app)
        await self.manager.send(uid, {"type": "apply_pending"})
        await self.emit("join_apply_notify", {"application": dict(app)}, uid=self.owner_uid)
        await self.broadcast_state()

    async def approve_join(self, owner_uid, target_uid):
        if owner_uid != self.owner_uid:
            await self.notify(owner_uid, "只有房主可以审核入座")
            return
        if self.phase not in ("waiting", "playing", "over"):
            await self.notify(owner_uid, "当前阶段无法审批入座")
            return
        app = next((a for a in self.applications if a["uid"] == target_uid), None)
        if not app:
            await self.notify(owner_uid, "该申请已失效")
            return
        if target_uid in self.players:
            self.applications = [a for a in self.applications if a["uid"] != target_uid]
            await self.broadcast_state()
            return
        seat = self._first_empty()
        if seat is None:
            self.applications = [a for a in self.applications if a["uid"] != target_uid]
            await self.manager.send(target_uid, {"type": "join_reject", "reason": "座位已满"})
            await self.broadcast_state()
            return
        p = Player(target_uid, app["nickname"], seat, self.config["chips"])
        p.connected = self.manager.has(target_uid)
        self.players[target_uid] = p
        self.seats[seat] = target_uid
        self.applications = [a for a in self.applications if a["uid"] != target_uid]
        if self.phase == "playing":
            # 对局中通过：本手旁观，下一手起参战
            p.ready = True
            if self.game:
                self.game.participants += 1
            await self.manager.send(target_uid, {"type": "join_approved", "seat": seat, "late": True})
            await self.notify(target_uid, "已入座，本手旁观，下一手起参战", "success")
        else:
            await self.manager.send(target_uid, {"type": "join_approved", "seat": seat})
        await self.broadcast_state()

    async def reject_join(self, owner_uid, target_uid):
        if owner_uid != self.owner_uid:
            await self.notify(owner_uid, "只有房主可以审核入座")
            return
        app = next((a for a in self.applications if a["uid"] == target_uid), None)
        if not app:
            return
        self.applications = [a for a in self.applications if a["uid"] != target_uid]
        await self.manager.send(target_uid, {"type": "join_reject", "reason": "房主拒绝了你的入座申请"})
        await self.broadcast_state()

    # ---------------- 机器人 ----------------
    async def add_bot(self, uid, seat, bot_type):
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以添加机器人")
            return
        if self.phase != "waiting":
            await self.notify(uid, "对局进行中不能添加机器人")
            return
        try:
            seat = int(seat)
        except (TypeError, ValueError):
            await self.notify(uid, "座位号无效")
            return
        if not (0 <= seat < MAX_SEATS) or self.seats[seat]:
            await self.notify(uid, "该座位不可用")
            return
        if bot_type not in BOT_TYPES:
            await self.notify(uid, "机器人类型无效")
            return
        used = {p.nickname for p in self.players.values()}
        candidates = [n for n in BOT_NAMES if n not in used] or [f"机器人{len(self.players) + 1}"]
        name = candidates[0]
        bot_uid = "bot-" + uuid.uuid4().hex[:8]
        p = Player(bot_uid, name, seat, self.config["chips"], is_bot=True, bot_type=bot_type)
        p.ready = True
        p.connected = True
        self.players[bot_uid] = p
        self.seats[seat] = bot_uid
        await self.broadcast_state()

    async def remove_bot(self, uid, seat):
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以移除机器人")
            return
        if self.phase != "waiting":
            await self.notify(uid, "对局进行中不能移除机器人")
            return
        try:
            seat = int(seat)
        except (TypeError, ValueError):
            return
        puid = self.seats[seat] if 0 <= seat < MAX_SEATS else None
        p = self.players.get(puid) if puid else None
        if not p or not p.is_bot:
            await self.notify(uid, "该座位没有机器人")
            return
        self.seats[seat] = None
        del self.players[p.uid]
        await self.broadcast_state()

    async def take_seat(self, uid, seat):
        """等待大厅自由选座：在座玩家可移动到任意空位。"""
        if self.phase != "waiting":
            await self.notify(uid, "仅等待大厅内可以自由选座")
            return
        p = self.players.get(uid)
        if not p or not self._is_seated(uid):
            await self.notify(uid, "你还没有入座")
            return
        try:
            seat = int(seat)
        except (TypeError, ValueError):
            await self.notify(uid, "座位号无效")
            return
        if not (0 <= seat < MAX_SEATS):
            await self.notify(uid, "座位号无效")
            return
        if seat == p.seat:
            return
        if self.seats[seat]:
            await self.notify(uid, "该座位已被占用")
            return
        self.seats[p.seat] = None
        p.seat = seat
        self.seats[seat] = uid
        await self.broadcast_state()

    # ---------------- 配置 / 准备 ----------------
    async def set_ready(self, uid, ready):
        if self.phase != "waiting":
            await self.notify(uid, "对局进行中无法修改准备状态")
            return
        p = self.players.get(uid)
        if not p or p.is_bot:
            return
        p.ready = bool(ready)
        await self.broadcast_state()

    async def transfer_owner(self, uid, target_uid):
        """房主转让：仅赛前可操作，对象须为在座真人玩家。"""
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以转让房主")
            return
        if self.phase != "waiting":
            await self.notify(uid, "对局进行中无法转让房主")
            return
        target = self.players.get(target_uid)
        if not target or target.is_bot or not self._is_seated(target_uid) or target.uid == uid:
            await self.notify(uid, "转让对象无效")
            return
        self.owner_uid = target.uid
        await self.broadcast_state()
        await self.notify(target.uid, "你已成为新房主", "success")
        await self.notify(uid, "已转让房主", "success")

    async def remind_ready(self, uid):
        """房主提醒未准备的玩家点击准备。"""
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以提醒准备")
            return
        if self.phase != "waiting":
            return
        targets = [p for p in self.seated_players() if not p.is_bot and not p.ready]
        for p in targets:
            await self.notify(p.uid, "房主提醒：请点击准备", "info")
        if targets:
            await self.notify(uid, f"已提醒 {len(targets)} 位玩家准备", "success")
        else:
            await self.notify(uid, "所有玩家都已准备", "info")

    async def update_config(self, uid, msg):
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以修改赛前配置")
            return
        if self.phase != "waiting":
            await self.notify(uid, "对局已开始，配置已锁定")
            return
        try:
            chips = int(msg.get("chips", self.config["chips"]))
            mode = msg.get("blind_mode", self.config["blind_mode"])
            speed = msg.get("blind_speed", self.config["blind_speed"])
            bot_reveal = int(msg.get("bot_fold_reveal", self.config["bot_fold_reveal"]))
            entertainment = bool(msg.get("entertainment", self.config.get("entertainment", False)))
        except (TypeError, ValueError):
            await self.notify(uid, "配置参数无效")
            return
        if mode not in ("timed", "fixed"):
            await self.notify(uid, "底分模式无效")
            return
        # 娱乐模式固定为定时 + 快速升档，初始积分固定 3 万
        if entertainment:
            mode = "timed"
            speed = "fast"
            chips = ENTERTAINMENT_CHIPS
        # 固定底分模式初始积分固定 1 万
        elif mode == "fixed":
            chips = FIXED_MODE_CHIPS
        if not (CHIPS_MIN <= chips <= CHIPS_MAX):
            await self.notify(uid, f"初始积分需在 {CHIPS_MIN} ~ {CHIPS_MAX} 之间")
            return
        if speed not in ("normal", "fast"):
            await self.notify(uid, "升盲速度无效")
            return
        if not (0 <= bot_reveal <= 100):
            await self.notify(uid, "机器人弃牌亮牌概率需在 0 ~ 100 之间")
            return
        self.config = {
            "chips": chips,
            "blind_mode": mode,
            "blind_speed": speed,
            "bot_fold_reveal": bot_reveal,
            "entertainment": entertainment,
        }
        if self.phase == "waiting":
            for p in self.players.values():
                p.chips = chips
        await self.broadcast_state()

    # ---------------- 开赛 / 重置 ----------------
    async def start_game(self, uid):
        if uid != self.owner_uid:
            await self.notify(uid, "只有房主可以开始比赛")
            return
        if self.phase != "waiting":
            return
        seated = self.seated_players()
        if len(seated) < MIN_PLAYERS:
            await self.notify(uid, f"至少需要 {MIN_PLAYERS} 名参赛者")
            return
        if any(not p.ready for p in seated):
            await self.notify(uid, "还有玩家未准备")
            return

        self.phase = "playing"
        self.result = None
        self.last_hand = None
        self.applications = []
        for p in seated:
            p.chips = self.config["chips"]
            p.chips_before = p.chips
            p.eliminated = False
            p.rank = None
            p.left = False
            p.ready = True
            p.reset_hand_state()
        self.blind.reset()
        self.blind.start()
        self.game = GameEngine(self)
        self.game.participants = len(seated)
        await self.emit("game_start", {
            "participants": len(seated),
            "chips": self.config["chips"],
            "blinds": {"sb": self.blind.sb, "bb": self.blind.bb},
            "blind_mode": self.config["blind_mode"],
            "entertainment": bool(self.config.get("entertainment")),
        })
        if self.config.get("entertainment"):
            await self.emit("entertainment_start")
        await self.broadcast_state()
        self._task = asyncio.create_task(self.game.run())

    async def force_reset(self):
        """公网入口强制结束当前对局：清空所有玩家与申请，回到等待状态。"""
        if self._task:
            self._task.cancel()
            self._task = None
        for t in self._reconnect_tasks.values():
            t.cancel()
        self._reconnect_tasks.clear()
        if self._kick_task and not self._kick_task.done():
            self._kick_task.cancel()
        self.kick_vote = None
        for p in list(self.players.values()):
            await self.manager.send(p.uid, {"type": "force_closed"})
        self.phase = "waiting"
        self.game = None
        self.result = None
        self.last_hand = None
        self.players.clear()
        self.seats = [None] * MAX_SEATS
        self.applications = []
        self.owner_uid = None
        self.blind.reset()
        await self.broadcast_state()

    async def reset_room(self, uid):
        if self.phase != "over":
            return
        if self.owner_uid and uid != self.owner_uid:
            await self.notify(uid, "只有房主可以重置房间")
            return
        # 没有房主时，允许任意玩家结束本局；若其在座则接管房主
        if not self.owner_uid and self._is_seated(uid):
            self.owner_uid = uid
        self.phase = "waiting"
        self.game = None
        self.result = None
        self.last_hand = None
        self.applications = []
        self.blind.reset()
        # 清理已离桌/未在座位上的残留记录
        for left_uid in [u for u in list(self.players.keys()) if not self._is_seated(u)]:
            self.players.pop(left_uid, None)
        for p in self.players.values():
            p.chips = self.config["chips"]
            p.eliminated = False
            p.rank = None
            p.left = False
            p.ready = p.is_bot
            p.reset_hand_state()
        await self.broadcast_state()

    # ---------------- 玩家行动 ----------------
    async def player_action(self, uid, msg):
        if self.phase != "playing" or not self.game:
            await self.notify(uid, "对局未开始")
            return
        ok, reason = self.game.submit_action(uid, msg.get("action"), msg.get("amount"))
        if not ok:
            await self.notify(uid, reason)

    async def reveal_fold(self, uid):
        if self.phase != "playing" or not self.game:
            return
        ok, reason = self.game.reveal_fold(uid)
        if not ok:
            await self.notify(uid, reason, "info")
            return
        await self.broadcast_state()

    async def send_last_hand(self, uid):
        if not self.last_hand:
            await self.notify(uid, "暂无手牌记录", "info")
            return
        await self.manager.send(uid, {"type": "last_hand", "record": self.last_hand})

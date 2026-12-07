"""机器人启发式决策：紧凶 / 松凶 / 紧弱 / 松弱。"""
import random

from .cards import postflop_strength, preflop_strength

# tight: 入局/继续牌力门槛；loose: 松度修正；aggr: 主动提升投入概率；
# bluff: 诈唬概率；odds: 积分池回报比容忍度（越大越愿意跟随）
PROFILES = {
    "tag": {"tight": 0.58, "loose": 0.03, "aggr": 0.66, "bluff": 0.10, "odds": 0.24},
    "lag": {"tight": 0.38, "loose": 0.12, "aggr": 0.80, "bluff": 0.24, "odds": 0.30},
    "tp":  {"tight": 0.62, "loose": 0.00, "aggr": 0.16, "bluff": 0.02, "odds": 0.20},
    "lp":  {"tight": 0.34, "loose": 0.16, "aggr": 0.07, "bluff": 0.01, "odds": 0.14},
}


def _raise_target(ctx, frac, preflop=False):
    max_target = ctx["street_bet"] + ctx["chips"]
    if preflop:
        target = ctx["big_blind"] * 3
    else:
        target = ctx["current_bet"] + max(ctx["min_raise"], int(ctx["pot"] * frac))
    target = max(target, ctx["current_bet"] + ctx["min_raise"])
    if target >= max_target:
        return {"action": "allin"}
    return {"action": "raise", "amount": int(target)}


def _preflop(ctx, s, prof):
    to_call = ctx["to_call"]
    chips = ctx["chips"]
    rnd = random.random()

    if to_call <= 0:
        if s >= 0.72 and rnd < prof["aggr"]:
            return _raise_target(ctx, 0, preflop=True)
        if s < 0.40 and rnd < prof["bluff"] * 0.6:
            return _raise_target(ctx, 0, preflop=True)
        return {"action": "check"}

    if to_call >= chips:
        if s >= 0.72 - prof["loose"]:
            return {"action": "allin"}
        return {"action": "fold"}

    if s >= 0.84 and rnd < prof["aggr"] + 0.15:
        return _raise_target(ctx, 0, preflop=True)
    if s >= prof["tight"] - prof["loose"]:
        if s >= 0.72 and rnd < prof["aggr"]:
            return _raise_target(ctx, 0, preflop=True)
        return {"action": "call"}
    if rnd < prof["bluff"] * 0.4:
        return _raise_target(ctx, 0, preflop=True)
    return {"action": "fold"}


def _postflop(ctx, s, prof):
    to_call = ctx["to_call"]
    chips = ctx["chips"]
    pot_odds = to_call / (ctx["pot"] + to_call) if to_call > 0 else 0.0
    rnd = random.random()

    if to_call <= 0:
        if s >= 0.66 and rnd < prof["aggr"]:
            return _raise_target(ctx, 0.65)
        if s < 0.38 and rnd < prof["bluff"]:
            return _raise_target(ctx, 0.5)
        return {"action": "check"}

    if to_call >= chips:
        threshold = 0.55 + (0 if prof["loose"] > 0.08 else 0.12)
        if s >= threshold:
            return {"action": "allin"}
        return {"action": "fold"}

    if s >= 0.72 and rnd < prof["aggr"]:
        return _raise_target(ctx, 0.8)
    if s >= 0.40 - prof["loose"] or pot_odds <= prof["odds"]:
        return {"action": "call"}
    if rnd < prof["bluff"] * 0.4:
        return _raise_target(ctx, 0.6)
    return {"action": "fold"}


def decide(bot_type: str, ctx: dict) -> dict:
    prof = PROFILES.get(bot_type, PROFILES["tag"])
    if ctx["street"] == "preflop":
        strength = preflop_strength(ctx["cards"])
        strength += random.uniform(-0.04, 0.04)
        return _preflop(ctx, strength, prof)
    strength = postflop_strength(ctx["cards"], ctx["community"])
    strength += random.uniform(-0.05, 0.05)
    return _postflop(ctx, strength, prof)

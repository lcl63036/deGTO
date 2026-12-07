"""牌面与牌型判定：7 选 5 最优牌型、牌力评估。"""
import random
from itertools import combinations

RANKS = "23456789TJQKA"
SUITS = "shdc"
SUIT_CN = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}

HAND_NAMES = [
    "高牌", "一对", "两对", "三条", "顺子",
    "同花", "葫芦", "四条", "同花顺",
]


def new_deck() -> list[str]:
    return [r + s for r in RANKS for s in SUITS]


def shuffled_deck() -> list[str]:
    deck = new_deck()
    random.shuffle(deck)
    return deck


def card_rank(card: str) -> int:
    return RANKS.index(card[0]) + 2


def card_suit(card: str) -> str:
    return card[1]


def _straight_high(unique_desc: list[int]) -> int:
    """返回最大顺子高牌，无顺子返回 0（A2345 视作 5 高）。"""
    ranks = list(unique_desc)
    if 14 in ranks:
        ranks.append(1)
    for i in range(len(ranks) - 4):
        window = ranks[i:i + 5]
        if len(set(window)) == 5 and window[0] - window[4] == 4:
            return window[0]
    return 0


def evaluate_five(cards: list[str]) -> tuple[int, tuple]:
    """五张牌牌型，返回 (类别, 比较用降序关键值)。类别越大越好。"""
    ranks = sorted((card_rank(c) for c in cards), reverse=True)
    suits = [card_suit(c) for c in cards]
    flush = len(set(suits)) == 1
    unique_desc = sorted(set(ranks), reverse=True)
    straight = _straight_high(unique_desc)

    counts: dict[int, int] = {}
    for r in ranks:
        counts[r] = counts.get(r, 0) + 1
    grouped = sorted(counts.items(), key=lambda kv: (-kv[1], -kv[0]))

    if flush and straight:
        return 8, (straight,)
    if grouped[0][1] == 4:
        quad = grouped[0][0]
        kicker = max(r for r in ranks if r != quad)
        return 7, (quad, kicker)
    if grouped[0][1] == 3 and grouped[1][1] >= 2:
        return 6, (grouped[0][0], grouped[1][0])
    if flush:
        return 5, tuple(ranks)
    if straight:
        return 4, (straight,)
    if grouped[0][1] == 3:
        kickers = sorted((r for r in ranks if r != grouped[0][0]), reverse=True)
        return 3, (grouped[0][0], *kickers)
    if grouped[0][1] == 2 and grouped[1][1] == 2:
        pairs = sorted([grouped[0][0], grouped[1][0]], reverse=True)
        kicker = max(r for r in ranks if r not in pairs)
        return 2, (pairs[0], pairs[1], kicker)
    if grouped[0][1] == 2:
        kickers = sorted((r for r in ranks if r != grouped[0][0]), reverse=True)
        return 1, (grouped[0][0], *kickers)
    return 0, tuple(ranks)


def evaluate_best(cards: list[str]) -> dict:
    """从 5~7 张牌中选出最优五张。"""
    if len(cards) < 5:
        return {"cat": -1, "tb": (), "name": "未成牌", "best": list(cards)}
    best_score = None
    best_combo = None
    for combo in combinations(cards, 5):
        score = evaluate_five(list(combo))
        if best_score is None or score > best_score:
            best_score = score
            best_combo = combo
    cat, tb = best_score
    name = "皇家同花顺" if cat == 8 and tb and tb[0] == 14 else HAND_NAMES[cat]
    return {
        "cat": cat,
        "tb": tb,
        "name": name,
        "best": list(best_combo),
    }


def compare_hands(a: list[str], b: list[str]) -> int:
    """比较两手牌，a 大返回 1，b 大返回 -1，平局返回 0。"""
    sa = evaluate_five(a) if len(a) == 5 else (evaluate_best(a)["cat"], evaluate_best(a)["tb"])
    sb = evaluate_five(b) if len(b) == 5 else (evaluate_best(b)["cat"], evaluate_best(b)["tb"])
    if sa > sb:
        return 1
    if sa < sb:
        return -1
    return 0


def preflop_strength(cards: list[str]) -> float:
    """起手牌强度，0~1，用于机器人决策。"""
    if len(cards) < 2:
        return 0.0
    r1, r2 = sorted((card_rank(c) for c in cards[:2]), reverse=True)
    suited = card_suit(cards[0]) == card_suit(cards[1])
    gap = r1 - r2
    s = (r1 - 2) / 12 * 0.55 + (r2 - 2) / 12 * 0.25
    if r1 == r2:
        s += 0.35 + (r1 - 2) / 12 * 0.2
    if suited:
        s += 0.04
    if gap == 1:
        s += 0.04
    elif gap == 2:
        s += 0.02
    elif gap >= 5:
        s -= 0.05
    return max(0.0, min(1.0, s / 1.3))


def _draw_bonus(cards: list[str], cat: int) -> float:
    """听牌加成：同花听牌 / 顺子听牌。"""
    if len(cards) < 5:
        return 0.0
    bonus = 0.0
    suit_count: dict[str, int] = {}
    for c in cards:
        suit_count[card_suit(c)] = suit_count.get(card_suit(c), 0) + 1
    if max(suit_count.values()) == 4 and cat < 5:
        bonus += 0.08
    ranks = set(card_rank(c) for c in cards)
    for start in range(2, 11):
        window = set(range(start, start + 5))
        if len(window & ranks) == 4:
            bonus += 0.05
            break
    return bonus


def postflop_strength(cards: list[str], community: list[str]) -> float:
    """翻后牌力，0~1。"""
    all_cards = list(cards) + list(community)
    if len(all_cards) < 5:
        return preflop_strength(cards)
    ev = evaluate_best(all_cards)
    base = [0.14, 0.33, 0.52, 0.67, 0.78, 0.84, 0.90, 0.95, 0.98][ev["cat"]]
    top = ev["tb"][0] if ev["tb"] else 2
    base += (top - 2) / 12 * 0.02
    return min(0.99, base + _draw_bonus(all_cards, ev["cat"]))

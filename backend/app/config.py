"""全局配置：房间规则、底分等级、机器人策略与积分分配。"""
import json
import os
from pathlib import Path

APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
# Render 等平台通过 PORT 注入端口，优先使用
APP_PORT = int(os.getenv("PORT") or os.getenv("APP_PORT", "8003"))


def _read_admin_token():
    """管理口令文件：backend/admin_token.txt（环境变量未配置时使用）。"""
    path = Path(__file__).resolve().parent.parent / "admin_token.txt"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# 管理口令：环境变量 ACCESS_TOKEN 优先，其次读取 admin_token.txt
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN", "").strip() or _read_admin_token()
GATE_ALIAS = os.getenv("GATE_ALIAS", "depoker").strip("/") or "depoker"
# 部署模式：1=本机直连放行（开发/内网），0=公网部署（关闭本机直通与公网管理入口）
LOCAL_DIRECT = os.getenv("LOCAL_DIRECT", "1") == "1"

# ---------------- 常用语 / 表情配置 ----------------
# 独立配置文件：backend/chat_config.json，修改后重启服务生效
CHAT_CONFIG_PATH = os.getenv("CHAT_CONFIG_PATH", "").strip() or str(
    Path(__file__).resolve().parent.parent / "chat_config.json"
)
DEFAULT_CHAT_CONFIG = {
    "quick_chats": [
        "搞快点！", "认真了！", "我真服了呀!", "nice fold!", "埋伏一手~",
        "想偷我的鸡？", "运气不错！", "打得不错！", "我有牌！", "Fold 早了!", "送你了！",
        "这你Raise我？",
    ],
    "emojis": ["🤣", "😎", "🤭", "🤩", "😏","😄", "😡", "🤬", "😭", "🥹",
               "🤔", "🥱", "🐟", "🤡", "🤦‍♂️", "6️⃣", "❓", "✌️"],
}


def _clean_list(values, limit):
    """过滤非字符串与空串，并限制数量。"""
    if not isinstance(values, list):
        return []
    return [v.strip() for v in values if isinstance(v, str) and v.strip()][:limit]


def load_chat_config():
    try:
        data = json.loads(Path(CHAT_CONFIG_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    quick = _clean_list(data.get("quick_chats"), 40)
    emojis = _clean_list(data.get("emojis"), 60)
    return {
        "quick_chats": quick or DEFAULT_CHAT_CONFIG["quick_chats"],
        "emojis": emojis or DEFAULT_CHAT_CONFIG["emojis"],
    }


CHAT_CONFIG = load_chat_config()

# ---------------- 房间规则 ----------------
MIN_PLAYERS = 3
MAX_SEATS = 9
DEFAULT_CHIPS = 30000
CHIPS_MIN = 5000
CHIPS_MAX = 100000

DEFAULT_BLIND_MODE = "timed"      # timed 定时提升底分 / fixed 固定底分
DEFAULT_BLIND_SPEED = "normal"    # normal 正常时长 / fast 各级时长缩减为 2/3

ACTION_TIMEOUT = 30               # 玩家操作限时（秒），超时自动放弃
HAND_GAP = 3.0                    # 两手牌之间的间隔（秒）
SHOWDOWN_GAP = 3.0                # 亮牌展示时间（秒）
SETTLE_GAP = 2.5                  # 每手收池后的展示停顿（秒）
DEAL_GAP = 0.7                    # 每条街发牌后的停顿（秒）
NO_HUMAN_GRACE = 60               # 牌桌无真人玩家时的自动结束倒计时（秒）
DEFAULT_BOT_FOLD_REVEAL = 35      # 机器人弃牌后主动展示底牌的概率（%）
BOT_THINK_MIN = 0.7
BOT_THINK_MAX = 1.6

# ---------------- 娱乐模式 / 互动 ----------------
DEFAULT_ENTERTAINMENT = False  # 娱乐模式：快速升盲 + 幸运手牌 + 炸弹位 + 额外奖励
BOMB_ANTE_BB = 1               # 炸弹池每人投入的大盲倍数
BONUS_POTS = 1                 # 命中奖励条件统一额外奖励的底池倍数
ENTERTAINMENT_CHIPS = 30000    # 娱乐模式固定初始积分
FIXED_MODE_CHIPS = 10000       # 固定底分模式固定初始积分
BONUS_FLAT = 10000             # 27 / 同花顺 / 四条 固定奖励积分
BONUS_BOMB_CAP = 10000         # 炸弹局奖励上限
BONUS_LUCKY_CAP = 30000        # 幸运手牌奖励上限（仍为一个底池）
ENTERTAINMENT_END_BB = 10000   # 娱乐模式升到 1 万级别后停止炸弹玩法（比赛继续）
KICK_VOTE_SECONDS = 30         # 踢真人投票限时（秒）

# 内置底分等级表（每级含独立时长，单位：分钟）
BLIND_LEVELS = [
    {"sb": 100, "bb": 200, "minutes": 10},
    {"sb": 200, "bb": 400, "minutes": 8},
    {"sb": 500, "bb": 1000, "minutes": 8},
    {"sb": 1000, "bb": 2000, "minutes": 6},
    {"sb": 2000, "bb": 4000, "minutes": 4},
    {"sb": 5000, "bb": 10000, "minutes": 4},
    {"sb": 10000, "bb": 20000, "minutes": 3},
    {"sb": 20000, "bb": 40000, "minutes": 3},
    {"sb": 50000, "bb": 100000, "minutes": 3},
]

# ---------------- 机器人 ----------------
BOT_TYPES = {
    "tag": "紧凶",
    "lag": "松凶",
    "tp": "紧弱",
    "lp": "松弱",
}

BOT_NAMES = ["阿杰", "老王", "小美", "大鹏", "阿飞", "球球", "K哥", "三石"]


def points_table(n: int) -> list[float]:
    """标准单桌赛积分分配比例（按参赛人数）。"""
    if n >= 7:
        return [0.50, 0.30, 0.20]
    if n >= 4:
        return [0.60, 0.30, 0.10]
    if n == 3:
        return [0.70, 0.30]
    return [1.00]


def points_for(n: int, rank: int) -> int:
    table = points_table(n)
    pool = n * 100
    if 1 <= rank <= len(table):
        return int(round(pool * table[rank - 1]))
    return 0

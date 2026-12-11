<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { state, act, getLastHand, leaveTable, resetRoom, revealFold, sendChat, approveJoin, rejectJoin, interact, castKickVote, togglePreFold } from '../store'
import { fmt, mmss } from '../fmt'
import { sfx } from '../sfx'
import PlayingCard from './PlayingCard.vue'
import SeatView from './SeatView.vue'
import ThemeToggle from './ThemeToggle.vue'

const room = computed(() => state.room)
const hand = computed(() => room.value.hand)
const me = computed(() => room.value.me)
const mySeat = computed(() => room.value.seats.find((s) => s.uid === me.value.uid) || null)
const anchor = computed(() => (me.value.seat === null || me.value.seat === undefined ? 0 : me.value.seat))
const isOwner = computed(() => !!me.value.is_owner)
const pendingApps = computed(() => room.value.applications || [])

// offset 0 固定为本人（屏幕下方），其余按顺时针分布
const POS = [
  [50, 86], [17, 80], [13, 55], [17, 25], [36, 13],
  [64, 13], [83, 25], [87, 55], [83, 80]
]

const tableSeats = computed(() =>
  room.value.seats.map((s) => {
    const offset = ((s.seat - anchor.value) % 9 + 9) % 9
    const [x, y] = POS[offset]
    return { ...s, x, y, self: s.uid === me.value.uid }
  })
)

const autoEndIn = computed(() => {
  const v = hand.value ? hand.value.auto_end_in : null
  return v === null || v === undefined ? null : v
})

const myTurn = computed(() => !!hand.value && hand.value.actor_uid === me.value.uid)
// 等待别人行动时，可预选本轮 Fold：轮到自己后自动弃牌
const canPreFold = computed(() =>
  room.value.phase === 'playing' &&
  !!hand.value &&
  !!mySeat.value &&
  mySeat.value.in_hand &&
  !mySeat.value.folded &&
  !mySeat.value.all_in &&
  !me.value.eliminated &&
  !myTurn.value
)
function togglePreselect() {
  togglePreFold()
  buzz()
}
const declinedRevealHand = ref(null)
const revealSentHand = ref(null)
const canRevealFold = computed(() =>
  room.value.phase === 'playing' &&
  !!hand.value &&
  !!hand.value.reveal_window &&
  !!mySeat.value &&
  mySeat.value.folded &&
  !mySeat.value.fold_reveal &&
  !me.value.eliminated &&
  Array.isArray(mySeat.value.cards) &&
  mySeat.value.cards.length === 2 &&
  declinedRevealHand.value !== hand.value.no &&
  revealSentHand.value !== hand.value.no
)
function declineReveal() {
  if (hand.value) declinedRevealHand.value = hand.value.no
}
function doReveal() {
  if (hand.value) revealSentHand.value = hand.value.no
  revealFold()
  buzz()
}
// 其余玩家全部弃牌、自己直接收池（未摊牌）时可主动亮牌
const canRevealWin = computed(() =>
  room.value.phase === 'playing' &&
  !!hand.value &&
  !!hand.value.reveal_window &&
  !hand.value.revealed &&
  !!mySeat.value &&
  mySeat.value.is_winner &&
  !mySeat.value.fold_reveal &&
  !mySeat.value.folded &&
  !me.value.eliminated &&
  Array.isArray(mySeat.value.cards) &&
  mySeat.value.cards.length === 2 &&
  declinedRevealHand.value !== hand.value.no &&
  revealSentHand.value !== hand.value.no
)

const winnerPanel = computed(() =>
  hand.value && Array.isArray(hand.value.showdown_winners) ? hand.value.showdown_winners : []
)
const dismissedWinnerHand = ref(null)
const showWinnerPanel = computed(() =>
  room.value.phase === 'playing' &&
  winnerPanel.value.length > 0 &&
  dismissedWinnerHand.value !== hand.value.no
)
const winnerCardSet = computed(() => {
  const set = new Set()
  winnerPanel.value.forEach(w => (w.cards || []).forEach(c => set.add(c)))
  return set
})
const communityHighlight = computed(() => {
  const set = new Set()
  if (!hand.value) return set
  ;(hand.value.community || []).forEach((c) => {
    if (winnerCardSet.value.has(c)) set.add(c)
  })
  return set
})
function dismissWinner() {
  if (hand.value) dismissedWinnerHand.value = hand.value.no
}
let winnerTimer = null
watch(showWinnerPanel, (show) => {
  clearTimeout(winnerTimer)
  if (!show || !hand.value) return
  const no = hand.value.no
  winnerTimer = setTimeout(() => {
    if (dismissedWinnerHand.value !== no) dismissedWinnerHand.value = no
  }, 5000)
}, { immediate: true })

// 发牌动画：从牌桌中央逐张飞向各座位
const dealSeq = ref([])
const dealing = ref(false)
const seatReveal = ref({})
let dealTimer = null
watch(() => (hand.value ? hand.value.no : null), (no, old) => {
  if (!no || no === old || room.value.phase !== 'playing') return
  if ((hand.value.community || []).length > 0) return
  startDeal()
})
function startDeal() {
  const seats = tableSeats.value.filter(s => s.occupied && !s.eliminated && s.cards && s.cards.length)
  if (!seats.length) return
  const seq = []
  const total = seats.length * 2
  const gap = 1.8 / total   // 整轮发牌固定 1.8 秒完成
  const reveals = {}
  let n = 0
  for (let round = 0; round < 2; round++) {
    seats.forEach((s) => {
      seq.push({ id: `${s.seat}-${round}`, x: s.x, y: s.y, delay: n * gap })
      if (!reveals[s.seat]) reveals[s.seat] = []
      reveals[s.seat][round] = n * gap + gap * 0.9
      n++
    })
  }
  dealSeq.value = seq
  seatReveal.value = reveals
  dealing.value = true
  sfx('deal')
  clearTimeout(dealTimer)
  dealTimer = setTimeout(() => {
    dealing.value = false
    dealSeq.value = []
    seatReveal.value = {}
  }, 2400)
}
// 结算：底池积分飞向赢家积分胶囊
const potFlights = ref([])
let potFlySeq = 0
let potFlyTimer = null
watch(() => state.settleInfo, (info) => {
  if (!info || !info.uids || !info.uids.length) return
  sfx('win')
  const flights = []
  info.uids.forEach((uid) => {
    const s = tableSeats.value.find((x) => x.uid === uid)
    if (!s) return
    for (let i = 0; i < 5; i++) {
      flights.push({ id: ++potFlySeq, tx: s.x + '%', ty: s.y + '%', delay: i * 0.07 })
    }
  })
  potFlights.value = flights
  clearTimeout(potFlyTimer)
  potFlyTimer = setTimeout(() => { potFlights.value = [] }, 1500)
})
onBeforeUnmount(() => {
  clearTimeout(winnerTimer)
  clearTimeout(dealTimer)
  clearTimeout(potFlyTimer)
  clearTimeout(turnFlashTimer)
  clearTimeout(bonusTimer)
  clearTimeout(entIntroTimer)
  clearTimeout(entFullTimer)
  clearTimeout(bombPopupTimer)
})
const myBet = computed(() => (mySeat.value ? mySeat.value.bet : 0))
const toCall = computed(() => (hand.value ? Math.max(0, hand.value.current_bet - myBet.value) : 0))
const callAmount = computed(() => Math.min(toCall.value, me.value.chips))
const canCheck = computed(() => toCall.value === 0)
const maxRaiseTo = computed(() => myBet.value + me.value.chips)
const canRaise = computed(() => !!hand.value && maxRaiseTo.value > hand.value.current_bet)
const isRaiseMode = computed(() => !!hand.value && hand.value.current_bet > 0)
// 翻前首次主动加注显示 Open，之后（含翻后）显示 Raise；无人下注时显示 Bet
const raiseLabel = computed(() => {
  if (!hand.value) return 'Raise'
  if (!hand.value.current_bet) return 'Bet'
  if (hand.value.street === 'preflop' && !hand.value.raised) return 'Open'
  return 'Raise'
})

// 最小合法目标：已有投入时为「当前投入 + 最小加注」，无投入时为最小下注
const minTarget = computed(() => {
  if (!hand.value) return 0
  const cur = hand.value.current_bet || 0
  const min = cur + (hand.value.min_raise || 1)
  return Math.min(maxRaiseTo.value, Math.max(cur + 1, min))
})
const maxTarget = computed(() => maxRaiseTo.value)

// 当前大盲尺度：BB 快捷键按 1 个大盲投入
const bbUnit = computed(() => {
  const b = room.value.blinds && room.value.blinds.bb
  return b || (hand.value && hand.value.blinds ? hand.value.blinds.bb : 0) || 0
})
// 面额按钮：按当前剩余积分自动缩放，显示千分位
const COIN_STEPS = computed(() => {
  const chips = Math.max(1, Math.round(me.value.chips || 0))
  const base = Math.pow(10, Math.floor(Math.log10(chips)))
  const vals = [base, base / 2, base / 10, base / 20, base / 100, base / 200]
    .map((v) => Math.round(v))
    .filter((v, i, arr) => v >= 1 && v <= chips && arr.indexOf(v) === i)
  if (vals.length > 1) vals.pop() // 最小面额由 BB 快捷键替代
  return vals.map((v) => ({ v, label: fmt(v) }))
})
const betTarget = ref(0)
const chipStack = ref([])
const chipCounts = computed(() => {
  const m = {}
  chipStack.value.forEach((v) => { m[v] = (m[v] || 0) + 1 })
  return m
})
const betNeeded = computed(() => Math.max(0, betTarget.value - myBet.value))
const betMultText = computed(() => {
  if (!hand.value || !hand.value.min_raise) return '1.00'
  const inc = Math.max(0, betTarget.value - (hand.value.current_bet || 0))
  return (inc / hand.value.min_raise).toFixed(2)
})

function buzz() {
  if (navigator.vibrate) navigator.vibrate(15)
}
function resetBet() {
  chipStack.value = []
  betTarget.value = minTarget.value
}
function clampBet() {
  if (betTarget.value < minTarget.value) betTarget.value = minTarget.value
  if (betTarget.value > maxTarget.value) betTarget.value = maxTarget.value
}
function addChip(v) {
  if (betTarget.value >= maxTarget.value) return
  chipStack.value.push(v)
  betTarget.value = Math.min(maxTarget.value, betTarget.value + v)
  buzz()
}
function undoChip() {
  const v = chipStack.value.pop()
  if (!v) return
  betTarget.value = Math.max(minTarget.value, betTarget.value - v)
  buzz()
}
function setMinBet() {
  chipStack.value = []
  betTarget.value = minTarget.value
  buzz()
}
function setMaxBet() {
  chipStack.value = []
  betTarget.value = maxTarget.value
  buzz()
}
// 按底池比例下注 / 加注
function setPotBet(ratio) {
  if (!hand.value) return
  const pot = hand.value.pot || 0
  const base = isRaiseMode.value ? (hand.value.current_bet || 0) : 0
  const target = Math.round(base + pot * ratio)
  chipStack.value = []
  betTarget.value = Math.max(minTarget.value, Math.min(maxTarget.value, target))
  buzz()
}

// 常用语 / 表情快捷聊天：内容来自后端 /api/chat_config（backend/chat_config.json）
const QUICK_CHATS = ref([
  '搞快点！', '认真了！', '我真服了呀!', 'nice fold!', '埋伏一手~',
  '想偷我的鸡？', '运气不错！', '打得不错！', '我有牌！', 'Fold 早了!', '送你了！',
  '这你Raise我？'
])
const EMOJIS = ref(['👍', '😂', '😭', '😎', '🤔', '🔥', '🌹', '💩', '😱', '😡', '🤝', '🫡'])
onMounted(async () => {
  try {
    const r = await fetch('/api/chat_config', { cache: 'no-store' })
    if (!r.ok) return
    const d = await r.json()
    if (Array.isArray(d.quick_chats) && d.quick_chats.length) QUICK_CHATS.value = d.quick_chats
    if (Array.isArray(d.emojis) && d.emojis.length) EMOJIS.value = d.emojis
  } catch (e) {
    /* 接口不可用时使用内置默认值 */
  }
})
const chatOpen = ref(false)
const emojiOpen = ref(false)
function toggleChat() {
  chatOpen.value = !chatOpen.value
  if (chatOpen.value) emojiOpen.value = false
}
function toggleEmoji() {
  emojiOpen.value = !emojiOpen.value
  if (emojiOpen.value) chatOpen.value = false
}
function sendQuickChat(text) {
  sendChat(text)
  chatOpen.value = false
  buzz()
}
function sendEmoji(emoji) {
  sendChat(emoji)
  emojiOpen.value = false
  buzz()
}

// 轮到自己时屏幕边缘轻微闪烁
const turnFlash = ref(false)
let turnFlashTimer = null
watch(myTurn, (v) => {
  if (v) {
    resetBet()
    turnFlash.value = false
    requestAnimationFrame(() => { turnFlash.value = true })
    clearTimeout(turnFlashTimer)
    turnFlashTimer = setTimeout(() => { turnFlash.value = false }, 1300)
  }
})
watch([minTarget, maxTarget], clampBet)

const secondsLeft = computed(() =>
  hand.value && hand.value.deadline
    ? Math.max(0, Math.ceil(hand.value.deadline - state.now / 1000))
    : null
)

const blindLeft = computed(() => {
  const b = room.value.blinds
  if (b.next_level_in === null || b.next_level_in === undefined) return null
  const drift = (state.now - (room.value.server_time || state.now)) / 1000
  return Math.max(0, b.next_level_in - drift)
})

const actorName = computed(() => {
  if (!hand.value || !hand.value.actor_uid) return ''
  const s = room.value.seats.find((x) => x.uid === hand.value.actor_uid)
  if (!s) return ''
  const no = s.seat + 1
  return s.is_bot ? `AI${no}` : `${no} 号`
})

const statusText = computed(() => {
  if (room.value.phase === 'over') return '本局比赛已结束'
  if (!me.value.seated) {
    if (me.value.left && me.value.rank) return `已离开本局 · 第 ${me.value.rank} 名`
    return '旁观中 · 等待本局结束'
  }
  if (me.value.eliminated) return `你已被淘汰 · 第 ${me.value.rank} 名`
  if (!mySeat.value) return '旁观中'
  if (mySeat.value.in_hand === false) return '已入座 · 下一手开始参战'
  if (mySeat.value.folded) return '你已 Fold，等待本手结束'
  if (mySeat.value.all_in) return '你已全部投入，等待发牌'
  if (myTurn.value) return '轮到你行动'
  return actorName.value ? `等待 ${actorName.value} 行动…` : '等待其他玩家行动…'
})

const settleText = computed(() => {
  const info = state.settleInfo
  if (!info || !info.winners.length) return ''
  const who = info.winners.join('、')
  const reason = info.hand && info.hand !== '其余玩家 Fold' ? `以 ${info.hand} ` : ''
  return `${who} ${reason}赢得 ${fmt(info.amount)}`
})

function doAct(action, amount) {
  buzz()
  act(action, amount)
}

// 确认投入时筹码飞向积分池
const flyingChips = ref([])
let flySeq = 0
function flyToPot() {
  const batch = [
    { id: ++flySeq, dx: -14, delay: 0 },
    { id: ++flySeq, dx: 10, delay: 0.05 },
    { id: ++flySeq, dx: -4, delay: 0.1 },
    { id: ++flySeq, dx: 16, delay: 0.14 }
  ]
  flyingChips.value.push(...batch)
  setTimeout(() => {
    const ids = new Set(batch.map((c) => c.id))
    flyingChips.value = flyingChips.value.filter((c) => !ids.has(c.id))
  }, 800)
}
function actWithFly(action, amount) {
  if (action === 'raise' || action === 'call') flyToPot()
  doAct(action, amount)
}

function openResult() {
  if (room.value.result) state.showResult = true
}

// ---------------- 娱乐模式 ----------------
const ent = computed(() => room.value.entertainment || { active: false, lucky_cards: [], bomb_seat: null })
const bombSeat = computed(() => (ent.value.active ? ent.value.bomb_seat : null))
function rankText(c) {
  if (!c) return ''
  return c[0] === 'T' ? '10' : c[0]
}
function seatLabel(seat) {
  if (seat === null || seat === undefined) return '—'
  const s = room.value.seats[seat]
  return s && s.is_bot ? `AI${seat + 1}` : `${seat + 1}号`
}

// 公示 5 秒后自动收起，固定展示在屏幕右上角
const entFull = ref(true)
let entFullTimer = null
function showEntFull(ms = 5000) {
  entFull.value = true
  clearTimeout(entFullTimer)
  entFullTimer = setTimeout(() => { entFull.value = false }, ms)
}
watch(() => ent.value.active, (v) => {
  if (v) showEntFull(5000)
}, { immediate: true })

// 炸弹池触发：重新弹出面板提示
const bombPopupShow = ref(false)
let bombPopupTimer = null
const lastBombHand = ref(null)
watch(() => (hand.value ? hand.value.bomb_pot : false), (v) => {
  if (!v || !hand.value) return
  if (lastBombHand.value === hand.value.no) return
  lastBombHand.value = hand.value.no
  bombPopupShow.value = true
  showEntFull(5000)
  sfx('allin')
  clearTimeout(bombPopupTimer)
  bombPopupTimer = setTimeout(() => { bombPopupShow.value = false }, 4200)
}, { immediate: true })

// 幸运手牌：只通知持牌者本人，弹窗样式与炸弹池一致
const luckyPopupShow = ref(false)
let luckyPopupTimer = null
watch(() => (state.luckyHand ? state.luckyHand.ts : 0), (v) => {
  if (!v) return
  luckyPopupShow.value = true
  sfx('bonus')
  clearTimeout(luckyPopupTimer)
  luckyPopupTimer = setTimeout(() => { luckyPopupShow.value = false }, 4200)
})

// ---------------- 长按头像互动 ----------------
const seatMenu = ref(null)
const menuTarget = computed(() => {
  if (!seatMenu.value) return null
  return room.value.seats.find((s) => s.uid === seatMenu.value.uid) || null
})
const menuStyle = computed(() => {
  if (!seatMenu.value) return {}
  const m = seatMenu.value
  if (typeof m.x === 'number' && typeof m.y === 'number') {
    return { left: m.x + 'px', top: m.y + 'px', transform: 'translate(-50%, -50%)' }
  }
  return {
    left: m.x + '%',
    top: m.y + '%',
    transform: m.y < 35 ? 'translate(-50%, 46%)' : 'translate(-50%, -112%)'
  }
})
// 头像中心（视口坐标）
function avatarCenter(seat) {
  const el = document.querySelector(`.seat[data-seat="${seat}"] .avatar-wrap`)
  if (!el) return null
  const r = el.getBoundingClientRect()
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 }
}
function onSeatInteract(payload) {
  if (!payload || !payload.uid || payload.uid === me.value.uid) return
  if (!me.value.seated || room.value.phase === 'over') return
  const c = avatarCenter(payload.seat)
  seatMenu.value = c ? { ...payload, x: c.x, y: c.y } : { ...payload }
  buzz()
}
function closeSeatMenu() {
  seatMenu.value = null
}
function doInteract(kind) {
  const m = seatMenu.value
  if (!m) return
  interact(m.uid, kind)
  seatMenu.value = null
  buzz()
}

// ---------------- emoji 飞行动画 ----------------
const emojiFlights = ref([])
let emojiSeq = 0
watch(() => state.interaction, (it) => {
  if (!it || !it.id) return
  const from = avatarCenter(it.from_seat)
  const to = avatarCenter(it.to_seat)
  if (!from || !to) return
  const item = {
    id: ++emojiSeq,
    emoji: it.kind === 'explode' ? '💩' : (it.kind === 'flower' ? '🌹' : '👍'),
    x: from.x,
    y: from.y,
    go: false
  }
  emojiFlights.value.push(item)
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      item.go = true
      item.x = to.x
      item.y = to.y
    })
  })
  setTimeout(() => {
    emojiFlights.value = emojiFlights.value.filter((f) => f.id !== item.id)
  }, 1300)
  sfx(it.kind === 'explode' ? 'allin' : 'chat')
})

// ---------------- 踢人投票 ----------------
const vote = computed(() => room.value.kick_vote || null)
const voteLeft = computed(() => {
  if (!vote.value) return 0
  return Math.max(0, Math.ceil(vote.value.deadline - state.now / 1000))
})
// 本轮投票的本地选择，用于立即反馈并防止重复点击
const myChoice = ref(null)
watch(() => vote.value && vote.value.id, () => { myChoice.value = null })
function castVote(yes) {
  if (myChoice.value) return
  myChoice.value = yes ? 'yes' : 'no'
  castKickVote(yes)
  buzz()
}

// ---------------- 娱乐额外奖励播报 ----------------
const bonusShow = ref(false)
let bonusTimer = null
watch(() => state.bonusInfo, (info) => {
  if (!info) return
  sfx('bonus')
  bonusShow.value = true
  clearTimeout(bonusTimer)
  bonusTimer = setTimeout(() => { bonusShow.value = false }, 3600)
})

// 娱乐模式开局玩法提示
const entIntroShow = ref(false)
let entIntroTimer = null
watch(() => state.entIntro, (v) => {
  if (!v) return
  sfx('bonus')
  entIntroShow.value = true
  clearTimeout(entIntroTimer)
  entIntroTimer = setTimeout(() => {
    entIntroShow.value = false
    state.entIntro = false
  }, 4600)
}, { immediate: true })
</script>

<template>
  <div class="screen" :class="{ 'turn-flash': turnFlash }">
    <header class="topbar game-topbar">
      <div>
        <div class="gt-hand">底分 {{ room.blinds.sb }} / {{ room.blinds.bb }}</div>
        <div class="gt-sub">
          {{ room.blinds.level_name }} · {{ hand ? '第 ' + hand.no + ' 手' : '准备发牌' }}
        </div>
      </div>
      <div class="gt-right">
        <span
          class="countdown-pill"
          :class="{ fixed: room.blinds.mode === 'fixed' || blindLeft === null }"
        >
          {{ room.blinds.mode === 'fixed' || blindLeft === null ? '固定底分' : '底分提升 ' + mmss(blindLeft) }}
        </span>
        <button
          v-if="!me.seated && room.phase === 'playing' && room.counts.seated < room.counts.max"
          class="icon-btn"
          @click="state.view = 'join'"
        >入座</button>
        <ThemeToggle />
        <button v-if="me.seated" class="icon-btn" @click="leaveTable">离开</button>
        <button class="icon-btn" @click="getLastHand">记录</button>
        <button v-if="room.result" class="icon-btn" @click="openResult">结果</button>
      </div>
    </header>

    <div class="join-apply-panel" v-if="isOwner && pendingApps.length">
      <div class="ja-title">入座申请</div>
      <div class="ja-row" v-for="a in pendingApps" :key="a.uid">
        <span class="ja-name">{{ a.nickname }}</span>
        <button class="ja-ok" @click="approveJoin(a.uid)">同意</button>
        <button class="ja-no" @click="rejectJoin(a.uid)">拒绝</button>
      </div>
    </div>

    <div class="felt-wrap" :class="{ dealing }">
      <div class="felt"></div>

      <div class="ent-bar" v-if="ent.active && entFull">
        <span class="ent-tag">娱乐模式</span>
        <span class="ent-item">
          幸运手牌
          <b v-for="c in ent.lucky_cards" :key="c" class="ent-card">{{ rankText(c) }}</b>o
        </span>
        <span class="ent-item">炸弹位 <b class="ent-bomb">{{ seatLabel(ent.bomb_seat) }}</b></span>
        <span v-if="hand && hand.bomb_pot" class="ent-item ent-bomb-live">本手炸弹池</span>
      </div>

      <div class="kick-vote-bar" v-if="vote">
        <div class="kv-title">投票请出 {{ seatLabel(vote.target_seat) }} · {{ voteLeft }}s</div>
        <div class="kv-counts">已同意 {{ vote.yes.length }} / {{ vote.eligible.length }}（过半即通过）</div>
        <div class="kv-actions" v-if="room.me_can_vote && !myChoice">
          <button class="kv-yes" @click="castVote(true)">同意</button>
          <button class="kv-no" @click="castVote(false)">拒绝</button>
        </div>
        <div class="kv-done" v-else-if="myChoice">
          已投 {{ myChoice === 'yes' ? '同意' : '拒绝' }}，等待其他玩家
        </div>
      </div>

      <div class="felt-center">
        <div class="timer-slot">
          <div class="timer-pill auto" v-if="autoEndIn !== null">
            无真人玩家 · {{ autoEndIn }}s 后自动结束
          </div>
          <div class="timer-pill" v-else-if="hand && hand.actor_uid && secondsLeft !== null">
            ⏰ {{ secondsLeft }}s
          </div>
        </div>
        <div class="pot-pill" v-if="!state.settleInfo">Pot <b>{{ fmt(hand ? hand.pot : 0) }}</b></div>
        <div class="settle-banner" v-else :class="{ 'is-hidden': showWinnerPanel }">{{ settleText }}</div>
        <div class="community-wrap">
          <div class="winner-panel" v-if="showWinnerPanel">
            <div class="winner-panel-head">
              <span class="winner-split" v-if="winnerPanel.length > 1">平分积分池</span>
              <button class="winner-next" @click="dismissWinner">下一局</button>
            </div>
            <div class="winner-item" v-for="w in winnerPanel" :key="w.uid">
              <div class="winner-text">{{ w.name }} 获胜｜牌型：{{ w.hand }}</div>
            </div>
          </div>
          <div class="community-row">
            <template v-for="i in 5" :key="i">
              <PlayingCard
                v-if="hand && hand.community[i - 1]"
                :card="hand.community[i - 1]"
                size="md"
                :highlight="communityHighlight.has(hand.community[i - 1])"
              />
              <div v-else class="pcard md empty-card"></div>
            </template>
          </div>
        </div>
        <div class="ent-lucky" v-if="ent.active">
          <span class="el-label">🍀</span>
          <b v-for="c in ent.lucky_cards" :key="c" class="em-card">{{ rankText(c) }}</b>o
        </div>
        <div class="street-label" v-else-if="hand">
          {{ hand.street_cn }}
        </div>
      </div>

      <SeatView
        v-for="s in tableSeats"
        :key="s.seat"
        :seat="s"
        :is-self="s.self"
        :is-bomb="bombSeat !== null && s.seat === bombSeat"
        :chat="state.chats[s.uid] || null"
        :card-delays="seatReveal[s.seat] || []"
        :turn-left="s.is_actor && secondsLeft !== null ? secondsLeft : null"
        :turn-total="30"
        @interact="onSeatInteract"
      />

      <div class="emoji-layer" v-if="emojiFlights.length">
        <div
          v-for="f in emojiFlights"
          :key="f.id"
          class="emoji-fly"
          :class="{ go: f.go }"
          :style="{ left: f.x + 'px', top: f.y + 'px' }"
        >{{ f.emoji }}</div>
      </div>

      <div class="seat-menu-mask" v-if="seatMenu" @click="closeSeatMenu"></div>
      <div class="seat-menu" v-if="seatMenu" :style="menuStyle">
        <div class="sm-emojis">
          <button class="sm-emoji" @click="doInteract('like')">👍</button>
          <button class="sm-emoji" @click="doInteract('flower')">🌹</button>
          <button class="sm-emoji" @click="doInteract('explode')">💩</button>
        </div>
        <button
          v-if="isOwner && menuTarget"
          class="sm-btn kick"
          @click="doInteract('kick')"
        >{{ menuTarget.is_bot ? '踢出' : '踢出投票' }}</button>
      </div>

      <div class="deal-layer" v-if="dealSeq.length">
        <div
          v-for="d in dealSeq"
          :key="d.id"
          class="deal-fly"
          :style="{ '--tx': d.x + '%', '--ty': d.y + '%', animationDelay: d.delay + 's' }"
        ></div>
      </div>

      <div
        v-for="c in flyingChips"
        :key="c.id"
        class="pot-fly"
        :style="{ left: 'calc(50% + ' + c.dx + 'px)', animationDelay: c.delay + 's' }"
      ></div>

      <div
        v-for="f in potFlights"
        :key="'pot-' + f.id"
        class="pot-to-winner"
        :style="{ '--tx': f.tx, '--ty': f.ty, animationDelay: f.delay + 's' }"
      ></div>
    </div>

    <div class="action-bar">
      <div v-if="room.phase === 'over'" class="over-bar">
        <div class="over-text">本局比赛已结束</div>
        <button
          v-if="me.is_owner || !room.owner_uid"
          class="btn primary over-reset"
          @click="resetRoom"
        >{{ me.is_owner ? '重置房间 · 开新一局' : '结束本局并重置' }}</button>
        <div v-else class="over-wait">等待房主重置房间</div>
      </div>
      <template v-else-if="canRevealFold">
        <div class="fold-reveal-bar">
          <div class="fold-reveal-text">
            本手已 Fold，可亮出底牌展示
          </div>
          <div class="fold-reveal-actions">
            <button class="btn ghost fold-reveal-btn" @click="declineReveal">保持隐藏</button>
            <button class="btn primary fold-reveal-btn" @click="doReveal">亮出底牌</button>
          </div>
        </div>
      </template>
      <template v-else-if="canRevealWin">
        <div class="fold-reveal-bar">
          <div class="fold-reveal-text">
            本手收池成功，可亮出底牌展示
          </div>
          <div class="fold-reveal-actions">
            <button class="btn ghost fold-reveal-btn" @click="declineReveal">保持隐藏</button>
            <button class="btn primary fold-reveal-btn" @click="doReveal">亮出底牌</button>
          </div>
        </div>
      </template>
      <template v-else-if="myTurn && room.phase === 'playing'">
        <div class="bet-row" v-if="canRaise">
          <div class="bet-info">
            <div class="bet-need">
              <span>共需</span>
              <b>{{ fmt(betNeeded) }}</b>
              <i v-if="isRaiseMode">{{ betMultText }}x</i>
            </div>
            <div class="bet-ctrls">
              <button class="bet-ctrl" @click="setMinBet">最小</button>
              <button class="bet-ctrl" :disabled="!chipStack.length" @click="undoChip">减</button>
              <button class="bet-ctrl ratio" @click="setPotBet(1)">全底池</button>
              <button class="bet-ctrl" @click="setMaxBet">全下</button>
            </div>
          </div>
          <div class="chips">
            <button
              v-for="(c, i) in COIN_STEPS"
              :key="c.v"
              class="coin"
              :class="'coin-' + i"
              @click="addChip(c.v)"
            >
              <span class="coin-val">{{ c.label }}</span>
              <span v-if="chipCounts[c.v]" class="coin-badge">+{{ chipCounts[c.v] }}</span>
            </button>
            <span v-if="bbUnit && bbUnit <= me.chips" class="chips-divider" aria-hidden="true"></span>
            <button
              v-if="bbUnit && bbUnit <= me.chips"
              class="coin coin-bb"
              @click="addChip(bbUnit)"
            >
              <span class="coin-val">BB</span>
              <span class="coin-sub">{{ fmt(bbUnit) }}</span>
              <span v-if="chipCounts[bbUnit]" class="coin-badge">+{{ chipCounts[bbUnit] }}</span>
            </button>
          </div>
        </div>
        <div class="actions">
          <button class="act-btn fold" @click="doAct('fold')">Fold</button>
          <button class="act-btn call" @click="actWithFly(canCheck ? 'check' : 'call')">
            {{ canCheck ? 'Check' : 'Call' }}
            <small v-if="!canCheck">{{ fmt(callAmount) }}</small>
          </button>
          <button class="act-btn raise" :disabled="!canRaise" @click="actWithFly('raise', betTarget)">
            {{ raiseLabel }}
            <small v-if="canRaise">{{ fmt(betTarget) }}</small>
          </button>
        </div>
      </template>
      <div v-else class="turn-hint" :class="{ strong: myTurn, bad: me.eliminated }">
        <span>{{ statusText }}</span>
        <button
          v-if="canPreFold"
          class="prefold-btn"
          :class="{ active: state.preFold }"
          @click="togglePreselect"
        >本轮 Fold</button>
        <span v-if="room.phase === 'playing' && !mySeat && room.owner_uid === me.uid" style="font-size: 11px">
          （房主观战）
        </span>
      </div>
    </div>

    <div class="bomb-pop" v-if="bombPopupShow">
      <div class="bp-title">💣 炸弹池触发</div>
      <div class="bp-desc">每位玩家投入 1 个 BB · 跳过翻前 · 收池奖励按参与人数 × 1 个 BB，上限 1 万</div>
    </div>

    <div class="bomb-pop lucky-pop" v-if="luckyPopupShow">
      <div class="bp-title">🍀 幸运手牌</div>
      <div class="bp-desc">你的底牌命中幸运手牌 · 收池额外奖励对手投入总额（上限 3 万）</div>
      <div class="bp-desc">获胜后需强制亮牌</div>
    </div>

    <div class="bonus-banner ent-intro" v-if="entIntroShow">
      <div class="bonus-glow"></div>
      <div class="bonus-title">✦ 娱乐模式开启 ✦</div>
      <div class="ent-intro-rules">
        <div>同花顺 · 四条 · 27o 各奖励 1 万 · 幸运手牌额外奖励对手投入总额（上限 3 万）</div>
        <div>炸弹局：参与人数 × 1 个BB（上限 1 万）</div>
      </div>
      <div class="bonus-sub">已公示幸运手牌与炸弹位，D 位轮到炸弹位时触发炸弹池（每人 1 个 BB）</div>
    </div>

    <div class="bonus-banner" v-if="bonusShow && state.bonusInfo">
      <div class="bonus-glow"></div>
      <div class="bonus-title">✦ 娱乐奖励触发 ✦</div>
      <div class="bonus-labels">
        <span v-for="l in state.bonusInfo.labels" :key="l" class="bonus-label">{{ l }}</span>
      </div>
      <div class="bonus-amount">额外奖励 <b>+{{ fmt(state.bonusInfo.amount) }}</b></div>
      <div class="bonus-sub" v-if="state.bonusInfo.hand_name">牌型：{{ state.bonusInfo.hand_name }}o</div>
    </div>

    <div class="chat-wrap" v-if="me.seated">
      <div class="chat-buttons">
        <button class="chat-trigger" aria-label="常用语" @click="toggleChat">
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
            <path d="M4 3h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z" fill="currentColor"/>
          </svg>
        </button>
        <button class="chat-trigger emoji-trigger" aria-label="表情" @click="toggleEmoji">🙂</button>
      </div>
      <div class="chat-menu" v-if="chatOpen">
        <button v-for="t in QUICK_CHATS" :key="t" @click="sendQuickChat(t)">{{ t }}</button>
      </div>
      <div class="emoji-menu" v-if="emojiOpen">
        <button v-for="e in EMOJIS" :key="e" @click="sendEmoji(e)">{{ e }}</button>
      </div>
    </div>
  </div>
</template>

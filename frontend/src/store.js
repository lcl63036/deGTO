import { reactive } from 'vue'

const UID_KEY = 'card_uid'
const NICK_KEY = 'card_nick'
const THEME_KEY = 'card_theme'

// 部分浏览器/隐私模式禁止访问本地存储会直接抛错，统一兜底避免整个页面加载失败
function readStore(key) {
  try {
    return localStorage.getItem(key)
  } catch (e) {
    return null
  }
}

function writeStore(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch (e) {
    /* 忽略存储不可用 */
  }
}

function loadThemeMode() {
  const saved = readStore(THEME_KEY)
  return saved === 'light' || saved === 'dark' ? saved : 'auto'
}

const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')

function resolveTheme(mode) {
  if (mode === 'auto') return darkQuery.matches ? 'dark' : 'light'
  return mode
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', theme === 'dark' ? '#171a20' : '#eef5f2')
}

function ensureUid() {
  let uid = readStore(UID_KEY)
  if (!uid) {
    uid = (typeof crypto !== 'undefined' && crypto.randomUUID)
      ? crypto.randomUUID()
      : 'u' + Date.now().toString(16) + Math.random().toString(16).slice(2)
    writeStore(UID_KEY, uid)
  }
  return uid
}

const savedThemeMode = loadThemeMode()

export const state = reactive({
  uid: ensureUid(),
  nickname: readStore(NICK_KEY) || '',
  themeMode: savedThemeMode,
  theme: resolveTheme(savedThemeMode),
  agreed: false,
  showAgreement: true,
  connected: false,
  room: null,
  welcome: null,
  applyStatus: '',
  rejectReason: '',
  view: 'auto',
  now: Date.now(),
  handRecord: null,
  settleInfo: null,
  chats: {},
  interaction: null,
  bonusInfo: null,
  luckyHand: null,
  entIntro: false,
  showRecord: false,
  showResult: false,
  preFold: false,
  toasts: []
})

applyTheme(state.theme)

export function setTheme(mode) {
  state.themeMode = mode === 'light' || mode === 'dark' ? mode : 'auto'
  state.theme = resolveTheme(state.themeMode)
  writeStore(THEME_KEY, state.themeMode)
  applyTheme(state.theme)
}

export function toggleTheme() {
  const order = ['auto', 'light', 'dark']
  const next = order[(order.indexOf(state.themeMode) + 1) % order.length]
  setTheme(next)
}

// 跟随系统：系统主题变化时自动切换（仅“自动”模式生效）
function onSystemThemeChange(e) {
  if (state.themeMode !== 'auto') return
  state.theme = e.matches ? 'dark' : 'light'
  applyTheme(state.theme)
}
if (darkQuery.addEventListener) darkQuery.addEventListener('change', onSystemThemeChange)
else if (darkQuery.addListener) darkQuery.addListener(onSystemThemeChange)

export function acceptAgreement() {
  state.agreed = true
  state.showAgreement = false
}

export function declineAgreement() {
  state.agreed = false
  state.showAgreement = false
}

let socket = null
let retryTimer = null
let toastSeq = 0

function pushToast(msg, level = 'info') {
  if (!msg) return
  const id = ++toastSeq
  state.toasts.push({ id, msg, level })
  setTimeout(() => {
    state.toasts = state.toasts.filter(t => t.id !== id)
  }, 2800)
}

export function toast(msg, level = 'info') {
  pushToast(msg, level)
}

// 访问后缀校验：直接从页面 URL /invite/<key> 中取出，随 WebSocket 带上
function accessKey() {
  const m = location.pathname.match(/^\/invite\/([^/]+)\/?$/)
  return m ? decodeURIComponent(m[1]) : ''
}

export function connect() {
  if (socket && (socket.readyState === WebSocket.CONNECTING || socket.readyState === WebSocket.OPEN)) return
  clearTimeout(retryTimer)
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const key = accessKey()
  const qs = key ? `?key=${encodeURIComponent(key)}` : ''
  socket = new WebSocket(`${proto}://${location.host}/ws${qs}`)

  socket.onopen = () => {
    state.connected = true
    socket.send(JSON.stringify({ type: 'hello', uid: state.uid, nickname: state.nickname }))
  }
  socket.onmessage = (ev) => {
    let msg
    try { msg = JSON.parse(ev.data) } catch { return }
    handle(msg)
  }
  socket.onclose = (ev) => {
    state.connected = false
    if (ev && ev.code === 4003) {
      window.location.href = '/gate'
      return
    }
    retryTimer = setTimeout(connect, 1500)
  }
  socket.onerror = () => {}
}

function handle(msg) {
  switch (msg.type) {
    case 'welcome':
      state.welcome = msg
      if (msg.uid && msg.uid !== state.uid) {
        state.uid = msg.uid
        writeStore(UID_KEY, msg.uid)
      }
      break
    case 'state':
      state.room = msg
      if (msg.me && msg.me.pending) state.applyStatus = 'pending'
      if (msg.phase === 'waiting') {
        state.showResult = false
        state.settleInfo = null
      }
      maybeAutoFold()
      break
    case 'join_approved':
      state.applyStatus = ''
      state.rejectReason = ''
      if (!msg.late) pushToast(msg.as_owner ? '你是房主，已入座' : '房主已同意入座', 'success')
      break
    case 'apply_pending':
      state.applyStatus = 'pending'
      break
    case 'join_apply_notify':
      pushToast(`${(msg.application && msg.application.nickname) || '有玩家'} 申请入座`, 'info')
      break
    case 'force_closed':
      pushToast('对局已被强行结束', 'error')
      setTimeout(() => window.location.reload(), 900)
      break
    case 'join_reject':
      state.applyStatus = 'rejected'
      state.rejectReason = msg.reason || '申请未通过'
      pushToast(msg.reason || '申请未通过', 'error')
      break
    case 'game_start':
      state.showResult = false
      state.handRecord = null
      state.settleInfo = null
      state.bonusInfo = null
      state.entIntro = false
      state.preFold = false
      pushToast('竞技赛开始', 'success')
      break
    case 'blind_update':
      pushToast(`底分提升：${msg.sb} / ${msg.bb}`, 'info')
      break
    case 'player_eliminate':
      pushToast(`${msg.name} 第 ${msg.rank} 名淘汰`, 'info')
      break
    case 'timeout_notice':
      pushToast(`${msg.name} 行动超时，自动 Fold`, 'info')
      break
    case 'match_end':
      state.showResult = true
      pushToast('本局竞技赛结束', 'success')
      break
    case 'hand_start':
      state.preFold = false
      state.settleInfo = null
      break
    case 'lucky_hand':
      // 只有持牌者本人收到：弹出面板提示，获胜后必须亮牌
      state.luckyHand = { hand_no: msg.hand_no || 0, ts: Date.now() }
      pushToast('你拿到了幸运手牌，获胜后有额外奖励', 'success')
      break
    case 'settle_result':
      state.settleInfo = {
        winners: msg.winners || [],
        uids: msg.uids || [],
        hand: msg.hand || '',
        amount: msg.amount || 0
      }
      break
    case 'chat':
      state.chats = {
        ...state.chats,
        [msg.uid]: { text: msg.text, id: msg.id }
      }
      break
    case 'interaction':
      state.interaction = { ...msg }
      break
    case 'kick_vote_result':
      pushToast(msg.kicked ? '投票通过，已将该玩家请出牌桌' : (msg.reason || '投票未通过'), msg.kicked ? 'success' : 'info')
      break
    case 'bonus_result':
      state.bonusInfo = {
        labels: msg.labels || [],
        amount: msg.amount || 0,
        uids: msg.uids || [],
        hand_name: msg.hand_name || ''
      }
      break
    case 'entertainment_start':
      state.entIntro = true
      break
    case 'last_hand':
      state.handRecord = msg.record
      state.showRecord = true
      break
    case 'toast':
      pushToast(msg.msg, msg.level || 'info')
      break
    default:
      break
  }
}

export function sendChat(text) {
  send('chat', { text })
}

export function interact(targetUid, kind) {
  send('interaction', { target_uid: targetUid, kind })
}

export function castKickVote(yes) {
  send('kick_vote', { yes: !!yes })
}

export function send(type, payload = {}) {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type, ...payload }))
  } else {
    pushToast('连接中，请稍候', 'error')
  }
}

export function applyJoin(nickname) {
  if (nickname) {
    state.nickname = nickname
    writeStore(NICK_KEY, nickname)
  }
  state.applyStatus = ''
  state.rejectReason = ''
  send('apply_join', nickname ? { nickname } : {})
}

export function setReady(ready) {
  send('set_ready', { ready })
}

export function transferOwner(targetUid) {
  send('transfer_owner', { target_uid: targetUid })
}

export function remindReady() {
  send('remind_ready')
}

export function startGame() {
  send('start_game')
}

export function addBot(seat, botType) {
  send('add_bot', { seat, bot_type: botType })
}

export function removeBot(seat) {
  send('remove_bot', { seat })
}

export function takeSeat(seat) {
  send('take_seat', { seat })
}

export function updateConfig(config) {
  send('config_update', config)
}

export function act(action, amount) {
  send('action', { action, amount })
}

export function togglePreFold() {
  state.preFold = !state.preFold
}

// 预选 Fold：轮到本人行动时自动弃牌（本轮有效，可随时取消）
function maybeAutoFold() {
  if (!state.preFold) return
  const room = state.room
  if (!room || room.phase !== 'playing' || !room.hand) return
  const seat = (room.seats || []).find((s) => s.uid === room.me.uid)
  if (!seat || !seat.in_hand || seat.folded || seat.all_in || room.me.eliminated) {
    state.preFold = false
    return
  }
  if (room.hand.actor_uid !== room.me.uid) return
  state.preFold = false
  send('action', { action: 'fold' })
}

export function revealFold() {
  send('reveal_fold')
}

export function getLastHand() {
  send('get_last_hand')
}

export function resetRoom() {
  send('reset_room')
}

export function approveJoin(uid) {
  send('join_approve', { apply_uid: uid })
}

export function rejectJoin(uid) {
  send('join_reject', { apply_uid: uid })
}

export function leaveTable() {
  if (!window.confirm('确定离开牌桌？对局中离开将视为放弃本局。')) return
  state.applyStatus = ''
  state.rejectReason = ''
  state.showResult = false
  state.showRecord = false
  state.view = 'auto'
  send('leave')
  pushToast('已离开牌桌', 'info')
}

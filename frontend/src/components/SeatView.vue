<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import PlayingCard from './PlayingCard.vue'
import { fmt } from '../fmt'
import { sfx } from '../sfx'

const props = defineProps({
  seat: { type: Object, required: true },
  isSelf: { type: Boolean, default: false },
  isBomb: { type: Boolean, default: false },
  cardDelays: { type: Array, default: () => [] },
  chat: { type: Object, default: null },
  turnLeft: { type: Number, default: null },
  turnTotal: { type: Number, default: 30 }
})
const emit = defineEmits(['interact'])

// 点击头像：弹出互动菜单（点赞 / 鲜花 / 炸弹 / 房主踢人）
function onAvatarClick() {
  if (!props.seat.occupied) return
  if (navigator.vibrate) navigator.vibrate(10)
  emit('interact', {
    uid: props.seat.uid,
    seat: props.seat.seat,
    x: props.seat.x,
    y: props.seat.y
  })
}

const initial = computed(() => {
  const no = props.seat.seat + 1
  return props.seat.is_bot ? `AI${no}` : `${no}`
})
const actionText = computed(() => {
  const t = props.seat.last_action || ''
  if (t.startsWith('小底分') || t.startsWith('大底分')) return ''
  return t
})
const pos = computed(() => ({
  left: props.seat.x + '%',
  top: props.seat.y + '%'
}))
// 座位在牌桌左半边时，靠近牌桌的一侧为右；右半边时为左
const sideClass = computed(() => (props.seat.x < 50 ? 'side-left' : 'side-right'))
// 贴近屏幕左右边缘的座位，底部信息行向内对齐，避免溢出被裁切
const edgeClass = computed(() => {
  if (props.seat.x <= 15) return 'edge-left'
  if (props.seat.x >= 85) return 'edge-right'
  return ''
})

// 头像外圈的圆形行动倒计时进度
const RING_LEN = 2 * Math.PI * 45
const ringProgress = computed(() => {
  if (props.turnLeft === null || props.turnLeft === undefined) return 0
  const total = props.turnTotal || 30
  return Math.max(0, Math.min(1, props.turnLeft / total))
})

const float = ref(null)
const actionKey = ref(0)
const betKey = ref(0)
const displayChips = ref(props.seat.chips || 0)
let chipRaf = null
let chipDelay = null

// 座位动作音效
watch(actionText, (t, old) => {
  if (!t || t === old) return
  if (t === 'Check' || t === '过牌') sfx('check')
  else if (t === 'Fold' || t === '弃牌') sfx('fold')
  else if (t === '全下' || t === 'ALL IN') sfx('allin')
  else sfx('bet')
})
let floatSeq = 0
let floatTimer = null
let chatTimer = null
const chatText = ref('')
const chatIsEmoji = ref(false)

// 纯表情消息用更大字号展示
function isEmojiOnly(text) {
  const t = (text || '').trim()
  return !!t && t.length <= 16 && !/[A-Za-z\u4e00-\u9fa5]/.test(t) && /\p{Emoji}/u.test(t)
}

// 常用语气泡：显示 4.5 秒后自动消失
watch(() => props.chat && props.chat.id, (id) => {
  if (!id) return
  sfx('chat')
  chatText.value = props.chat.text || ''
  chatIsEmoji.value = isEmojiOnly(chatText.value)
  clearTimeout(chatTimer)
  chatTimer = setTimeout(() => { chatText.value = '' }, 4500)
})

function showFloat(delta) {
  float.value = {
    text: (delta > 0 ? '+' : '-') + fmt(Math.abs(delta)),
    gain: delta > 0,
    id: ++floatSeq
  }
  clearTimeout(floatTimer)
  floatTimer = setTimeout(() => { float.value = null }, 1650)
}

// 积分变化：只在获胜收池时显示绿色 +N，投入不显示扣分
watch(() => props.seat.chips, (v, old) => {
  if (typeof v !== 'number' || typeof old !== 'number') return
  const delta = v - old
  if (delta > 0 && props.seat.is_winner) showFloat(delta)
})

// 积分增加时做滚动增长动画（底池飞抵后开始）
watch(() => props.seat.chips, (v, old) => {
  if (typeof v !== 'number') return
  if (typeof old !== 'number' || v <= old) {
    displayChips.value = v
    return
  }
  const from = old
  const to = v
  clearTimeout(chipDelay)
  cancelAnimationFrame(chipRaf)
  chipDelay = setTimeout(() => {
    const start = performance.now()
    const dur = 650
    const step = (t) => {
      const k = Math.min(1, (t - start) / dur)
      const eased = 1 - Math.pow(1 - k, 3)
      displayChips.value = Math.round(from + (to - from) * eased)
      if (k < 1) chipRaf = requestAnimationFrame(step)
      else displayChips.value = to
    }
    chipRaf = requestAnimationFrame(step)
  }, 850)
})

watch(() => props.seat.last_action, (v) => {
  if (v) actionKey.value++
})

watch(() => props.seat.bet, (v, old) => {
  if (typeof v !== 'number' || typeof old !== 'number') return
  if (v > old) betKey.value++
})

onBeforeUnmount(() => {
  clearTimeout(floatTimer)
  clearTimeout(chatTimer)
  clearTimeout(chipDelay)
  cancelAnimationFrame(chipRaf)
})
</script>

<template>
  <div
    class="seat"
    :data-seat="seat.seat"
    :class="[sideClass, edgeClass, {
      self: isSelf,
      folded: seat.folded,
      eliminated: seat.eliminated,
      actor: seat.is_actor,
      allin: seat.all_in,
      winner: seat.is_winner,
      empty: !seat.occupied,
      'has-under': !!actionText || seat.bet > 0,
      'fold-revealed': !!seat.fold_reveal
    }]"
    :style="pos"
  >
    <div class="seat-no" v-if="!seat.occupied">{{ seat.seat + 1 }}号</div>
    <template v-if="seat.occupied">
      <div class="seat-action chat" :class="{ emoji: chatIsEmoji }" v-if="chatText">{{ chatText }}</div>
      <div class="seat-profile">
        <div
          class="avatar-wrap"
          @click.stop="onAvatarClick"
          @contextmenu.prevent
        >
          <svg
            v-if="seat.is_actor && turnLeft !== null"
            class="turn-ring"
            viewBox="0 0 100 100"
          >
            <circle class="turn-ring-track" cx="50" cy="50" r="45" />
            <circle
              class="turn-ring-bar"
              :class="{ urgent: turnLeft !== null && turnLeft <= 5 }"
              cx="50" cy="50" r="45"
              :style="{
                strokeDasharray: RING_LEN,
                strokeDashoffset: RING_LEN * (1 - ringProgress)
              }"
            />
          </svg>
          <div class="avatar" :class="{ bot: seat.is_bot, 'txt-long': initial.length >= 3 }">
            {{ initial }}
          </div>
          <span v-if="isBomb" class="bomb-avatar-badge" title="炸弹位">💣</span>
        </div>
        <div class="chips-wrap">
          <div class="seat-chips">{{ fmt(displayChips) }}</div>
          <div class="seat-badges" v-if="seat.is_dealer || seat.is_sb || seat.is_bb">
            <span v-if="seat.is_dealer" class="dealer-badge">D</span>
            <span v-if="seat.is_sb" class="seat-tag blind">SB</span>
            <span v-if="seat.is_bb" class="seat-tag blind bb">BB</span>
          </div>
          <div class="seat-bet-row" v-if="actionText || seat.bet > 0" :key="actionKey + '-' + betKey">
            <span class="bet-act" v-if="actionText">{{ actionText }}</span>
            <span class="bet-amt" v-if="seat.bet > 0">{{ fmt(seat.bet) }}</span>
          </div>
        </div>
      </div>
      <div class="seat-cards" v-if="seat.cards && seat.cards.length">
        <PlayingCard
          v-for="(c, i) in seat.cards"
          :key="i"
          :card="c"
          :size="isSelf ? 'md' : 'xs'"
          :highlight="(seat.best_cards || []).includes(c)"
          :style="{ '--card-delay': (cardDelays[i] || 0) + 's' }"
        />
      </div>
      <div v-if="seat.all_in && seat.in_hand && !seat.folded" class="allin-badge">ALL IN</div>
      <div class="seat-tags">
        <span v-if="isSelf" class="seat-tag me">我</span>
        <span v-if="seat.is_winner" class="seat-tag win">胜</span>
        <span v-if="seat.folded && seat.fold_reveal" class="seat-tag fold-show">弃牌展示</span>
      </div>
      <div class="seat-rank" v-if="seat.eliminated">第 {{ seat.rank }} 名</div>
    </template>
    <template v-else>
      <div class="seat-empty-label">空位</div>
    </template>
    <div v-if="float" :key="float.id" class="chips-float" :class="{ gain: float.gain }">
      {{ float.text }}
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import {
  state, setReady, startGame, addBot, removeBot, updateConfig,
  approveJoin, rejectJoin, toast, leaveTable, takeSeat,
  transferOwner, remindReady
} from '../store'
import { fmt } from '../fmt'
import ThemeToggle from './ThemeToggle.vue'

const room = computed(() => state.room)
const me = computed(() => room.value.me)
const isOwner = computed(() => me.value.is_owner)
const seats = computed(() => room.value.seats)
const apps = computed(() => room.value.applications || [])
const counts = computed(() => room.value.counts)

const canStart = computed(() =>
  isOwner.value && counts.value.seated >= 3 && counts.value.ready >= counts.value.seated
)

const cfg = reactive({
  chips: room.value.config.chips,
  blind_mode: room.value.config.blind_mode,
  blind_speed: room.value.config.blind_speed || 'normal',
  bot_fold_reveal: room.value.config.bot_fold_reveal ?? 35,
  entertainment: !!room.value.config.entertainment
})
watch(
  () => room.value.config,
  (v) => {
    cfg.chips = v.chips
    cfg.blind_mode = v.blind_mode
    cfg.blind_speed = v.blind_speed || 'normal'
    cfg.bot_fold_reveal = v.bot_fold_reveal ?? 35
    cfg.entertainment = !!v.entertainment
  },
  { deep: true }
)

const BOT_TYPES = [
  { key: 'tag', name: '紧凶', desc: '只玩强牌，主动施压' },
  { key: 'lag', name: '松凶', desc: '范围很宽，高频提升投入' },
  { key: 'tp', name: '紧弱', desc: '只玩大牌，偏被动' },
  { key: 'lp', name: '松弱', desc: '爱跟随，很少提升投入' }
]

const showBot = ref(false)
const botSeat = ref(0)

function openBot(seat) {
  if (!isOwner.value) return
  botSeat.value = seat
  showBot.value = true
}

// 等待大厅自由选座：点击空位即可移动过去
function onEmptySeat(seat) {
  if (isOwner.value) {
    openBot(seat)
    return
  }
  takeSeat(seat)
}

function moveToSeat() {
  takeSeat(botSeat.value)
  showBot.value = false
}

function confirmBot(type) {
  addBot(botSeat.value, type)
  showBot.value = false
}

// 初始积分按 1 万档位增减，不再手动输入
const CHIP_STEP = 10000
const CHIP_MIN_UI = 10000
const CHIP_MAX_UI = 100000
const ENT_CHIPS = 30000
const FIXED_CHIPS = 10000
// 娱乐模式固定 3 万、固定底分模式固定 1 万，均不允许调整
const chipsLocked = computed(() => cfg.entertainment || cfg.blind_mode === 'fixed')
function adjustChips(delta) {
  if (!isOwner.value || chipsLocked.value) return
  const cur = Number(cfg.chips) || CHIP_MIN_UI
  cfg.chips = Math.min(CHIP_MAX_UI, Math.max(CHIP_MIN_UI, cur + delta * CHIP_STEP))
}

// 切换底分模式：固定底分时积分锁定为 1 万，切回定时但非娱乐时恢复可调
function setBlindMode(v) {
  cfg.blind_mode = v
  if (v === 'fixed' && !cfg.entertainment) cfg.chips = FIXED_CHIPS
  else if (v === 'timed' && cfg.entertainment) cfg.chips = ENT_CHIPS
}

function saveConfig() {
  const chips = Number(cfg.chips)
  if (!Number.isFinite(chips)) return toast('初始积分无效')
  if (chips < 5000 || chips > 100000) return toast('初始积分需在 5000 ~ 100000 之间')
  const botReveal = Number(cfg.bot_fold_reveal)
  if (!Number.isFinite(botReveal) || botReveal < 0 || botReveal > 100) {
    return toast('机器人弃牌亮牌概率需在 0 ~ 100 之间')
  }
  updateConfig({
    chips,
    blind_mode: cfg.blind_mode,
    blind_speed: cfg.blind_speed,
    bot_fold_reveal: Math.round(botReveal),
    entertainment: !!cfg.entertainment
  })
  toast('配置已保存', 'success')
}

// 升盲速度点击后立即保存生效
function setSpeed(v) {
  if (!isOwner.value) return
  cfg.blind_speed = v
  updateConfig({
    chips: Number(cfg.chips),
    blind_mode: cfg.blind_mode,
    blind_speed: v,
    bot_fold_reveal: Math.round(Number(cfg.bot_fold_reveal) || 0),
    entertainment: !!cfg.entertainment
  })
}

// 娱乐模式开关：立即保存生效（娱乐模式强制快速升档、积分固定 3 万）
function setEntertainment(v) {
  if (!isOwner.value) return
  cfg.entertainment = v
  cfg.chips = v ? ENT_CHIPS : (cfg.blind_mode === 'fixed' ? FIXED_CHIPS : Number(cfg.chips))
  updateConfig({
    chips: Number(cfg.chips),
    blind_mode: cfg.blind_mode,
    blind_speed: v ? 'fast' : cfg.blind_speed,
    bot_fold_reveal: Math.round(Number(cfg.bot_fold_reveal) || 0),
    entertainment: v
  })
  toast(v ? '已开启娱乐模式' : '已关闭娱乐模式', 'success')
}

function initial(s) {
  return s.is_bot ? `AI${s.seat + 1}` : `${s.seat + 1}`
}

// 房主转让：二次确认，避免误点
function confirmTransfer(uid) {
  if (!isOwner.value) return
  const s = seats.value.find((x) => x.uid === uid)
  if (!s) return
  if (!confirm(`确定把房主转让给 ${s.seat + 1} 号座位？转让后你将失去房主权限。`)) return
  transferOwner(uid)
}
</script>

<template>
  <div class="screen">
    <header class="topbar">
      <div>
        <h2>GTO策略学习</h2>
        <div class="sub">等待开赛 · {{ counts.seated }}/{{ counts.max }} 人</div>
      </div>
      <div style="display: flex; align-items: center; gap: 6px">
        <ThemeToggle />
        <span class="conn-dot" :class="{ on: state.connected }"></span>
        <span class="role-chip" :class="{ owner: isOwner }">{{ isOwner ? '房主' : '玩家' }}</span>
        <button class="icon-btn" @click="leaveTable">离开</button>
      </div>
    </header>

    <div class="scroll">
      <div class="wait-grid">
        <div
          v-for="s in seats"
          :key="s.seat"
          class="wait-seat"
          :class="{ empty: !s.occupied, owner: isOwner, mine: s.uid === me.uid }"
          @click="!s.occupied && onEmptySeat(s.seat)"
        >
          <div class="seat-no">{{ s.seat + 1 }}号</div>
          <template v-if="s.occupied">
            <div class="avatar" :class="{ bot: s.is_bot }">
              {{ initial(s) }}
              <span v-if="s.uid === room.owner_uid" class="dealer-dot">主</span>
            </div>
            <div class="wchips">{{ fmt(s.chips) }}</div>
            <div style="display: flex; gap: 3px; flex-wrap: wrap; justify-content: center">
              <span v-if="s.is_bot" class="wtag ai">{{ s.bot_label }}</span>
              <span v-else class="wtag" :class="{ ready: s.ready }">{{ s.ready ? '已准备' : '未准备' }}</span>
              <span v-if="s.uid === me.uid" class="wtag me">我</span>
              <span v-if="s.uid === room.owner_uid" class="wtag owner">房主</span>
              <button
                v-if="isOwner && !s.is_bot && s.uid !== me.uid"
                class="wtag owner-act"
                @click.stop="confirmTransfer(s.uid)"
              >转让房主</button>
            </div>
            <button
              v-if="isOwner && s.is_bot"
              class="remove-bot"
              @click.stop="removeBot(s.seat)"
              title="移除机器人"
            >×</button>
          </template>
          <template v-else>
            <div class="plus">{{ isOwner ? '+' : '·' }}</div>
            <div style="font-size: 11px">{{ isOwner ? '添加机器人' : '点击入座' }}</div>
          </template>
        </div>
      </div>
      <div class="seat-hint">点击任意空位可自由选择或更换座位</div>

      <section class="panel" v-if="isOwner">
        <h3>入座申请 <span class="count-badge">{{ apps.length }}</span></h3>
        <div v-if="apps.length === 0" class="empty-hint">暂无新的入座申请</div>
        <div v-for="a in apps" :key="a.uid" class="app-row">
          <span class="app-name">{{ a.nickname }}</span>
          <div class="app-actions">
            <button class="mini-btn ok" @click="approveJoin(a.uid)">同意</button>
            <button class="mini-btn no" @click="rejectJoin(a.uid)">拒绝</button>
          </div>
        </div>
      </section>

      <section class="panel" v-if="isOwner">
        <h3>赛前配置 <span class="count-badge">开局后锁定</span></h3>
        <div class="form-row">
          <label>初始积分</label>
          <div class="chips-stepper">
            <button
              class="step-btn"
              :disabled="chipsLocked || Number(cfg.chips) <= CHIP_MIN_UI"
              @click="adjustChips(-1)"
            >−</button>
            <b>{{ fmt(cfg.chips) }}</b>
            <button
              class="step-btn"
              :disabled="chipsLocked || Number(cfg.chips) >= CHIP_MAX_UI"
              @click="adjustChips(1)"
            >+</button>
          </div>
        </div>
        <div class="form-row">
          <label>底分模式</label>
          <div class="seg">
            <button :class="{ active: cfg.blind_mode === 'timed' }" @click="setBlindMode('timed')">定时提升底分</button>
            <button :class="{ active: cfg.blind_mode === 'fixed' }" @click="setBlindMode('fixed')">固定底分</button>
          </div>
        </div>
        <div class="form-row" v-if="cfg.blind_mode === 'timed' && !cfg.entertainment">
          <label>升盲速度</label>
          <div class="seg">
            <button :class="{ active: cfg.blind_speed === 'normal' }" @click="setSpeed('normal')">正常</button>
            <button :class="{ active: cfg.blind_speed === 'fast' }" @click="setSpeed('fast')">快速</button>
          </div>
        </div>
        <div class="form-row">
          <label>娱乐模式</label>
          <div class="seg">
            <button :class="{ active: !cfg.entertainment }" @click="setEntertainment(false)">关闭</button>
            <button :class="{ active: cfg.entertainment }" @click="setEntertainment(true)">开启</button>
          </div>
        </div>
        <div class="form-row" v-if="cfg.entertainment">
          <div class="status-line" style="text-align: left; margin: 0">
            娱乐模式固定初始积分 3 万 · 同花顺 / 四条 / 27o 各奖励 1 万积分 · 幸运手牌额外奖励1个底池（上限 3 万）· 炸弹局奖励上限 1 万
          </div>
        </div>
        <div class="form-row" v-if="cfg.blind_mode === 'timed'">
          <label>本级时长</label>
          <div class="input" style="display: flex; align-items: center">{{ room.blinds.level_minutes }} 分钟</div>
        </div>
        <div class="form-row">
          <label>机器人弃牌亮牌概率（%）</label>
          <input class="input" type="number" v-model.number="cfg.bot_fold_reveal" min="0" max="100" step="5" />
        </div>
        <button class="btn ghost" style="width: 100%; margin-top: 8px" @click="saveConfig">保存配置</button>
        <div class="status-line" style="text-align: left; margin-top: 8px">
          当前底分 {{ room.blinds.sb }}/{{ room.blinds.bb }} · 初始积分 {{ fmt(room.config.chips) }}
        </div>
      </section>

      <section class="panel">
        <h3>参赛信息</h3>
        <div class="info-row"><span>已入座</span><b>{{ counts.seated }} / {{ counts.max }}</b></div>
        <div class="info-row"><span>已准备</span><b>{{ counts.ready }} / {{ counts.seated }}</b></div>
        <div class="info-row"><span>机器人</span><b>{{ counts.bots }} 个</b></div>
        <div class="info-row">
          <span>底分模式</span>
          <b>{{ room.blinds.mode === 'timed' ? `定时提升底分 · ${room.blinds.speed === 'fast' ? '快速' : '正常'} · 第 ${room.blinds.level + 1} 级 ${room.blinds.level_minutes} 分钟` : '固定底分' }}</b>
        </div>
        <div class="status-line" style="text-align: left; margin-top: 10px; margin-bottom: 0">
          开赛条件：至少 3 人且全部准备完毕，由房主开始。机器人计入参赛人数与名次。
        </div>
      </section>
    </div>

    <footer class="wait-footer">
      <button class="btn" :class="me.ready ? 'ghost' : 'primary'" @click="setReady(!me.ready)">
        {{ me.ready ? '取消准备' : '准备' }}
      </button>
      <button v-if="isOwner" class="btn ghost" @click="remindReady">提醒准备</button>
      <button v-if="isOwner" class="btn primary" :disabled="!canStart" @click="startGame">
        开始竞技赛
      </button>
    </footer>

    <div class="modal-mask" v-if="showBot" @click.self="showBot = false">
      <div class="modal">
        <div class="modal-head">
          <h3>座位 {{ botSeat + 1 }}</h3>
          <button class="close-x" @click="showBot = false">×</button>
        </div>
        <button class="btn ghost" style="width: 100%; margin-bottom: 10px" @click="moveToSeat">
          移动到此座位
        </button>
        <div class="bot-list">
          <button v-for="b in BOT_TYPES" :key="b.key" class="bot-option" @click="confirmBot(b.key)">
            <div class="bot-name">{{ b.name }}</div>
            <div class="bot-desc">{{ b.desc }}</div>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.info-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: #4d6b60;
  padding: 5px 0;
  border-bottom: 1px solid #f3f8f6;
}
.info-row:last-of-type { border-bottom: 0; }
.info-row b { color: #20332c; font-size: 13px; }
.bot-list { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.bot-option {
  border: 1px solid var(--line);
  background: #f8fbf9;
  border-radius: 14px;
  padding: 14px 10px;
  text-align: center;
  transition: 0.15s;
}
.bot-option:active { background: #ecf8f2; border-color: #b9e6d2; }
.bot-name { font-size: 15px; font-weight: 800; color: #20332c; margin-bottom: 3px; }
.bot-desc { font-size: 11px; color: var(--sub); line-height: 1.4; }
.seat-hint { margin: 8px 0 0; text-align: center; font-size: 11px; color: var(--sub); }

[data-theme="dark"] .info-row {
  color: #9fb0c7;
  border-bottom-color: #1c2940;
}
[data-theme="dark"] .info-row b { color: #e6edf7; }
[data-theme="dark"] .bot-option { background: #171a20; }
[data-theme="dark"] .bot-option:active { background: #171a20; border-color: #2b4364; }
[data-theme="dark"] .bot-name { color: #e6edf7; }
[data-theme="dark"] .seat-hint { color: #7d8ea6; }
</style>

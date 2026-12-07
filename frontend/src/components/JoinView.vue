<script setup>
import { computed } from 'vue'
import { state, applyJoin } from '../store'
import { fmt } from '../fmt'
import ThemeToggle from './ThemeToggle.vue'

const room = computed(() => state.room)
const waiting = computed(() => room.value.phase === 'waiting')
const playing = computed(() => room.value.phase === 'playing')
const applying = computed(() => state.applyStatus === 'pending')
const seatsFree = computed(() => room.value.counts.seated < room.value.counts.max)
const leftMatch = computed(() => !!room.value.me.left && !room.value.me.seated)
const canApply = computed(() => {
  if (applying.value) return false
  if (waiting.value) return true
  if (playing.value) return seatsFree.value && !leftMatch.value
  return seatsFree.value
})

function submit() {
  if (!canApply.value) return
  applyJoin()
}
</script>

<template>
  <div class="screen join-screen">
    <div class="theme-fixed"><ThemeToggle /></div>

    <div class="brand">
      <div class="logo">♠</div>
      <h1>GTO策略学习</h1>
      <p>策略练习 · 3-9 人 · 虚拟积分</p>
    </div>

    <div class="join-card">
      <template v-if="waiting">
        <button class="btn primary" :disabled="!canApply" @click="submit">
          {{ applying ? '等待房主审核…' : '申请入座' }}
        </button>

        <div class="status-line" v-if="applying">申请已提交，请等待房主审核</div>
        <div class="status-line err" v-else-if="state.applyStatus === 'rejected'">{{ state.rejectReason }}</div>
        <div class="status-line" v-else-if="!room.owner_uid">你是第一位玩家，入座后自动成为房主</div>
        <div class="status-line err" v-else-if="!room.owner_online">房主暂时离开，请稍后再试</div>
        <div class="status-line" v-else>房主在线，提交申请后等待审核</div>
      </template>

      <template v-else-if="playing">
        <template v-if="leftMatch">
          <div class="status-line" style="margin-top: 0">你已离开本局比赛，可旁观等待下一局</div>
          <button class="btn ghost" style="margin-top: 12px" @click="state.view = 'table'">旁观对局</button>
        </template>
        <template v-else-if="seatsFree">
          <div class="status-line" style="margin-top: 0">对局进行中 · 可入座参战</div>
          <button class="btn primary" :disabled="!canApply" @click="submit">
            {{ applying ? '入座中…' : '入座参战' }}
          </button>
          <div class="status-line" v-if="state.applyStatus === 'rejected' && state.rejectReason">
            {{ state.rejectReason }}
          </div>
          <div class="status-line" v-else>
            本手旁观，下一手起参战 · 携带初始积分 {{ fmt(room.config.chips) }}
          </div>
          <button class="btn ghost" style="margin-top: 10px" @click="state.view = 'table'">先旁观</button>
        </template>
        <template v-else>
          <div class="status-line" style="margin-top: 0">
            座位已满（{{ room.counts.seated }}/{{ room.counts.max }}），可旁观等待
          </div>
          <button class="btn primary" style="margin-top: 12px" @click="state.view = 'table'">旁观对局</button>
        </template>
      </template>

      <template v-else>
        <template v-if="seatsFree">
          <div class="status-line" style="margin-top: 0">本局已结束 · 可入座等待下一局</div>
          <button class="btn primary" :disabled="!canApply" @click="submit">
            {{ applying ? '入座中…' : '入座等待' }}
          </button>
          <div class="status-line" v-if="state.applyStatus === 'rejected' && state.rejectReason">
            {{ state.rejectReason }}
          </div>
          <div class="status-line" v-else>房主重置房间后即可开始下一局</div>
          <button class="btn ghost" style="margin-top: 10px" @click="state.view = 'table'">查看牌桌</button>
        </template>
        <template v-else>
          <div class="status-line" style="margin-top: 0">
            座位已满（{{ room.counts.seated }}/{{ room.counts.max }}），等待房主重置房间
          </div>
          <button class="btn ghost" style="margin-top: 12px" @click="state.view = 'table'">查看牌桌</button>
        </template>
      </template>
    </div>

    <div class="room-meta">
      <span class="meta-chip">
        <span class="conn-dot" :class="{ on: state.connected }"></span>
        {{ state.connected ? '已连接' : '连接中' }}
      </span>
      <span class="meta-chip">座位 {{ room.counts.seated }}/{{ room.counts.max }}</span>
      <span class="meta-chip">底分 {{ room.blinds.sb }}/{{ room.blinds.bb }}</span>
      <span class="meta-chip">初始积分 {{ fmt(room.config.chips) }}</span>
    </div>
  </div>
</template>

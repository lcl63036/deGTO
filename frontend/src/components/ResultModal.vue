<script setup>
import { computed } from 'vue'
import { state, resetRoom } from '../store'
import { fmt } from '../fmt'

const room = computed(() => state.room)
const result = computed(() => room.value.result)
const isOwner = computed(() => room.value.me.is_owner)

// 座位号即玩家标识：展示「座位号 + 玩家」，机器人额外备注（AI）
function seatLabel(r) {
  if (!r) return ''
  if (r.seat === null || r.seat === undefined) return r.name || '玩家'
  const no = r.seat + 1
  return r.is_bot ? `${no}号玩家（AI）` : `${no}号玩家`
}

const championLabel = computed(() => {
  const list = result.value.ranking || []
  const top = list.find((r) => r.rank === 1) || list[0]
  return top ? seatLabel(top) : result.value.champion
})

function close() {
  state.showResult = false
}

function reset() {
  resetRoom()
  state.showResult = false
}
</script>

<template>
  <div class="modal-mask">
    <div class="modal">
      <div class="result-hero">
        <div class="trophy">🏆</div>
        <h2>{{ championLabel }} 夺冠</h2>
        <p>共 {{ result.participants }} 人参赛 · 虚拟积分结算</p>
      </div>

      <ul class="rank-list">
        <li
          v-for="r in result.ranking"
          :key="r.uid"
          class="rank-item"
          :class="{ champion: r.rank === 1, me: r.uid === state.uid }"
        >
          <span class="rank-no">{{ r.rank }}</span>
          <span class="rank-name">{{ seatLabel(r) }}</span>
          <span class="rank-chips">{{ fmt(r.chips) }}</span>
          <span class="rank-points">+{{ r.points }}</span>
        </li>
      </ul>

      <div class="modal-actions">
        <button v-if="isOwner" class="btn primary" @click="reset">重置房间</button>
        <button class="btn ghost" @click="close">关闭</button>
      </div>
    </div>
  </div>
</template>

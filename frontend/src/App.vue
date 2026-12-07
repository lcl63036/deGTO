<script setup>
import { computed, onMounted } from 'vue'
import { state, connect } from './store'
import JoinView from './components/JoinView.vue'
import WaitingRoom from './components/WaitingRoom.vue'
import GameTable from './components/GameTable.vue'
import ResultModal from './components/ResultModal.vue'
import HandRecordModal from './components/HandRecordModal.vue'
import AgreementModal from './components/AgreementModal.vue'
import ToastStack from './components/ToastStack.vue'

const screen = computed(() => {
  if (!state.room) return 'loading'
  const seated = state.room.me.seated
  if (state.room.phase === 'waiting') return seated ? 'waiting' : 'join'
  if (seated || state.view === 'table') return 'table'
  return 'join'
})

onMounted(() => {
  connect()
})
</script>

<template>
  <div class="app-shell">
    <template v-if="state.agreed">
      <div v-if="screen === 'loading'" class="loading-screen">
        <div class="spinner"></div>
        <div>{{ state.connected ? '正在进入房间…' : '正在连接服务器…' }}</div>
      </div>
      <JoinView v-else-if="screen === 'join'" />
      <WaitingRoom v-else-if="screen === 'waiting'" />
      <GameTable v-else />
      <ResultModal v-if="state.showResult && state.room && state.room.result" />
      <HandRecordModal v-if="state.showRecord && state.handRecord" />
      <ToastStack />
    </template>
    <div v-else-if="!state.showAgreement" class="blocked-screen">
      <h2>未同意用户协议</h2>
      <p>如您不同意本协议条款，请勿进入、使用本游戏。</p>
      <button class="btn primary" @click="state.showAgreement = true">重新阅读协议</button>
    </div>
    <AgreementModal v-if="state.showAgreement" />
  </div>
</template>

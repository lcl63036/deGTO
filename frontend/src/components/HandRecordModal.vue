<script setup>
import { computed } from 'vue'
import { state } from '../store'
import { fmt } from '../fmt'
import PlayingCard from './PlayingCard.vue'

const record = computed(() => state.handRecord)

function close() {
  state.showRecord = false
}
</script>

<template>
  <div class="modal-mask" @click.self="close">
    <div class="modal">
      <div class="modal-head">
        <h3>上一手记录 · 第 {{ record.hand_no }} 手</h3>
        <button class="close-x" @click="close">×</button>
      </div>

      <div class="record-section">
        <h4>公共牌</h4>
        <div class="record-board">
          <PlayingCard v-for="(c, i) in record.community" :key="i" :card="c" size="sm" />
          <span v-if="!record.community || !record.community.length" class="record-hand">本手未发公共牌</span>
        </div>
      </div>

      <div class="record-section">
        <h4>积分分配 · 总计 {{ fmt(record.total_pot) }}</h4>
        <div v-for="(p, i) in record.pots" :key="i" class="record-pot">
          <b>{{ fmt(p.amount) }}</b> → {{ (p.winners || []).join('、') }}
          <span class="record-hand">（{{ p.hand }}）</span>
        </div>
      </div>

      <div class="record-section">
        <h4>玩家明细</h4>
        <table class="record-players">
          <thead>
            <tr>
              <th>玩家</th>
              <th>底牌</th>
              <th>牌型</th>
              <th style="text-align: right">积分变动</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in record.players" :key="p.uid">
              <td>{{ p.name }}<span v-if="p.is_bot" style="color: #6a4ecb; font-size: 9px"> AI</span></td>
              <td>
                <span v-if="p.cards && p.cards.length" style="display: inline-flex; gap: 2px">
                  <PlayingCard v-for="(c, i) in p.cards" :key="i" :card="c" size="xs" />
                </span>
                <span v-else class="record-hand">-</span>
              </td>
              <td class="record-hand">{{ p.hand }}</td>
              <td style="text-align: right" :class="p.delta > 0 ? 'pos' : (p.delta < 0 ? 'neg' : '')">
                {{ p.delta > 0 ? '+' : '' }}{{ fmt(p.delta) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="record-section">
        <h4>行动序列</h4>
        <div class="record-actions">
          <span v-for="(a, i) in record.actions" :key="i">
            [{{ a.street }}] <b>{{ a.name }}</b>
            {{ a.action }}
            <span v-if="a.amount > 0"> {{ fmt(a.amount) }}</span>
          </span>
          <span v-if="!record.actions || !record.actions.length" class="record-hand">无</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.record-players .pos { color: var(--green-2); font-weight: 700; }
.record-players .neg { color: #d63c54; font-weight: 700; }
</style>

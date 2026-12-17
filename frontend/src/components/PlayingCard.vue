<script setup>
import { computed } from 'vue'

const props = defineProps({
  card: { type: String, default: '' },
  size: { type: String, default: 'sm' },
  highlight: { type: Boolean, default: false }
})

const isBack = computed(() => !props.card || props.card === '??')
const rank = computed(() => {
  const r = (props.card || '')[0]
  return r === 'T' ? '10' : r
})
const suit = computed(() => ({ s: '♠', h: '♥', d: '♦', c: '♣' }[(props.card || '')[1]] || ''))
const isRed = computed(() => ['h', 'd'].includes((props.card || '')[1]))
</script>

<template>
  <div class="pcard" :class="[size, { back: isBack, red: !isBack && isRed, hl: highlight && !isBack }]">
    <template v-if="!isBack">
      <span class="idx">
        <span class="r">{{ rank }}</span>
      </span>
      <span class="sb">{{ suit }}</span>
    </template>
  </div>
</template>

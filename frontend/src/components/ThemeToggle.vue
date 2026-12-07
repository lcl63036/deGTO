<script setup>
import { computed } from 'vue'
import { state, toggleTheme } from '../store'

const label = computed(() => {
  if (state.themeMode === 'auto') return '自动'
  return state.themeMode === 'dark' ? '暗色' : '亮色'
})
const title = computed(() => {
  if (state.themeMode === 'auto') return `跟随系统（当前${state.theme === 'dark' ? '暗色' : '亮色'}），点击切换`
  return `当前${label.value}，点击切换`
})
</script>

<template>
  <button class="icon-btn theme-toggle" :title="title" @click="toggleTheme">
    {{ label }}
  </button>
</template>

<style scoped>
.theme-toggle { flex: none; }
</style>

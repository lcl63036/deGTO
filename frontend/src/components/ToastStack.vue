<script setup>
import { state } from '../store'
</script>

<template>
  <div class="toasts">
    <div v-for="t in state.toasts" :key="t.id" class="toast" :class="t.level">{{ t.msg }}</div>
  </div>
</template>

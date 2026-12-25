<script setup>
import Icon from './Icon.vue'
defineProps({ checks: { type: Array, required: true } })
const icon = { ok: 'check', warn: 'warn', stop: 'stop' }
const word = { ok: 'Порядок', warn: 'Внимание', stop: 'Нельзя' }
</script>

<template>
  <ul class="checks">
    <li v-for="c in checks" :key="c.code" :class="c.level">
      <Icon :name="icon[c.level]" :size="18" /><span class="sr">{{ word[c.level] }}:</span> <span>{{ c.text }}</span>
    </li>
  </ul>
</template>

<style scoped>
.checks { display: grid; gap: 6px; }
li { display: flex; gap: 8px; line-height: 1.4; font-size: 0.9375rem; }
li svg { flex: none; margin-top: 2px; }
.ok svg { color: var(--ok); }
.warn svg { color: var(--warn); }
.stop svg { color: var(--stop); }
.stop { font-weight: 600; }
</style>

<script setup>
/* Ход работы сегментами сменного лезвия: каждый заполненный сегмент - ещё кусок готов. */
import { computed } from 'vue'
const props = defineProps({ value: { type: Number, default: 0 }, label: { type: String, default: '' }, parts: { type: Number, default: 8 } })
const filled = computed(() => Math.round(props.value * props.parts))
</script>

<template>
  <span class="blade" role="progressbar" :aria-label="label" aria-valuemin="0" aria-valuemax="100"
        :aria-valuenow="Math.round(value * 100)">
    <i v-for="n in parts" :key="n" :class="{ on: n <= filled }" />
  </span>
</template>

<style scoped>
.blade { display: inline-flex; gap: 2px; }
i { width: 13px; height: 14px; background: color-mix(in srgb, currentColor 22%, transparent);
  clip-path: polygon(5px 0, 100% 0, calc(100% - 5px) 100%, 0 100%); margin-right: -4px; transition: background-color 0.2s; }
i.on { background: var(--blade); }
</style>

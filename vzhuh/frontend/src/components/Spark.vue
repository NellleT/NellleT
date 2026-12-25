<script setup>
/* Онлайн за двое суток на той же бумаге: клетка по вертикали общая, поэтому каналы можно сравнивать. */
import { computed, ref } from 'vue'
import { number } from '../format.js'
const props = defineProps({ points: { type: Array, required: true }, label: { type: String, required: true }, scale: { type: Number, default: 1 } })
const W = 176
const H = 56
const max = computed(() => Math.max(...props.points, 1))
const x = (i) => (i / Math.max(props.points.length - 1, 1)) * (W - 8) + 4
const y = (v) => H - 5 - (v / max.value) * (H - 14)
const path = computed(() => `M${props.points.map((v, i) => `${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('L')}`)
const over = ref(null)
function move(event) {
  const r = event.currentTarget.getBoundingClientRect()
  over.value = Math.min(Math.max(Math.round(((event.clientX - r.left) / r.width) * (props.points.length - 1)), 0), props.points.length - 1)
}
</script>

<template>
  <figure v-if="points.length > 1" class="spark" @pointermove="move" @pointerleave="over = null">
    <svg :viewBox="`0 0 ${W} ${H}`" role="img" :aria-label="`${label}: от ${number(Math.min(...points))} до ${number(max)}`">
      <rect :width="W" :height="H" class="paper" />
      <path v-for="i in 7" :key="i" :d="`M${(i * W) / 8} 0V${H}`" class="grid" />
      <path :d="path" class="line" />
      <circle :cx="x(over ?? points.length - 1)" :cy="y(points[over ?? points.length - 1])" r="4" class="dot" />
    </svg>
    <figcaption class="small soft tab">{{ number(points[over ?? points.length - 1]) }} {{ over == null || over === points.length - 1 ? 'сейчас' : `за ${points.length - 1 - over} ч до этого` }}</figcaption>
  </figure>
</template>

<style scoped>
.spark { max-width: 220px; }
svg { display: block; width: 100%; }
.paper { fill: var(--paper); }
.grid { stroke: var(--grid-2); }
.line { fill: none; stroke: var(--ink); stroke-width: 2; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
.dot { fill: var(--stop); stroke: var(--paper); stroke-width: 2; }
</style>

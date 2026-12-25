<script setup>
/* Кусок ленты под лупой: клетка здесь равна секунде. Ручки начала и конца двигаются мышью, пальцем и стрелками. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { clock } from '../format.js'
import { groupWords } from '../layout.js'

const props = defineProps({
  moment: { type: Object, required: true },
  curve: { type: Array, required: true },
  duration: { type: Number, required: true },
  at: { type: Number, default: 0 },
})
const emit = defineEmits(['change', 'done', 'seek'])

const box = ref(null)
const width = ref(860)
const H = 104
const hold = ref(null)

// Пока ручку тянут, лупа стоит на месте, иначе лента уезжала бы из-под пальца.
const frozen = ref(null)
const range = computed(() => frozen.value ?? {
  a: Math.max(Math.min(props.moment.start - 20, props.moment.piece?.start ?? Infinity), 0),
  b: Math.min(Math.max(props.moment.end + 20, props.moment.piece?.end ?? 0), props.duration),
})
const scale = computed(() => width.value / (range.value.b - range.value.a))
const x = (t) => (t - range.value.a) * scale.value

const path = computed(() => {
  const step = props.duration / props.curve.length
  const points = []
  const first = Math.max(Math.floor(range.value.a / step) - 1, 0)
  const last = Math.min(Math.ceil(range.value.b / step) + 1, props.curve.length - 1)
  for (let i = first; i <= last; i++) points.push(`${x((i + 0.5) * step).toFixed(1)} ${(H - 24 - props.curve[i] * (H - 40)).toFixed(1)}`)
  return `M${points.join('L')}`
})
const ticks = computed(() => {
  const every = scale.value > 11 ? 5 : scale.value > 5 ? 10 : 20
  const out = []
  for (let t = Math.ceil(range.value.a / every) * every; t < range.value.b; t += every) out.push({ t, x: x(t), big: t % (every * 2) === 0 })
  return out
})
const talk = computed(() => groupWords(props.moment.edit.words ?? [])
  .map((line) => ({ a: line[0].t, b: line.at(-1).t + line.at(-1).d, text: line.map((w) => w.w).join(' ') }))
  .filter((l) => l.b > range.value.a && l.a < range.value.b))

const least = 3
const most = 180
function put(side, t) {
  let { start, end } = props.moment
  if (side === 'start') start = Math.min(Math.max(t, 0, end - most), end - least)
  else end = Math.max(Math.min(t, props.duration, start + most), start + least)
  emit('change', { start: Number(start.toFixed(2)), end: Number(end.toFixed(2)) }, side)
}
function down(side, event) {
  hold.value = side
  frozen.value = { ...range.value }
  event.currentTarget.setPointerCapture(event.pointerId)
}
function move(event) {
  if (!hold.value) return
  const r = box.value.getBoundingClientRect()
  put(hold.value, range.value.a + (event.clientX - r.left) / scale.value)
}
function up() {
  if (hold.value) emit('done')
  hold.value = null
  frozen.value = null
}
function key(side, event) {
  const by = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1 }[event.key]
  if (!by) return
  event.preventDefault()
  put(side, props.moment[side] + by * (event.shiftKey ? 1 : 0.1))
  emit('done')
}
function tap(event) {
  if (event.target.closest('[role=slider]')) return
  const r = box.value.getBoundingClientRect()
  emit('seek', range.value.a + (event.clientX - r.left) / scale.value - props.moment.start)
}

let observer
onMounted(() => {
  observer = new ResizeObserver(([e]) => (width.value = e.contentRect.width))
  observer.observe(box.value)
})
onBeforeUnmount(() => observer.disconnect())
</script>

<template>
  <div ref="box" class="ruler">
    <svg :width="width" :height="H + 22" role="group" aria-label="Границы ролика" @click="tap">
      <defs>
        <pattern id="sec" :x="x(Math.ceil(range.a))" :width="scale" :height="(H - 24) / 5" patternUnits="userSpaceOnUse">
          <path :d="`M0 0V${H}M0 ${(H - 24) / 5}H${scale}`" class="g2" />
        </pattern>
        <clipPath id="lens"><rect :width="width" :height="H" /></clipPath>
      </defs>
      <rect class="paper" :width="width" :height="H" />
      <rect :width="width" :height="H - 24" fill="url(#sec)" />
      <path v-for="t in ticks" :key="t.t" :d="`M${t.x} 0V${H - 24}`" class="g1" />
      <path :d="path" class="trace" clip-path="url(#lens)" />
      <rect v-for="l in talk" :key="l.a" class="talk" :x="x(l.a)" :y="H - 17" :width="Math.max((l.b - l.a) * scale, 3)" height="10"><title>{{ l.text }}</title></rect>
      <rect class="off" x="0" y="0" :width="Math.max(x(moment.start), 0)" :height="H" />
      <rect class="off" :x="x(moment.end)" y="0" :width="Math.max(width - x(moment.end), 0)" :height="H" />
      <path :d="`M${x(moment.start + Math.max(at, 0))} 0V${H}`" class="head" />
      <g v-for="side in ['start', 'end']" :key="side" role="slider" tabindex="0" :class="['knob', side]"
         :transform="`translate(${x(moment[side])} 0)`" :aria-label="side === 'start' ? 'Начало ролика' : 'Конец ролика'"
         aria-valuemin="0" :aria-valuemax="Math.round(duration)" :aria-valuenow="Math.round(moment[side])" :aria-valuetext="clock(moment[side], true)"
         @pointerdown="down(side, $event)" @pointermove="move" @pointerup="up" @pointercancel="up" @keydown="key(side, $event)">
        <rect class="hit" :x="side === 'start' ? -30 : -14" y="-6" width="44" :height="H + 12" />
        <path class="edge" :d="side === 'start' ? `M0 -6V${H + 6}h-13V6z` : `M0 -6V${H + 6}h13V6z`" />
        <text :y="H + 21" :text-anchor="side === 'start' ? (x(moment.start) < 40 ? 'start' : 'middle') : x(moment.end) > width - 40 ? 'end' : 'middle'">{{ clock(moment[side], true) }}</text>
      </g>
    </svg>
  </div>
</template>

<style scoped>
.ruler { user-select: none; -webkit-user-select: none; padding-top: 6px; }
svg { display: block; overflow: visible; }
.paper { fill: var(--paper); }
.g1 { stroke: var(--grid); }
.g2 { stroke: var(--grid-2); fill: none; }
.trace { fill: none; stroke: var(--ink); stroke-width: 2; stroke-linejoin: round; }
.talk { fill: var(--series); }
.off { fill: var(--mat-deep); opacity: 0.62; }
.head { stroke: var(--stop); stroke-width: 2; pointer-events: none; }
.knob { cursor: ew-resize; touch-action: none; outline: none; }
.hit { fill: transparent; }
.edge { fill: var(--blade); }
.knob:hover .edge { fill: var(--blade-deep); }
.knob:focus-visible .edge { stroke: #fff; stroke-width: 2.5; }
text { font: 800 1.05rem/1 var(--display); fill: var(--on-mat); }
</style>

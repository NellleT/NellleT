<script setup>
/* Лента эфира: реакция чата по времени, построчно, как выписка кардиограммы.
   Найденные моменты вырезаны и приподняты, от выкинутых остаётся дыра. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { clock } from '../format.js'

const props = defineProps({
  duration: { type: Number, required: true },
  curve: { type: Array, required: true },
  moments: { type: Array, default: () => [] },
  active: { type: Number, default: null },
})
const emit = defineEmits(['pick', 'cut'])

const box = ref(null)
const width = ref(1100)
const narrow = computed(() => width.value < 640)
const gutter = computed(() => (narrow.value ? 38 : 52))
const paperH = computed(() => (narrow.value ? 34 : 46))
const rowH = computed(() => paperH.value + (narrow.value ? 16 : 22))
const inner = computed(() => width.value - gutter.value - 4)

/** Лента складывается в четыре строки, на телефоне в семь. Шаг строки круглый, чтобы время читалось. */
const rowSeconds = computed(() => {
  const wanted = props.duration / (narrow.value ? 7 : 4)
  return [300, 600, 900, 1200, 1800, 2700, 3600].find((s) => s >= wanted) ?? 3600
})
const scale = computed(() => inner.value / rowSeconds.value)
const minor = computed(() => rowSeconds.value / 30)

const rows = computed(() => {
  const out = []
  const total = Math.max(props.duration, 1)
  const step = total / props.curve.length
  for (let from = 0, i = 0; from < total; from += rowSeconds.value, i++) {
    const to = Math.min(from + rowSeconds.value, total)
    const points = []
    for (let k = Math.max(Math.floor(from / step) - 1, 0); k <= Math.min(Math.ceil(to / step), props.curve.length - 1); k++) {
      const x = ((k + 0.5) * step - from) * scale.value
      points.push(`${x.toFixed(1)} ${(paperH.value - 4 - props.curve[k] * (paperH.value - 9)).toFixed(1)}`)
    }
    out.push({ i, from, to, w: (to - from) * scale.value, path: `M${points.join('L')}` })
  }
  return out
})

/** Кусок ленты под момент. Совсем узкие расширяются, иначе в них не попасть пальцем. */
const pieces = computed(() => props.moments.map((m) => {
  const row = rows.value[Math.min(Math.floor(m.peak / rowSeconds.value), rows.value.length - 1)]
  if (!row) return null
  const least = narrow.value ? 14 : 20
  let x = (m.start - row.from) * scale.value
  let w = (m.end - m.start) * scale.value
  if (w < least) { x -= (least - w) / 2; w = least }
  x = Math.min(Math.max(x, 0), Math.max(row.w - w, 0))
  const lift = m.status === 'trash' ? 0 : m.id === props.active ? 13 : m.status === 'kept' ? 7 : 5
  return { m, row, x, w: Math.min(w, row.w - x), lift, tilt: m.status === 'trash' ? 0 : m.id % 2 ? -1.6 : 1.4 }
}).filter(Boolean))

/** Целые участки бумаги между вырезами. */
const paper = computed(() => rows.value.map((row) => {
  const holes = pieces.value.filter((p) => p.row === row).sort((a, b) => a.x - b.x)
  const out = []
  let at = 0
  for (const hole of holes) {
    if (hole.x - 1.5 > at) out.push({ x: at, w: hole.x - 1.5 - at })
    at = Math.max(at, hole.x + hole.w + 1.5)
  }
  if (at < row.w) out.push({ x: at, w: row.w - at })
  return out
}))

const word = { new: 'ждёт решения', kept: 'в деле', trash: 'выкинут' }
const label = (m) => `Момент ${clock(m.start)}, оценка ${Math.round(m.score)}, ${word[m.status]}`

// Вырезание руками: провести по бумаге.
const cut = ref(null)
function point(event) {
  const r = box.value.getBoundingClientRect()
  const y = event.clientY - r.top
  const row = rows.value[Math.min(Math.max(Math.floor(y / rowH.value), 0), rows.value.length - 1)]
  const x = Math.min(Math.max(event.clientX - r.left - gutter.value, 0), row.w)
  return { row, t: row.from + x / scale.value }
}
function down(event) {
  if (event.button || event.target.closest('[role=button]')) return
  const { row, t } = point(event)
  cut.value = { row, a: t, b: t, live: true }
  box.value.setPointerCapture(event.pointerId)
}
function move(event) {
  if (cut.value?.live) {
    const { row, t } = point(event)
    cut.value.b = row === cut.value.row ? t : row.i > cut.value.row.i ? cut.value.row.to : cut.value.row.from
  }
}
function up() {
  if (!cut.value?.live) return
  const a = Math.min(cut.value.a, cut.value.b)
  const b = Math.max(cut.value.a, cut.value.b)
  // Ноготь чиркнул по ленте: это не вырезка.
  if (b - a < 6) cut.value = null
  else cut.value = { ...cut.value, a, b: Math.min(b, a + 180), live: false }
}
const cutBox = computed(() => cut.value && {
  x: (Math.min(cut.value.a, cut.value.b) - cut.value.row.from) * scale.value,
  w: Math.max(Math.abs(cut.value.b - cut.value.a) * scale.value, 2),
  y: cut.value.row.i * rowH.value,
})
function confirm() {
  emit('cut', { start: cut.value.a, end: cut.value.b })
  cut.value = null
}
let observer
onMounted(() => {
  observer = new ResizeObserver(([entry]) => (width.value = entry.contentRect.width))
  observer.observe(box.value)
})
onBeforeUnmount(() => observer.disconnect())
</script>

<template>
  <div ref="box" class="strip" :style="{ height: `${rows.length * rowH + 14}px` }"
       @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="cut = null">
    <svg :width="width" :height="rows.length * rowH + 14" role="group" aria-label="Лента эфира с найденными моментами">
      <defs>
        <pattern id="mm" :width="minor * scale" :height="paperH / 5" patternUnits="userSpaceOnUse">
          <path :d="`M${minor * scale} 0V${paperH}M0 ${paperH / 5}H${minor * scale}`" class="g2" />
        </pattern>
        <pattern id="mm5" :width="minor * 5 * scale" :height="paperH" patternUnits="userSpaceOnUse">
          <rect :width="minor * 5 * scale" :height="paperH" fill="url(#mm)" />
          <path :d="`M${minor * 5 * scale} 0V${paperH}`" class="g1" />
        </pattern>
        <clipPath v-for="row in rows" :id="`whole-${row.i}`" :key="row.i">
          <rect v-for="(s, k) in paper[row.i]" :key="k" :x="s.x" y="0" :width="s.w" :height="paperH" />
        </clipPath>
        <clipPath v-for="p in pieces" :id="`cut-${p.m.id}`" :key="p.m.id">
          <rect :x="p.x" y="0" :width="p.w" :height="paperH" />
        </clipPath>
      </defs>

      <g v-for="row in rows" :key="row.i" :transform="`translate(${gutter} ${row.i * rowH + 14})`">
        <text class="mark" :x="-8" :y="paperH / 2 + 5" text-anchor="end">{{ clock(row.from).replace(/:00$/, '') || '0' }}</text>
        <g class="print" :style="{ animationDelay: `${row.i * 45}ms` }">
          <g :clip-path="`url(#whole-${row.i})`">
            <rect class="paper" :width="row.w" :height="paperH" />
            <rect :width="row.w" :height="paperH" fill="url(#mm5)" />
            <path class="trace" :d="row.path" />
          </g>
        </g>
      </g>

      <g v-for="p in pieces" :key="p.m.id" :transform="`translate(${gutter} ${p.row.i * rowH + 14})`">
        <g role="button" tabindex="0" :aria-label="label(p.m)" :aria-pressed="p.m.id === active"
           :class="['piece', p.m.status, { active: p.m.id === active }]"
           @click="emit('pick', p.m.id)" @keydown.enter.prevent="emit('pick', p.m.id)" @keydown.space.prevent="emit('pick', p.m.id)">
          <title>{{ label(p.m) }}</title>
          <rect class="hole" :x="p.x - 1.5" y="0" :width="p.w + 3" :height="paperH" />
          <rect class="hit" :x="p.x - 6" y="-12" :width="p.w + 12" :height="paperH + 16" />
          <g v-if="p.m.status !== 'trash'" class="up"
             :style="{ transform: `translateY(${-p.lift}px) rotate(${p.tilt}deg)`, transformOrigin: `${p.x + p.w / 2}px ${paperH}px` }">
            <rect class="shade" :x="p.x + 2" y="3" :width="p.w" :height="paperH" />
            <g :clip-path="`url(#cut-${p.m.id})`">
              <rect class="paper" :x="p.x" :width="p.w" :height="paperH" />
              <rect :x="p.x" :width="p.w" :height="paperH" fill="url(#mm5)" />
              <path class="trace" :d="p.row.path" />
              <rect v-if="p.m.status === 'kept'" class="grip" :x="p.x" y="0" :width="p.w" height="6" />
            </g>
          </g>
        </g>
      </g>

      <g v-if="cutBox" :transform="`translate(${gutter + cutBox.x} ${cutBox.y + 14})`" class="mine">
        <rect :width="cutBox.w" :height="paperH" />
        <path :d="`M0 -5V${paperH + 5}M${cutBox.w} -5V${paperH + 5}`" />
      </g>
    </svg>
    <div v-if="cut && !cut.live" class="ask" @pointerdown.stop
         :style="{ top: `${cutBox.y + 14 + paperH + 6}px`, left: `${Math.min(gutter + cutBox.x, Math.max(width - 250, 0))}px` }">
      <button class="btn main slim" @click="confirm">Вырезать {{ Math.round(cut.b - cut.a) }} с</button>
      <button class="btn plain slim" @click="cut = null">Отмена</button>
    </div>
  </div>
</template>

<style scoped>
.strip { position: relative; user-select: none; -webkit-user-select: none; touch-action: pan-y; cursor: crosshair; }
svg { display: block; overflow: visible; }
.mark { font: 700 17px/1 var(--display); fill: var(--on-mat-2); }
.paper { fill: var(--paper); }
.g1 { stroke: var(--grid); stroke-width: 1; fill: none; }
.g2 { stroke: var(--grid-2); stroke-width: 1; fill: none; }
.trace { fill: none; stroke: var(--ink); stroke-width: 1.5; stroke-linejoin: round; }
.print { animation: print 0.7s cubic-bezier(0.2, 0.7, 0.2, 1) both; }
@keyframes print { from { clip-path: inset(0 100% 0 0); } to { clip-path: inset(0 0 0 0); } }
.piece { cursor: pointer; outline: none; }
.hole { fill: var(--mat-deep); }
.hit { fill: transparent; }
.shade { fill: rgb(0 0 0 / 0.32); }
.grip { fill: var(--blade); }
.up { transition: transform 0.18s cubic-bezier(0.2, 0.8, 0.2, 1); animation: lift 0.35s 0.55s cubic-bezier(0.2, 0.8, 0.2, 1) backwards; }
@keyframes lift { from { transform: none; } }
.active .paper { fill: var(--blade); }
.active .trace { stroke: #14211f; stroke-width: 2; }
.piece:hover .paper { fill: color-mix(in srgb, var(--blade) 35%, var(--paper)); }
.active:hover .paper { fill: var(--blade); }
.piece:focus-visible .hit { stroke: var(--blade); stroke-width: 2.5; }
.trash .hole { stroke: var(--on-mat-2); stroke-dasharray: 3 3; }
.mine rect { fill: var(--blade); opacity: 0.45; }
.mine path { stroke: var(--blade); stroke-width: 2.5; }
.ask { position: absolute; z-index: 3; display: flex; padding: 6px; background: var(--mat-deep); color: var(--on-mat); cursor: default; }
@media (prefers-reduced-motion: reduce) { .print, .up { animation: none; } }
</style>

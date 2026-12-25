<script setup>
/* Настоящий кадр стрима: на нём обводят вебку и закрывают чужую рекламу. Один раз на стримера, дальше сайт помнит. */
import { computed, ref } from 'vue'
import { media } from '../api.js'

const props = defineProps({
  momentId: { type: Number, required: true },
  cam: { type: Object, default: null },
  cover: { type: Array, default: () => [] },
})
/** Какое пятно выбрано: его и уберёт кнопка под кадром. */
const picked = defineModel('picked', { type: Number, default: null })
const emit = defineEmits(['cam', 'cover', 'done', 'drop'])
const box = ref(null)
let grab = null

const frames = computed(() => [
  ...props.cover.map((spot, i) => ({ id: i, spot, about: `Пятно ${i + 1}: стрелки двигают, с Shift меняют размер, Delete убирает` })),
  ...(props.cam ? [{ id: 'cam', spot: props.cam, about: 'Рамка вебки: стрелки двигают, с Shift меняют размер' }] : []),
])
const clamp = (v, a, b) => Math.min(Math.max(v, a), b)
function put(id, next) {
  const least = id === 'cam' ? 0.06 : 0.03
  const [w, h] = [clamp(next.w, least, 1), clamp(next.h, least, 1)]
  const spot = { x: clamp(next.x, 0, 1 - w), y: clamp(next.y, 0, 1 - h), w, h }
  if (id === 'cam') emit('cam', spot)
  else emit('cover', props.cover.map((c, i) => (i === id ? spot : c)))
}
defineExpose({ focus: (i) => box.value.querySelectorAll('.ad')[i]?.focus() })
const pick = (id) => (picked.value = id === 'cam' ? null : id)
function down({ id, spot }, size, event) {
  pick(id)
  grab = { id, size, x: event.clientX, y: event.clientY, from: { ...spot } }
  event.currentTarget.setPointerCapture(event.pointerId)
}
function move(event) {
  if (!grab) return
  const r = box.value.getBoundingClientRect()
  const dx = (event.clientX - grab.x) / r.width
  const dy = (event.clientY - grab.y) / r.height
  const f = grab.from
  put(grab.id, grab.size ? { ...f, w: f.w + dx, h: f.h + dy } : { ...f, x: f.x + dx, y: f.y + dy })
}
function up() {
  if (grab) emit('done')
  grab = null
}
function key({ id, spot }, event) {
  if (id !== 'cam' && ['Delete', 'Backspace'].includes(event.key)) {
    event.preventDefault()
    return emit('drop', id)
  }
  const d = { ArrowLeft: [-0.01, 0], ArrowRight: [0.01, 0], ArrowUp: [0, -0.01], ArrowDown: [0, 0.01] }[event.key]
  if (!d) return
  event.preventDefault()
  put(id, event.shiftKey ? { ...spot, w: spot.w + d[0], h: spot.h + d[1] } : { ...spot, x: spot.x + d[0], y: spot.y + d[1] })
  emit('done')
}
</script>

<template>
  <div ref="box" class="frame">
    <img :src="media.frame(momentId)" alt="Кадр из эфира" draggable="false" />
    <div v-for="f in frames" :key="f.id" class="spot" :class="{ ad: f.id !== 'cam', on: f.id === picked }" tabindex="0" role="application" :aria-label="f.about"
         :style="{ left: `${f.spot.x * 100}%`, top: `${f.spot.y * 100}%`, width: `${f.spot.w * 100}%`, height: `${f.spot.h * 100}%` }"
         @pointerdown.self="down(f, false, $event)" @pointermove="move" @pointerup="up" @pointercancel="up" @focus="pick(f.id)" @keydown="key(f, $event)">
      <span class="corner" @pointerdown.stop="down(f, true, $event)" @pointermove="move" @pointerup="up" @pointercancel="up" />
    </div>
  </div>
</template>

<style scoped>
.frame { position: relative; max-width: 520px; background: #0b1213; user-select: none; -webkit-user-select: none; }
img { width: 100%; }
.spot { position: absolute; border: 3px solid var(--blade); box-shadow: 0 0 0 1px #14211f; cursor: move; touch-action: none; }
.spot.ad { border: 2px dashed #fff; backdrop-filter: blur(7px); }
.spot.ad.on { border-style: solid; }
.spot:focus-visible { outline: 3px solid #fff; }
.corner { position: absolute; right: -14px; bottom: -14px; width: 30px; height: 30px; cursor: nwse-resize; touch-action: none; display: grid; place-content: center; }
.corner::after { content: ''; width: 14px; height: 14px; background: var(--blade); border: 1px solid #14211f; }
.ad .corner::after { background: #fff; }
</style>

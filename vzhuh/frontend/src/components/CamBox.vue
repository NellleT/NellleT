<script setup>
/* Рамка вебки поверх настоящего кадра. Один раз на стримера: дальше сайт помнит. */
import { ref } from 'vue'
import { media } from '../api.js'

const props = defineProps({ momentId: { type: Number, required: true }, cam: { type: Object, default: null } })
const emit = defineEmits(['change', 'done'])
const box = ref(null)
let grab = null

const clamp = (v, a, b) => Math.min(Math.max(v, a), b)
function put(next) {
  const w = clamp(next.w, 0.06, 1)
  const h = clamp(next.h, 0.06, 1)
  emit('change', { x: clamp(next.x, 0, 1 - w), y: clamp(next.y, 0, 1 - h), w, h })
}
function down(kind, event) {
  grab = { kind, x: event.clientX, y: event.clientY, from: { ...props.cam } }
  event.currentTarget.setPointerCapture(event.pointerId)
}
function move(event) {
  if (!grab) return
  const r = box.value.getBoundingClientRect()
  const dx = (event.clientX - grab.x) / r.width
  const dy = (event.clientY - grab.y) / r.height
  const f = grab.from
  put(grab.kind === 'move' ? { ...f, x: f.x + dx, y: f.y + dy } : { ...f, w: f.w + dx, h: f.h + dy })
}
function up() {
  if (grab) emit('done')
  grab = null
}
function key(event) {
  const d = { ArrowLeft: [-0.01, 0], ArrowRight: [0.01, 0], ArrowUp: [0, -0.01], ArrowDown: [0, 0.01] }[event.key]
  if (!d) return
  event.preventDefault()
  put(event.shiftKey ? { ...props.cam, w: props.cam.w + d[0], h: props.cam.h + d[1] } : { ...props.cam, x: props.cam.x + d[0], y: props.cam.y + d[1] })
  emit('done')
}
</script>

<template>
  <div ref="box" class="frame">
    <img :src="media.frame(momentId)" alt="Кадр из эфира" draggable="false" />
    <div v-if="cam" class="cam" tabindex="0" role="application" aria-label="Рамка вебки: стрелки двигают, с Shift меняют размер"
         :style="{ left: `${cam.x * 100}%`, top: `${cam.y * 100}%`, width: `${cam.w * 100}%`, height: `${cam.h * 100}%` }"
         @pointerdown.self="down('move', $event)" @pointermove="move" @pointerup="up" @pointercancel="up" @keydown="key">
      <span class="corner" @pointerdown.stop="down('size', $event)" @pointermove="move" @pointerup="up" @pointercancel="up" />
    </div>
  </div>
</template>

<style scoped>
.frame { position: relative; max-width: 520px; background: #0b1213; user-select: none; -webkit-user-select: none; }
img { width: 100%; }
.cam { position: absolute; border: 3px solid var(--blade); box-shadow: 0 0 0 1px #14211f; cursor: move; touch-action: none; }
.cam:focus-visible { outline: 3px solid #fff; }
.corner { position: absolute; right: -14px; bottom: -14px; width: 30px; height: 30px; cursor: nwse-resize; touch-action: none; display: grid; place-content: center; }
.corner::after { content: ''; width: 14px; height: 14px; background: var(--blade); border: 1px solid #14211f; }
</style>

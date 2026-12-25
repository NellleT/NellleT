<script setup>
/* Живой предпросмотр: та же раскладка, крючок, баннер и субтитры, что соберёт сервер, но сразу. */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { media } from '../api.js'
import { H, W, focusPast, groupWords, slots, subtitlesY, wrap } from '../layout.js'
import Icon from './Icon.vue'

const props = defineProps({
  moment: { type: Object, required: true },
  platform: { type: String, default: 'youtube' },
  zones: { type: Array, default: null },
  movable: { type: Boolean, default: false },
  autoplay: { type: Boolean, default: false },
})
const emit = defineEmits(['time', 'banner'])

const canvas = ref(null)
const video = ref(null)
const ad = ref(null)
const playing = ref(false)
const muted = ref(true)
const ready = ref(false)
const at = ref(0) // секунда ролика без вставки
const shown = ref(0) // секунда на счётчике
const visible = ref(true)
let banner = null
let raf = 0
/** Где мы относительно вставки: до неё, пока она играет или уже после. */
let part = 'before'

const edit = computed(() => props.moment.edit)
const piece = computed(() => props.moment.piece)
const length = computed(() => props.moment.end - props.moment.start)
const words = computed(() => groupWords((edit.value.words ?? [])
  .filter((w) => w.t >= props.moment.start - 0.1 && w.t < props.moment.end)
  .map((w) => ({ ...w, t: Math.max(w.t - props.moment.start, 0) }))))
const mode = computed(() => edit.value.banner?.modes?.[props.platform] ?? 'overlay')
const from = computed(() => edit.value.banner?.from ?? 3)
/** Видеобаннер. Заставкой он стоит как картинка, поэтому там его нет. */
const movie = computed(() => (edit.value.banner && mode.value !== 'card' && props.moment.campaign?.seconds) || 0)
const insert = computed(() => (mode.value === 'insert' && movie.value ? edit.value.banner.at : null))
const total = computed(() => length.value + (insert.value == null ? 0 : movie.value))

function bannerOn(t) {
  if (!edit.value.banner || !banner?.complete || !banner.naturalWidth) return false
  if (insert.value != null) return part === 'ad' || (!playing.value && Math.abs(t - insert.value) < 0.06)
  return mode.value === 'card' ? t < 5 || t > Math.max(length.value - 5, 5) : t >= from.value
}

/** Кадр, на котором чужая реклама уже закрыта. Пятен нет - берём прямо с видео. */
const clean = document.createElement('canvas')
const tiny = document.createElement('canvas')
function source(v) {
  const spots = edit.value.cover ?? []
  if (!spots.length) return v
  if (clean.width !== v.videoWidth || clean.height !== v.videoHeight) Object.assign(clean, { width: v.videoWidth, height: v.videoHeight })
  const g = clean.getContext('2d')
  g.imageSmoothingQuality = 'high'
  g.drawImage(v, 0, 0)
  for (const s of spots) {
    const [x, y, w, h] = [s.x * clean.width, s.y * clean.height, s.w * clean.width, s.h * clean.height]
    const cell = Math.max(w, h) / 8
    Object.assign(tiny, { width: Math.max(Math.round(w / cell), 1), height: Math.max(Math.round(h / cell), 1) })
    const small = tiny.getContext('2d')
    small.imageSmoothingQuality = 'high'
    small.drawImage(clean, x, y, w, h, 0, 0, tiny.width, tiny.height)
    g.drawImage(tiny, x, y, w, h)
  }
  return clean
}

function draw() {
  const v = video.value
  const c = canvas.value
  if (!v || !c || v.readyState < 2) return
  const g = c.getContext('2d')
  const k = c.width / W
  const frame = v.videoWidth / v.videoHeight
  const kind = edit.value.layout
  const focus = edit.value.focus ?? focusPast(edit.value.cam, kind, frame)
  const look = source(v)
  g.setTransform(k, 0, 0, k, 0, 0)
  g.imageSmoothingQuality = 'high'
  if (kind === 'blur') {
    // Размытие дёшево: рисуем фон крошечным и растягиваем обратно.
    const w = H * frame
    soft.getContext('2d').drawImage(look, 0, 0, soft.width, soft.height)
    g.drawImage(soft, (W - w) / 2, 0, w, H)
    g.fillStyle = 'rgb(0 0 0 / 0.2)'
    g.fillRect(0, 0, W, H)
  }
  for (const { src, dst } of slots(kind, frame, edit.value.cam, focus)) {
    g.drawImage(look, src.x * v.videoWidth, src.y * v.videoHeight, src.w * v.videoWidth, src.h * v.videoHeight, dst.x, dst.y, dst.w, dst.h)
  }
  const t = time()
  at.value = t
  shown.value = t + { before: 0, ad: ad.value?.currentTime ?? 0, after: movie.value }[insert.value == null ? 'before' : part]
  subtitles(g, t, kind, frame)
  const spot = edit.value.banner
  const on = bannerOn(t)
  visible.value = insert.value == null || on
  if (movie.value && insert.value == null) tune(t)
  if (on) {
    const w = spot.w * W
    const h = (banner.naturalHeight * w) / banner.naturalWidth
    const moves = movie.value && ad.value?.readyState > 1 && (insert.value == null || part === 'ad')
    g.drawImage(moves ? ad.value : banner, spot.x * W, spot.y * H, w, h)
    g.fillStyle = 'rgb(16 20 24 / 0.85)'
    g.fillRect(spot.x * W, spot.y * H + h, w, 34)
    g.fillStyle = '#fff'
    g.font = "20px 'Dela Gothic One'"
    g.textAlign = 'left'
    g.textBaseline = 'middle'
    let label = props.moment.campaign?.label || 'Реклама'
    const fits = (text) => g.measureText(text).width <= w - 24
    if (!fits(label)) { while (label && !fits(`${label}…`)) label = label.slice(0, -1); label = `${label.trimEnd()}…` }
    g.fillText(label, spot.x * W + 12, spot.y * H + h + 18)
  }
  const until = insert.value != null ? Math.min(3, insert.value - 0.1) : spot && mode.value === 'overlay' ? from.value : 3
  if (edit.value.hook && t < until) hook(g, insert.value == null ? spot : null, on)
}
/** Анимация баннера идёт вместе с роликом: и при просмотре, и когда ползут по линейке. */
function tune(t) {
  const a = ad.value
  if (!a || a.readyState < 1) return
  const due = t < from.value ? 0 : Math.min((t - from.value) % movie.value, a.duration - 0.05)
  if (playing.value && t >= from.value) {
    if (a.paused) { a.currentTime = due; a.play().catch(() => {}) }
    return
  }
  a.pause()
  if (Math.abs(a.currentTime - due) > 0.05) a.currentTime = due
}
const soft = Object.assign(document.createElement('canvas'), { width: 24, height: 14 })

function hook(g, spot, on) {
  let size = 76
  let lines
  const measure = (s) => { g.font = `${size}px 'Dela Gothic One'`; return g.measureText(s).width }
  for (;;) {
    lines = wrap(edit.value.hook.toUpperCase(), measure, 904)
    if ((lines.length <= 3 && lines.every((s) => measure(s) <= 904)) || size <= 34) break
    size -= 4
  }
  const step = Math.round(size * 1.42)
  let y = (spot?.y ?? 0.12) * H + (on ? 260 : 0)
  y = Math.min(Math.max(y, 140), H - step * lines.length - 400)
  g.textAlign = 'center'
  g.textBaseline = 'middle'
  lines.slice(0, 3).forEach((line, i) => {
    const w = measure(line) + 52
    g.fillStyle = '#fff'
    g.fillRect((W - w) / 2, y + i * step, w, step + 1)
    g.fillStyle = '#101418'
    g.fillText(line, W / 2, y + i * step + step / 2 + size * 0.04)
  })
}

function subtitles(g, t, kind, frame) {
  if (!edit.value.subs) return
  const i = words.value.findLastIndex((line) => line[0].t <= t)
  const line = words.value[i]
  if (!line) return
  const last = line.at(-1)
  if (t > Math.min(last.t + last.d + 0.25, words.value[i + 1]?.[0].t ?? Infinity)) return
  let size = 81
  g.font = `${size}px 'Dela Gothic One'`
  const text = line.map((w) => w.w.toUpperCase())
  const wide = g.measureText(text.join(' ')).width
  if (wide > 880) { size *= 880 / wide; g.font = `${size}px 'Dela Gothic One'` }
  const gap = g.measureText(' ').width
  const widths = text.map((w) => g.measureText(w).width)
  let x = (W - widths.reduce((a, b) => a + b, 0) - gap * (text.length - 1)) / 2
  const now = line.findLastIndex((w) => w.t <= t)
  const y = subtitlesY(kind, frame)
  g.textAlign = 'left'
  g.textBaseline = 'middle'
  g.lineJoin = 'round'
  g.lineWidth = 20
  g.strokeStyle = '#101418'
  text.forEach((w, k) => {
    g.strokeText(w, x, y)
    g.fillStyle = k === now ? '#ffd200' : '#fff'
    g.fillText(w, x, y)
    x += widths[k] + gap
  })
}

const time = () => video.value.currentTime + piece.value.start - props.moment.start
function loop() {
  const v = video.value
  if (v && ready.value) {
    if (part === 'ad') {
      if (insert.value == null || !ad.value || ad.value.ended || ad.value.error) resume()
    } else if (playing.value && insert.value != null && part === 'before' && time() >= insert.value) {
      part = 'ad'
      v.pause()
      if (ad.value) ad.value.currentTime = 0
      ad.value?.play().catch(resume)
    } else if (playing.value && (time() >= length.value || v.ended)) seek(0)
    draw()
    emit('time', at.value)
  }
  raf = playing.value ? requestAnimationFrame(loop) : 0
}
function resume() {
  part = 'after'
  if (playing.value) video.value?.play().catch(() => {})
}
function seek(t) {
  if (!video.value || !piece.value) return
  if (part === 'ad') { ad.value?.pause(); if (playing.value) video.value.play().catch(() => {}) }
  part = insert.value != null && t > insert.value ? 'after' : 'before'
  video.value.currentTime = Math.max(props.moment.start - piece.value.start + t, 0)
}
async function toggle() {
  const v = video.value
  if (!v || !ready.value) return
  if (playing.value) { v.pause(); ad.value?.pause(); playing.value = false; requestAnimationFrame(draw); return }
  if (at.value < 0 || at.value >= length.value - 0.1) seek(0)
  try {
    await (part === 'ad' && ad.value ? ad.value : v).play()
    playing.value = true
    if (!raf) loop()
  } catch { playing.value = false }
}
defineExpose({ toggle, seek, playing })

function loaded() {
  ready.value = true
  seek(0)
  document.fonts.load("76px 'Dela Gothic One'", 'Аа').then(draw)
  if (props.autoplay && !matchMedia('(prefers-reduced-motion: reduce)').matches) toggle()
}
function picture() {
  if (!props.moment.campaign || !edit.value.banner) return (banner = null)
  banner = new Image()
  banner.onload = draw
  banner.src = media.banner(props.moment.campaign.id, props.moment.campaign.file)
}
watch(() => [props.moment.campaign?.id, props.moment.campaign?.file].join(), picture)
// Списком, а не массивом из одной функции: иначе любое обновление данных останавливало бы просмотр.
watch([() => props.moment.id, () => piece.value?.start], () => { ready.value = false; playing.value = false; at.value = 0; part = 'before' })
watch(() => [props.moment.edit, props.platform], () => {
  if (insert.value == null) part = 'before'
  requestAnimationFrame(draw)
}, { deep: true })
watch(() => [props.moment.start, props.moment.end], () => { if (!playing.value) requestAnimationFrame(draw) })
onMounted(picture)
onBeforeUnmount(() => cancelAnimationFrame(raf))

// Баннер можно перетащить мышью или подвинуть стрелками.
const spot = computed(() => edit.value.banner)
let grab = null
function take(event) {
  grab = { x: event.clientX, y: event.clientY, from: { ...spot.value } }
  event.currentTarget.setPointerCapture(event.pointerId)
}
function drag(event) {
  if (!grab) return
  const r = canvas.value.getBoundingClientRect()
  shift((event.clientX - grab.x) / r.width, (event.clientY - grab.y) / r.height, grab.from)
}
function shift(dx, dy, base = spot.value) {
  const x = Math.min(Math.max(base.x + dx, 0), 1 - base.w)
  const y = Math.min(Math.max(base.y + dy, 0), 1 - (base.h ?? 0.1))
  emit('banner', { x: Number(x.toFixed(4)), y: Number(y.toFixed(4)) }, false)
}
function nudge(event) {
  const step = { ArrowLeft: [-0.01, 0], ArrowRight: [0.01, 0], ArrowUp: [0, -0.01], ArrowDown: [0, 0.01] }[event.key]
  if (!step) return
  event.preventDefault()
  shift(...step)
  emit('banner', {}, true)
}
function drop() {
  if (grab) emit('banner', {}, true)
  grab = null
}
</script>

<template>
  <div class="screen">
    <canvas ref="canvas" width="540" height="960" @click="toggle" />
    <video v-if="piece" ref="video" :key="`${moment.id}-${piece.start}`" :src="media.piece(moment.id)" playsinline preload="auto"
           :muted="muted" @loadeddata="loaded" @seeked="draw" />
    <video v-if="movie" ref="ad" :key="moment.campaign.file" :src="media.ad(moment.campaign.id, moment.campaign.file)" playsinline preload="auto"
           :muted="muted || insert == null" :loop="insert == null" @loadeddata="draw" @seeked="draw" />
    <p v-if="!piece" class="wait">Кусок записи ещё качается. Решить можно и по описанию.</p>
    <div v-for="(z, i) in zones ?? []" :key="i" class="zone"
         :style="{ left: `${z.x * 100}%`, top: `${z.y * 100}%`, width: `${z.w * 100}%`, height: `${z.h * 100}%` }" />
    <button v-if="movable && spot && visible" class="grab" :style="{ left: `${spot.x * 100}%`, top: `${spot.y * 100}%`, width: `${spot.w * 100}%`, height: `${(spot.h ?? 0.1) * 100}%` }"
            aria-label="Баннер: перетащи или двигай стрелками" @pointerdown="take" @pointermove="drag" @pointerup="drop" @pointercancel="drop" @keydown="nudge" />
    <div class="bar">
      <button class="ctl" :aria-label="playing ? 'Пауза' : 'Смотреть'" :disabled="!ready" @click="toggle"><Icon :name="playing ? 'pause' : 'play'" /></button>
      <span class="tab small">{{ Math.max(shown, 0).toFixed(0) }} / {{ total.toFixed(0) }} с</span>
      <button class="ctl" :aria-label="muted ? 'Включить звук' : 'Выключить звук'" @click="muted = !muted"><Icon :name="muted ? 'mute' : 'sound'" /></button>
    </div>
  </div>
</template>

<style scoped>
.screen { position: relative; aspect-ratio: 9 / 16; background: #0b1213; color: #fff; overflow: hidden; }
canvas { width: 100%; height: 100%; cursor: pointer; }
video { position: absolute; width: 2px; height: 2px; opacity: 0; pointer-events: none; }
.wait { position: absolute; inset: 0; display: grid; place-content: center; padding: 24px; text-align: center; }
.zone { position: absolute; background: rgb(179 38 30 / 0.34); outline: 1px solid rgb(255 157 148 / 0.7); pointer-events: none; }
.grab { position: absolute; border: 2px dashed var(--blade); background: transparent; cursor: grab; touch-action: none; padding: 0; }
.grab:active { cursor: grabbing; }
.bar { position: absolute; inset: auto 0 0; display: flex; align-items: center; justify-content: space-between; padding: 4px 6px;
  background: rgb(11 18 19 / 0.72); }
.ctl { width: 44px; height: 40px; display: grid; place-content: center; border: 0; background: none; color: inherit; }
</style>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Blade from '../components/Blade.vue'
import Checks from '../components/Checks.vue'
import FrameBox from '../components/FrameBox.vue'
import Icon from '../components/Icon.vue'
import Preview from '../components/Preview.vue'
import Ruler from '../components/Ruler.vue'
import { api, media, page } from '../api.js'
import { clock, count, dayName, parseClock, timeIn } from '../format.js'
import { covered, groupWords, insertWindow } from '../layout.js'
import { attempt, platformName, poll, store, toast } from '../store.js'

const id = Number(store.route.id)
const moment = ref(null)
const stream = ref(null)
const campaigns = ref([])
const missing = ref(false)
const values = store.settings.values
const platform = ref(values.platforms[0])
const zones = ref(false)
const final = ref(false)
const time = ref(0)
const preview = ref(null)
const saved = ref('')
const picked = ref(null)
const frame = ref(null)

const version = computed(() => moment.value.versions[platform.value])
const post = computed(() => moment.value.posts.find((p) => p.platform === platform.value))
const building = computed(() => store.state?.jobs.find((j) => j.kind === 'build' && j.payload.moment_id === id && j.payload.platform === platform.value))
const card = computed(() => moment.value.edit.banner?.modes?.[platform.value] === 'card')
const offers = computed(() => campaigns.value.filter((c) => c.active || c.id === moment.value.campaign_id))

/* ---------- сохранение: правка видна сразу, на сервер уходит через полсекунды ---------- */
let waiting = {}
let timer = 0
let sending = null
function change(patch, wait = 500) {
  const { edit, ...rest } = patch
  Object.assign(moment.value, rest)
  if (edit) moment.value.edit = { ...moment.value.edit, ...edit }
  waiting = { ...waiting, ...rest, ...(edit && { edit: { ...waiting.edit, ...edit } }) }
  final.value = false
  clearTimeout(timer)
  if (wait != null) timer = setTimeout(flush, wait)
}
async function flush() {
  clearTimeout(timer)
  if (sending) await sending
  if (!Object.keys(waiting).length) return true
  const patch = waiting
  waiting = {}
  saved.value = 'Сохраняю'
  sending = attempt(() => api.patch(`/moments/${id}`, patch))
  const fresh = await sending
  sending = null
  if (!fresh) { saved.value = 'Не сохранилось'; await load(); return false }
  // Пока ответ шёл, могли поправить ещё что-то: свежие правки важнее ответа.
  if (Object.keys(waiting).length) Object.assign(moment.value, { versions: fresh.versions, posts: fresh.posts, piece: fresh.piece })
  else moment.value = fresh
  saved.value = 'Всё сохранено'
  if (!fresh.piece || fresh.start < fresh.piece.start || fresh.end > fresh.piece.end) poll()
  return true
}

async function load() {
  const fresh = await attempt(() => api.get(`/moments/${id}`))
  if (!fresh) return (missing.value = !moment.value)
  if (!Object.keys(waiting).length) moment.value = fresh
}
onMounted(async () => {
  await load()
  if (!moment.value) return
  const [streams, rows] = await Promise.all([api.get('/streams'), api.get('/campaigns')])
  stream.value = streams.find((s) => s.id === moment.value.stream_id)
  campaigns.value = rows
})
watch(() => store.tick, load)
onBeforeUnmount(flush)

/* ---------- границы ---------- */
function bounds(next, side) {
  change(next, null)
  preview.value?.seek(side === 'start' ? 0 : next.end - next.start - 0.6)
}
function shift(side, by) {
  const { start, end } = moment.value
  const next = side === 'start' ? { start: Math.min(Math.max(start + by, 0), end - 3), end } : { start, end: Math.max(end + by, start + 3) }
  bounds(next, side)
  flush()
}
function typed(side, event) {
  const t = parseClock(event.target.value)
  const { start, end } = moment.value
  const next = side === 'start' ? { start: t, end } : { start, end: t }
  if (t == null || next.end - next.start < 3 || next.end - next.start > 180 || next.end > (stream.value?.duration ?? Infinity)) {
    toast('Нужно время вида 1:08:47, а ролик от 3 секунд до 3 минут', true)
    event.target.value = clock(moment.value[side], true)
    return
  }
  bounds(next, side)
  flush()
}

/* ---------- чужая реклама на стриме ---------- */
const covers = computed(() => moment.value.edit.cover ?? [])
const cover = (list, wait = 0) => change({ edit: { cover: list } }, wait)
function addCover() {
  picked.value = covers.value.length
  cover([...covers.value, { x: 0.3, y: 0.05 + 0.2 * (covers.value.length % 4), w: 0.4, h: 0.15 }])
  nextTick(() => frame.value?.focus(picked.value)) // дальше пятно сразу двигают стрелками
}
function dropCover(i) {
  const left = covers.value.filter((_, k) => k !== i)
  picked.value = null
  cover(left.length ? left : null) // пятен не осталось - это ещё не ответ, что рекламы нет
}

/* ---------- субтитры ---------- */
const lines = computed(() => groupWords((moment.value.edit.words ?? []).filter((w) => w.t >= moment.value.start - 0.1 && w.t < moment.value.end)))
function retype(line, event) {
  const words = event.target.value.trim().split(/\s+/).filter(Boolean)
  const from = line[0].t
  const long = line.at(-1).t + line.at(-1).d - from
  // Слов столько же - время каждого остаётся. Стало больше или меньше - делим строку поровну.
  const fresh = words.length === line.length
    ? line.map((w, i) => ({ ...w, w: words[i] }))
    : words.map((w, i) => ({ t: from + (long * i) / words.length, d: (long / words.length) * 0.9, w }))
  change({ edit: { words: moment.value.edit.words.flatMap((w) => (w === line[0] ? fresh : line.includes(w) ? [] : [w])) } }, 0)
}

/* ---------- баннер ---------- */
function moveBanner(spot, done) {
  change({ edit: { banner: { ...moment.value.edit.banner, ...spot, moved: true } } }, done ? 0 : null)
}
const setMode = (mode) => change({ edit: { banner: { ...moment.value.edit.banner, modes: { ...moment.value.edit.banner.modes, [platform.value]: mode } } } }, 0)
const autoPlace = () => change({ edit: { banner: { ...moment.value.edit.banner, moved: false } } }, 0)
/** Вставка в середине: когда ролик замрёт и что про это время говорит кампания. */
const insert = computed(() => {
  const window = offers.value.find((c) => c.id === moment.value.campaign_id)?.rules.banner?.insert
  const spot = moment.value.edit.banner
  if (!window || spot?.modes?.[platform.value] !== 'insert') return null
  const long = moment.value.end - moment.value.start
  const [first, last] = insertWindow(window, long)
  return { first: Math.max(first, 0.5), last: Math.min(Math.max(last, 0.5), long - 0.5), at: spot.at }
})
function setInsert(at, wait) {
  change({ edit: { banner: { ...moment.value.edit.banner, at, at_set: true } } }, wait)
  preview.value?.seek(at)
}
const autoInsert = () => change({ edit: { banner: { ...moment.value.edit.banner, at_set: false } } }, 0)
const second = (t) => `${t.toFixed(1).replace('.0', '').replace('.', ',')} с`

/* ---------- сборка и выпуск ---------- */
async function build() {
  if (!(await flush())) return
  if (await attempt(() => api.post(`/moments/${id}/build`, { platform: platform.value }))) poll()
}
async function release() {
  if (!(await flush())) return
  const made = await attempt(() => api.post(`/moments/${id}/post`, { platform: platform.value }))
  if (!made) return
  toast(`В выпуске: ${platformName(platform.value)}, ${dayName(made.at, values.audience_tz).toLowerCase()} в ${timeIn(made.at, values.audience_tz)}`)
  await load()
  poll()
}
async function rewrite() {
  await flush()
  const fresh = await attempt(() => api.post(`/moments/${id}/words`))
  if (fresh) moment.value = fresh
}
const tags = computed(() => moment.value.edit.tags.map((t) => `#${t}`).join(' '))
async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast('Подпись скопирована') } catch { toast('Браузер не дал скопировать: выдели текст руками', true) }
}
const shapes = {
  split: ['M1 1h20v13H1z', 'M1 15h20v24H1z'],
  fill: ['M1 1h20v38H1z'],
  blur: ['M1 11h20v13H1z'],
}
</script>

<template>
  <div v-if="missing" class="page empty"><h1>Такого момента нет</h1><p>Его могли убрать вместе с эфиром.</p><p><a class="btn" href="#tape">На ленту</a></p></div>
  <div v-else-if="moment" class="table">
    <section class="mat on-mat">
      <p class="crumbs small"><a href="#tape">Лента</a>, {{ moment.channel.name }}: {{ moment.stream.title }}</p>
      <h1>{{ moment.edit.title }}</h1>
    </section>
    <section class="mat on-mat rule">
      <Ruler v-if="stream?.analysis" :moment="moment" :curve="stream.analysis.curve" :duration="stream.duration" :at="time" @change="bounds" @done="flush" @seek="preview?.seek($event)" />
      <div class="ends">
        <div v-for="side in ['start', 'end']" :key="side" class="end">
          <button class="btn slim" :aria-label="side === 'start' ? 'Начать на секунду раньше' : 'Закончить на секунду раньше'" @click="shift(side, -1)">−1 с</button>
          <label><span class="sr">{{ side === 'start' ? 'Начало' : 'Конец' }}</span><input class="tab" :value="clock(moment[side], true)" @change="typed(side, $event)" /></label>
          <button class="btn slim" :aria-label="side === 'start' ? 'Начать на секунду позже' : 'Закончить на секунду позже'" @click="shift(side, 1)">+1 с</button>
        </div>
        <p class="num long">{{ (moment.end - moment.start).toFixed(1).replace('.', ',') }} с</p>
        <p v-if="lines.length" class="small hint">Бирюзовые полоски внизу: речь. Режь между ними.</p>
      </div>
    </section>

    <div class="look">
      <div class="seg" role="group" aria-label="Площадка">
        <button v-for="p in values.platforms" :key="p" :aria-pressed="p === platform" @click="platform = p; final = false">{{ platformName(p) }}</button>
      </div>
      <video v-if="final && version.render" class="final" :src="media.clip(version.render)" controls autoplay playsinline />
      <Preview v-else ref="preview" :moment="moment" :platform="platform" movable :zones="zones ? covered(store.settings.platforms[platform].ui) : null" @time="time = $event" @banner="moveBanner" />
      <label v-if="!final" class="check small"><input v-model="zones" type="checkbox" /> Показать, что закроют кнопки {{ platformName(platform) }}</label>
      <button v-else class="btn plain slim" @click="final = false">Вернуться к правке</button>
    </div>

    <div class="tools">
      <p class="saved small soft" role="status">{{ saved }}</p>

      <section>
        <h2>Кадр</h2>
        <div class="shapes" role="radiogroup" aria-label="Раскладка кадра">
          <label v-for="(name, key) in store.settings.layouts" :key="key" :class="{ off: key === 'split' && !moment.edit.cam }">
            <input type="radio" name="layout" :value="key" :checked="moment.edit.layout === key" :disabled="key === 'split' && !moment.edit.cam" @change="change({ edit: { layout: key } }, 0)" />
            <svg width="22" height="40" viewBox="0 0 22 40" aria-hidden="true"><path d="M1 1h20v38H1z" class="phone" /><path v-for="(d, i) in shapes[key]" :key="i" :d="d" :class="{ second: i }" class="part" /></svg>
            <span>{{ name }}</span>
          </label>
        </div>
        <template v-if="moment.frame">
          <FrameBox v-if="moment.edit.cam || covers.length" ref="frame" v-model:picked="picked" :moment-id="id" :cam="moment.edit.cam" :cover="covers"
                    @cam="change({ edit: { cam: $event } }, null)" @cover="cover($event, null)" @drop="dropCover" @done="flush" />
          <div class="marks">
            <p v-if="moment.edit.cam">Жёлтой рамкой обведена вебка.</p><p v-else>Вебка не отмечена, поэтому сверху её не поставить.</p>
            <button v-if="moment.edit.cam" class="btn slim" @click="change({ edit: { cam: null } }, 0)">Вебки нет</button>
            <button v-else class="btn slim" @click="change({ edit: { cam: { x: 0.02, y: 0.62, w: 0.25, h: 0.34 } } }, 0)">Отметить вебку</button>
          </div>
          <div class="marks">
            <p>{{ covers.length ? 'Размытые места закроют рекламу, которая висит у стримера на экране.' : moment.edit.cover ? 'Чужой рекламы на экране нет.' : 'Висит ли у стримера на экране реклама? За казино ролик могут снять.' }}</p>
            <button class="btn slim" :disabled="covers.length > 5" @click="addCover">{{ covers.length ? 'Закрыть ещё место' : 'Закрыть рекламу' }}</button>
            <button v-if="covers.length" class="btn plain slim" @click="dropCover(picked ?? covers.length - 1)">{{ covers.length < 2 ? 'Убрать пятно' : picked == null ? 'Убрать последнее' : 'Убрать выбранное' }}</button>
            <button v-else-if="!moment.edit.cover" class="btn plain slim" @click="cover([])">Рекламы нет</button>
          </div>
          <p class="small soft">Рамки запомнятся для всех роликов с этим стримером.</p>
        </template>
        <label v-if="moment.edit.layout !== 'blur'" class="field range"><span>Куда смотрит игровая часть</span>
          <input type="range" min="0" max="1" step="0.01" :value="moment.edit.focus ?? 0.5" @input="change({ edit: { focus: Number($event.target.value) } })" /></label>
      </section>

      <section>
        <h2>Слова</h2>
        <label class="field"><span>Крючок на первые три секунды, лучше до 40 знаков</span>
          <input :value="moment.edit.hook" maxlength="80" @input="change({ edit: { hook: $event.target.value } })" /></label>
        <label class="field"><span>Название ролика</span>
          <input :value="moment.edit.title" maxlength="150" @input="change({ edit: { title: $event.target.value } })" /></label>
        <label class="field"><span>Хештеги через пробел</span>
          <input :value="tags" @change="change({ edit: { tags: $event.target.value.split(/[\s,#]+/).filter(Boolean) } }, 0)" /></label>
        <p><button class="btn slim" @click="rewrite"><Icon name="again" :size="18" /> Придумать заново</button></p>
        <div class="row">
          <label class="check"><input type="checkbox" :checked="moment.edit.subs" @change="change({ edit: { subs: $event.target.checked } }, 0)" /> Субтитры</label>
          <label class="check"><input type="checkbox" :checked="moment.edit.beep" @change="change({ edit: { beep: $event.target.checked } }, 0)" /> Запикать мат</label>
        </div>
        <details v-if="lines.length">
          <summary>Поправить субтитры, {{ count(lines.length, 'строка', 'строки', 'строк') }}</summary>
          <ol class="lines">
            <li v-for="line in lines" :key="line[0].t"><span class="tab small soft">{{ clock(line[0].t - moment.start, true) }}</span>
              <input :value="line.map((w) => w.w).join(' ')" :aria-label="`Субтитр на ${clock(line[0].t - moment.start, true)}`" @change="retype(line, $event)" /></li>
          </ol>
        </details>
        <p v-else-if="moment.edit.subs" class="small soft">Речи нет или распознавание не подключено. Как включить, написано в <a href="#setup">настройках</a>.</p>
      </section>

      <section>
        <h2>Баннер</h2>
        <label class="field"><span>Кампания</span>
          <select :value="moment.campaign_id ?? ''" @change="change({ campaign_id: $event.target.value ? Number($event.target.value) : null }, 0)">
            <option value="">Без рекламы</option>
            <option v-for="c in offers" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select></label>
        <template v-if="moment.edit.banner && insert">
          <label class="field range"><span>Ролик замрёт и покажет рекламу на {{ second(insert.at) }}</span>
            <input type="range" :min="insert.first" :max="insert.last" step="0.1" :value="insert.at" :aria-valuetext="second(insert.at)" @input="setInsert(Number($event.target.value), 500)" /></label>
          <p class="small soft">Кампания разрешает место между {{ second(insert.first) }} и {{ second(insert.last) }}. Сайт ставит вставку перед развязкой: оттуда уходят реже.
            <button v-if="moment.edit.banner.at_set" class="link" @click="autoInsert">Вернуть, как было</button>
            <button v-if="moment.edit.banner.moved" class="link" @click="autoPlace">Поставить по центру</button></p>
        </template>
        <template v-else-if="moment.edit.banner">
          <fieldset class="stack"><legend class="label">Как показывать в {{ platformName(platform) }}</legend>
            <label class="check"><input type="radio" name="mode" :checked="!card" @change="setMode('overlay')" /> Весь ролик, после крючка</label>
            <label class="check"><input type="radio" name="mode" :checked="card" @change="setMode('card')" /> Заставкой: первые и последние 5 секунд</label>
          </fieldset>
          <p class="small soft">Баннер на превью можно перетащить мышью или подвинуть стрелками.
            <button v-if="moment.edit.banner.moved" class="link" @click="autoPlace">Поставить автоматически</button></p>
        </template>
        <p v-else-if="moment.campaign_id" class="small soft">У кампании нет картинки баннера. Добавить её можно в <a href="#banners">баннерах</a>.</p>
      </section>

      <section>
        <h2>Проверка и выпуск, {{ platformName(platform) }}</h2>
        <Checks :checks="version.checks" />
        <div class="text"><pre>{{ version.text.text }}</pre>
          <button class="btn slim" @click="copy(version.text.text)"><Icon name="copy" :size="18" /> Скопировать</button></div>
        <p v-if="post">Стоит в выпуске: {{ dayName(post.at, values.audience_tz).toLowerCase() }} в {{ timeIn(post.at, values.audience_tz) }}. <a href="#release">Открыть выпуск</a></p>
        <div class="row">
          <button v-if="!post" class="btn main" :disabled="version.verdict === 'stop'" @click="release">В выпуск</button>
          <span v-if="building" class="row"><Blade :value="building.progress" label="Сборка ролика" :parts="10" /> {{ building.note || 'в очереди' }}</span>
          <template v-else-if="version.render">
            <button class="btn" @click="final = true"><Icon name="play" /> Готовый ролик</button>
            <a v-if="!page" class="btn plain" :href="media.clip(version.render, true)" download><Icon name="save" /> Скачать</a>
          </template>
          <button v-else class="btn" @click="build">Собрать ролик</button>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.table { display: grid; grid-template-columns: minmax(0, 1fr) 306px; column-gap: 48px; max-width: 1240px; margin: 0 auto; padding: 0 24px 80px; }
.mat { position: relative; color: var(--on-mat); grid-column: 1; }
.mat:first-child { grid-column: 1 / -1; padding: 26px 0 20px; }
.mat::before { content: ''; position: absolute; z-index: -1; inset: 0 -100vw; background: var(--mat); }
.mat h1 { margin-top: 8px; overflow-wrap: anywhere; }
.crumbs { color: var(--on-mat-2); }
.rule { padding-bottom: 26px; }
.ends { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 26px; margin-top: 16px; }
.end { display: flex; gap: 4px; align-items: center; }
.end input { width: 7.4rem; text-align: center; min-height: 36px; padding: 4px 6px; color: var(--ink); border-color: transparent; }
.long { font-size: 1.7rem; }
.hint { color: var(--on-mat-2); }
.look { grid-column: 2; grid-row: 2 / span 2; position: sticky; top: 16px; align-self: start; display: grid; gap: 8px; }
.final { width: 100%; aspect-ratio: 9 / 16; background: #0b1213; }
.seg { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 2px; }
.seg button { min-height: 40px; border: 0; background: var(--mat-deep); color: var(--on-mat-2); font-weight: 600; font-size: 0.9375rem; }
.seg [aria-pressed='true'] { background: var(--blade); color: #14211f; }
.tools { grid-column: 1; max-width: 700px; display: grid; gap: 38px; padding-top: 30px; position: relative; }
.tools section { display: grid; gap: 14px; }
.saved { position: absolute; right: 0; top: 30px; }
.shapes { display: flex; flex-wrap: wrap; gap: 8px 22px; }
.shapes label { display: flex; align-items: center; gap: 10px; min-height: 48px; cursor: pointer; max-width: 200px; line-height: 1.25; font-size: 0.9375rem; }
.shapes .off { opacity: 0.5; cursor: default; }
.shapes svg { flex: none; }
.phone { fill: var(--line); }
.part { fill: var(--series); }
.part.second { fill: var(--ink); }
.marks { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; max-width: 620px; }
.marks p { flex: 1 1 260px; }
.range { max-width: 420px; }
.link { border: 0; background: none; padding: 6px 2px; text-decoration: underline; text-underline-offset: 0.18em; }
summary { cursor: pointer; min-height: 36px; font-weight: 500; }
.lines { display: grid; gap: 6px; margin-top: 8px; }
.lines li { display: grid; grid-template-columns: 52px minmax(0, 1fr); align-items: center; }
.text { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; background: var(--paper); padding: 14px 16px; }
.text pre { margin: 0; font: inherit; white-space: pre-wrap; overflow-wrap: anywhere; min-width: 0; }
.text .btn { flex: none; }

@media (max-width: 860px) {
  .table { grid-template-columns: minmax(0, 1fr); padding: 0 16px 110px; }
  .mat:first-child { padding: 18px 0 14px; }
  .rule { padding-bottom: 54px; }
  .look { grid-column: 1; grid-row: auto; position: relative; top: 0; width: min(78vw, 306px); margin: -34px auto 0; }
  .text { flex-direction: column; }
}
</style>

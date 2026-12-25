<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AddStream from '../components/AddStream.vue'
import Blade from '../components/Blade.vue'
import Checks from '../components/Checks.vue'
import Icon from '../components/Icon.vue'
import Preview from '../components/Preview.vue'
import Strip from '../components/Strip.vue'
import { api } from '../api.js'
import { clock, count, dayName, hours, reason, timeIn } from '../format.js'
import { attempt, go, platformName, poll, store, toast } from '../store.js'

const streams = ref(null)
const moments = ref([])
const active = ref(null)
const adding = ref(false)
const busy = ref(false)
const preview = ref(null)
const title = ref('')
const loaded = ref(false)

const stream = computed(() => streams.value?.find((s) => s.id === store.stream) ?? streams.value?.[0])
const moment = computed(() => moments.value.find((m) => m.id === active.value))
const waits = (m) => m.status !== 'trash' && !m.posts.length
const left = computed(() => moments.value.filter(waits))
const shown = computed(() => moments.value.map((m) => ({ ...m, status: m.status === 'trash' ? 'trash' : m.posts.length ? 'kept' : 'new' })))
const platforms = computed(() => store.settings.values.platforms)
const zone = computed(() => store.settings.values.audience_tz)
/** На какие площадки ролик пустят правила. */
const allowed = computed(() => platforms.value.filter((p) => moment.value?.versions[p].verdict !== 'stop'))
const working = (s) => store.state?.jobs.find((j) => j.kind === 'ingest' && j.payload.stream_id === s.id)

const checks = computed(() => {
  const seen = new Map()
  for (const p of platforms.value) {
    for (const c of moment.value.versions[p].checks) {
      const key = c.code + c.text
      if (seen.has(key)) seen.get(key).on.push(p)
      else seen.set(key, { ...c, on: [p] })
    }
  }
  return [...seen.values()]
    .map((c) => ({ ...c, code: c.code + c.on.join(), text: c.on.length < platforms.value.length ? `${platformName(c.on[0])}: ${c.text}` : c.text }))
    .sort((a, b) => 'stop warn ok'.indexOf(a.level) - 'stop warn ok'.indexOf(b.level))
})

async function load() {
  const rows = await attempt(() => api.get('/streams'))
  if (!rows) return
  streams.value = rows
  if (!rows.some((s) => s.id === store.stream)) store.stream = (rows.find((s) => s.fresh) ?? rows[0])?.id ?? null
  await loadMoments()
}
async function loadMoments() {
  if (!stream.value) return (moments.value = [])
  const id = stream.value.id
  const rows = await attempt(() => api.get(`/moments?stream=${id}`))
  if (!rows || stream.value?.id !== id) return
  moments.value = rows.sort((a, b) => a.start - b.start)
  loaded.value = true
  if (!moment.value) active.value = best()?.id ?? null
}
const best = () => left.value.toSorted((a, b) => b.score - a.score)[0] ?? moments.value[0]

function choose(id) {
  store.stream = id
  active.value = null
  moments.value = []
  loaded.value = false
  loadMoments()
}
function step(by) {
  const i = moments.value.findIndex((m) => m.id === active.value)
  const next = moments.value[i + by]
  if (next) active.value = next.id
}
/** Следующий нерешённый: сначала правее по ленте, потом с начала. */
function next() {
  const i = moments.value.findIndex((m) => m.id === active.value)
  const order = [...moments.value.slice(i + 1), ...moments.value.slice(0, i)]
  active.value = order.find(waits)?.id ?? active.value
}
const replace = (fresh) => (moments.value = moments.value.map((m) => (m.id === fresh.id ? fresh : m)))

async function edit(patch) {
  const fresh = await attempt(() => api.patch(`/moments/${moment.value.id}`, patch))
  if (fresh) replace(fresh)
  return fresh
}
async function throwOut() {
  if (busy.value || !waits(moment.value)) return
  busy.value = true
  if (await edit({ status: 'trash' })) next()
  busy.value = false
}
async function release() {
  if (busy.value || !waits(moment.value)) return
  if (!allowed.value.length) return toast('Ни одна площадка не пройдёт: посмотри красные пункты', true)
  busy.value = true
  const id = moment.value.id
  if (title.value.trim() !== moment.value.edit.title) await edit({ edit: { title: title.value } })
  const done = []
  for (const platform of allowed.value) {
    const post = await attempt(() => api.post(`/moments/${id}/post`, { platform }))
    if (post) done.push(`${platformName(platform)} ${dayName(post.at, zone.value).toLowerCase()} в ${timeIn(post.at, zone.value)}`)
  }
  if (done.length) {
    toast(`В выпуске: ${done.join(', ')}`)
    replace(await api.get(`/moments/${id}`))
    next()
    poll()
  }
  busy.value = false
}
async function rewrite() {
  busy.value = true
  const fresh = await attempt(() => api.post(`/moments/${moment.value.id}/words`))
  if (fresh) replace(fresh)
  busy.value = false
}
async function cut(part) {
  const made = await attempt(() => api.post(`/streams/${stream.value.id}/cut`, part), 'Вырезал. Подправь границы, если надо')
  if (!made) return
  await loadMoments()
  active.value = made.id
  poll()
}
async function again() {
  await attempt(() => api.post(`/streams/${stream.value.id}/again`), 'Пробую ещё раз')
  poll()
}
async function drop() {
  if (await attempt(() => api.drop(`/streams/${stream.value.id}`), 'Эфир убран')) load()
}
function added(id) {
  adding.value = false
  store.stream = id
  load()
  poll()
}

function keys(event) {
  if (event.ctrlKey || event.metaKey || event.altKey || !moment.value) return
  if (event.target.closest('input, textarea, select, button, a, [role=button]')) {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || event.target.closest('input, textarea, select')) return
  }
  const act = {
    ArrowLeft: () => step(-1), ArrowRight: () => step(1), Enter: release, Delete: throwOut, Backspace: throwOut,
    e: () => go('cut', moment.value.id), у: () => go('cut', moment.value.id), ' ': () => preview.value?.toggle(),
  }[event.key]
  if (act) { event.preventDefault(); act() }
}

watch(() => moment.value?.id, () => {
  title.value = moment.value?.edit.title ?? ''
  // Кусок, на который смотрят, качается раньше остальных.
  if (moment.value && !moment.value.piece) api.post(`/moments/${moment.value.id}/want`).catch(() => {})
})
watch(() => moment.value?.edit.title, (t) => (title.value = t ?? ''))
watch(() => store.tick, load)
onMounted(() => { load(); addEventListener('keydown', keys) })
onBeforeUnmount(() => removeEventListener('keydown', keys))
</script>

<template>
  <div class="table">
    <section class="mat on-mat" aria-label="Стол с лентой">
      <div class="top">
        <h1 v-if="!streams">Лента</h1>
        <h1 v-else-if="!streams.length">Положи на стол первый эфир</h1>
        <h1 v-else-if="stream.status !== 'ready'">{{ stream.channel }}</h1>
        <h1 v-else-if="left.length">{{ stream.channel }}: {{ count(left.length, 'момент ждёт', 'момента ждут', 'моментов ждут') }} решения</h1>
        <h1 v-else-if="loaded && !moments.length">{{ stream.channel }}: ничего яркого</h1>
        <h1 v-else>{{ stream.channel }}: всё разобрано</h1>
        <button v-if="streams?.length" class="btn" :aria-expanded="adding" @click="adding = !adding"><Icon :name="adding ? 'stop' : 'plus'" /> {{ adding ? 'Закрыть' : 'Добавить эфир' }}</button>
      </div>
      <AddStream v-if="streams && (adding || !streams.length)" @added="added" />
      <div v-if="streams?.length" class="streams" role="group" aria-label="Эфиры">
        <button v-for="s in streams" :key="s.id" :aria-pressed="s.id === stream.id" @click="choose(s.id)">
          <b>{{ s.channel }}<span v-if="s.fresh" class="n"> {{ s.fresh }}<span class="sr"> ждут решения</span></span></b>
          <span v-if="working(s)">{{ working(s).note || 'в очереди на разбор' }}</span>
          <span v-else-if="s.status === 'failed'">не разобрался</span>
          <span v-else>{{ s.game || s.title }}<template v-if="s.duration">, {{ hours(s.duration) }}</template></span>
        </button>
      </div>
    </section>

    <section v-if="streams?.length" class="mat on-mat tape" aria-label="Лента эфира">
      <template v-if="stream.analysis">
        <Strip :key="stream.id" :duration="stream.duration" :curve="stream.analysis.curve" :moments="shown" :active="active" @pick="active = $event" @cut="cut" />
        <p class="notes small">
          <span v-if="stream.analysis.messages">Линия показывает, как бурлит чат: {{ count(stream.analysis.messages, 'сообщение', 'сообщения', 'сообщений') }}.
            <template v-if="stream.analysis.lag_measured">Он отстаёт от картинки на {{ stream.analysis.lag }} с, это учтено.</template></span>
          <span v-else>Чата у записи нет, линия показывает громкость.<template v-if="stream.platform === 'twitch'"> Как его подключить, написано в <a href="#settings">настройках</a>.</template></span>
          <span>Проведи по бумаге, чтобы вырезать свой кусок.</span>
        </p>
      </template>
      <div v-else-if="working(stream)" class="wait">
        <p>{{ working(stream).note || 'Эфир стоит в очереди на разбор' }}</p>
        <Blade :value="working(stream).progress" label="Разбор эфира" :parts="14" />
      </div>
      <div v-else-if="stream.status === 'failed'" class="wait">
        <p>Разобрать не получилось. {{ stream.error }}</p>
        <p class="row"><button class="btn" @click="again"><Icon name="again" /> Ещё раз</button>
          <button class="btn plain" @click="drop">Убрать эфир</button></p>
      </div>
    </section>

    <div v-if="moment" class="look">
      <Preview ref="preview" :key="moment.id" :moment="moment" :platform="platforms[0]" autoplay />
    </div>

    <section v-if="moment" class="about" :aria-label="`Момент ${clock(moment.start)}`">
      <div class="score">
        <p class="num big">{{ moment.score ? Math.round(moment.score) : 'Свой' }}</p>
        <p v-if="moment.score">из 100<br />{{ moment.score >= 85 ? 'редкий момент' : moment.score >= 60 ? 'крепкий момент' : 'на любителя' }}</p>
        <p v-else>кусок<br />вырезан вручную</p>
        <p class="when tab">с {{ clock(moment.start) }}<br />{{ Math.round(moment.end - moment.start) }} секунд</p>
      </div>
      <dl v-if="moment.reasons.length" class="why">
        <div v-for="r in moment.reasons" :key="r.kind"><dt class="num">{{ reason(r)[0] }}</dt><dd>{{ reason(r)[1] }}</dd></div>
      </dl>

      <fieldset class="titles">
        <legend class="label">Название</legend>
        <label v-for="t in moment.edit.titles" :key="t" class="check"><input v-model="title" type="radio" name="title" :value="t" /><span>{{ t }}</span></label>
        <div class="own">
          <input v-model="title" aria-label="Своё название" maxlength="150" @change="edit({ edit: { title } })" />
          <button class="btn slim" :disabled="busy" @click="rewrite"><Icon name="again" :size="18" /> Другие варианты</button>
        </div>
        <p class="tags small soft">{{ moment.edit.tags.map((t) => `#${t}`).join(' ') }}</p>
      </fieldset>

      <div>
        <p class="offer">{{ moment.campaign ? `Баннер: ${moment.campaign.name}` : 'Без рекламы, денег ролик не принесёт' }}</p>
        <Checks :checks="checks" />
      </div>

      <div v-if="moment.posts.length" class="placed">
        <p v-for="p in moment.posts" :key="p.id">{{ platformName(p.platform) }}: {{ dayName(p.at, zone).toLowerCase() }} в {{ timeIn(p.at, zone) }}</p>
        <p class="row"><a class="btn" href="#release">Открыть выпуск</a><button v-if="left.length" class="btn plain" @click="next">К следующему</button></p>
      </div>
      <div v-else-if="moment.status === 'trash'" class="placed">
        <p>Этот кусок выкинут.</p>
        <p class="row"><button class="btn" @click="edit({ status: 'new' })">Вернуть на ленту</button><button v-if="left.length" class="btn plain" @click="next">К следующему</button></p>
      </div>
      <div v-else class="act">
        <button class="btn main" :disabled="busy || !allowed.length" @click="release">В выпуск</button>
        <a class="btn" :href="`#cut-${moment.id}`">Подправить</a>
        <button class="btn plain" :disabled="busy" @click="throwOut">Выкинуть</button>
      </div>
      <p v-if="waits(moment)" class="keys small soft">С клавиатуры: ← → листают, Enter ставит в выпуск, E открывает монтажку, Del выкидывает, пробел играет.</p>
    </section>
    <section v-else-if="stream?.status === 'ready' && loaded && !moments.length" class="about">
      <h2>Режь сам</h2>
      <p>{{ stream.analysis.messages ? 'Чат был ровным весь эфир.' : 'Чата у записи нет, а громких мест не нашлось.' }} Проведи по бумажной ленте там, где помнишь хорошее место.</p>
    </section>
  </div>
</template>

<style scoped>
/* Стол тянется на всю ширину экрана, а ролик лежит поверх его нижнего края. */
.table { display: grid; grid-template-columns: minmax(0, 1fr) 306px; column-gap: 48px; max-width: 1240px; margin: 0 auto; padding: 0 24px 80px; }
.mat { position: relative; color: var(--on-mat); grid-column: 1; }
.mat:first-child { grid-column: 1 / -1; padding: 26px 0 22px; }
.mat::before { content: ''; position: absolute; z-index: -1; inset: 0 -100vw; background: var(--mat); }
.tape { padding-bottom: 26px; }
.top { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px 24px; flex-wrap: wrap; }
.top h1 { flex: 1 1 420px; }
.streams { display: flex; gap: 8px 28px; margin-top: 20px; overflow-x: auto; scrollbar-width: thin; }
.streams button { display: grid; text-align: left; border: 0; background: none; padding: 4px 0 8px; min-width: max-content; color: var(--on-mat-2);
  font-size: 0.875rem; line-height: 1.4; border-bottom: 4px solid transparent; }
.streams b { font: 800 1.45rem/1.15 var(--display); color: var(--on-mat); }
.streams .n { color: var(--blade); margin-left: 6px; }
.streams button:hover { color: var(--on-mat); }
.streams [aria-pressed='true'] { border-color: var(--blade); color: var(--on-mat); }
.notes { display: flex; flex-wrap: wrap; gap: 4px 20px; margin-top: 12px; color: var(--on-mat-2); }
.wait { padding: 8px 0 32px; display: grid; gap: 14px; }

.look { grid-column: 2; grid-row: 2 / span 2; position: sticky; top: 20px; align-self: start; margin-top: 14px; }
.about { grid-column: 1; display: grid; gap: 26px; max-width: 700px; padding-top: 34px; }
.score { display: flex; align-items: flex-end; gap: 14px; line-height: 1.25; }
.big { font-size: 5.5rem; line-height: 0.78; }
.when { margin-left: auto; color: var(--ink-2); text-align: right; }
.why { display: flex; flex-wrap: wrap; gap: 16px 30px; }
.why div { max-width: 150px; }
.why dt { font-size: 2rem; }
.why dd { font-size: 0.9375rem; line-height: 1.3; color: var(--ink-2); margin-top: 4px; }
.titles { display: grid; gap: 2px; }
.titles .check span { line-height: 1.35; }
.own { display: flex; gap: 8px; margin-top: 8px; }
.own .btn { min-height: 44px; }
.tags { margin-top: 8px; }
.offer { font-weight: 600; margin-bottom: 8px; }
.act { display: flex; flex-wrap: wrap; gap: 10px; }
.act .btn { min-height: 52px; }
.act .main { font-size: 1.125rem; padding: 0 44px 0 26px; }
.placed { display: grid; gap: 12px; }

@media (max-width: 860px) {
  .table { grid-template-columns: minmax(0, 1fr); padding: 0 16px 100px; }
  .mat:first-child { padding: 18px 0 16px; }
  .top h1 { flex-basis: 260px; }
  .tape { padding-bottom: 60px; }
  .look { grid-column: 1; grid-row: auto; position: relative; top: 0; width: min(76vw, 300px); margin: -34px auto 0; }
  .about { padding-top: 26px; }
  .own { flex-wrap: wrap; }
  .keys { display: none; }
  .act { position: sticky; bottom: 60px; z-index: 5; background: var(--desk); padding: 10px 0; }
  .act .main { flex: 1; padding: 0 28px 0 16px; }
  .act .btn { padding-inline: 14px; }
}
</style>

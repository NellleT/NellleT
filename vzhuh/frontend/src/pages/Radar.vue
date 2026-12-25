<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Icon from '../components/Icon.vue'
import Spark from '../components/Spark.vue'
import { api } from '../api.js'
import { count, rub, short } from '../format.js'
import { attempt, poll, store, toast } from '../store.js'

const data = ref(null)
const safe = ref(false)
const adding = ref(false)
const fresh = ref({ platform: 'twitch', login: '' })

const rights = { unknown: 'Не спрашивал', asked: 'Жду ответа', allowed: 'Разрешил', campaign: 'Сам платит', forbidden: 'Запретил' }
const sites = { twitch: 'Twitch', youtube: 'YouTube', kick: 'Kick' }
const connected = computed(() => store.settings.connections.twitch || store.settings.connections.youtube_data)
const rows = computed(() => (data.value?.channels ?? []).filter((c) => !safe.value || ['allowed', 'campaign'].includes(c.rights_now)))
const groups = computed(() => [
  { name: 'Можно резать', of: ['allowed', 'campaign'] },
  { name: 'Сначала спроси', of: ['unknown', 'asked'], note: 'Без ответа автопилот их ролики не выпускает.' },
  { name: 'Не трогай', of: ['forbidden'], note: 'Стример запретил нарезки.' },
].map((g) => ({ ...g, rows: rows.value.filter((c) => g.of.includes(c.rights_now)) })).filter((g) => g.rows.length))
const most = computed(() => Math.max(...rows.value.map((c) => c.viewers), 1))

const load = async () => (data.value = (await attempt(() => api.get('/radar'))) ?? data.value)
async function edit(row, patch) {
  if (await attempt(() => api.patch(`/channels/${encodeURIComponent(row.id)}`, patch))) load()
}
async function add() {
  if (!(await attempt(() => api.post('/channels', { ...fresh.value, login: fresh.value.login.trim().replace(/^@/, '') }), 'Добавил, слежу'))) return
  fresh.value.login = ''
  adding.value = false
  load()
}
async function refresh() {
  if (await attempt(() => api.post('/radar/refresh'), 'Обновляю, это около минуты')) poll()
}
/** Вежливая просьба, честная про рекламу: стримеры чаще злятся не на нарезку, а на чужой баннер поверх себя. */
async function ask(row) {
  const text = `Привет! Режу моменты со стримов для Shorts и TikTok и хочу делать клипы с твоих эфиров. `
    + `В каждом ролике будет твой ник и ссылка на канал. Иногда на ролике стоит рекламная плашка, покажу какая до публикации. `
    + `Можно? Если есть темы или моменты, которые трогать не надо, скажи, учту.`
  try { await navigator.clipboard.writeText(text) } catch { return toast('Браузер не дал скопировать', true) }
  toast(`Текст для ${row.name} скопирован, отправь в личку`)
  if (row.rights === 'unknown') edit(row, { rights: 'asked' })
}
/** 1.22 → «на 22% лучше среднего». */
const compare = (k) => (k >= 1 ? `на ${Math.round((k - 1) * 100)}% лучше` : `на ${Math.round((1 - k) * 100)}% хуже`)
onMounted(load)
watch(() => store.tick, load)
</script>

<template>
  <div class="page">
    <div class="row spread head">
      <h1>Кого резать сегодня</h1>
      <div class="row">
        <button v-if="connected && !store.state?.demo" class="btn" @click="refresh"><Icon name="again" /> Обновить</button>
        <button class="btn" :aria-expanded="adding" @click="adding = !adding"><Icon :name="adding ? 'stop' : 'plus'" /> {{ adding ? 'Закрыть' : 'Добавить стримера' }}</button>
      </div>
    </div>
    <form v-if="adding" class="new" @submit.prevent="add">
      <label class="field"><span>Площадка</span><select v-model="fresh.platform"><option v-for="(name, key) in sites" :key="key" :value="key">{{ name }}</option></select></label>
      <label class="field"><span>Ник, как в адресе канала</span><input v-model="fresh.login" required pattern="@?[\w.\-]{2,60}" autocapitalize="off" spellcheck="false" /></label>
      <button class="btn main">Следить</button>
    </form>

    <template v-if="data?.channels.length">
      <p class="lead">Чем выше, тем выгоднее резать прямо сейчас. Учтены рост онлайна, клипы зрителей, твоя статистика и ставка кампаний.</p>
      <div v-if="data.topics.length" class="topics">
        <h2>О чём режут зрители</h2>
        <p><span v-for="t in data.topics" :key="t.word"><b>{{ t.word }}</b> {{ count(t.channels, 'канал', 'канала', 'каналов') }}, {{ short(t.views) }}</span></p>
      </div>
      <label class="check only"><input v-model="safe" type="checkbox" /> Только те, кто разрешил нарезки</label>

      <section v-for="g in groups" :key="g.name" class="group">
        <h2>{{ g.name }}</h2>
        <p v-if="g.note" class="small soft">{{ g.note }}</p>
        <ol class="list">
          <li v-for="c in g.rows" :key="c.id" :class="{ no: c.rights_now === 'forbidden' }">
            <div class="heat"><span class="num">{{ c.heat }}</span><span class="small soft">жар</span></div>
            <div class="who">
              <h3><a v-if="c.url" :href="c.url" target="_blank" rel="noopener">{{ c.name }}</a><template v-else>{{ c.name }}</template></h3>
              <p class="small soft">{{ sites[c.platform] }}{{ c.live ? `, в эфире, ${count(c.viewers, 'зритель', 'зрителя', 'зрителей')}` : ', не в эфире' }}</p>
              <p v-if="c.live" class="title">{{ c.title }}<span v-if="c.game" class="soft">{{ `, ${c.game}` }}</span></p>
              <ul v-if="c.reasons.length" class="why"><li v-for="r in c.reasons" :key="r.kind">{{ r.text }}</li></ul>
            </div>
            <Spark class="spark" :points="c.spark" :label="`Онлайн ${c.name} за двое суток`" :scale="c.viewers / most" />
            <div class="pay">
              <p v-if="c.rub_per_1000"><span class="num">{{ rub(c.rub_per_1000 < 10 ? Math.round(c.rub_per_1000 * 10) / 10 : c.rub_per_1000) }}</span><br /><span class="small soft">за 1000 просмотров, {{ c.campaign }}</span></p>
              <p v-else class="small soft">Кампании под него нет</p>
              <p v-if="c.performance && Math.abs(c.performance - 1) >= 0.05" class="small">Твои ролики с ним заходят {{ compare(c.performance) }} среднего</p>
            </div>
            <div class="deal">
              <label class="field"><span>Разрешение</span>
                <select :value="c.rights" @change="edit(c, { rights: $event.target.value })"><option v-for="(name, key) in rights" :key="key" :value="key">{{ name }}</option></select></label>
              <label class="check small"><input type="checkbox" :checked="!!c.watch" @change="edit(c, { watch: $event.target.checked })" /> Следить за эфирами</label>
              <button v-if="['unknown', 'asked'].includes(c.rights)" class="btn slim" @click="ask(c)"><Icon name="copy" :size="18" /> Текст с просьбой</button>
            </div>
          </li>
        </ol>
      </section>
      <p v-if="!rows.length" class="empty">Пока никто не разрешил. Напиши стримеру из списка и отметь ответ: без разрешения автопилот ролики не выпускает.</p>
    </template>
    <div v-else-if="data" class="empty">
      <h2>Радар пустой</h2>
      <p v-if="connected">Первый обзор ещё идёт. Он обновляется каждые десять минут.</p>
      <p v-else>Подключи Twitch или YouTube в <a href="#settings">настройках</a>: сайт сам найдёт русскоязычные эфиры, которые растут прямо сейчас. Или добавь стримера руками.</p>
    </div>
  </div>
</template>

<style scoped>
.head h1 { flex: 1 1 320px; }
.lead { margin-top: 14px; max-width: 44rem; color: var(--ink-2); }
.new { display: grid; grid-template-columns: 160px minmax(0, 320px) auto; gap: 12px; align-items: end; margin-top: 20px; }
.new .btn { justify-self: start; }
.topics { margin-top: 28px; }
.topics h2 { font-size: 1.4rem; }
.topics p { display: flex; flex-wrap: wrap; gap: 4px 26px; margin-top: 8px; color: var(--ink-2); font-size: 0.9375rem; }
.topics b { font-weight: 600; color: var(--ink); }
.only { margin-top: 18px; }
.list { margin-top: 14px; }
.list li { display: grid; grid-template-columns: 74px minmax(0, 1.5fr) minmax(130px, 0.8fr) minmax(150px, 0.8fr) 200px; gap: 8px 26px; padding: 22px 0; border-top: 1px solid var(--line); align-items: start; }
.heat .num { font-size: 3.4rem; line-height: 0.8; display: block; }
.heat .small { display: block; margin-top: 8px; }
.group { margin-top: 36px; }
.group > .small { margin-top: 6px; }
.who h3 { font-size: 1.75rem; }
.who h3 a { text-decoration: none; }
.who h3 a:hover { text-decoration: underline; }
.title { margin-top: 8px; line-height: 1.35; }
.why { margin-top: 6px; }
.list .why li { display: block; padding: 0; border: 0; font-size: 0.9375rem; line-height: 1.45; color: var(--ink-2); }
.pay .num { font-size: 1.75rem; }
.pay p + p { margin-top: 8px; }
.pay .small { line-height: 1.35; display: inline-block; }
.deal { display: grid; gap: 6px; justify-items: start; }
.deal .field { width: 100%; }
.no .heat .num, .no .who h3 { color: var(--ink-2); text-decoration: line-through; text-decoration-thickness: 2px; }
@media (max-width: 1000px) {
  .list li { grid-template-columns: 62px minmax(0, 1fr) 190px; }
  .spark { grid-column: 2; }
  .pay { grid-column: 2; }
  .deal { grid-column: 3; grid-row: 1 / span 3; }
}
@media (max-width: 640px) {
  .new { grid-template-columns: 1fr; }
  .list li { grid-template-columns: 54px minmax(0, 1fr); }
  .deal { grid-column: 2; grid-row: auto; }
  .heat .num { font-size: 2.6rem; }
}
</style>

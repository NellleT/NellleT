<script setup>
import { computed, onMounted, ref } from 'vue'
import CampaignForm from '../components/CampaignForm.vue'
import Icon from '../components/Icon.vue'
import { api, media } from '../api.js'
import { count, money, number, rub, short } from '../format.js'
import { income } from '../money.js'
import { attempt, platformName, store } from '../store.js'

const rows = ref(null)
const channels = ref([])
const editing = ref(null) // id кампании или 'new'
const draft = ref(null)
const views = ref(100000)
const stamp = ref(Date.now())
const sending = ref(null) // видео принимается несколько секунд
const conf = store.settings
const usd = conf.values.usd_rub

const load = async () => (rows.value = (await attempt(() => api.get('/campaigns'))) ?? rows.value ?? [])
const people = async () => (channels.value = (await api.get('/radar').catch(() => null))?.channels ?? channels.value)
onMounted(() => { load(); people() })

// Ползунок логарифмический: разница между 5 и 50 тысячами важнее, чем между 1 и 2 миллионами.
const slide = computed({ get: () => Math.log10(views.value) * 100, set: (v) => (views.value = Number((10 ** (v / 100)).toPrecision(2))) })
const compared = computed(() => (rows.value ?? []).filter((c) => c.active).map((c) => ({
  id: c.id, name: c.name, sums: Object.keys(conf.platforms).map((p) => ({ p, sum: income(c.rules, p, views.value, usd) })),
})).toSorted((a, b) => Math.max(...b.sums.map((s) => s.sum)) - Math.max(...a.sums.map((s) => s.sum))))
const top = computed(() => Math.max(...compared.value.flatMap((c) => c.sums.map((s) => s.sum)), 1))

/** Сколько платят. Одинаковые ступени на двух площадках называем один раз. */
function pays(rates) {
  const plain = rates.filter((r) => !r.steps).map((r) => `${money(r.amount, r.currency)} за ${number(r.per)} просмотров в ${platformName(r.platform)}${r.from_views ? ` после ${short(r.from_views)}` : ''}`)
  const same = Map.groupBy(rates.filter((r) => r.steps), (r) => JSON.stringify([r.steps, r.currency]))
  const stepped = [...same.values()].map((list) => {
    const [{ steps, currency }] = list
    return `${steps.map((s, i) => `${money(s.amount, currency)} за ${short(s.views)}${i ? '' : ' просмотров'}`).join(', ')}, один раз за ролик в ${list.map((r) => platformName(r.platform)).join(' и ')}`
  })
  return [...plain, ...stepped].join(', ')
}
/** Условия обычным текстом, как их объяснил бы человек. */
function terms(rules) {
  const out = [pays(rules.rates)]
  if (rules.min_views && !rules.rates.every((r) => r.steps)) out.push(`Платят, когда ролик набрал ${number(rules.min_views)}`)
  const need = []
  const { whole_clip: whole, from, width, insert } = rules.banner ?? {}
  if (rules.min_duration) need.push(`ролик от ${rules.min_duration} секунд`)
  if (rules.max_age_days) need.push(`стрим не старше ${count(rules.max_age_days, 'дня', 'дней', 'дней')}`)
  if (whole) need.push(from ? `баннер всё время, кроме первых ${from} секунд` : 'баннер всё время')
  if (width) need.push(`баннер от ${Math.round(width * 100)}% ширины`)
  if (insert) need.push(`видео рекламодателя между ${insert[0]}-й и ${insert[1]}-й секундой, ролик на это время замирает`)
  if (rules.cover_ads) need.push('реклама на стриме закрыта')
  if (need.length) out.push(`Условия: ${need.join(', ')}`)
  const words = [rules.must?.text, ...(rules.must?.tags ?? []).map((t) => `#${t}`)].filter(Boolean)
  if (words.length) out.push(`В подписи сами встанут: ${words.join(', ')}`)
  if (rules.claim?.days) out.push(`На заявку после выхода ролика есть ${count(rules.claim.days, 'день', 'дня', 'дней')}`)
  if (rules.cap_per_clip) out.push(`Больше ${money(rules.cap_per_clip, rules.rates[0].currency)} за ролик не дадут`)
  if (rules.fee) out.push(`Комиссия ${Math.round(rules.fee * 100)}%`)
  if (rules.channels?.length) out.push(`Только для: ${rules.channels.map((id) => channels.value.find((c) => c.id === id)?.name ?? id.split(':')[1]).join(', ')}`)
  return out
}
function start(preset) {
  draft.value = preset
    ? { ...JSON.parse(JSON.stringify({ name: preset.name, category: preset.category, rules: preset.rules, note: preset.note, checked_at: preset.checked_at, channel: preset.channel })), label: 'Реклама', link: '' }
    : { name: '', category: 'market', rules: { rates: [{ platform: 'youtube', amount: 500, per: 100000, currency: 'RUB' }], banner: { whole_clip: true, from: 3 } }, label: 'Реклама', link: '', note: '' }
  editing.value = 'new'
}
async function save(data) {
  const id = editing.value === 'new' ? null : editing.value
  const made = await attempt(() => (id ? api.patch(`/campaigns/${id}`, data) : api.post('/campaigns', data)), 'Сохранил')
  if (!made) return
  editing.value = null
  load()
  if (data.channel) people() // вместе с конкурсом на радаре появился его стример
}
async function toggle(c) {
  if (await attempt(() => api.patch(`/campaigns/${c.id}`, { active: c.active ? 0 : 1 }))) load()
}
async function upload(c, event) {
  const file = event.target.files[0]
  if (!file) return
  const form = new FormData()
  form.append('image', file)
  sending.value = c.id
  if (await attempt(() => api.post(`/campaigns/${c.id}/banner`, form), 'Баннер поставил, ролики пересоберутся')) { stamp.value = Date.now(); await load() }
  sending.value = null
  event.target.value = ''
}
</script>

<template>
  <div class="page">
    <div class="row spread">
      <h1>Баннеры</h1>
      <button class="btn" @click="start(null)"><Icon name="plus" /> Своя кампания</button>
    </div>

    <CampaignForm v-if="editing === 'new'" :key="draft.name" :start="draft" :channels="channels" @save="save" @cancel="editing = null" />

    <template v-if="rows">
      <section v-if="compared.length" class="calc">
        <label for="views"><h2>Ролик набрал {{ number(views) }}. Сколько это денег?</h2></label>
        <input id="views" v-model.number="slide" type="range" min="300" max="700" step="1" :aria-valuetext="`${number(views)} просмотров`" />
        <table>
          <thead><tr><th>Кампания</th><th v-for="(p, key) in conf.platforms" :key="key" class="right">{{ p.name }}</th></tr></thead>
          <tbody>
            <tr v-for="c in compared" :key="c.id"><td>{{ c.name }}</td>
              <td v-for="s in c.sums" :key="s.p" class="right tab"><span class="sum"><span class="track"><i :style="{ width: `${(s.sum / top) * 100}%` }" /></span><span>{{ s.sum ? rub(s.sum) : 'ничего' }}</span></span></td></tr>
          </tbody>
        </table>
      </section>

      <ul class="list">
        <li v-for="c in rows" :key="c.id" :class="{ off: !c.active }">
          <CampaignForm v-if="editing === c.id" :start="c" :channels="channels" @save="save" @cancel="editing = null" />
          <template v-else>
            <div class="pic">
              <video v-if="c.banner_seconds" :src="media.ad(c.id, stamp)" :poster="media.banner(c.id, stamp)" controls loop playsinline preload="none" :aria-label="`Видеобаннер ${c.name}`" />
              <img v-else-if="c.banner_path" :src="media.banner(c.id, stamp)" :alt="`Баннер ${c.name}`" />
              <p v-else class="small soft">{{ c.rules.banner?.insert ? 'Нужно видео рекламодателя, лучше со звуком' : c.rules.banner?.whole_clip ? 'Баннера пока нет' : 'Баннер здесь не обязателен' }}</p>
              <p v-if="sending === c.id" role="status">Принимаю файл…</p>
              <label v-else class="btn slim">{{ c.banner_path ? 'Заменить' : 'Загрузить баннер' }}<input type="file" accept="image/png,image/jpeg,image/webp,image/gif,video/mp4,video/quicktime,video/webm,.mov" class="sr" @change="upload(c, $event)" /></label>
            </div>
            <div class="stack">
              <h2>{{ c.name }}</h2>
              <p class="small soft">{{ conf.categories[c.category] }}{{ c.active ? '' : ', выключена' }}</p>
              <p v-if="conf.risky[c.category]" class="risk"><Icon name="warn" /> {{ conf.risky[c.category] }}</p>
              <ul class="terms"><li v-for="t in terms(c.rules)" :key="t">{{ t }}</li></ul>
              <p class="small">Подпись в ролике: {{ c.label || 'Реклама' }}<template v-if="c.link">, ссылка <a :href="c.link" target="_blank" rel="noopener">{{ c.link.replace('https://', '') }}</a></template></p>
              <p v-if="c.note" class="small soft">{{ c.note }}<template v-if="c.checked_at"> Проверено {{ c.checked_at.split('-').reverse().join('.') }}.</template></p>
              <p class="row"><button class="btn slim" @click="editing = c.id">Изменить</button><button class="btn plain slim" @click="toggle(c)">{{ c.active ? 'Выключить' : 'Включить' }}</button></p>
            </div>
          </template>
        </li>
      </ul>

      <section class="presets">
        <h2>Готовые условия</h2>
        <p class="soft">Заполнены по открытым источникам. Ставки меняются: перед стартом сверь их по ссылке. Возьмёшь конкурс, и сайт начнёт следить за эфирами этого стримера.</p>
        <ul>
          <li v-for="p in conf.presets" :key="p.key">
            <div><h3>{{ p.name }}</h3><p>{{ terms(p.rules)[0] }}</p><p class="small soft">{{ p.note }} <a :href="p.source" target="_blank" rel="noopener">Источник</a>, {{ p.checked_at.split('-').reverse().join('.') }}</p></div>
            <button class="btn slim" @click="start(p)">Взять</button>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>

<style scoped>
.calc { margin-top: 30px; max-width: 760px; }
.calc label h2 { cursor: default; font-variant-numeric: tabular-nums; }
.calc input { margin: 16px 0 8px; min-height: 32px; }
.sum { display: inline-grid; grid-template-columns: 90px 92px; align-items: center; }
.track i { display: block; height: 12px; min-width: 1px; border-radius: 0 3px 3px 0; background: var(--series); }
.calc tbody tr:last-child td { border: 0; }
.list { margin-top: 24px; }
.list > li { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 16px 36px; padding: 28px 0; border-top: 1px solid var(--line); }
.list > li > form { grid-column: 1 / -1; }
.off .pic img, .off h2 { opacity: 0.5; }
.pic { display: grid; gap: 10px; justify-items: start; align-content: start; }
.pic img { width: 100%; }
.pic video { max-width: 100%; max-height: 300px; background: #0b1213; }
.pic .btn { cursor: pointer; }
.pic .btn:focus-within { outline: 3px solid var(--ink); outline-offset: 2px; }
.stack > * + * { margin-top: 8px; }
.terms { max-width: 40rem; }
.terms li + li { margin-top: 2px; }
.risk { display: flex; gap: 10px; padding: 12px 14px; background: var(--stop-bg); color: var(--stop); max-width: 40rem; }
.risk svg { flex: none; margin-top: 2px; }
.presets { margin-top: 28px; }
.presets > p { margin-top: 8px; max-width: 40rem; }
.presets li { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; padding: 16px 0; border-bottom: 1px solid var(--line); max-width: 860px; }
.presets h3 { margin-bottom: 4px; }
@media (max-width: 720px) {
  .list > li { grid-template-columns: minmax(0, 1fr); }
  .sum { grid-template-columns: auto; }
  .track { display: none; }
}
</style>

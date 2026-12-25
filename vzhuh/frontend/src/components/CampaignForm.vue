<script setup>
import { reactive } from 'vue'
import { store } from '../store.js'
import Icon from './Icon.vue'

const props = defineProps({ start: { type: Object, required: true }, channels: { type: Array, default: () => [] } })
const emit = defineEmits(['save', 'cancel'])
const conf = store.settings
const r = props.start.rules
const need = r.banner ?? {}
const form = reactive({
  name: props.start.name, advertiser: props.start.advertiser ?? '', category: props.start.category, label: props.start.label || 'Реклама', link: props.start.link ?? '', note: props.start.note ?? '',
  rates: r.rates.map((x) => ({ amount: 500, ...x, per: x.steps ? 'steps' : x.per, steps: (x.steps ?? []).map((s) => ({ ...s })) })),
  min_views: r.min_views || 0, min_duration: r.min_duration || 0, max_age_days: r.max_age_days || 0, cap_per_clip: r.cap_per_clip || 0,
  fee: Math.round((r.fee || 0) * 100),
  kind: need.insert ? 'insert' : need.whole_clip ? 'whole' : 'free', from: need.from ?? 3, width: Math.round((need.width || 0) * 100),
  first: need.insert?.[0] ?? 10, last: need.insert?.[1] ?? 20, cover: !!r.cover_ads,
  text: r.must?.text ?? '', tags: (r.must?.tags ?? []).map((t) => `#${t}`).join(' '), title: !!r.must?.title,
  days: r.claim?.days || 0, url: r.claim?.url ?? '',
  only: [...(r.channels ?? [])], accepted: !!r.accepted?.includes('youtube_overlay'),
})
/** Стример из готовых условий на радар ещё не попал, но галочка должна быть видна. */
const people = [...props.channels, ...(r.channels ?? []).filter((id) => !props.channels.some((c) => c.id === id)).map((id) => ({ id, name: props.start.channel?.name ?? id.split(':')[1] }))]
const add = () => form.rates.push({ platform: 'tiktok', amount: 100, per: 100000, currency: 'RUB', steps: [] })
function addStep(rate) {
  const last = rate.steps.at(-1)
  rate.steps.push(last ? { views: last.views * 2, amount: last.amount * 2 } : { views: 100000, amount: 1000 })
}
function rated(rate) {
  if (rate.per === 'steps' && !rate.steps.length) addStep(rate)
}
function save() {
  const banner = { free: {}, whole: { whole_clip: true, from: form.from || 0 }, insert: { insert: [form.first || 0, form.last || 0] } }[form.kind]
  emit('save', {
    name: form.name, advertiser: form.advertiser, category: form.category, label: form.label, link: form.link.trim(), note: form.note,
    ...(props.start.checked_at && { checked_at: props.start.checked_at }),
    ...(props.start.channel && { channel: props.start.channel }),
    rules: {
      rates: form.rates.map(({ steps, per, amount, ...rate }) => (per === 'steps' ? { ...rate, steps } : { ...rate, amount, per })),
      min_views: form.min_views || 0, min_duration: form.min_duration || 0, max_age_days: form.max_age_days || 0,
      cap_per_clip: form.cap_per_clip || 0, fee: (form.fee || 0) / 100,
      banner: form.kind === 'whole' && form.width ? { ...banner, width: form.width / 100 } : banner,
      must: { text: form.text, tags: form.tags.split(/[\s,#]+/).filter(Boolean), title: form.title },
      claim: { days: form.days || 0, url: form.url.trim() }, cover_ads: form.cover,
      channels: form.only, accepted: form.accepted ? ['youtube_overlay'] : [],
    },
  })
}
</script>

<template>
  <form class="sheet form" @submit.prevent="save">
    <div class="two">
      <label class="field"><span>Название</span><input v-model="form.name" required maxlength="80" /></label>
      <label class="field"><span>Кто платит</span><select v-model="form.category"><option v-for="(name, key) in conf.categories" :key="key" :value="key">{{ name }}</option></select></label>
    </div>
    <p v-if="conf.risky[form.category]" class="risk" role="alert">{{ conf.risky[form.category] }} Автопилот такие кампании не берёт.</p>

    <fieldset class="rates">
      <legend class="label">Ставки</legend>
      <template v-for="(rate, i) in form.rates" :key="i">
        <div class="rate">
          <select v-model="rate.platform" aria-label="Площадка"><option v-for="(p, key) in conf.platforms" :key="key" :value="key">{{ p.name }}</option></select>
          <select v-model="rate.per" aria-label="За сколько просмотров платят" @change="rated(rate)">
            <option :value="1000">за 1 000</option><option :value="10000">за 10 000</option><option :value="100000">за 100 000</option><option :value="1000000">за 1 000 000</option><option value="steps">по ступеням</option></select>
          <input v-if="rate.per !== 'steps'" v-model.number="rate.amount" type="number" min="0.01" step="0.01" required aria-label="Сколько платят" />
          <select v-model="rate.currency" aria-label="Валюта"><option value="RUB">₽</option><option value="USD">$</option><option value="USDT">USDT</option></select>
          <button v-if="form.rates.length > 1" type="button" class="btn plain slim" aria-label="Убрать ставку" @click="form.rates.splice(i, 1)"><Icon name="trash" /></button>
        </div>
        <ul v-if="rate.per === 'steps'" class="steps">
          <li v-for="(s, k) in rate.steps" :key="k">
            <span class="small soft">от</span><input v-model.number="s.views" type="number" min="1" required :aria-label="`Ступень ${k + 1}, просмотры`" />
            <span class="small soft"><span class="long">просмотров </span>платят</span><input v-model.number="s.amount" type="number" min="0.01" step="0.01" required :aria-label="`Ступень ${k + 1}, сумма`" />
            <button v-if="rate.steps.length > 1" type="button" class="btn plain slim" :aria-label="`Убрать ступень ${k + 1}`" @click="rate.steps.splice(k, 1)"><Icon name="trash" /></button>
          </li>
          <li><button type="button" class="btn plain slim" @click="addStep(rate)"><Icon name="plus" :size="18" /> Ещё ступень</button></li>
        </ul>
      </template>
      <button type="button" class="btn plain slim" @click="add"><Icon name="plus" :size="18" /> Ещё ставка</button>
    </fieldset>

    <div class="many">
      <label class="field"><span>Порог просмотров</span><input v-model.number="form.min_views" type="number" min="0" /></label>
      <label class="field"><span>Ролик от, секунд</span><input v-model.number="form.min_duration" type="number" min="0" /></label>
      <label class="field"><span>Стрим не старше, дней</span><input v-model.number="form.max_age_days" type="number" min="0" /></label>
      <label class="field"><span>Потолок за ролик</span><input v-model.number="form.cap_per_clip" type="number" min="0" /></label>
      <label class="field"><span>Комиссия, %</span><input v-model.number="form.fee" type="number" min="0" max="90" /></label>
      <label class="field"><span>Дней на заявку</span><input v-model.number="form.days" type="number" min="0" max="365" /></label>
    </div>
    <p class="small soft">Ноль значит «нет такого условия».</p>

    <fieldset class="stack">
      <legend class="label">Баннер</legend>
      <label class="check"><input v-model="form.kind" type="radio" value="free" /> Не нужен или место любое</label>
      <label class="check"><input v-model="form.kind" type="radio" value="whole" /> Нужен весь ролик</label>
      <div v-if="form.kind === 'whole'" class="deep">
        <label class="field"><span>Появиться не позже секунды</span><input v-model.number="form.from" type="number" min="0" max="10" step="0.5" /></label>
        <label class="field"><span>Занять от, % ширины</span><input v-model.number="form.width" type="number" min="0" max="100" /></label>
      </div>
      <label class="check"><input v-model="form.kind" type="radio" value="insert" /> Вставка: ролик замирает и один раз играет их видео</label>
      <div v-if="form.kind === 'insert'" class="deep">
        <label class="field"><span>Не раньше секунды</span><input v-model.number="form.first" type="number" min="0" max="170" /></label>
        <label class="field"><span>Не позже секунды</span><input v-model.number="form.last" type="number" min="0" max="170" /></label>
      </div>
      <label v-if="form.kind !== 'free'" class="check"><input v-model="form.accepted" type="checkbox" /> Знаю про правила YouTube о вшитой рекламе и ставлю её на свой риск</label>
      <label class="check"><input v-model="form.cover" type="checkbox" /> Просят закрывать рекламу, которая висит на стриме</label>
    </fieldset>

    <div class="two">
      <label class="field"><span>Текст, без которого не заплатят</span><input v-model="form.text" maxlength="60" placeholder="twitch: ник_стримера" /></label>
      <label class="field"><span>Обязательные хештеги, до трёх</span><input v-model="form.tags" maxlength="80" placeholder="#ник_стримера" /></label>
      <label v-if="form.text || form.tags" class="check"><input v-model="form.title" type="checkbox" /> В Shorts они нужны прямо в названии</label>
    </div>
    <div class="two">
      <label class="field"><span>Подпись на баннере и в описании, с erid, если выдали</span><input v-model="form.label" maxlength="200" /></label>
      <label class="field"><span>Ссылка для описания</span><input v-model="form.link" type="url" placeholder="https://" /></label>
      <label class="field"><span>Куда подавать заявку на выплату</span><input v-model="form.url" type="url" placeholder="https://" /></label>
    </div>
    <fieldset v-if="people.length">
      <legend class="label">Только для этих стримеров, если кампания именная</legend>
      <div class="row"><label v-for="c in people" :key="c.id" class="check"><input v-model="form.only" type="checkbox" :value="c.id" /> {{ c.name }}</label></div>
    </fieldset>
    <label class="field"><span>Заметка</span><textarea v-model="form.note" rows="2" maxlength="500" /></label>
    <div class="row"><button class="btn main">Сохранить</button><button type="button" class="btn plain" @click="emit('cancel')">Отмена</button></div>
  </form>
</template>

<style scoped>
.form { display: grid; gap: 20px; margin-top: 24px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: end; }
.many { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 16px; align-items: end; }
.rates { display: grid; gap: 8px; justify-items: start; }
.rate { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.rate > * { flex: 0 0 auto; }
.rate select:nth-child(1) { width: 172px; }
.rate select:nth-child(2) { width: 150px; }
.rate input { width: 110px; }
.rate select:nth-last-of-type(1) { width: 92px; }
.steps { display: grid; gap: 6px; padding-left: 16px; }
.steps li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.steps input { width: 116px; }
.steps .btn[aria-label] { width: 40px; padding: 0; justify-content: center; }
.deep { display: grid; grid-template-columns: repeat(2, minmax(0, 220px)); gap: 16px; padding: 0 0 8px 30px; align-items: end; }
.risk { padding: 12px 14px; background: var(--stop-bg); color: var(--stop); }
@media (max-width: 720px) {
  .two { grid-template-columns: minmax(0, 1fr); }
  .deep { padding-left: 0; }
}
@media (max-width: 600px) {
  .rate select:nth-child(1), .rate select:nth-child(2) { flex: 1 1 40%; width: auto; }
  .rate input { flex: 1; }
  .steps { padding-left: 0; }
  .steps li:not(:last-child) { display: grid; grid-template-columns: auto minmax(0, 3fr) auto minmax(0, 2fr) 40px; }
  .steps input { width: 100%; }
  .long { display: none; }
}
</style>

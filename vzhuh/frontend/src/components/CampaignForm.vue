<script setup>
import { reactive } from 'vue'
import { store } from '../store.js'
import Icon from './Icon.vue'

const props = defineProps({ start: { type: Object, required: true }, channels: { type: Array, default: () => [] } })
const emit = defineEmits(['save', 'cancel'])
const conf = store.settings
const r = props.start.rules
const form = reactive({
  name: props.start.name, advertiser: props.start.advertiser ?? '', category: props.start.category, label: props.start.label || 'Реклама', link: props.start.link ?? '', note: props.start.note ?? '',
  rates: r.rates.map((x) => ({ ...x })),
  min_views: r.min_views || 0, min_duration: r.min_duration || 0, max_age_days: r.max_age_days || 0, cap_per_clip: r.cap_per_clip || 0,
  fee: Math.round((r.fee || 0) * 100), whole: !!r.banner?.whole_clip, from: r.banner?.from ?? 3,
  only: [...(r.channels ?? [])], accepted: !!r.accepted?.includes('youtube_overlay'),
})
const add = () => form.rates.push({ platform: 'tiktok', amount: 100, per: 100000, currency: 'RUB' })
function save() {
  emit('save', {
    name: form.name, advertiser: form.advertiser, category: form.category, label: form.label, link: form.link.trim(), note: form.note,
    ...(props.start.checked_at && { checked_at: props.start.checked_at }),
    rules: {
      rates: form.rates, min_views: form.min_views || 0, min_duration: form.min_duration || 0, max_age_days: form.max_age_days || 0,
      cap_per_clip: form.cap_per_clip || 0, fee: (form.fee || 0) / 100, banner: form.whole ? { whole_clip: true, from: form.from || 0 } : {},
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
      <div v-for="(rate, i) in form.rates" :key="i" class="rate">
        <input v-model.number="rate.amount" type="number" min="0.01" step="0.01" required aria-label="Сколько платят" />
        <select v-model="rate.currency" aria-label="Валюта"><option value="RUB">₽</option><option value="USD">$</option><option value="USDT">USDT</option></select>
        <span>за</span>
        <select v-model.number="rate.per" aria-label="За сколько просмотров"><option :value="1000">1 000</option><option :value="10000">10 000</option><option :value="100000">100 000</option><option :value="1000000">1 000 000</option></select>
        <select v-model="rate.platform" aria-label="Площадка"><option v-for="(p, key) in conf.platforms" :key="key" :value="key">{{ p.name }}</option></select>
        <button v-if="form.rates.length > 1" type="button" class="btn plain slim" aria-label="Убрать ставку" @click="form.rates.splice(i, 1)"><Icon name="trash" /></button>
      </div>
      <button type="button" class="btn plain slim" @click="add"><Icon name="plus" :size="18" /> Ещё ставка</button>
    </fieldset>

    <div class="many">
      <label class="field"><span>Порог просмотров</span><input v-model.number="form.min_views" type="number" min="0" /></label>
      <label class="field"><span>Ролик от, секунд</span><input v-model.number="form.min_duration" type="number" min="0" /></label>
      <label class="field"><span>Не старше, дней</span><input v-model.number="form.max_age_days" type="number" min="0" /></label>
      <label class="field"><span>Потолок за ролик</span><input v-model.number="form.cap_per_clip" type="number" min="0" /></label>
      <label class="field"><span>Комиссия, %</span><input v-model.number="form.fee" type="number" min="0" max="90" /></label>
    </div>
    <p class="small soft">Ноль значит «нет такого условия».</p>

    <div class="stack">
      <label class="check"><input v-model="form.whole" type="checkbox" /> Баннер нужен весь ролик</label>
      <label v-if="form.whole" class="field short"><span>С какой секунды он обязан появиться</span><input v-model.number="form.from" type="number" min="0" max="10" step="0.5" /></label>
      <label v-if="form.whole" class="check"><input v-model="form.accepted" type="checkbox" /> Знаю про правила YouTube о вшитой рекламе и ставлю баннер на свой риск</label>
    </div>

    <div class="two">
      <label class="field"><span>Подпись на баннере и в описании, с erid, если выдали</span><input v-model="form.label" maxlength="200" /></label>
      <label class="field"><span>Ссылка для описания</span><input v-model="form.link" type="url" placeholder="https://" /></label>
    </div>
    <fieldset v-if="channels.length">
      <legend class="label">Только для этих стримеров, если кампания именная</legend>
      <div class="row"><label v-for="c in channels" :key="c.id" class="check"><input v-model="form.only" type="checkbox" :value="c.id" /> {{ c.name }}</label></div>
    </fieldset>
    <label class="field"><span>Заметка</span><textarea v-model="form.note" rows="2" maxlength="500" /></label>
    <div class="row"><button class="btn main">Сохранить</button><button type="button" class="btn plain" @click="emit('cancel')">Отмена</button></div>
  </form>
</template>

<style scoped>
.form { display: grid; gap: 20px; margin-top: 24px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.many { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 16px; }
.rates { display: grid; gap: 8px; justify-items: start; }
.rate { display: grid; grid-template-columns: 110px 92px auto 130px 170px auto; gap: 8px; align-items: center; }
.short { max-width: 300px; }
.risk { padding: 12px 14px; background: var(--stop-bg); color: var(--stop); }
@media (max-width: 720px) {
  .two { grid-template-columns: 1fr; }
  .rate { grid-template-columns: 1fr 1fr; }
  .rate span { display: none; }
}
</style>

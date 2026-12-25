<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Blade from '../components/Blade.vue'
import { api } from '../api.js'
import { count, date, number, rub, short } from '../format.js'
import { attempt, platformName, store } from '../store.js'

const data = ref(null)
const over = ref(null)
const load = async () => (data.value = (await attempt(() => api.get('/money'))) ?? data.value)
onMounted(load)
watch(() => store.tick, load)

/** Круглая верхняя отметка шкалы: 1, 2, 2,5 или 5 на степень десяти. */
const top = computed(() => {
  const most = Math.max(...data.value.weeks.map((w) => w.rub), 1)
  const base = 10 ** Math.floor(Math.log10(most))
  return [1, 2, 2.5, 5, 10].map((k) => k * base).find((v) => v >= most)
})
const best = computed(() => data.value.weeks.reduce((a, b) => (b.rub > a.rub ? b : a)))
const hours = computed(() => data.value.hours.filter((h) => h.posts >= 3).toSorted((a, b) => b.ratio - a.ratio))
const most = computed(() => Math.max(...hours.value.map((h) => h.ratio), 1))
const rate = (r) => (r.views ? (r.rub / r.views) * 1000 : 0).toLocaleString('ru-RU', { maximumFractionDigits: 1 })
const tables = computed(() => [['По кампаниям', data.value.campaigns], ['По стримерам', data.value.channels]])
</script>

<template>
  <div class="page">
    <template v-if="data?.posts">
      <h1>{{ rub(data.rub) }} заработано</h1>
      <p class="sub">{{ count(data.posts, 'ролик', 'ролика', 'роликов') }}, {{ count(data.views, 'просмотр', 'просмотра', 'просмотров') }}.
        <template v-if="data.waiting">Ещё {{ rub(data.waiting) }} придут, когда ролики доберут до порога.</template></p>
      <p v-if="data.claims.posts" class="sub">{{ rub(data.claims.rub) }} из заработанного не придут без заявки, это {{ count(data.claims.posts, 'ролик', 'ролика', 'роликов') }}. <a href="#release">Подать</a></p>
      <p v-if="store.state?.demo" class="small soft">Это демо: цифры выдуманы.</p>

      <div class="cols">
        <figure class="weeks">
          <h2>По неделям выхода</h2>
          <div class="chart">
            <!-- Невидимая копия верхней отметки: слева остаётся ровно столько места, сколько ей нужно. -->
            <span class="gutter small tab">{{ rub(top) }}</span>
            <div class="plot" @pointerleave="over = null">
              <span v-for="k in [1, 0.5, 0]" :key="k" class="tick small tab" :style="{ bottom: `${k * 100}%` }">{{ k ? rub(top * k) : '0' }}</span>
              <button v-for="w in data.weeks" :key="w.at" class="col" :aria-label="`Неделя с ${date(w.at)}: ${rub(w.rub)}`" @pointerenter="over = w" @focus="over = w" @blur="over = null">
                <span class="val small tab" v-if="w === best || w === over">{{ rub(w.rub) }}</span>
                <i :style="{ height: `${(w.rub / top) * 100}%` }" :class="{ on: w === over }" />
                <span class="day small">{{ date(w.at) }}</span>
              </button>
            </div>
          </div>
        </figure>

        <section v-if="data.near.length" class="near">
          <h2>Скоро дойдут до порога</h2>
          <ul>
            <li v-for="p in data.near.slice(0, 4)" :key="p.id">
              <p>{{ p.title }} <span class="small soft">{{ platformName(p.platform) }}</span></p>
              <p class="row small"><Blade :value="p.views / (p.views + p.left)" :parts="10" label="Путь до порога" /> ещё {{ number(p.left) }}, и будет {{ rub(p.rub) }}</p>
            </li>
          </ul>
          <p class="small soft">Ниже порога не платят ничего. Подтолкни их: ответь в комментариях, выложи продолжение.</p>
        </section>
      </div>

      <div class="cols">
        <section v-for="[name, rows] in tables" :key="name">
          <h2>{{ name }}</h2>
          <table>
            <thead><tr><th><span class="sr">Название</span></th><th class="right">Просмотры</th><th class="right">₽ за 1000</th><th class="right">Заработано</th></tr></thead>
            <tbody><tr v-for="r in rows" :key="r.name">
              <td>{{ r.name }}<br /><span class="small soft">{{ count(r.posts, 'ролик', 'ролика', 'роликов') }}</span></td>
              <td class="right tab">{{ short(r.views) }}</td><td class="right tab">{{ rate(r) }}</td>
              <td class="right tab"><b>{{ rub(r.rub) }}</b><template v-if="r.waiting"><br /><span class="small soft">ждёт {{ rub(r.waiting) }}</span></template></td>
            </tr></tbody>
          </table>
        </section>
      </div>

      <section v-if="hours.length" class="hours">
        <h2>В какие часы заходит</h2>
        <p class="soft">Просмотры ролика против твоего среднего на той же площадке. Единица значит «как обычно».</p>
        <ul>
          <li v-for="h in hours" :key="h.hour"><span class="num">{{ h.hour }}:00</span>
            <span class="track"><i :style="{ width: `${(h.ratio / most) * 100}%` }" /><em :style="{ left: `${(1 / most) * 100}%` }" /></span>
            <span class="tab">×{{ h.ratio.toFixed(2).replace('.', ',') }} <span class="small soft">{{ count(h.posts, 'ролик', 'ролика', 'роликов') }}</span></span></li>
        </ul>
      </section>
    </template>
    <div v-else-if="data" class="empty">
      <h1>Денег пока нет</h1>
      <p>Они появятся, когда выйдет первый ролик с кампанией. Впиши в «Выпуске» его просмотры, и сайт посчитает выплату по условиям.</p>
      <p class="row"><a class="btn main" href="#tape">На ленту</a><a class="btn" href="#banners">Выбрать кампанию</a></p>
    </div>
  </div>
</template>

<style scoped>
.sub { margin-top: 12px; font-size: 1.125rem; }
.cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 40px 64px; margin-top: 44px; align-items: start; }
.chart { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px; margin: 34px 0; }
.gutter { visibility: hidden; white-space: nowrap; }
.plot { container-type: inline-size; position: relative; display: flex; justify-content: space-around; height: 190px; background: var(--paper);
  background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(var(--grid-2) 1px, transparent 1px); background-size: 100% 50%, 100% 10%; border-bottom: 2px solid var(--ink); }
.tick { position: absolute; right: calc(100% + 8px); transform: translateY(50%); color: var(--ink-2); white-space: nowrap; }
.col { position: relative; flex: 1; min-width: 0; border: 0; padding: 0; background: none; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; cursor: default; }
.col i { width: 22px; background: var(--series); border-radius: 4px 4px 0 0; }
.col i.on { background: var(--ink); }
.val { white-space: nowrap; font-weight: 600; line-height: 1.5; }
.day { position: absolute; top: 100%; margin-top: 6px; color: var(--ink-2); white-space: nowrap; }
.near ul { margin: 14px 0; }
.near li { padding: 12px 0; border-bottom: 1px solid var(--line); display: grid; gap: 6px; }
section > table { margin-top: 8px; }
td.right { white-space: nowrap; }
.hours { margin-top: 48px; max-width: 620px; }
.hours ul { margin-top: 14px; display: grid; gap: 10px; }
.hours li { display: grid; grid-template-columns: 58px minmax(0, 1fr) 130px; gap: 14px; align-items: center; }
.hours .num { font-size: 1.4rem; }
.track { position: relative; height: 18px; }
.track i { display: block; height: 100%; background: var(--series); border-radius: 0 4px 4px 0; }
.track em { position: absolute; top: -4px; bottom: -4px; width: 2px; background: var(--ink); }
@media (max-width: 560px) {
  .hours li { grid-template-columns: 48px minmax(0, 1fr) 108px; }
}
/* Даты прореживаются по ширине графика: в две колонки он на большом экране уже, чем на планшете. */
@container (min-width: 251px) and (max-width: 520px) { .col:nth-of-type(even) .day { display: none; } }
@container (max-width: 250px) { .col:not(:nth-of-type(3n + 1)) .day { display: none; } }
</style>

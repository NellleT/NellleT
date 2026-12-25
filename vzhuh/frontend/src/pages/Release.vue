<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Blade from '../components/Blade.vue'
import Icon from '../components/Icon.vue'
import { api, media, page } from '../api.js'
import { count, date, dayKey, dayName, money, number, timeIn } from '../format.js'
import { attempt, platformName, poll, store, toast } from '../store.js'

const posts = ref(null)
const moving = ref(null)
const many = ref(12)
const links = ref({})
const zone = computed(() => store.settings.values.audience_tz)
const mine = Intl.DateTimeFormat().resolvedOptions().timeZone
/** Своё время показываем, только если оно правда другое. */
const apart = computed(() => timeIn(Date.now() / 1000, zone.value) !== timeIn(Date.now() / 1000, mine))
const city = computed(() => ({ 'Europe/Moscow': 'московское' })[zone.value] ?? zone.value.split('/').at(-1).replaceAll('_', ' '))

const drafts = computed(() => posts.value.filter((p) => p.status === 'draft'))
const failed = computed(() => posts.value.filter((p) => p.status === 'failed'))
const live = computed(() => posts.value.filter((p) => p.status === 'live').toSorted((a, b) => b.at - a.at))
/** Порог набран, заявка не подана: эти деньги сами не придут. Ближний срок сверху. */
const unclaimed = computed(() => live.value.filter((p) => p.claim?.due).toSorted((a, b) => (a.claim.by ?? Infinity) - (b.claim.by ?? Infinity)))
function until(by) {
  const days = Math.ceil((by - Date.now() / 1000) / 86400)
  if (days < 1) return 'срок вышел, но спросить стоит'
  return `до ${date(by)}, ${days === 1 ? 'последний день' : `ещё ${count(days, 'день', 'дня', 'дней')}`}`
}
const hot = (p) => p.claim.by && p.claim.by - Date.now() / 1000 < 3 * 86400
const days = computed(() => {
  const out = new Map()
  for (const p of posts.value.filter((x) => ['planned', 'sending'].includes(x.status))) {
    const key = dayKey(p.at, zone.value)
    if (!out.has(key)) out.set(key, { name: dayName(p.at, zone.value), rows: [] })
    out.get(key).rows.push(p)
  }
  return [...out.values()]
})
const job = (p) => store.state?.jobs.find((j) => (j.kind === 'publish' && j.payload.post_id === p.id)
  || (j.kind === 'build' && j.payload.moment_id === p.moment_id && j.payload.platform === p.platform))

const load = async () => (posts.value = (await attempt(() => api.get('/posts'))) ?? posts.value ?? [])
async function edit(p, patch, done) {
  if (!(await attempt(() => api.patch(`/posts/${p.id}`, patch), done))) return
  await load()
  poll()
}
async function now(p) {
  if (await attempt(() => api.post(`/posts/${p.id}/now`), 'Собираю и отправляю')) poll()
}
async function drop(p) {
  if (await attempt(() => api.drop(`/posts/${p.id}`), 'Убрал из выпуска. Ролик остался на ленте')) { load(); poll() }
}
async function copy(p) {
  try { await navigator.clipboard.writeText(p.text); toast('Подпись скопирована') } catch { toast('Браузер не дал скопировать: выдели текст руками', true) }
}
function move(p, event) {
  const at = new Date(event.target.value).getTime() / 1000
  if (!at) return
  moving.value = null
  edit(p, { at }, 'Время поменял')
}
/** Значение для поля даты и времени, по часам этого компьютера. */
const local = (ts) => new Date(ts * 1000).toLocaleString('sv-SE').slice(0, 16).replace(' ', 'T')
const earned = (p) => {
  const pay = p.payout
  if (!pay || pay.state === 'none') return 'без оплаты'
  if (pay.state === 'late') return 'не успел к сроку'
  if (pay.state === 'below') return `ещё ${number(pay.left)} до порога`
  return money(pay.amount, pay.currency) + (pay.state === 'capped' ? ', потолок' : '')
}
onMounted(load)
watch(() => store.tick, load)
</script>

<template>
  <div class="page">
    <h1>Выпуск</h1>
    <template v-if="posts">
      <section v-if="failed.length" class="part">
        <h2>Не вышло</h2>
        <ul>
          <li v-for="p in failed" :key="p.id" class="item">
            <img v-if="p.frame" :src="media.frame(p.moment_id)" alt="" loading="lazy" /><span v-else class="blank" />
            <div class="what"><p class="name"><a :href="`#cut-${p.moment_id}`">{{ p.title }}</a></p><p class="small soft">{{ platformName(p.platform) }}, {{ p.channel }}</p><p class="bad">{{ p.error }}</p></div>
            <div class="do"><button class="btn slim" @click="now(p)"><Icon name="again" :size="18" /> Ещё раз</button><button class="btn plain slim" @click="drop(p)">Убрать</button></div>
          </li>
        </ul>
      </section>

      <section v-if="unclaimed.length" class="part">
        <h2>Подай заявку: {{ unclaimed.length }}</h2>
        <p class="soft">Эти ролики набрали своё, но без заявки за них не заплатят.</p>
        <ul>
          <li v-for="p in unclaimed" :key="p.id" class="item claim">
            <p class="num sum">{{ money(p.payout.amount, p.payout.currency) }}</p>
            <div class="what">
              <p class="name"><a v-if="p.url" :href="p.url" target="_blank" rel="noopener">{{ p.title }}</a><template v-else>{{ p.title }}</template></p>
              <p class="small soft">{{ platformName(p.platform) }}, {{ count(p.views, 'просмотр', 'просмотра', 'просмотров') }}, {{ p.campaign }}</p>
              <p v-if="p.claim.by" class="small" :class="{ bad: hot(p) }">Подать {{ until(p.claim.by) }}</p>
            </div>
            <div class="do">
              <a v-if="p.claim.url" class="btn slim" :href="p.claim.url" target="_blank" rel="noopener">Открыть форму</a>
              <button class="btn plain slim" @click="edit(p, { claimed: true }, 'Записал: заявка подана')"><Icon name="check" :size="18" /> Подал</button>
            </div>
          </li>
        </ul>
      </section>

      <section v-if="drafts.length" class="part">
        <h2>Осталось выложить: {{ drafts.length }}</h2>
        <p class="soft">Скачай ролик, вставь подпись и включи в приложении отметку о рекламе. Потом нажми «Выложил», чтобы пошёл счёт денег.</p>
        <ul>
          <li v-for="p in drafts" :key="p.id" class="item">
            <img v-if="p.frame" :src="media.frame(p.moment_id)" alt="" loading="lazy" /><span v-else class="blank" />
            <div class="what">
              <p class="name"><a :href="`#cut-${p.moment_id}`">{{ p.title }}</a></p>
              <p class="small soft">{{ platformName(p.platform) }}, {{ p.channel }}<template v-if="p.route !== 'manual' && p.error">. {{ p.error }}</template></p>
              <form class="sent" @submit.prevent="edit(p, { live: true, ...(links[p.id] && { url: links[p.id].trim() }) }, 'Записал. Просмотры впиши, когда наберутся')">
                <input v-model="links[p.id]" type="url" placeholder="Ссылка на ролик, можно без неё" aria-label="Ссылка на вышедший ролик" />
                <button class="btn main">Выложил</button>
              </form>
            </div>
            <div class="do">
              <a v-if="page" class="btn slim" :href="`#cut-${p.moment_id}`"><Icon name="play" :size="18" /> Ролик</a>
              <a v-else-if="p.render" class="btn slim" :href="media.clip(p.render, true)" download><Icon name="save" :size="18" /> Ролик</a>
              <button class="btn slim" @click="copy(p)"><Icon name="copy" :size="18" /> Подпись</button>
              <button class="btn plain slim" @click="drop(p)">Убрать</button>
            </div>
          </li>
        </ul>
      </section>

      <section class="part">
        <h2 v-if="days.length">По расписанию</h2>
        <p v-if="days.length" class="soft">Время {{ city }}{{ apart ? ', рядом твоё' : '' }}. Часы выхода меняются в <a href="#setup">настройках</a>.</p>
        <div v-for="d in days" :key="d.name" class="day">
          <h3>{{ d.name }}</h3>
          <ul>
            <li v-for="p in d.rows" :key="p.id" class="item timed">
              <p class="time"><span class="num">{{ timeIn(p.at, zone) }}</span><span v-if="apart" class="small soft">у тебя {{ timeIn(p.at) }}</span></p>
              <img v-if="p.frame" :src="media.frame(p.moment_id)" alt="" loading="lazy" /><span v-else class="blank" />
              <div class="what">
                <p class="name"><a :href="`#cut-${p.moment_id}`">{{ p.title }}</a></p>
                <p class="small soft">{{ platformName(p.platform) }}, {{ p.channel }}{{ p.campaign ? `, кампания «${p.campaign}»` : '' }}</p>
                <p v-if="job(p)" class="small row"><Blade :value="job(p).progress" label="Ход работы" /> {{ job(p).note || 'в очереди' }}</p>
                <label v-if="moving === p.id" class="field when"><span>Новое время по твоим часам</span><input type="datetime-local" :value="local(p.at)" @change="move(p, $event)" /></label>
              </div>
              <div class="do">
                <select :value="p.route" class="route" aria-label="Как выложить" @change="edit(p, { route: $event.target.value })">
                  <option v-for="r in store.settings.routes[p.platform]" :key="r" :value="r">{{ store.settings.route_names[r] }}</option>
                </select>
                <button class="btn slim" :aria-expanded="moving === p.id" @click="moving = moving === p.id ? null : p.id">Перенести</button>
                <button class="btn plain slim" @click="now(p)">Сейчас</button>
                <button class="btn plain slim" @click="drop(p)">Убрать</button>
              </div>
            </li>
          </ul>
        </div>
        <div v-if="!days.length" class="empty">
          <h2>Расписание пустое</h2>
          <p>Отбери моменты на ленте: каждый встанет на ближайшее свободное время.</p>
          <p><a class="btn main" href="#tape">На ленту</a></p>
        </div>
      </section>

      <section v-if="live.length" class="part">
        <h2>Вышло: {{ count(live.length, 'ролик', 'ролика', 'роликов') }}</h2>
        <p class="soft">{{ store.settings.connections.youtube_data ? 'Просмотры YouTube обновляются сами, если есть ссылка. TikTok впиши руками.' : 'Впиши просмотры, и сайт посчитает деньги по условиям кампании.' }}</p>
        <table>
          <thead><tr><th>Ролик</th><th class="wide">Вышел</th><th>Просмотры</th><th class="right">Заработал</th></tr></thead>
          <tbody>
            <tr v-for="p in live.slice(0, many)" :key="p.id">
              <td><a v-if="p.url" :href="p.url" target="_blank" rel="noopener">{{ p.title }}</a><template v-else>{{ p.title }}</template><br /><span class="small soft">{{ platformName(p.platform) }}, {{ p.channel }}</span></td>
              <td class="wide small tab">{{ date(p.at) }}</td>
              <td><input class="views tab" type="number" min="0" inputmode="numeric" :value="p.views" :aria-label="`Просмотры: ${p.title}`" @change="edit(p, { views: Number($event.target.value) || 0 })" /></td>
              <td class="right tab" :class="{ soft: ['below', 'late'].includes(p.payout?.state) }">{{ earned(p) }}<template v-if="p.claim?.done"><br /><span class="small soft">заявка подана</span></template></td>
            </tr>
          </tbody>
        </table>
        <button v-if="live.length > many" class="btn" @click="many += 30">Показать ещё {{ Math.min(live.length - many, 30) }}</button>
      </section>
    </template>
  </div>
</template>

<style scoped>
.part { margin-top: 40px; }
.part > * + * { margin-top: 10px; }
.day { margin-top: 26px; }
.day h3 { text-transform: none; }
.day h3::first-letter { text-transform: uppercase; }
.item { display: grid; grid-template-columns: 112px minmax(0, 1fr) auto; gap: 8px 20px; align-items: start; padding: 16px 0; border-bottom: 1px solid var(--line); }
.timed { grid-template-columns: 78px 112px minmax(0, 1fr) auto; }
.item img, .blank { width: 112px; aspect-ratio: 16 / 9; object-fit: cover; background: var(--line); }
.claim { grid-template-columns: 112px minmax(0, 1fr) auto; }
.sum { font-size: 1.6rem; white-space: nowrap; }
.time .num { font-size: 1.9rem; display: block; }
.time .small { display: block; margin-top: 4px; }
.what { display: grid; gap: 4px; justify-items: start; }
.name { font-weight: 600; line-height: 1.35; }
.name a { text-decoration: none; }
.name a:hover { text-decoration: underline; }
.do { display: flex; gap: 6px; justify-content: flex-end; }
.do .route { width: 196px; min-height: 36px; padding: 4px 8px; font-size: 0.9375rem; }
.sent { display: flex; gap: 8px; width: 100%; max-width: 460px; margin-top: 6px; }
.when { margin-top: 8px; }
.bad { color: var(--stop); }
.views { width: 8rem !important; min-height: 38px !important; }
td { line-height: 1.35; }

@media (max-width: 860px) {
  .item { grid-template-columns: 84px minmax(0, 1fr); }
  .item img, .blank { width: 84px; }
  .timed { grid-template-columns: 84px minmax(0, 1fr); }
  .timed .time { grid-row: 1; }
  .timed .what { grid-column: 2; grid-row: 1 / span 2; }
  .do { grid-column: 1 / -1; justify-content: flex-start; flex-wrap: wrap; }
  .sent { flex-wrap: wrap; }
  .wide { display: none; }
  .views { width: 6.2rem !important; }
}
</style>

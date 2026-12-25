<script setup>
import { computed, onMounted, ref } from 'vue'
import Icon from '../components/Icon.vue'
import { api } from '../api.js'
import { date } from '../format.js'
import { attempt, loadSettings, platformName, store, toast } from '../store.js'

const values = computed(() => store.settings.values)
const ready = computed(() => store.settings.connections)
const slot = ref('')
const origin = location.origin

async function save(patch) {
  const fresh = await attempt(() => api.patch('/settings', patch), 'Сохранил')
  if (fresh) store.settings.values = fresh
}
const levels = [
  ['Показывать', 'Сайт находит моменты и ждёт. Решаешь и собираешь сам.'],
  ['Собирать и спрашивать', 'Лучшие моменты сразу собраны в ролики. В выпуск ставишь ты: на ленте или кнопкой в Telegram.'],
  ['Выпускать самому', 'Ролик без единого замечания встаёт в расписание и выходит. Всё спорное по-прежнему ждёт тебя.'],
]
function addSlot() {
  if (slot.value) save({ slots: [...values.value.slots, slot.value] })
  slot.value = ''
}
/* ---------- разгон нового аккаунта: темп тот же, что в planner.py ---------- */
const today = () => new Date().toLocaleDateString('sv-SE')
const warm = (key, on) => save({ fresh: { ...values.value.fresh, [key]: on ? today() : null } })
function pace(since) {
  const age = Math.round((Date.parse(today()) - Date.parse(since)) / 864e5)
  const last = (days) => date(Date.parse(since) / 1000 + days * 86400)
  if (age < 7) return `Один ролик в день до ${last(7)}, потом неделю по два`
  return age < 14 ? `Два ролика в день до ${last(14)}, дальше обычный темп` : 'Разгон закончен, темп обычный'
}
const platforms = (key, on) => save({ platforms: on ? [...values.value.platforms, key] : values.value.platforms.filter((p) => p !== key) })

const links = computed(() => [
  { key: 'twitch', name: 'Twitch', on: ready.value.twitch, gives: 'Радар русскоязычных эфиров и клипы зрителей.',
    steps: ['Создай приложение на dev.twitch.tv/console/apps', 'Впиши в файл .env: TWITCH_CLIENT_ID и TWITCH_CLIENT_SECRET'] },
  { key: 'twitch_chat', name: 'Чат записей Twitch', on: ready.value.twitch_chat, gives: 'Моменты ищутся по чату. Без него в записях Twitch остаются только громкость и клипы зрителей.',
    steps: ['Скачай TwitchDownloaderCLI со страницы github.com/lay295/TwitchDownloader/releases', 'Положи рядом с ffmpeg или впиши полный путь в .env: TWITCH_DOWNLOADER', 'У каналов, за которыми сайт следит, чат эфира он пишет сам'] },
  { key: 'youtube_data', name: 'YouTube, чтение', on: ready.value.youtube_data, gives: 'Эфиры YouTube на радаре и просмотры твоих роликов.',
    steps: ['В console.cloud.google.com включи YouTube Data API v3 и создай ключ', 'Впиши в .env: YOUTUBE_API_KEY'] },
  { key: 'youtube', name: 'YouTube, публикация', on: ready.value.youtube_upload, signed: ready.value.youtube_signed, account: 'youtube', gives: 'Ролики сами уходят в Shorts с отметкой о рекламе.',
    steps: ['Там же создай OAuth-клиент типа «Веб-приложение»', `Адрес возврата: ${origin}/oauth/youtube/callback`, 'Впиши в .env: GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET'] },
  { key: 'tiktok', name: 'TikTok, черновики', on: ready.value.tiktok, signed: ready.value.tiktok_signed, account: 'tiktok', gives: 'Ролик приходит во входящие приложения TikTok. Подпись вставляешь и публикуешь сам: полный автопостинг TikTok таким программам не разрешает.',
    steps: ['Создай приложение на developers.tiktok.com с Login Kit и Content Posting API', `Адрес возврата: ${origin}/oauth/tiktok/callback`, 'Впиши в .env: TIKTOK_CLIENT_KEY и TIKTOK_CLIENT_SECRET'] },
  { key: 'uploadpost', name: 'Upload-Post', on: ready.value.uploadpost, gives: 'Публикует в TikTok и Shorts полностью сам, через сторонний сервис.',
    steps: ['Заведи профиль на upload-post.com и подключи там аккаунты', 'Впиши в .env: UPLOADPOST_API_KEY и UPLOADPOST_USER'] },
  { key: 'telegram', name: 'Telegram', on: ready.value.telegram, gives: 'Готовые ролики приходят в чат с кнопками «В выпуск» и «Выкинуть».',
    steps: ['Создай бота у @BotFather и напиши ему первым', 'Впиши в .env: TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID'] },
  { key: 'claude', name: 'Claude', on: ready.value.claude, gives: 'Названия, крючки и хештеги придумывает модель. Без неё работают шаблоны.',
    steps: ['Поставь дополнение: pip install -e ".[claude]"', 'Впиши в .env: ANTHROPIC_API_KEY и VZHUH_CLAUDE_MODEL'] },
  { key: 'speech', name: 'Распознавание речи', on: ready.value.speech, gives: 'Субтитры и запикивание мата. Работает на этом компьютере, без интернета.',
    steps: ['Поставь дополнение: pip install -e ".[speech]"', 'При первом ролике модель скачается сама'] },
])
async function signOut(name) {
  if (await attempt(() => api.drop(`/accounts/${name}`), 'Вышел из аккаунта')) loadSettings()
}
onMounted(() => {
  if (store.route.id === 'ok') toast('Аккаунт подключён')
  if (store.route.id === 'denied') toast('Площадка не пустила: доступ не выдан', true)
})
</script>

<template>
  <div class="page set">
    <h1>Настройки</h1>

    <section>
      <h2>Автопилот</h2>
      <fieldset class="levels">
        <legend class="sr">Сколько доверить сайту</legend>
        <label v-for="([name, text], i) in levels" :key="i" :class="{ on: values.autopilot === i }">
          <input type="radio" name="autopilot" :checked="values.autopilot === i" @change="save({ autopilot: i })" />
          <span><b>{{ name }}</b><br /><span class="small">{{ text }}</span></span>
        </label>
      </fieldset>
      <div v-if="values.autopilot" class="pair">
        <label class="field"><span>Брать моменты с оценкой от</span><input type="number" min="0" max="100" :value="values.score_from" @change="save({ score_from: Number($event.target.value) })" /></label>
        <label class="field"><span>Не больше роликов с одного эфира</span><input type="number" min="1" max="20" :value="values.per_stream" @change="save({ per_stream: Number($event.target.value) })" /></label>
      </div>
      <p class="small soft">Автопилот трогает только стримеров с отметкой «Разрешил» или «Сам платит», а казино и кейсы не берёт никогда.</p>
    </section>

    <section>
      <h2>Куда и когда</h2>
      <div v-for="(p, key) in store.settings.platforms" :key="key" class="route">
        <label class="check"><input type="checkbox" :checked="values.platforms.includes(key)" @change="platforms(key, $event.target.checked)" /> <b>{{ p.name }}</b></label>
        <label class="field"><span class="sr">Как выкладывать в {{ p.name }}</span>
          <select :value="values.routes[key]" @change="save({ routes: { ...values.routes, [key]: $event.target.value } })">
            <option v-for="r in store.settings.routes[key]" :key="r" :value="r">{{ store.settings.route_names[r] }}</option>
          </select></label>
        <div v-if="values.platforms.includes(key)" class="warm">
          <label class="check"><input type="checkbox" :checked="!!values.fresh[key]" @change="warm(key, $event.target.checked)" /> Аккаунт новый, разгонять постепенно</label>
          <p v-if="values.fresh[key]" class="small soft">{{ pace(values.fresh[key]) }}.</p>
        </div>
      </div>
      <div class="field">
        <span id="slots">Часы выхода по времени зрителей</span>
        <ul class="slots" aria-labelledby="slots">
          <li v-for="s in values.slots" :key="s"><span class="num">{{ s }}</span><button :aria-label="`Убрать ${s}`" @click="save({ slots: values.slots.filter((x) => x !== s) })"><Icon name="stop" :size="16" /></button></li>
          <li class="add"><input v-model="slot" type="time" aria-label="Новое время" /><button class="btn slim" :disabled="!slot" @click="addSlot">Добавить</button></li>
        </ul>
      </div>
      <div class="pair">
        <label class="field"><span>Часовой пояс зрителей</span>
          <select :value="values.audience_tz" @change="save({ audience_tz: $event.target.value })">
            <option v-for="[tz, name] in [['Europe/Moscow', 'Москва'], ['Europe/Minsk', 'Минск'], ['Asia/Almaty', 'Алматы'], ['Asia/Yekaterinburg', 'Екатеринбург'], ['Asia/Novosibirsk', 'Новосибирск'], ['Europe/Berlin', 'Берлин']]" :key="tz" :value="tz">{{ name }}</option>
          </select></label>
        <label class="field"><span>Рублей за доллар<template v-if="values.usd_rub_at">, курс на {{ values.usd_rub_at.split('-').reverse().join('.') }}</template></span>
          <input type="number" min="1" step="0.01" :value="values.usd_rub" @change="save({ usd_rub: Number($event.target.value), usd_rub_at: new Date().toLocaleDateString('sv-SE') })" /></label>
      </div>
      <div class="row">
        <label class="check"><input type="checkbox" :checked="values.subtitles" @change="save({ subtitles: $event.target.checked })" /> Субтитры в новых роликах</label>
        <label class="check"><input type="checkbox" :checked="values.beep" @change="save({ beep: $event.target.checked })" /> Запикивать мат</label>
      </div>
    </section>

    <section>
      <h2>Подключения</h2>
      <p class="soft">Ничего из этого не обязательно: файл с диска режется и без ключей. Ключи лежат только на твоём компьютере, в файле .env рядом с программой. После правки перезапусти её.</p>
      <ul class="links">
        <li v-for="l in links" :key="l.key">
          <div class="state" :class="{ on: l.account ? l.signed : l.on }"><Icon :name="(l.account ? l.signed : l.on) ? 'check' : 'plus'" /><span class="sr">{{ (l.account ? l.signed : l.on) ? 'Подключено' : 'Не подключено' }}</span></div>
          <div class="stack">
            <h3>{{ l.name }}</h3>
            <p>{{ l.gives }}</p>
            <details v-if="!l.on"><summary>Как подключить</summary><ol><li v-for="s in l.steps" :key="s">{{ s }}</li></ol></details>
            <p v-else-if="l.account && !l.signed"><a class="btn main" :href="`/oauth/${l.account}/start`">Войти в {{ platformName(l.account) }}</a></p>
            <p v-else-if="l.account"><button class="btn slim" @click="signOut(l.account)">Выйти из аккаунта</button></p>
          </div>
        </li>
      </ul>
    </section>

    <section v-if="store.state?.broken.length">
      <h2>Что сломалось недавно</h2>
      <ul class="broken"><li v-for="b in store.state.broken" :key="b.id"><b>{{ b.name }}.</b> {{ b.error }}</li></ul>
    </section>
    <p class="small soft">Вжух {{ store.state?.version }}<template v-if="store.state?.demo">, демо: стримеры, магазин и цифры выдуманы</template></p>
  </div>
</template>

<style scoped>
.set { max-width: 880px; }
section { margin-top: 44px; display: grid; gap: 16px; }
.levels { display: grid; gap: 2px; }
.levels label { display: flex; gap: 14px; padding: 14px 16px; background: var(--paper); cursor: pointer; line-height: 1.4; }
.levels label.on { background: var(--blade); color: #14211f; }
.levels input { margin-top: 2px; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.route { display: grid; grid-template-columns: 200px minmax(0, 1fr); gap: 16px; align-items: center; }
.warm { grid-column: 2; margin-top: -8px; }
.warm p { padding-left: 30px; }
.slots { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.slots li { display: flex; align-items: center; background: var(--paper); padding-left: 14px; }
.slots .num { font-size: 1.35rem; }
.slots li:not(.add) button { width: 40px; height: 44px; display: grid; place-content: center; border: 0; background: none; color: var(--ink-2); }
.slots .add { gap: 6px; padding: 0; background: none; }
.slots .add .btn { min-height: 44px; }
.slots input { width: 8rem; }
.links > li { display: grid; grid-template-columns: 34px minmax(0, 1fr); gap: 12px; padding: 18px 0; border-top: 1px solid var(--line); }
.state { width: 30px; height: 30px; display: grid; place-content: center; color: var(--ink-2); }
.state.on { background: var(--ok-bg); color: var(--ok); }
.stack > * + * { margin-top: 6px; }
summary { cursor: pointer; min-height: 32px; text-decoration: underline; text-underline-offset: 0.2em; }
details ol { list-style: decimal; padding-left: 22px; margin-top: 4px; overflow-wrap: anywhere; }
.broken li { padding: 8px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
@media (max-width: 560px) {
  .pair, .route { grid-template-columns: 1fr; gap: 10px; }
  .warm { grid-column: 1; margin: 0; }
}
</style>

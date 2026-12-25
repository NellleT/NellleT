<script setup>
import { computed, onMounted, ref } from 'vue'
import Blade from './components/Blade.vue'
import Icon from './components/Icon.vue'
import Logo from './components/Logo.vue'
import { api, page } from './api.js'
import Banners from './pages/Banners.vue'
import Cut from './pages/Cut.vue'
import Money from './pages/Money.vue'
import Radar from './pages/Radar.vue'
import Release from './pages/Release.vue'
import Settings from './pages/Settings.vue'
import Tape from './pages/Tape.vue'
import { plural } from './format.js'
import { close, start, store } from './store.js'

const pages = { tape: Tape, cut: Cut, radar: Radar, release: Release, banners: Banners, money: Money, setup: Settings }
const nav = computed(() => [
  ['tape', 'Лента', store.state?.fresh],
  ['radar', 'Радар'],
  ['release', 'Выпуск', store.state?.drafts],
  ['banners', 'Баннеры'],
  ['money', 'Деньги'],
])
const here = computed(() => (store.route.name === 'cut' ? 'tape' : store.route.name))
const jobs = computed(() => store.state?.jobs ?? [])
const running = computed(() => jobs.value.find((j) => j.status === 'running'))
const rest = computed(() => jobs.value.length - 1)

const password = ref('')
const denied = ref('')
async function enter() {
  denied.value = ''
  try {
    await api.post('/login', { password: password.value })
    password.value = ''
    await start()
  } catch (error) { denied.value = error.message }
}
onMounted(start)
</script>

<template>
  <main v-if="store.locked" class="lock">
    <Logo />
    <form @submit.prevent="enter">
      <label class="field"><span>Пароль</span>
        <input v-model="password" type="password" autocomplete="current-password" required :aria-invalid="!!denied" aria-describedby="denied" /></label>
      <button class="btn main">Войти</button>
      <p id="denied" role="alert" class="bad">{{ denied }}</p>
    </form>
  </main>
  <template v-else>
    <a class="skip" href="#content" @click.prevent="$refs.content.focus()">К содержанию</a>
    <header>
      <a href="#tape" class="home" aria-label="Вжух, на главную"><Logo /></a>
      <nav aria-label="Разделы">
        <a v-for="[key, name, n] in nav" :key="key" :href="`#${key}`" :aria-current="here === key ? 'page' : undefined">
          {{ name }}<span v-if="n" class="n">{{ n }}<span class="sr"> {{ plural(n, 'ждёт', 'ждут', 'ждут') }} решения</span></span>
        </a>
      </nav>
      <div class="right">
        <p v-if="store.offline" class="bad small" role="status">Сервер не отвечает</p>
        <p v-else-if="running" class="work small">
          <span class="what">{{ running.name }}<template v-if="rest > 0">, ещё {{ rest }}</template></span>
          <Blade :value="running.progress" :label="running.note || running.name" :parts="6" />
        </p>
        <a href="#setup" class="gear" :aria-current="here === 'setup' ? 'page' : undefined"><Icon name="gear" :size="22" /><span>Настройки</span></a>
      </div>
    </header>
    <main id="content" ref="content" tabindex="-1">
      <component :is="pages[store.route.name]" v-if="store.settings" :key="store.route.name + (store.route.id ?? '')" />
      <p v-else-if="store.offline" class="page">Сервер не отвечает. Запусти его командой <code>python -m vzhuh</code> и обнови страницу.</p>
    </main>
    <footer v-if="page" class="small">Витрина: стримеры, магазин и цифры выдуманы, картинки нарисованы программой. Новые эфиры, сборка и публикация работают в самом Вжухе на компьютере.</footer>
  </template>
  <div class="toasts" aria-live="polite">
    <div v-for="t in store.toasts" :key="t.id" :class="['toast', { failed: t.bad }]" :role="t.bad ? 'alert' : undefined">
      <Icon :name="t.bad ? 'warn' : 'check'" /><p>{{ t.text }}</p>
      <button aria-label="Закрыть" @click="close(t.id)"><Icon name="stop" :size="18" /></button>
    </div>
  </div>
</template>

<style scoped>
header { display: flex; align-items: center; gap: 28px; min-height: 68px; padding: env(safe-area-inset-top) 24px 0; max-width: 1240px; margin: 0 auto; }
.home { text-decoration: none; }
nav { display: flex; gap: 4px; }
nav a { position: relative; display: inline-flex; align-items: center; gap: 7px; min-height: 44px; padding: 0 14px;
  text-decoration: none; font-weight: 500; color: var(--ink-2); }
nav a:hover { color: var(--ink); }
nav a[aria-current] { color: #14211f; background: var(--blade); font-weight: 600; clip-path: polygon(8px 0, 100% 0, calc(100% - 8px) 100%, 0 100%); }
.n { font: 800 1.15rem/1 var(--display); color: var(--ink); }
nav a[aria-current] .n { color: #14211f; }
.right { flex: 1; min-width: 0; display: flex; align-items: center; justify-content: flex-end; gap: 20px; }
.work { display: flex; align-items: center; gap: 10px; min-width: 0; color: var(--ink-2); }
.work > :last-child { flex: none; }
.what { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gear { flex: none; display: inline-flex; align-items: center; gap: 8px; min-height: 44px; min-width: 44px; justify-content: center; color: var(--ink-2); text-decoration: none; font-weight: 500; }
.gear:hover, .gear[aria-current] { color: var(--ink); }
.gear[aria-current] span { text-decoration: underline; text-decoration-thickness: 3px; text-decoration-color: var(--blade); text-underline-offset: 6px; }
#content { outline: none; overflow-x: clip; }
footer { max-width: 1240px; margin: 0 auto; padding: 0 24px 40px; color: var(--ink-2); }
.skip { position: absolute; left: 16px; top: -60px; z-index: 20; background: var(--blade); color: #14211f; padding: 12px 16px; }
.skip:focus { top: 12px; }
.bad { color: var(--stop); }
.lock { min-height: 100vh; display: grid; place-content: center; gap: 28px; padding: 24px; }
.lock form { display: grid; gap: 14px; width: min(320px, 86vw); }

.toasts { position: fixed; right: 20px; bottom: 20px; z-index: 30; display: grid; gap: 8px; width: min(420px, calc(100vw - 32px)); }
.toast { display: flex; gap: 10px; align-items: flex-start; padding: 12px 6px 12px 14px; background: var(--ink); color: var(--desk); }
.toast p { flex: 1; padding-top: 1px; }
.toast > svg { flex: none; margin-top: 3px; color: var(--blade); }
.toast.failed { background: var(--stop-bg); color: var(--stop); }
.toast.failed > svg { color: inherit; }
.toast button { flex: none; width: 36px; height: 30px; display: grid; place-content: center; border: 0; background: none; }

@media (max-width: 860px) {
  header { padding: env(safe-area-inset-top) 16px 0; min-height: 58px; gap: 12px; }
  .gear span { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .right { gap: 6px; }
  nav { position: fixed; inset: auto 0 0; z-index: 15; justify-content: space-around; gap: 0; background: var(--paper);
    border-top: 1px solid var(--line); padding: 6px 4px calc(6px + env(safe-area-inset-bottom)); }
  nav a { flex: 1; justify-content: center; padding: 0 4px; min-height: 46px; font-size: 0.9375rem; gap: 4px; }
  .toasts { right: 16px; bottom: 76px; }
  footer { padding: 0 16px 96px; }
}
@media (max-width: 350px) {
  nav { padding-inline: 0; }
  nav a { padding: 0 2px; font-size: 0.8125rem; gap: 3px; }
}
</style>

import { reactive } from 'vue'
import { api } from './api.js'

export const store = reactive({
  route: { name: 'tape', id: null },
  state: null,
  settings: null,
  locked: false,
  offline: false,
  toasts: [],
  /** Растёт, когда фоновая работа что-то закончила: страницы по нему перечитывают данные. */
  tick: 0,
  stream: null,
})

const PAGES = ['tape', 'cut', 'radar', 'release', 'banners', 'money', 'settings']

export function go(name, id) {
  location.hash = id == null ? name : `${name}-${id}`
}

export function readRoute() {
  const [name, id] = location.hash.slice(1).split('-')
  store.route = { name: PAGES.includes(name) ? name : 'tape', id: id ?? null }
}

let number = 0
export function toast(text, bad = false) {
  const id = ++number
  store.toasts.push({ id, text, bad })
  if (!bad) setTimeout(() => close(id), 4500)
}
export const close = (id) => (store.toasts = store.toasts.filter((t) => t.id !== id))

/** Выполняет действие и показывает ошибку человеку, если она случилась. */
export async function attempt(action, done) {
  try {
    const result = await action()
    if (done) toast(done)
    return result
  } catch (error) {
    if (error.status === 401) store.locked = true
    else toast(error.message, true)
    return undefined
  }
}

let seen = ''
let timer
export async function poll() {
  clearTimeout(timer)
  try {
    const state = await api.get('/state')
    const mark = state.jobs.map((j) => j.id).join() + '|' + state.broken.map((j) => j.id).join() + '|' + state.planned + state.drafts + state.fresh
    if (seen && mark !== seen) store.tick++
    seen = mark
    store.state = state
    store.offline = false
  } catch (error) {
    if (error.status === 401) store.locked = true
    else store.offline = true
  }
  timer = setTimeout(poll, store.state?.jobs.length ? 1500 : 6000)
}

export async function start() {
  readRoute()
  addEventListener('hashchange', readRoute)
  const hello = await api.get('/hello').catch(() => null)
  store.locked = hello?.locked ?? false
  if (store.locked) return
  await loadSettings()
  poll()
}

export async function loadSettings() {
  store.settings = await api.get('/settings').catch(() => store.settings)
}

export const platformName = (key) => store.settings?.platforms[key]?.name ?? key

const nbsp = '\u00a0'

export function plural(n, one, few, many) {
  const tens = Math.abs(n) % 100
  const unit = tens % 10
  if (tens > 10 && tens < 20) return many
  if (unit === 1) return one
  return unit > 1 && unit < 5 ? few : many
}

export const count = (n, one, few, many) => `${number(n)}${nbsp}${plural(n, one, few, many)}`

export const number = (n) => Math.round(n).toLocaleString('ru-RU').replaceAll(' ', nbsp)

export function short(n) {
  if (n >= 1e6) return `${trim(n / 1e6)}${nbsp}млн`
  if (n >= 1e4) return `${trim(n / 1e3)}${nbsp}тыс.`
  return number(n)
}

const trim = (n) => n.toLocaleString('ru-RU', { maximumFractionDigits: n < 10 ? 1 : 0 })

export const rub = (n) => `${number(n)}${nbsp}₽`

export function money(amount, currency) {
  const sign = { RUB: '₽', USD: '$', USDT: 'USDT' }[currency]
  return `${amount.toLocaleString('ru-RU', { maximumFractionDigits: 2 })}${nbsp}${sign}`
}

/** 4127.5 → «1:08:47». */
export function clock(seconds, tenths = false) {
  const s = Math.max(seconds, 0)
  const whole = Math.floor(s)
  const h = Math.floor(whole / 3600)
  const m = Math.floor(whole / 60) % 60
  const text = `${h ? `${h}:${String(m).padStart(2, '0')}` : m}:${String(whole % 60).padStart(2, '0')}`
  return tenths ? `${text},${Math.floor((s % 1) * 10)}` : text
}

/** «1:08:47», «68:47» или «4127» → секунды. Не разобрали - null. */
export function parseClock(text) {
  const parts = String(text).trim().replace(',', '.').split(':')
  if (!parts.length || parts.length > 3 || parts.some((p) => !/^\d+(\.\d+)?$/.test(p))) return null
  return parts.reduce((sum, part) => sum * 60 + Number(part), 0)
}

export const hours = (seconds) => {
  const h = Math.floor(seconds / 3600)
  const m = Math.round((seconds % 3600) / 60)
  return [h && `${h}${nbsp}ч`, m && `${m}${nbsp}мин`].filter(Boolean).join(' ') || '0 мин'
}

export const timeIn = (ts, zone) =>
  new Date(ts * 1000).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: zone })

export const dayKey = (ts, zone) => new Date(ts * 1000).toLocaleDateString('sv-SE', { timeZone: zone })

export function dayName(ts, zone) {
  const key = dayKey(ts, zone)
  const now = Date.now() / 1000
  if (key === dayKey(now, zone)) return 'Сегодня'
  if (key === dayKey(now + 86400, zone)) return 'Завтра'
  if (key === dayKey(now - 86400, zone)) return 'Вчера'
  return new Date(ts * 1000).toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long', timeZone: zone })
}

export const date = (ts) => new Date(ts * 1000).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' })

/** Причина момента: крупное число и короткое пояснение к нему. */
export function reason(r) {
  const ratio = (v) => (v < 10 ? v.toLocaleString('ru-RU') : Math.round(v))
  return {
    surge: () => [`×${ratio(r.value)}`, 'чат ускорился'],
    laugh: () => [r.value, 'смеются разом'],
    clips: () => [r.value, `${plural(r.value, 'клип', 'клипа', 'клипов')} от зрителей, ${short(r.views ?? 0)} просмотров`],
    ask: () => [r.value, 'просят сделать клип'],
    voice: () => [`+${r.value}${nbsp}дБ`, 'крик громче обычного'],
    words: () => [r.value, 'пишут про тему из трендов'],
  }[r.kind]?.() ?? ['', r.text]
}

/* Повторяет payout и rate_for из backend/vzhuh/campaigns.py. */
function rateFor(rules, platform, views) {
  const fits = (rules.rates ?? []).filter((r) => r.platform === platform).toSorted((a, b) => (a.from_views ?? 0) - (b.from_views ?? 0))
  return fits.findLast((r) => (r.from_views ?? 0) <= views) ?? fits[0]
}

/** Сколько заработал ролик и сколько просмотров осталось до порога. */
export function payout(rules, platform, views) {
  const rate = rateFor(rules, platform, views)
  if (!rate) return { state: 'none', amount: 0, expected: 0, currency: 'RUB', left: 0 }
  if (rate.steps) return stepped(rate, views, 1 - (rules.fee ?? 0))
  const need = Math.trunc(rules.min_views ?? 0)
  const raw = (views / rate.per) * rate.amount * (1 - (rules.fee ?? 0))
  const cap = rules.cap_per_clip
  const amount = Math.round((cap ? Math.min(raw, cap) : raw) * 100) / 100
  const state = views < need ? 'below' : cap && raw >= cap ? 'capped' : 'earned'
  return { state, amount: state === 'below' ? 0 : amount, expected: amount, currency: rate.currency, left: Math.max(need - views, 0) }
}

/** Конкурсы стримеров: один раз за ролик, по самой высокой набранной ступени. */
function stepped({ steps, currency }, views, share) {
  const done = steps.filter((s) => s.views <= views)
  const sum = (s) => Math.round(s.amount * share * 100) / 100
  if (!done.length) return { state: 'below', amount: 0, expected: sum(steps[0]), currency, left: steps[0].views - views }
  return { state: done.length === steps.length ? 'capped' : 'earned', amount: sum(done.at(-1)), expected: sum(done.at(-1)), currency, left: 0 }
}

export const toRub = (sum, currency, usd) => sum * (currency === 'RUB' ? 1 : usd)

/** Рублей за ролик с таким числом просмотров. */
export function income(rules, platform, views, usd) {
  const pay = payout(rules, platform, views)
  return toRub(pay.amount, pay.currency, usd)
}

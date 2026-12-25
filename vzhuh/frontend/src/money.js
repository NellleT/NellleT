/* Повторяет backend/vzhuh/campaigns.py: сколько рублей принесёт ролик с таким числом просмотров. */
export function income(rules, platform, views, usd) {
  const rates = (rules.rates ?? []).filter((r) => r.platform === platform && views >= (r.from_views ?? 0))
  const rate = rates.toSorted((a, b) => (b.from_views ?? 0) - (a.from_views ?? 0))[0]
  if (!rate || views < (rules.min_views ?? 0)) return 0
  let sum = (views / rate.per) * rate.amount * (1 - (rules.fee ?? 0))
  if (rules.cap_per_clip) sum = Math.min(sum, rules.cap_per_clip)
  return sum * (rate.currency === 'RUB' ? 1 : usd)
}

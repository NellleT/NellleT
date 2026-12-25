/* Витрина без сервера: ответы считаются прямо в браузере по тем же правилам, что в backend/vzhuh
   (campaigns.py, captions.py, planner.py, service.py). scripts/page-data.mjs при выгрузке данных
   сверяет их с ответами настоящего сервера. */
import { focusPast, insertWindow, placeBanner, placeInsert, withLabel } from '../layout.js'
import { payout, toRub } from '../money.js'

const DAY = 86400
const PLACES = {
  tiktok: { name: 'TikTok', title: 2200, tags: 5, max: 600, perDay: 15 },
  youtube: { name: 'YouTube Shorts', title: 100, tags: 3, max: 180, perDay: 10 },
}
const ALONE = 'Это витрина без сервера. Запусти Вжух на компьютере, там это заработает'
const refuse = (text) => { throw new Error(text) }
const copy = (value) => (value === undefined ? value : JSON.parse(JSON.stringify(value)))
const sum = (rows, key) => rows.reduce((n, r) => n + r[key], 0)
const between = (v, a, b) => Math.min(Math.max(v, a), b)

function cut(text, limit) {
  if (text.length <= limit) return text
  const short = text.slice(0, limit - 1)
  return `${(short.includes(' ') ? short.slice(0, short.lastIndexOf(' ')) : short).replace(/[ ,.:;-]+$/, '')}…`
}
const dayIn = (at, zone) => new Date(at * 1000).toLocaleDateString('sv-SE', { timeZone: zone })
const hourIn = (at, zone) => Number(new Date(at * 1000).toLocaleTimeString('sv-SE', { timeZone: zone }).slice(0, 2))
/** «19:20» по часам другого города → секунды. */
function moscow(day, slot, zone) {
  const guess = Date.parse(`${day}T${slot}:00Z`) / 1000
  const there = Date.parse(`${new Date(guess * 1000).toLocaleString('sv-SE', { timeZone: zone }).replace(' ', 'T')}Z`) / 1000
  return guess - (there - guess)
}

const kinds = (spot) => Object.values(spot?.modes ?? {})
const seconds = (t) => String(Math.round(t * 100) / 100)

/**
 * raw - выгрузка настоящего демо-сервера.
 * kept - правки прошлой вкладки, если страница обновилась сама.
 * live: сдвинуть даты к сегодняшним. Для сверки с сервером выключается.
 */
export function create(raw, { kept = null, live = true, now = () => Math.floor(Date.now() / 1000) } = {}) {
  const base = copy(raw)
  const db = kept ?? { settings: base.settings, channels: base.radar.channels, moments: base.moments, campaigns: base.campaigns, posts: base.posts }
  const streams = base.streams
  const pictures = {}
  const get = (table, id, name) => db[table].find((r) => String(r.id) === String(id)) ?? refuse(`${name}: такого нет`)
  const conf = () => db.settings.values

  /* ---------- проверки ---------- */
  const offerOf = (m) => (m.campaign_id ? get('campaigns', m.campaign_id, 'Кампания') : null)
  const channelOf = (m) => get('channels', m.channel.id, 'Канал')
  function rightsOf(ch, offer) {
    const paid = offer?.category === 'streamer' && offer.rules.channels?.includes(ch.id)
    return paid && ['unknown', 'asked'].includes(ch.rights) ? 'campaign' : ch.rights
  }
  function checks(m, key) {
    const place = PLACES[key]
    const offer = offerOf(m)
    const long = m.end - m.start
    const out = []
    const add = (level, code, text) => out.push({ level, code, text })
    const extra = offer && m.edit.banner?.modes?.[key] === 'insert' ? offer.banner_seconds : 0
    const rights = {
      allowed: ['ok', 'Стример разрешил нарезки'], campaign: ['ok', 'Нарезки разрешены условиями кампании'],
      asked: ['warn', 'Ждём ответа стримера'], forbidden: ['stop', 'Стример запретил нарезки'],
    }[rightsOf(channelOf(m), offer)] ?? ['warn', 'Разрешения на нарезку нет: могут прислать страйк']
    add(rights[0], 'rights', rights[1])
    if (long + extra > place.max) add('stop', 'too_long', `${place.name}: максимум ${place.max} с`)
    if (!offer) add('ok', 'no_banner', 'Без баннера: ролик на рост канала')
    else {
      const { rules } = offer
      if (db.settings.risky[offer.category]) add('warn', 'risky', db.settings.risky[offer.category])
      if (!rules.rates.some((r) => r.platform === key)) add('stop', 'platform', `Кампания не платит за ${place.name}`)
      if (rules.min_duration && long < rules.min_duration) add('stop', 'too_short', `Нужно от ${rules.min_duration} с, сейчас ${Math.round(long)} с`)
      banner(m.edit.banner, rules, key, add, long, extra)
      if (rules.cover_ads && !m.edit.cover) add('warn', 'stream_ads', 'Стример просит замазать рекламу на экране. Отметь её в «Кадре» или нажми «Рекламы нет»')
      if (out.every((c) => c.level === 'ok')) add('ok', 'rules', 'Условия кампании выполнены')
    }
    const twin = db.moments.some((o) => o.id !== m.id && o.stream_id === m.stream_id
      && db.posts.some((p) => p.moment_id === o.id && p.platform === key && p.status !== 'failed')
      && Math.min(o.end, m.end) - Math.max(o.start, m.start) > 0.5 * long)
    if (twin) add('stop', 'duplicate', 'Почти такой же кусок уже выпущен на этой площадке')
    if (m.reasons.length && m.reasons.every((r) => r.kind === 'voice')) add('warn', 'loud_only', 'Найдено только по громкости, реакции зрителей не видно')
    return out
  }
  function banner(spot, rules, key, add, long, extra) {
    const need = rules.banner ?? {}
    if (!spot) return (need.whole_clip || need.insert) && add('stop', 'banner_missing', 'Кампании нужен баннер, а его нет')
    const mode = spot.modes?.[key] ?? 'overlay'
    if (need.insert) inserted(need.insert, mode, spot, add, long, extra)
    if (need.whole_clip && mode !== 'overlay') add('stop', 'banner_short', `Кампания требует баннер почти весь ролик, а стоит ${mode === 'card' ? 'заставка' : 'вставка'}`)
    if (need.whole_clip && mode === 'overlay' && need.from != null && spot.from > need.from) add('stop', 'banner_late', `Баннер должен появиться не позже ${need.from}-й секунды`)
    if (need.width && spot.w < need.width - 0.005) add('stop', 'banner_narrow', `Баннер должен занимать от ${Math.round(need.width * 100)}% ширины, сейчас ${Math.round(spot.w * 100)}%`)
    if (key !== 'youtube' || mode === 'card') return
    const what = mode === 'insert' ? 'Вставка' : 'Постоянный баннер'
    if (rules.accepted?.includes('youtube_overlay')) add('ok', 'youtube_overlay', `Риск на YouTube принят: ${what.toLowerCase()}`)
    else add('warn', 'youtube_overlay', `YouTube прямо разрешает только заставку спонсора до 5 с и плашку в последние 30 с. ${what} на твой риск`)
  }
  function inserted(window, mode, spot, add, long, extra) {
    if (mode !== 'insert') return add('stop', 'insert_missing', 'Кампания платит за вставку в середине, а стоит обычный баннер')
    if (!extra) return add('stop', 'insert_silent', 'Для вставки нужен видеобаннер, а загружена картинка')
    const [first, last] = insertWindow(window, long)
    if (spot.at < first - 1 || spot.at > last + 1) add('stop', 'insert_place', `Вставка должна начаться между ${seconds(first)}-й и ${seconds(last)}-й секундой`)
  }
  const verdict = (list) => ['stop', 'warn'].find((level) => list.some((c) => c.level === level)) ?? 'ok'

  /* ---------- подписи ---------- */
  function compose(m, key) {
    const place = PLACES[key]
    const offer = offerOf(m)
    const { name, url } = channelOf(m)
    const label = offer ? offer.label || 'Реклама' : ''
    const title = (m.edit.title || m.edit.titles?.[0] || 'Момент со стрима').trim()
    const { text: first = '', tags: asked = [], title: loud } = offer?.rules.must ?? {}
    const plain = [...new Set([...(label ? ['реклама'] : []), ...asked, ...(m.edit.tags ?? [])])].slice(0, place.tags)
    const tags = plain.map((t) => `#${t}`).join(' ')
    if (key === 'youtube') {
      const short = loud ? ['', first, ...asked.map((t) => `#${t}`), '#shorts'].filter((part, i) => part || !i).join(' ') : ' #shorts'
      const body = [first, title, `Стример: ${name}${url ? ` ${url}` : ''}`, label, offer?.link, tags]
      return { title: cut(title, place.title - short.length) + short, text: body.filter(Boolean).join('\n'), tags: plain }
    }
    return { title, text: cut([first, title, label, tags].filter(Boolean).join('\n'), place.title), tags: plain }
  }

  /* ---------- моменты ---------- */
  /** Всё, от чего зависит картинка ролика. Не изменилось - годится ролик, собранный сервером. */
  const spec = (m) => {
    const { layout, cam, focus = null, hook, subs, beep, words, cover } = m.edit
    const { x, y, w, h, from, at, modes } = m.edit.banner ?? {}
    const offer = offerOf(m)
    const spot = [x, y, w, h, modes, kinds(m.edit.banner).includes('insert') ? at : from]
    return JSON.stringify([m.start, m.end, layout, cam, focus, hook, subs, beep, words, cover ?? [], spot, m.campaign_id, offer?.label, offer && pictures[offer.id]?.url])
  }
  const original = new Map()
  const render = (m, key) => (original.get(m.id) === spec(m) && raw.clips[`${m.id}-${key}`]) || null
  function view(m) {
    const offer = offerOf(m)
    const versions = Object.fromEntries(conf().platforms.map((key) => {
      const list = checks(m, key)
      return [key, { checks: list, verdict: verdict(list), render: render(m, key), text: compose(m, key) }]
    }))
    return {
      ...m, versions,
      channel: { ...m.channel, rights: channelOf(m).rights },
      campaign: offer && { id: offer.id, name: offer.name, category: offer.category, label: offer.label || 'Реклама', seconds: offer.banner_seconds, file: pictures[offer.id]?.url ?? '' },
      posts: db.posts.filter((p) => p.moment_id === m.id).map(({ id, platform, status, at, views, url }) => ({ id, platform, status, at, views, url })),
    }
  }
  function place(m) {
    const offer = offerOf(m)
    const { edit } = m
    if (edit.layout === 'split' && !edit.cam) edit.layout = 'blur'
    if (!offer?.banner_path) return (edit.banner = null)
    const need = offer.rules.banner ?? {}
    const { width, height } = pictures[offer.id] ?? raw.sizes[offer.id]
    let spot = edit.banner ?? {}
    if (!!need.insert !== kinds(spot).includes('insert')) spot = {} // баннер и вставка стоят по-разному, прошлое место не подходит
    if (need.insert) {
      if (!spot.moved) Object.assign(spot, placeInsert(withLabel(width, height, 0.9)))
      const long = m.end - m.start
      // Прямо перед развязкой: досмотреть хочется сильнее всего.
      if (!spot.at_set) spot.at = between(m.peak - m.start - 1, ...insertWindow(need.insert, long))
      spot.at = Math.round(between(spot.at, 0.5, long - 0.5) * 100) / 100
      return (edit.banner = { ...spot, modes: Object.fromEntries(Object.keys(PLACES).map((p) => [p, 'insert'])), from: 0 })
    }
    if (!spot.moved) {
      const uis = Object.values(db.settings.platforms).map((p) => p.ui)
      const focus = edit.focus ?? focusPast(edit.cam, edit.layout, 16 / 9)
      Object.assign(spot, placeBanner(edit.layout, withLabel(width, height, 0.8), uis, { cam: edit.cam, focus, least: need.width || 0 }))
    }
    spot.modes ??= { youtube: need.whole_clip ? 'overlay' : 'card', tiktok: 'overlay' }
    spot.from ??= Math.min(need.from || 3, 3)
    edit.banner = spot
  }
  function borders(m, start, end) {
    if (end - start < 3) refuse('Кусок короче трёх секунд')
    if (end - start > 180) refuse('Длиннее трёх минут Shorts не примет')
    if (start < m.piece.start || end > m.piece.end) refuse('В витрине есть только кусок записи вокруг момента, дальше этого края видео нет')
    return { start: Math.round(start * 100) / 100, end: Math.round(end * 100) / 100 }
  }
  function editMoment(id, patch) {
    const m = get('moments', id, 'Момент')
    if (patch.start != null || patch.end != null) Object.assign(m, borders(m, patch.start ?? m.start, patch.end ?? m.end))
    if (patch.status) m.status = patch.status
    if ('campaign_id' in patch) m.campaign_id = patch.campaign_id
    if ('cover' in (patch.edit ?? {})) coverOthers(m, patch.edit.cover)
    Object.assign(m.edit, patch.edit)
    if (patch.edit?.tags) m.edit.tags = patch.edit.tags.map((t) => t.toLowerCase().replace(/[^0-9a-zа-яё_]/g, '')).filter(Boolean).slice(0, 8)
    if (patch.edit?.hook != null) m.edit.hook = patch.edit.hook.replace('₽', ' руб.').replace(/[^\p{Script=Cyrillic}\p{Script=Latin}\d\s!-~«»„“”‘’…№—–]/gu, '').replace(/\s+/g, ' ').trim()
    place(m)
    return view(m)
  }
  /** Та же реклама висит и на соседних моментах. Уже поставленные в выпуск ролики не трогаем. */
  function coverOthers(seen, cover) {
    const before = JSON.stringify(seen.edit.cover ?? null)
    for (const m of db.moments) {
      if (m === seen || m.channel.id !== seen.channel.id || db.posts.some((p) => p.moment_id === m.id)) continue
      if (!m.edit.cover || JSON.stringify(m.edit.cover) === before) m.edit.cover = copy(cover)
    }
  }
  function words(id) {
    const m = get('moments', id, 'Момент')
    const rounds = raw.variants[m.piece_of ?? m.id]
    m.round = ((m.round ?? -1) + 1) % rounds.length
    Object.assign(m.edit, copy(rounds[m.round]))
    return view(m)
  }
  function cutOut(streamId, { start, end }) {
    const shared = (m) => (m.piece ? Math.min(end, m.piece.end) - Math.max(start, m.piece.start) : 0)
    const near = db.moments.filter((m) => String(m.stream_id) === streamId).toSorted((a, b) => shared(b) - shared(a))[0]
    if (shared(near) < 5) refuse('В витрине видео есть только рядом с найденными моментами. Проведи прямо по одному из них')
    ;[start, end] = [Math.max(start, near.piece.start), Math.min(end, near.piece.end)]
    const m = {
      ...copy(near), ...borders(near, start, end), id: Math.max(...db.moments.map((o) => o.id)) + 1, piece_of: near.piece_of ?? near.id,
      peak: (start + end) / 2, score: 0, quote: '', status: 'kept', reasons: [{ kind: 'manual', text: 'Вырезано руками' }],
    }
    db.moments.push(m)
    return view(m)
  }
  const waiting = (m) => m.status === 'new' || (m.status === 'kept' && !db.posts.some((p) => p.moment_id === m.id))

  /* ---------- выпуск ---------- */
  /** Новый аккаунт: неделю по одному ролику в день, вторую по два. */
  function dayLimit(platform, day) {
    const since = conf().fresh?.[platform]
    const age = since ? (Date.parse(day) - Date.parse(since)) / 864e5 : Infinity
    return age < 7 ? 1 : age < 14 ? 2 : PLACES[platform].perDay
  }
  function nextSlot(taken, platform) {
    const { slots, audience_tz: zone } = conf()
    const times = taken.filter((p) => p.platform === platform && p.status !== 'failed').map((p) => p.at)
    for (let i = 0; i < 60; i++) {
      const day = dayIn(now() + i * DAY, zone)
      if (times.filter((t) => dayIn(t, zone) === day).length >= dayLimit(platform, day)) continue
      for (const slot of slots.toSorted()) {
        const at = moscow(day, slot, zone)
        if (at >= now() + 300 && times.every((t) => Math.abs(at - t) >= 45 * 60)) return at
      }
    }
    return now() + 3600
  }
  function schedule(id, { platform, at, route }) {
    const m = get('moments', id, 'Момент')
    const stop = checks(m, platform).find((c) => c.level === 'stop')
    if (stop) refuse(stop.text)
    if (db.posts.some((p) => p.moment_id === m.id && p.platform === platform)) refuse('Этот ролик уже стоит в выпуске на этой площадке')
    m.status = 'kept'
    const post = {
      id: Math.max(0, ...db.posts.map((p) => p.id)) + 1, moment_id: m.id, platform, route: route ?? conf().routes[platform] ?? 'manual',
      status: 'planned', at: at ?? nextSlot(db.posts, platform), url: null, views: 0, claimed: 0, error: null, stream_id: m.stream_id, channel_id: m.channel.id, channel: m.channel.name,
    }
    db.posts.push(post)
    return post
  }
  /** Заявка на выплату: до какого дня её ждут и пора ли подавать. */
  function claim(rules, p, pay) {
    const { days, url } = rules.claim ?? {}
    if (!days && !url) return null
    const reached = p.status === 'live' && ['earned', 'capped'].includes(pay.state)
    return { by: days ? p.at + days * DAY : null, url: url || '', done: !!p.claimed, due: reached && !p.claimed }
  }
  function posts() {
    return db.posts.toSorted((a, b) => a.at - b.at).map((p) => {
      const m = db.moments.find((o) => o.id === p.moment_id)
      const offer = m ? offerOf(m) : p.campaign_id && get('campaigns', p.campaign_id, 'Кампания')
      const pay = offer ? payout(offer.rules, p.platform, p.views) : null
      const due = offer ? claim(offer.rules, p, pay) : null
      if (due?.by && due.by < now() && pay.state === 'below') Object.assign(pay, { state: 'late', expected: 0 }) // порога нет, а заявку уже не примут
      return {
        ...p, title: m ? m.edit.title : p.title, campaign: offer?.name ?? null, frame: !!m, render: m ? render(m, p.platform) : null,
        payout: pay, claim: due,
        ...(m && p.status !== 'live' && { text: compose(m, p.platform).text }),
      }
    })
  }
  function editPost(id, patch) {
    const p = get('posts', id, 'Выпуск')
    if (patch.views != null) p.views = Math.max(Math.trunc(patch.views) || 0, 0)
    if (patch.url) {
      if (!/^https:\/\/([\w-]+\.)*(youtube\.com|youtu\.be|tiktok\.com)\//.test(patch.url)) refuse('Нужна ссылка на ролик в YouTube или TikTok')
      p.url = patch.url
    }
    if (patch.at != null) Object.assign(p, { at: Math.trunc(patch.at), status: 'planned', error: null })
    if (patch.route) p.route = patch.route
    if (patch.claimed != null) p.claimed = Number(patch.claimed)
    if (patch.live) Object.assign(p, { status: 'live', error: null, at: Math.min(p.at, now()) })
    return p
  }
  function publish(id) {
    return Object.assign(get('posts', id, 'Выпуск'), { status: 'draft', at: now(), error: 'Ролик и подпись готовы, выложи и нажми «Выложил»' })
  }

  /* ---------- деньги ---------- */
  function money() {
    const usd = conf().usd_rub
    const done = posts().filter((p) => p.status === 'live')
    const tables = [new Map(), new Map()]
    const weeks = new Map()
    const near = []
    for (const p of done) {
      const pay = p.payout ?? { state: 'none', amount: 0, expected: 0, currency: 'RUB', left: 0 }
      const got = toRub(pay.amount, pay.currency, usd)
      const wait = pay.state === 'below' ? toRub(pay.expected, pay.currency, usd) : 0
      ;[p.campaign ?? 'Без баннера', p.channel].forEach((name, i) => {
        const row = tables[i].get(name) ?? { name, rub: 0, waiting: 0, views: 0, posts: 0 }
        tables[i].set(name, { name, rub: row.rub + got, waiting: row.waiting + wait, views: row.views + p.views, posts: row.posts + 1 })
      })
      const week = Math.floor((Math.floor(p.at / DAY) + 3) / 7)
      weeks.set(week, (weeks.get(week) ?? 0) + got)
      if (pay.state === 'below') near.push({ id: p.id, title: p.title, platform: p.platform, views: p.views, left: pay.left, rub: Math.round(wait) })
    }
    const [campaigns, channels] = tables.map((t) => [...t.values()].toSorted((a, b) => b.rub - a.rub).map((r) => ({ ...r, rub: Math.round(r.rub), waiting: Math.round(r.waiting) })))
    const unclaimed = done.filter((p) => p.claim?.due)
    const last = Math.max(0, ...weeks.keys())
    return {
      rub: sum(campaigns, 'rub'), waiting: sum(campaigns, 'waiting'), views: sum(done, 'views'), posts: done.length, campaigns, channels,
      weeks: weeks.size ? Array.from({ length: 8 }, (_, i) => last - 7 + i).map((w) => ({ at: (w * 7 - 3) * DAY, rub: Math.round(weeks.get(w) ?? 0) })) : [],
      near: near.toSorted((a, b) => a.left - b.left).slice(0, 6), hours: hours(done),
      claims: { posts: unclaimed.length, rub: Math.round(unclaimed.reduce((n, p) => n + toRub(p.payout.amount, p.payout.currency, usd), 0)) },
    }
  }
  function hours(done) {
    const rows = done.filter((p) => p.views > 0)
    if (rows.length < 8) return []
    const mean = sum(rows, 'views') / rows.length
    const by = Map.groupBy(rows, (p) => hourIn(p.at, conf().audience_tz))
    return [...by].map(([hour, list]) => ({ hour, posts: list.length, ratio: Math.round((sum(list, 'views') / list.length / mean) * 100) / 100 })).toSorted((a, b) => a.hour - b.hour)
  }

  /* ---------- остальное ---------- */
  function saveSettings(patch) {
    const next = { ...conf(), ...patch }
    if (!(next.usd_rub > 0)) refuse('Курс должен быть больше нуля')
    if (!next.platforms.length) refuse('Оставь хотя бы одну площадку')
    next.platforms = Object.keys(PLACES).filter((p) => next.platforms.includes(p))
    next.slots = [...new Set(next.slots)].toSorted()
    if (!next.slots.length) refuse('Время пиши как 19:20')
    next.score_from = between(Math.trunc(next.score_from), 0, 100)
    next.per_stream = between(Math.trunc(next.per_stream), 1, 20)
    return (db.settings.values = next)
  }
  function saveCampaign(id, data) {
    if ('name' in data && !data.name.trim()) refuse('Дай кампании название')
    const { channel, ...fields } = data
    if (fields.rules) fields.rules = cleanRules(fields.rules)
    if (fields.link && !fields.link.startsWith('https://')) refuse('Ссылка должна начинаться с https://')
    if (!id) db.campaigns.push({ id: Math.max(0, ...db.campaigns.map((c) => c.id)) + 1, active: 1, banner_path: null, banner_seconds: 0, note: '', label: '', link: '' })
    const row = id ? get('campaigns', id, 'Кампания') : db.campaigns.at(-1)
    Object.assign(row, fields)
    if (!id && channel) watch(channel, row) // стример сам платит за нарезки: сразу следим за его эфирами
    db.moments.filter((m) => m.campaign_id === row.id).forEach(place)
    return row
  }
  function cleanRules(rules) {
    const rates = (rules.rates ?? []).map((r) => {
      if (!r.steps) return r.amount > 0 && r.per > 0 ? r : refuse('Ставка должна быть больше нуля')
      const steps = r.steps.toSorted((a, b) => a.views - b.views)
      if (new Set(steps.map((s) => s.views)).size < steps.length || steps.some((s) => !(s.views > 0 && s.amount > 0))) refuse('У каждой ступени должны быть свои просмотры и сумма больше нуля')
      return { ...r, steps }
    })
    if (!rates.length) refuse('Добавь хотя бы одну ставку')
    if (rules.claim?.url && !rules.claim.url.startsWith('https://')) refuse('Ссылка на заявку должна начинаться с https://')
    const must = rules.must && { ...rules.must, tags: (rules.must.tags ?? []).map((t) => t.toLowerCase().replace(/[^\p{L}\p{N}_]/gu, '')).filter(Boolean).slice(0, 3) }
    return { ...rules, rates, ...(must && { must }), ...(rates.every((r) => r.steps) && { min_views: Math.min(...rates.map((r) => r.steps[0].views)) }) }
  }
  async function setBanner(id, form) {
    const row = get('campaigns', id, 'Кампания')
    const file = form.get('image')
    const picture = file.type.startsWith('video/') ? await still(file) : await createImageBitmap(file).catch(() => refuse('Это не картинка или файл повреждён'))
    const { width, height, seconds: long = 0, poster } = picture
    if (width < 300 || height < 40) refuse(`Баннер слишком мелкий: ${width}×${height}, нужно хотя бы 300×40`)
    pictures[row.id] = { url: poster ?? URL.createObjectURL(file), movie: long ? URL.createObjectURL(file) : null, width, height }
    Object.assign(row, { banner_path: 'витрина', banner_seconds: long })
    db.moments.filter((m) => m.campaign_id === row.id).forEach(place)
    return row
  }
  /** Кадр из середины видео: он стоит на месте баннера, пока само видео не играет. */
  async function still(file) {
    const v = Object.assign(document.createElement('video'), { muted: true, playsInline: true, preload: 'auto', src: URL.createObjectURL(file) })
    const wait = (event) => new Promise((ok, no) => { v.addEventListener(event, ok, { once: true }); v.addEventListener('error', no, { once: true }) })
    const broken = () => refuse('Браузер не смог открыть это видео. Попробуй mp4 или webm')
    await wait('loadeddata').catch(broken)
    if (v.duration > 60) refuse(`Видео идёт ${Math.round(v.duration)} с, а баннер бывает до 60 с`)
    v.currentTime = v.duration / 2
    await wait('seeked').catch(broken)
    const c = Object.assign(document.createElement('canvas'), { width: v.videoWidth, height: v.videoHeight })
    c.getContext('2d').drawImage(v, 0, 0)
    const poster = URL.createObjectURL(await new Promise((ok) => c.toBlob(ok)))
    return { width: c.width, height: c.height, seconds: v.duration, poster }
  }
  function saveChannel(id, patch) {
    const ch = get('channels', id, 'Канал')
    if (patch.rights) ch.rights = ch.rights_now = patch.rights
    if (patch.watch != null) ch.watch = Number(patch.watch)
    return ch
  }
  /** Рублей за 1000 просмотров в среднем по включённым площадкам. */
  function perThousand({ rates, fee }) {
    const { platforms, usd_rub: usd } = conf()
    const one = (key) => {
      const r = rates.find((x) => x.platform === key)
      return r ? toRub(r.steps ? r.steps[0].amount / r.steps[0].views : r.amount / r.per, r.currency, usd) * 1000 * (1 - (fee ?? 0)) : 0
    }
    return platforms.reduce((n, key) => n + one(key), 0) / platforms.length
  }
  function watch({ platform, login, name }, offer = null) {
    const id = `${platform}:${login.toLowerCase()}`
    const known = db.channels.find((c) => c.id === id)
    if (known) return Object.assign(known, { watch: 1 })
    const row = { id, platform, login, name: name || login, url: platform === 'twitch' ? `https://www.twitch.tv/${login.toLowerCase()}` : null, rights: 'unknown', rights_now: offer ? 'campaign' : 'unknown', watch: 1, heat: 0, live: false, viewers: 0, reasons: [], spark: [], rub_per_1000: offer ? perThousand(offer.rules) : 0, campaign: offer?.name ?? null, performance: 0 }
    db.channels.push(row)
    return row
  }
  const state = () => {
    const at = (status) => db.posts.filter((p) => p.status === status).length
    return { demo: true, version: raw.version, fresh: db.moments.filter(waiting).length, drafts: at('draft'), failed: at('failed'), planned: at('planned'), jobs: [], broken: [] }
  }

  const routes = {
    'GET /hello': () => ({ locked: false, demo: true }),
    'GET /state': state,
    'GET /settings': () => db.settings,
    'PATCH /settings': (_, body) => saveSettings(body),
    'GET /radar': () => ({ ...base.radar, channels: db.channels }),
    'POST /channels': (_, body) => watch(body),
    'PATCH /channels/:id': ([id], body) => saveChannel(id, body),
    'GET /streams': () => streams.map((s) => {
      const mine = db.moments.filter((m) => m.stream_id === s.id)
      return { ...s, fresh: mine.filter(waiting).length, kept: mine.filter((m) => db.posts.some((p) => p.moment_id === m.id)).length }
    }),
    'POST /streams/:id/cut': ([id], body) => cutOut(id, body),
    'GET /moments': (_, __, query) => db.moments.filter((m) => String(m.stream_id) === query.get('stream')).map(view),
    'GET /moments/:id': ([id]) => view(get('moments', id, 'Момент')),
    'PATCH /moments/:id': ([id], body) => editMoment(id, body),
    'POST /moments/:id/words': ([id]) => words(id),
    'POST /moments/:id/post': ([id], body) => schedule(id, body),
    'POST /moments/:id/build': () => refuse('Правки уже видны в превью, а файл собирает только сайт на компьютере'),
    'GET /campaigns': () => db.campaigns.toSorted((a, b) => b.active - a.active || a.id - b.id),
    'POST /campaigns': (_, body) => saveCampaign(null, body),
    'PATCH /campaigns/:id': ([id], body) => saveCampaign(id, body),
    'POST /campaigns/:id/banner': ([id], body) => setBanner(id, body),
    'GET /posts': posts,
    'PATCH /posts/:id': ([id], body) => editPost(id, body),
    'POST /posts/:id/now': ([id]) => publish(id),
    'DELETE /posts/:id': ([id]) => { db.posts = db.posts.filter((p) => String(p.id) !== id); return {} },
    'GET /money': money,
  }

  /* ---------- даты: витрину откроют не в день выгрузки ---------- */
  if (kept) { // загруженный баннер обновления страницы не переживает
    for (const c of db.campaigns) {
      const { banner_path = null, banner_seconds = 0 } = base.campaigns.find((o) => o.id === c.id) ?? {}
      Object.assign(c, { banner_path, banner_seconds })
    }
  }
  for (const m of base.moments) original.set(m.id, spec(m))
  if (live && !kept) {
    const days = Math.max(Math.floor((now() - raw.at) / DAY), 0) * DAY
    const planned = db.posts.filter((p) => p.status === 'planned').toSorted((a, b) => a.at - b.at)
    const taken = db.posts.filter((p) => p.status !== 'planned')
    for (const p of taken) p.at += days
    for (const p of planned) {
      const ready = raw.clips[`${p.moment_id}-${p.platform}`]
      if (ready && !taken.some((t) => t.status === 'draft')) Object.assign(p, { status: 'draft', at: now() - 1200, error: 'Ролик и подпись готовы, выложи и нажми «Выложил»' })
      else p.at = nextSlot(taken, p.platform)
      taken.push(p)
    }
  }

  return {
    db,
    async call(method, path, body) {
      const [plain, query] = path.split('?')
      for (const [pattern, run] of Object.entries(routes)) {
        const found = `${method} ${plain}`.match(new RegExp(`^${pattern.replace(':id', '([^/]+)')}$`))
        const plainBody = body instanceof FormData ? body : copy(body)
        if (found) return copy(await run(found.slice(1).map(decodeURIComponent), plainBody, new URLSearchParams(query)))
      }
      return refuse(ALONE)
    },
    media(kind, id) {
      const m = db.moments.find((o) => o.id === id)
      if (kind === 'banner') return pictures[id]?.url ?? raw.media[`banner-${id}`]
      if (kind === 'ad') return pictures[id]?.movie ?? raw.media[`ad-${id}`]
      return raw.media[kind === 'clip' ? id : `${kind}-${m?.piece_of ?? id}`]
    },
  }
}

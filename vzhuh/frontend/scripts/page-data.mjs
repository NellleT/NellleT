/* Готовит витрину: страницу, которая работает без сервера.
   1. python -m vzhuh --demo --port 8090, подождать, пока соберутся ролики
   2. node scripts/page-data.mjs http://localhost:8090
   3. npm run build:page, результат в dist-page/
   Заодно сверяет src/page/server.js с настоящим сервером: разошлись правила - выгрузка падает. */
import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdir, readdir, readFile, stat, unlink, writeFile } from 'node:fs/promises'
import { availableParallelism } from 'node:os'
import { promisify } from 'node:util'
import { create } from '../src/page/server.js'

const site = (process.argv[2] ?? 'http://localhost:8080').replace(/\/$/, '')
const out = new URL('../page-media/', import.meta.url).pathname
const run = promisify(execFile)
const ask = async (path, method = 'GET', body) => {
  const reply = await fetch(`${site}/api${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  if (!reply.ok) throw new Error(`${method} ${path}: ${reply.status} ${await reply.text()}`)
  return reply.json()
}
const file = async (path) => Buffer.from(await (await fetch(`${site}/media/${path}`)).arrayBuffer())

const state = await ask('/state')
if (!state.demo) throw new Error('Это не демо-режим: в витрину попали бы настоящие данные')
if (state.jobs.length) throw new Error(`Сервер ещё работает: ${state.jobs.length} задач в очереди. Подожди и запусти снова`)

const [settings, radar, streams, campaigns, posts, money] = await Promise.all(['/settings', '/radar', '/streams', '/campaigns', '/posts', '/money'].map((p) => ask(p)))
const moments = (await Promise.all(streams.map((s) => ask(`/moments?stream=${s.id}`)))).flat()
const at = Math.floor(Date.now() / 1000)

await mkdir(`${out}media`, { recursive: true })
const old = new Set(await readdir(`${out}media`))
const media = {}
const clips = {}
const work = []
const mark = (...parts) => parts.reduce((hash, part) => hash.update(part), createHash('md5')).digest('hex').slice(0, 8)
const save = async (key, name, data) => { await writeFile(`${out}media/${name}`, data); media[key] = `./media/${name}` }
/** Для показа в браузере хватает половины размера: страница открывается быстрее. Уже сжатое второй раз не сжимаем. */
function shrink(key, data, size) {
  const how = ['-vf', `scale=${size}:flags=area`, '-c:v', 'libx264', '-preset', 'medium', '-crf', '30', '-c:a', 'aac', '-ac', '1', '-b:a', '48k', '-movflags', '+faststart']
  const name = `${key}-${mark(data, how.join())}.mp4`
  media[key] = `./media/${name}`
  if (old.has(name)) return
  work.push(async () => {
    const from = `${out}media/${key}.src.mp4`
    await writeFile(from, data)
    await run('ffmpeg', ['-v', 'error', '-y', '-i', from, ...how, `${out}media/${name}`])
    await unlink(from)
  })
}
const sizes = {}
for (const c of campaigns.filter((c) => c.banner_path)) {
  const picture = await file(`banner/${c.id}`)
  sizes[c.id] = { width: picture.readUInt32BE(16), height: picture.readUInt32BE(20) } // так они лежат в заголовке PNG
  await save(`banner-${c.id}`, `banner-${c.id}.png`, picture)
  c.banner_path = 'banner.png' // путь на диске посторонним не нужен
  if (!c.banner_video) continue
  await save(`ad-${c.id}`, `ad-${c.id}.webm`, await file(`banner/${c.id}/video`))
  c.banner_video = 'banner.webm'
}
const same = new Map()
for (const m of moments) {
  await save(`frame-${m.id}`, `frame-${m.id}.jpg`, await file(`frame/${m.id}`))
  shrink(`piece-${m.id}`, await file(`piece/${m.id}`), '960:540')
  for (const [platform, version] of Object.entries(m.versions)) {
    if (!version.render) continue
    const data = await file(`clip/${version.render}`)
    const id = mark(data)
    if (!same.has(id)) { same.set(id, `clip-${m.id}-${platform}`); shrink(same.get(id), data, '540:960') }
    clips[`${m.id}-${platform}`] = same.get(id)
  }
}
await Promise.all(Array.from({ length: Math.max(availableParallelism() >> 1, 1) }, async () => { while (work.length) await work.shift()() }))
const used = new Set(Object.values(media).map((f) => f.split('/').at(-1)))
for (const name of await readdir(`${out}media`)) if (!used.has(name)) await unlink(`${out}media/${name}`)

// Куда сервер сам поставит баннер в каждой раскладке и с каждой кампанией: ниже витрина должна ответить так же.
const placed = []
const tries = campaigns.flatMap((c) => ['split', 'fill', 'blur'].map((layout) => ({ campaign_id: c.id, edit: { layout } })))
for (const m of streams.map((s) => moments.find((one) => one.stream_id === s.id))) { // по одному с каждого эфира: у них разные вебки
  for (const patch of tries) placed.push([m.id, patch, await ask(`/moments/${m.id}`, 'PATCH', patch)])
  await ask(`/moments/${m.id}`, 'PATCH', { campaign_id: m.campaign_id, edit: { layout: m.edit.layout } })
}
// Какие названия он предложит следующими.
const variants = {}
for (const m of moments) {
  variants[m.id] = []
  for (let i = 0; i < 4; i++) {
    const { edit } = await ask(`/moments/${m.id}/words`, 'POST', {})
    variants[m.id].push({ titles: edit.titles, title: edit.title, hook: edit.hook, tags: edit.tags })
  }
  const { title, hook, tags } = m.edit
  await ask(`/moments/${m.id}`, 'PATCH', { edit: { title, hook, tags } }) // иначе готовые ролики на сервере устареют
}

const round = (list) => list.map((v) => Math.round(v * 100) / 100)
const slim = streams.map((s) => ({ ...s, analysis: { ...s.analysis, curve: round(s.analysis.curve) } }))
// Проверки, подписи и выпуски витрина считает сама, хранить их незачем.
const bare = moments.map(({ versions, posts, campaign, ...m }) => m)
const raw = { version: state.version, at, settings, radar, streams: slim, campaigns, posts, moments: bare, clips, sizes, variants, media }

/* ---------- сверка ---------- */
const wrong = []
const compare = (name, mine, theirs) => {
  if (typeof mine === 'number' && typeof theirs === 'number' ? Math.abs(mine - theirs) > 0.011 : JSON.stringify(mine) !== JSON.stringify(theirs)) wrong.push(`${name}\n  витрина: ${JSON.stringify(mine)}\n  сервер:  ${JSON.stringify(theirs)}`)
}
const fake = create(raw, { live: false, now: () => at })
for (const m of moments) {
  const mine = await fake.call('GET', `/moments/${m.id}`)
  for (const [key, theirs] of Object.entries(m.versions)) {
    compare(`момент ${m.id} ${key}, проверки`, mine.versions[key].checks, theirs.checks)
    compare(`момент ${m.id} ${key}, подпись`, mine.versions[key].text, theirs.text)
    compare(`момент ${m.id} ${key}, собран ли`, !!mine.versions[key].render, !!theirs.render)
  }
}
const other = create(raw, { live: false, now: () => at })
for (const [id, patch, theirs] of placed) {
  const { edit, versions } = await other.call('PATCH', `/moments/${id}`, patch)
  const name = `момент ${id}, кампания ${patch.campaign_id}, ${patch.edit.layout}`
  for (const key of ['x', 'y', 'w', 'h', 'at', 'from']) compare(`${name}: баннер, ${key}`, edit.banner?.[key] ?? null, theirs.edit.banner?.[key] ?? null)
  for (const key of Object.keys(theirs.versions)) compare(`${name}, ${key}: проверки`, versions[key].checks, theirs.versions[key].checks)
}
const mine = await fake.call('GET', '/money')
for (const key of ['rub', 'waiting', 'views', 'posts', 'campaigns', 'channels', 'weeks', 'near', 'claims']) compare(`деньги, ${key}`, mine[key], money[key])
for (const [i, h] of money.hours.entries()) compare(`деньги, час ${h.hour}`, mine.hours[i].ratio, h.ratio)
const list = await fake.call('GET', '/posts')
for (const [i, p] of posts.entries()) compare(`выпуск ${p.id}`, [list[i].id, list[i].payout, list[i].claim, list[i].text, list[i].campaign], [p.id, p.payout, p.claim, p.text, p.campaign])
const counted = await fake.call('GET', '/state')
for (const key of ['fresh', 'planned', 'drafts']) compare(`счётчик ${key}`, counted[key], state[key])
if (wrong.length) throw new Error(`Правила разошлись:\n${wrong.join('\n')}`)

await writeFile(`${out}demo.json`, JSON.stringify(raw))
const weights = await Promise.all(Object.values(media).map((f) => stat(out + f.slice(2)).then((s) => s.size)))
const total = weights.reduce((a, b) => a + b, (await readFile(`${out}demo.json`)).length)
console.log(`Готово: ${moments.length} моментов, ${same.size} готовых роликов, ${weights.length + 1} файлов, ${(total / 1048576).toFixed(1)} МБ. Правила совпали`)

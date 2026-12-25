import { create } from './server.js'

const raw = await (await fetch('./demo.json')).json()
// Страница по ссылке обновляется сама, когда выходит новая версия: правки переносим через её же память.
const hot = globalThis.claude?.hot
const kept = hot?.ready ? await Promise.race([new Promise((ok) => hot.ready(ok)), new Promise((ok) => setTimeout(ok, 800))]) : hot?.data
const server = create(raw, { kept: kept?.at === raw.at ? kept.db : null })
hot?.snapshot?.(() => ({ at: raw.at, db: server.db }))

export default server

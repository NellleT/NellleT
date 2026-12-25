/* Геометрия кадра. Повторяет backend/vzhuh/layout.py и speech.py, чтобы предпросмотр совпадал с готовым роликом. */
export const W = 1080
export const H = 1920
const SPLIT_AT = 0.37
const even = (v) => Math.floor(Math.floor(v) / 2) * 2

export function cropTo(aspect, src, frame, focus = 0.5) {
  const have = (src.w * frame) / src.h
  if (have > aspect) {
    const w = (src.h * aspect) / frame
    const x = Math.min(Math.max(src.x + src.w * focus - w / 2, src.x), src.x + src.w - w)
    return { x, y: src.y, w, h: src.h }
  }
  const h = (src.w * frame) / aspect
  return { x: src.x, y: src.y + (src.h - h) / 2, w: src.w, h }
}

export function slots(kind, frame, cam, focus = 0.5) {
  const whole = { x: 0, y: 0, w: 1, h: 1 }
  if (kind === 'split' && cam) {
    const top = even(H * SPLIT_AT)
    return [
      { src: cropTo(W / top, cam, frame), dst: { x: 0, y: 0, w: W, h: top } },
      { src: cropTo(W / (H - top), whole, frame, focus), dst: { x: 0, y: top, w: W, h: H - top } },
    ]
  }
  if (kind === 'blur') {
    const h = even(W / frame)
    return [{ src: whole, dst: { x: 0, y: even((H - h) * 0.44), w: W, h } }]
  }
  return [{ src: cropTo(W / H, whole, frame, focus), dst: { x: 0, y: 0, w: W, h: H } }]
}

export function focusPast(cam, kind, frame) {
  if (!cam || kind === 'blur') return 0.5
  const { dst } = slots(kind, frame, cam).at(-1)
  const { w } = cropTo(dst.w / dst.h, { x: 0, y: 0, w: 1, h: 1 }, frame)
  return cam.x + cam.w / 2 < 0.5
    ? Math.min(Math.max(0.5, cam.x + cam.w + w / 2), 1 - w / 2)
    : Math.max(Math.min(0.5, cam.x - w / 2), w / 2)
}

const overlap = (a, b) => {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
  const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
  return (Math.max(w, 0) * Math.max(h, 0)) / (a.w * a.h)
}
const four = (v) => Math.round(v * 1e4) / 1e4

/** Где на готовом ролике лицо стримера: баннер его не закрывает. */
function face(kind, cam, frame, focus) {
  if (!cam) return null
  const { src: s, dst: d } = slots(kind, frame, cam, focus)[0]
  if (kind === 'split') return { x: d.x + d.w * 0.2, y: d.y + d.h * 0.08, w: d.w * 0.6, h: d.h * 0.76 }
  const left = Math.max(cam.x, s.x)
  const right = Math.min(cam.x + cam.w, s.x + s.w)
  if (right <= left) return null
  const [kx, ky] = [d.w / s.w, d.h / s.h]
  return { x: d.x + (left - s.x) * kx, y: d.y + (cam.y - s.y) * ky, w: (right - left) * kx, h: cam.h * ky }
}

/** Лучшее место для баннера: не на лице, не под кнопками площадок и не поверх субтитров. */
export function placeBanner(kind, aspect, uis, { cam = null, focus = 0.5, least = 0, frame = 16 / 9 } = {}) {
  let w = W * Math.max(0.8, least ? Math.min(least + 0.02, 1) : 0)
  let h = w / aspect
  const limit = H * 0.16
  if (h > limit && (w * limit) / h >= W * least) [w, h] = [(w * limit) / h, limit]
  const blocked = uis.flatMap(([top, right, bottom, left]) => [
    { x: 0, y: 0, w: W, h: top }, { x: 0, y: H - bottom, w: W, h: bottom },
    { x: W - right, y: H * 0.42, w: right, h: H * 0.58 }, { x: 0, y: 0, w: left, h: H },
  ])
  const who = face(kind, cam, frame, focus)
  const subs = { x: 90, y: Math.trunc(subtitlesY(kind, frame)) - 75, w: W - 180, h: 150 }
  const { dst } = slots(kind, frame, cam, focus)[0]
  const under = dst.y + dst.h
  const ys = { split: [under - h / 2, under + 12], blur: [dst.y - h - 28, under + 28], fill: [150, H * 0.62] }[kind !== 'split' || cam ? kind : 'fill']
  for (let y = 140; y < H - 380 - Math.trunc(h); y += 40) ys.push(y)
  const x = (W - w) / 2
  let best = Infinity
  let at = ys[0]
  ys.forEach((y, order) => {
    const box = { x, y, w, h }
    const cost = blocked.reduce((n, r) => n + overlap(box, r), 0) * 6 + (who ? overlap(box, who) * 5 : 0) + overlap(box, subs) * 3 + order * 0.004
    if (cost < best) [best, at] = [cost, y]
  })
  return { x: four(x / W), y: four(at / H), w: four(w / W), h: four(h / H) }
}

/** Вставка играет поверх замершего кадра: крупно и посередине. */
export function placeInsert(aspect) {
  let w = 0.9
  let h = (0.9 * W) / aspect / H
  if (h > 0.62) [w, h] = [Math.min((w * 0.62) / h, 0.9), 0.62]
  return { x: four((1 - w) / 2), y: four(Math.max(0.46 - h / 2, 0.08)), w: four(w), h: four(h) }
}

/** Когда рекламодатель разрешает остановить ролик. */
export const insertWindow = ([first, last], long) => (long < 20 ? [0, Math.max(long - 3, 0)] : [first, Math.min(last, long - 1)])

/** Соотношение сторон баннера вместе с полоской «Реклама» под ним. */
export const withLabel = (w, h, width) => w / (h + (34 * w) / (W * width))

export const subtitlesY = (kind, frame) =>
  kind === 'blur' ? slots('blur', frame, null)[0].dst.y + slots('blur', frame, null)[0].dst.h + 250 : H * (kind === 'split' ? 0.66 : 0.7)

/** Короткие строки субтитров: до трёх слов. */
export function groupWords(words) {
  const lines = []
  for (const word of words) {
    const line = lines.at(-1)
    const last = line?.at(-1)
    const size = line ? line.reduce((n, w) => n + w.w.length + 1, 0) : 0
    if (line && line.length < 3 && word.t - (last.t + last.d) < 0.7 && size + word.w.length <= 16 && !/[.!?]$/.test(last.w)) line.push(word)
    else lines.push([word])
  }
  return lines
}

/** Перенос крючка: строки похожей длины, предлоги не висят в конце. */
export function wrap(text, measure, width) {
  const words = text.replace(/(^|\s)(\S{1,2}) (?=\S)/g, '$1$2\u00a0').split(' ')
  const fill = (limit) => {
    const lines = []
    for (const word of words) {
      if (lines.length && measure(`${lines.at(-1)} ${word}`) <= limit) lines[lines.length - 1] += ` ${word}`
      else lines.push(word)
    }
    return lines
  }
  let best = fill(width)
  for (let limit = width; limit > width * 0.4; limit -= width * 0.04) {
    const tighter = fill(limit)
    if (tighter.length !== best.length) break
    best = tighter
  }
  return best
}

/** Что на площадке закрывают её кнопки и подпись: поля сверху, справа, снизу, слева. */
export function covered([top, right, bottom, left]) {
  const t = top / H
  const b = bottom / H
  return [
    { x: 0, y: 0, w: 1, h: t },
    { x: 0, y: 1 - b, w: 1, h: b },
    { x: 1 - right / W, y: 0.42, w: right / W, h: 0.58 - b },
    { x: 0, y: t, w: left / W, h: 1 - t - b },
  ]
}

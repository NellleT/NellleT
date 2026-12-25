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

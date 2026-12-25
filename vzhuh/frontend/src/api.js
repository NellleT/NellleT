/** Витрина: страница открыта по ссылке, без сервера за спиной. */
export const page = __PAGE__
let impl = null
if (__PAGE__) impl = (await import('./page/fake.js')).default

async function call(method, path, body) {
  if (impl) return impl.call(method, path, body)
  const form = body instanceof FormData
  let reply
  try {
    reply = await fetch(`/api${path}`, {
      method,
      headers: body && !form ? { 'Content-Type': 'application/json' } : {},
      body: form ? body : body && JSON.stringify(body),
    })
  } catch {
    throw new Error('Сервер не отвечает. Он запущен?')
  }
  const data = await reply.json().catch(() => ({}))
  if (!reply.ok) {
    const error = new Error(data.error ?? data.detail?.[0]?.msg ?? `Ошибка ${reply.status}`)
    error.status = reply.status
    throw error
  }
  return data
}

export const api = {
  get: (path) => call('GET', path),
  post: (path, body) => call('POST', path, body ?? {}),
  patch: (path, body) => call('PATCH', path, body),
  drop: (path) => call('DELETE', path),
}

export const media = {
  piece: (id) => (impl ? impl.media('piece', id) : `/media/piece/${id}`),
  frame: (id) => (impl ? impl.media('frame', id) : `/media/frame/${id}`),
  clip: (id, save = false) => (impl ? impl.media('clip', id) : `/media/clip/${id}${save ? '?save=true' : ''}`),
  ad: (id, stamp = '') => (impl ? impl.media('ad', id) : `/media/banner/${id}/video?${stamp}`),
  banner: (id, stamp = '') => (impl ? impl.media('banner', id) : `/media/banner/${id}?${stamp}`),
}

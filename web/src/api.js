const BASE = '/api/v1'

export async function api(path, options = {}) {
  const token = localStorage.getItem('orbit-token')
  const response = await fetch(`${BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
    ...options,
  })
  const text = await response.text()
  let payload = null
  try { payload = text ? JSON.parse(text) : null } catch { payload = text }
  if (!response.ok) {
    const message = payload?.detail || payload?.message || `HTTP ${response.status}`
    throw new Error(typeof message === 'string' ? message : JSON.stringify(message))
  }
  return payload
}

export const get = (path) => api(path)
export const post = (path, body) => api(path, { method: 'POST', body: JSON.stringify(body || {}) })
export const patch = (path, body) => api(path, { method: 'PATCH', body: JSON.stringify(body || {}) })
export const put = (path, body) => api(path, { method: 'PUT', body: JSON.stringify(body || {}) })
export const del = (path) => api(path, { method: 'DELETE' })

export async function loadAll(paths) {
  const results = await Promise.allSettled(paths.map((path) => get(path)))
  return Object.fromEntries(paths.map((path, index) => [
    path,
    results[index].status === 'fulfilled' ? results[index].value : [],
  ]))
}

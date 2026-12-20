// Talks to the game server, which serves this page from the same origin: the anonymous session
// (an HttpOnly cookie the page never sees), the state stream and the sabotages.

/** Creates the session, or reuses the one in the cookie. It has to exist before the WebSocket opens. */
export async function startSession() {
  const response = await fetch('/api/session', { method: 'POST', credentials: 'same-origin' })
  if (response.status === 429) return null // too many new sessions from this network: watch only
  if (!response.ok) throw new Error(`session: HTTP ${response.status}`)
  return response.json() // { nickname, sabotages_left, score }
}

/** Opens /ws and keeps it open, reconnecting with backoff. Returns a function that reconnects now. */
export function streamState({ onState, onConnection }) {
  const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`
  let socket, wait = 500, timer
  function open() {
    clearTimeout(timer)
    socket = new WebSocket(url)
    socket.onopen = () => { wait = 500; onConnection(true) }
    socket.onmessage = (message) => {
      const state = JSON.parse(message.data)
      if (state.type === 'state') onState(state)
    }
    socket.onclose = () => {
      onConnection(false)
      if (socket.replaced) return
      timer = setTimeout(open, wait)
      wait = Math.min(wait * 2, 5000)
    }
  }
  open()
  return () => { socket.replaced = true; socket.close(); open() }
}

/** POST /api/sabotage. Resolves to { ok: true, ... } or { ok: false, code, retryAfterMs }. */
export async function sabotage(kind) {
  try {
    const response = await fetch('/api/sabotage', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'content-type': 'application/json' }, body: JSON.stringify({ kind }),
    })
    const body = await response.json().catch(() => ({}))
    if (response.ok) return { ok: true, ...body }
    return { ok: false, code: body.error ?? `http_${response.status}`, retryAfterMs: body.retry_after_ms }
  } catch {
    return { ok: false, code: 'network' }
  }
}

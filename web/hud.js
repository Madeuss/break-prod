// Everything on the page around the 3D scene: status line, round clock, score, scoreboard and
// the sabotage buttons. In live mode the server decides; the page only shows what it said.
const $ = (id) => document.getElementById(id)
const BUTTONS = { 'kill-consumer': 'kill_consumer', burst: 'burst', poison: 'poison', duplicate: 'duplicate' }
const LIVE_LABELS = { kill_consumer: 'Kill a consumer', burst: 'Send a burst', poison: 'Poison message', duplicate: 'Duplicate an order' }
const REFUSALS = {
  cooldown: (seconds) => `Someone just did that: wait ${seconds} s`,
  recovery: () => 'Break between rounds: the system is recovering',
  session_quota: () => "You've used all your sabotages this round",
  ip_quota: () => 'Your network has used up its sabotages this round',
  consumer_down: () => 'Every consumer is already down',
  system_unavailable: () => "The system didn't answer: try again",
  too_many_requests: () => 'Easy there: too many clicks',
  no_session: () => 'Your session expired: try again',
  network: () => 'No connection to the server',
}
const clock = (ms) => { const s = Math.max(0, Math.ceil(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` }

export const refusal = (code, retryAfterMs) =>
  (REFUSALS[code] ?? (() => "That didn't work: try again"))(Math.ceil((retryAfterMs ?? 0) / 1000))

export function createHud({ live, onSabotage, offlineReason }) {
  let state = null, receivedAt = 0, player = null, pending = false
  for (const [id, kind] of Object.entries(BUTTONS)) {
    if (live) $(id).textContent = LIVE_LABELS[kind]
    $(id).onclick = async () => {
      if (!live) return onSabotage(kind)
      if (pending) return // one request at a time
      pending = true
      try { await onSabotage(kind) } finally { pending = false }
    }
  }
  $('mode').textContent = live ? '' : `Offline mode: everything here is simulated${offlineReason ? ` (${offlineReason})` : ''}`
  $('mode').hidden = live

  const hud = {
    setPlayer(p) { player = p },
    apply(next) { state = next; receivedAt = performance.now(); if (next.you) player = next.you },
    update(world) {
      $('status').textContent = world.status()
      if (!live) { $('points').textContent = `${world.points} pts`; return }
      const elapsed = performance.now() - receivedAt
      if (player) $('points').textContent = `${player.nickname} · ${player.score ?? 0} pts`
      else $('points').textContent = 'Just watching'
      if (!state) return
      const round = state.round, left = round.ends_in_ms - elapsed
      const playing = round.phase === 'playing'
      $('round').textContent = playing ? `Round ${round.number} · ${clock(left)}` : `Recovery break · ${clock(left)}`
      $('left').textContent = player ? `${player.sabotages_left} sabotage${player.sabotages_left === 1 ? '' : 's'} left this round` : ''
      const board = state.scoreboard.slice(0, 5).map((row, i) => `${i + 1}. ${row.nickname} · ${row.score}`).join('\n')
      if ($('board').textContent !== board) $('board').textContent = board
      for (const [id, kind] of Object.entries(BUTTONS)) {
        const wait = (state.cooldowns_ms[kind] ?? 0) - elapsed
        const button = $(id)
        button.disabled = pending || !player || !playing || player.sabotages_left <= 0 || wait > 0
        const label = wait > 0 ? `${LIVE_LABELS[kind]} · ${Math.ceil(wait / 1000)} s` : LIVE_LABELS[kind]
        if (button.textContent !== label) button.textContent = label
      }
    },
  }
  return hud
}

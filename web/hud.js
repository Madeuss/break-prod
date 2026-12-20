// Everything on the page around the 3D scene: status line, round clock, score, scoreboard and
// the sabotage buttons. In live mode the server decides; the page only shows what it said.
const $ = (id) => document.getElementById(id)
const BUTTONS = { 'kill-consumer': 'kill_consumer', burst: 'burst', poison: 'poison', duplicate: 'duplicate' }
const LIVE_LABELS = { kill_consumer: 'Derrubar um consumer', burst: 'Mandar uma rajada', poison: 'Mensagem podre', duplicate: 'Duplicar pedido' }
const REFUSALS = {
  cooldown: (seconds) => `Alguém acabou de fazer isso: espere ${seconds} s`,
  recovery: () => 'Pausa entre rodadas: o sistema está se recuperando',
  session_quota: () => 'Você já usou todas as sabotagens desta rodada',
  ip_quota: () => 'Sua rede já usou as sabotagens desta rodada',
  consumer_down: () => 'Os consumers já estão todos caídos',
  system_unavailable: () => 'O sistema não respondeu: tente de novo',
  too_many_requests: () => 'Calma: cliques demais',
  no_session: () => 'Sua sessão expirou: tente de novo',
  network: () => 'Sem conexão com o servidor',
}
const clock = (ms) => { const s = Math.max(0, Math.ceil(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` }

export const refusal = (code, retryAfterMs) =>
  (REFUSALS[code] ?? (() => 'Não deu certo: tente de novo'))(Math.ceil((retryAfterMs ?? 0) / 1000))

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
  $('mode').textContent = live ? '' : `Modo offline: tudo aqui é simulado${offlineReason ? ` (${offlineReason})` : ''}`
  $('mode').hidden = live

  const hud = {
    setPlayer(p) { player = p },
    apply(next) { state = next; receivedAt = performance.now(); if (next.you) player = next.you },
    update(world) {
      $('status').textContent = world.status()
      if (!live) { $('points').textContent = `${world.points} pts`; return }
      const elapsed = performance.now() - receivedAt
      if (player) $('points').textContent = `${player.nickname} · ${player.score ?? 0} pts`
      else $('points').textContent = 'Só assistindo'
      if (!state) return
      const round = state.round, left = round.ends_in_ms - elapsed
      const playing = round.phase === 'playing'
      $('round').textContent = playing ? `Rodada ${round.number} · ${clock(left)}` : `Pausa para recuperar · ${clock(left)}`
      $('left').textContent = player ? `${player.sabotages_left} sabotage${player.sabotages_left === 1 ? 'm' : 'ns'} nesta rodada` : ''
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

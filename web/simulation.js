// The offline mode: game rules made up in the browser, with no server and no Kafka.
// In live mode live-world.js takes its place and the real system is in charge.
import { LANES, PICKUP_X, createWorld, moveQueues, moveFlights, launch, walkTo, toQuarantine, discard, toBank } from './belt.js'

export function createSimulation() {
  const s = createWorld({
    owner: [0, 1, 2], points: 0, processed: 0,
    robots: LANES.map((z, i) => ({ id: i, z, down: 0, fall: 0, wait: 0, load: null, walking: false })),
  })
  let burst = 0, nextIn = 0, turn = 0, poisoned = 0, lastId = 0
  const charged = new Set()

  const send = ({ kind = 'normal', id = ++lastId, lane = turn++ % 3 } = {}) => launch(s, { kind, id }, lane)

  s.actions = {
    killConsumer() {
      const r = [1, 0, 2].map((i) => s.robots[i]).find((x) => !x.down)
      if (!r) return
      if (r.load) { s.queues[r.id].unshift(Object.assign(r.load, { x: PICKUP_X, y: 0.45 })); r.load = null }
      r.down = 10
      s.owner = s.owner.map((o, lane) => (o === r.id ? lane : o))
      s.notify(`Consumer ${r.id + 1} caiu`, 3)
      s.points += 50
    },
    burst() { burst = Math.min(100, burst + 50); s.notify('50 mil pedidos chegando'); s.points += 30 },
    poison() { poisoned++; s.notify('Mensagem podre a caminho'); s.points += 20 },
    duplicate() {
      const id = ++lastId, lane = turn++ % 3 // the same key always lands on the same partition
      for (let i = 0; i < 5; i++) setTimeout(() => send({ kind: 'duplicate', id, lane }), i * 180)
      s.notify('O mesmo pedido chegou 5 vezes'); s.points += 20
    },
  }

  s.step = (dt) => {
    s.now += dt
    nextIn -= dt
    if (nextIn <= 0) {
      nextIn = burst > 0 ? 0.05 : 0.8
      if (burst > 0) burst--
      send({ kind: poisoned > 0 ? 'poison' : 'normal' })
      if (poisoned > 0) poisoned--
    }
    moveFlights(s, dt)
    moveQueues(s, dt)

    for (const r of s.robots) {
      r.walking = false
      if (r.down) {
        r.fall = Math.min(1, r.fall + dt * 3)
        r.down -= dt
        // The broker only notices the fall after the session timeout. Here it is 3 s; Kafka's default is much longer.
        if (r.down < 7 && s.owner[r.id] === r.id) {
          const alive = s.robots.filter((x) => !x.down).sort((a, b) => Math.abs(a.id - r.id) - Math.abs(b.id - r.id))[0]
          if (alive) { s.owner[r.id] = alive.id; s.notify(`Consumer ${alive.id + 1} assumiu a partição ${r.id + 1}`, 3.5) }
        }
        if (r.down <= 0) { r.down = 0; s.owner[r.id] = r.id; s.notify(`Consumer ${r.id + 1} voltou`) }
        continue
      }
      r.fall = Math.max(0, r.fall - dt * 3)
      if (r.load) {
        r.wait -= dt
        if (r.wait > 0) continue
        const b = r.load
        r.load = null
        if (b.kind === 'poison') toQuarantine(s, r, b, '3 tentativas, foi para a quarentena')
        else if (b.kind === 'duplicate' && charged.has(b.id)) discard(s, r, b)
        else { charged.add(b.id); s.processed++; toBank(s, r, b) }
        continue
      }
      // Each partition has a single owner. An idle consumer does not help its neighbour.
      const mine = [0, 1, 2].filter((lane) => s.owner[lane] === r.id).sort((a, b) => s.queues[b].length - s.queues[a].length)
      if (!mine.length) continue
      const lane = s.queues[mine[0]].length ? mine[0] : r.id
      if (!walkTo(r, lane, dt)) continue
      const b = s.queues[lane][0]
      if (b && b.x >= PICKUP_X - 0.06) { s.queues[lane].shift(); r.load = b; r.wait = b.kind === 'poison' ? 1.6 : 0.45 }
    }
  }
  s.status = () => {
    const down = s.robots.filter((r) => r.down).length, n = s.total()
    if (down === 3) return 'Você quebrou a produção!'
    if (s.now < s.noticeUntil) return s.notice
    return `${down ? 'Consumer caído' : n > 14 ? 'Fila crescendo' : 'Tudo no ar'} · ${n} mil na fila`
  }
  s.screens = () => ({ queue: `${s.total()} mil`, processed: s.processed, quarantined: s.quarantined })
  return s
}

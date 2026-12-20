// Game rules with no Three.js at all. In the product the real Kafka is in charge:
// this module becomes the offline mode, and the live state comes over the WebSocket.
export const LANES = [-2.4, 0, 2.4] // z position of each partition
export const PICKUP_X = 2.3 // where the consumer picks the box up
export const PER_LAYER = 11
// a box leaves the store's door, goes into the hub's wall and comes back out at the far end of its partition's tunnel (x = TUNNEL_EXIT_X)
export const PATH = { store: [-4.6, 0.45, 7], overhead: [-4, 1.8, 5.8], kafka: [-5.2, 0.9, 3.4], bank: [6.1, 1.5, 0], quarantine: [0.4, 1.1, 5.4] }
export const TUNNEL_EXIT_X = -5.6

export function createSimulation() {
  const s = {
    now: 0, queues: [[], [], []], flying: [], owner: [0, 1, 2], points: 0, processed: 0, quarantined: 0,
    robots: LANES.map((z, i) => ({ id: i, z, down: 0, fall: 0, wait: 0, load: null, walking: false })),
    notice: '', noticeUntil: 0, lidOpenUntil: 0,
  }
  let burst = 0, nextIn = 0, turn = 0, poisoned = 0, lastId = 0
  const charged = new Set()

  const notify = (text, seconds = 3) => { s.notice = text; s.noticeUntil = s.now + seconds }

  function send({ kind = 'normal', id = ++lastId, lane = turn++ % 3 } = {}) {
    const box = { kind, id }
    s.flying.push({ box, from: PATH.store, via: PATH.overhead, to: PATH.kafka, t: 0, speed: 1.1, arc: 0,
      done: () => s.queues[lane].push(Object.assign(box, { x: TUNNEL_EXIT_X, y: 0.45 })) })
  }

  s.actions = {
    killConsumer() {
      const r = [1, 0, 2].map((i) => s.robots[i]).find((x) => !x.down)
      if (!r) return
      if (r.load) { s.queues[r.id].unshift(Object.assign(r.load, { x: PICKUP_X, y: 0.45 })); r.load = null }
      r.down = 10
      s.owner = s.owner.map((o, lane) => (o === r.id ? lane : o))
      notify(`Consumer ${r.id + 1} caiu`, 3)
      s.points += 50
    },
    burst() { burst = Math.min(100, burst + 50); notify('50 mil pedidos chegando'); s.points += 30 },
    poison() { poisoned++; notify('Mensagem podre a caminho'); s.points += 20 },
    duplicate() {
      const id = ++lastId, lane = turn++ % 3 // the same key always lands on the same partition
      for (let i = 0; i < 5; i++) setTimeout(() => send({ kind: 'duplicate', id, lane }), i * 180)
      notify('O mesmo pedido chegou 5 vezes'); s.points += 20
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
    for (const f of s.flying) { f.t += dt * f.speed; if (f.t >= 1) f.done?.() }
    s.flying = s.flying.filter((f) => f.t < 1)

    for (const queue of s.queues) queue.forEach((b, i) => {
      const x = PICKUP_X - (i % PER_LAYER) * 0.5, y = 0.45 + Math.floor(i / PER_LAYER) * 0.42
      b.x = b.x < x ? Math.min(x, b.x + dt * 4) : x
      b.y += (y - b.y) * Math.min(1, dt * 9)
    })

    for (const r of s.robots) {
      r.walking = false
      if (r.down) {
        r.fall = Math.min(1, r.fall + dt * 3)
        r.down -= dt
        // The broker only notices the fall after the session timeout. Here it is 3 s; Kafka's default is much longer.
        if (r.down < 7 && s.owner[r.id] === r.id) {
          const alive = s.robots.filter((x) => !x.down).sort((a, b) => Math.abs(a.id - r.id) - Math.abs(b.id - r.id))[0]
          if (alive) { s.owner[r.id] = alive.id; notify(`Consumer ${alive.id + 1} assumiu a partição ${r.id + 1}`, 3.5) }
        }
        if (r.down <= 0) { r.down = 0; s.owner[r.id] = r.id; notify(`Consumer ${r.id + 1} voltou`) }
        continue
      }
      r.fall = Math.max(0, r.fall - dt * 3)
      if (r.load) {
        r.wait -= dt
        if (r.wait > 0) continue
        const b = r.load
        r.load = null
        const from = [2.75, 0.8, r.z] // in the robot's hands, in front of it
        if (b.kind === 'poison') {
          const speed = 0.9 // the trip takes 1 / speed seconds: the lid waits for the box and closes half a second later
          s.lidOpenUntil = s.now + 1 / speed + 0.5
          notify('3 tentativas, foi para a quarentena', 3.5)
          s.flying.push({ box: b, from, to: PATH.quarantine, t: 0, speed, arc: 1.6, done: () => s.quarantined++ })
        } else if (b.kind === 'duplicate' && charged.has(b.id)) {
          notify('Repetido: já foi cobrado, ignorado')
          s.flying.push({ box: b, from, to: [2.75, 2.6, r.z], t: 0, speed: 1.8, arc: 0, fades: true })
        } else {
          charged.add(b.id); s.processed++
          s.flying.push({ box: b, from, to: PATH.bank, via: [2.75, 4.2, r.z], t: 0, speed: 1.3, arc: 0 })
        }
        continue
      }
      // Each partition has a single owner. An idle consumer does not help its neighbour.
      const mine = [0, 1, 2].filter((lane) => s.owner[lane] === r.id).sort((a, b) => s.queues[b].length - s.queues[a].length)
      if (!mine.length) continue
      const lane = s.queues[mine[0]].length ? mine[0] : r.id
      const dz = LANES[lane] - r.z
      if (Math.abs(dz) > 0.04) { r.z += Math.sign(dz) * Math.min(Math.abs(dz), dt * 5.5); r.walking = true; continue }
      const b = s.queues[lane][0]
      if (b && b.x >= PICKUP_X - 0.06) { s.queues[lane].shift(); r.load = b; r.wait = b.kind === 'poison' ? 1.6 : 0.45 }
    }
  }
  s.total = () => s.queues.reduce((a, q) => a + q.length, 0)
  s.status = () => {
    const down = s.robots.filter((r) => r.down).length, n = s.total()
    if (down === 3) return 'Você quebrou a produção!'
    if (s.now < s.noticeUntil) return s.notice
    return `${down ? 'Consumer caído' : n > 14 ? 'Fila crescendo' : 'Tudo no ar'} · ${n} mil na fila`
  }
  return s
}

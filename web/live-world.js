// The live mode: turns the state the game server streams (ten times a second) into the same
// world the scene draws in offline mode. Nothing here is made up: a box comes in when a partition's
// end offset moves, leaves when the group commits, a robot falls when its process stops answering,
// and walks to another belt when the group gives it that partition.
import { LANES, PICKUP_X, TUNNEL_EXIT_X, slot, createWorld, moveQueues, moveFlights, launch, walkTo, toQuarantine, discard, toBank } from './belt.js'

export const MESSAGES_PER_BOX = 10
export const MAX_BOXES_PER_LANE = 66 // six layers; whatever is beyond that is only counted
const LAUNCH_GAP = 0.05 // seconds between two boxes leaving the store
const HANDLE_SECONDS = 0.45
const POISON_SECONDS = 1.6 // about what the real retries take before the dead letter queue
const MAX_OWED = 8 // boxes a lane may owe before they leave the belt with no robot carrying them
const MAX_UNLAUNCHED = 30 // boxes waiting at the store before they skip the flight (after a hidden tab, say)
const MAX_SPECIALS = 5

const ease = (a, b, dt, v) => a + (b - a) * Math.min(1, dt * v)

export function createLiveWorld({ messagesPerBox = MESSAGES_PER_BOX } = {}) {
  const w = createWorld({
    owner: [null, null, null], connected: false, healthy: true, state: null,
    lag: 0, shownLag: 0, shownProcessed: 0,
    robots: LANES.map((z, i) => ({ id: i, z, down: false, fall: 0, wait: 0, load: null, walking: false,
      name: null, away: false, killedBy: null })),
  })
  // Per lane: offsets seen so far (in boxes) and the boxes still to show coming in or going out.
  // Invariant: queue + hidden + arriving + toLaunch - toTake = sent - taken.
  const lanes = LANES.map(() => ({ sent: null, taken: null, toLaunch: 0, toTake: 0, hidden: 0, arriving: 0,
    specials: [], deadLettered: null, duplicates: null }))
  let launchIn = 0, lastEvent = null

  const robotNumber = (name) => w.robots.findIndex((r) => r.name === name) + 1

  function reset(id, sent, taken) {
    const lane = lanes[id], backlog = sent - taken, shown = Math.min(backlog, MAX_BOXES_PER_LANE)
    w.flying = w.flying.filter((f) => f.lane !== id)
    w.queues[id] = Array.from({ length: shown }, (_, i) => ({ kind: 'normal', ...slot(i) }))
    Object.assign(lane, { sent, taken, toLaunch: 0, toTake: 0, arriving: 0, hidden: backlog - shown })
  }

  function describe(event) {
    const who = event.nickname
    if (event.kind === 'kill_consumer') return `${who} derrubou o consumer ${robotNumber(event.target)}`
    if (event.kind === 'burst') return `${who} mandou ${event.count} pedidos de uma vez`
    if (event.kind === 'poison') return `${who} mandou uma mensagem podre`
    return `${who} duplicou um pedido`
  }

  w.apply = (state) => {
    const first = w.state === null
    w.state = state
    w.healthy = state.healthy
    state.consumers.slice(0, LANES.length).forEach((c, i) => { w.robots[i].name = c.name })

    const newest = Math.max(0, ...(state.events ?? []).map((e) => e.id))
    if (lastEvent === null || newest < lastEvent) lastEvent = newest // first state, or the server restarted
    for (const event of state.events ?? []) {
      if (event.id <= lastEvent) continue
      w.notify(describe(event), 3.5)
      const victim = w.robots.find((r) => r.name === event.target)
      if (event.kind === 'kill_consumer' && victim) victim.killedBy = w.now
    }
    lastEvent = newest

    for (const p of state.partitions.slice(0, LANES.length)) {
      const lane = lanes[p.id]
      const owner = p.owner == null ? null : w.robots.findIndex((r) => r.name === p.owner)
      const next = owner === -1 ? null : owner
      if (!first && next !== null && next !== w.owner[p.id]) w.notify(`Consumer ${next + 1} assumiu a partição ${p.id + 1}`, 3.5)
      w.owner[p.id] = next

      const sent = Math.floor(p.end_offset / messagesPerBox), taken = Math.floor(p.committed_offset / messagesPerBox)
      if (lane.sent === null || sent < lane.sent || taken < lane.taken) reset(p.id, sent, taken)
      else {
        lane.toLaunch += sent - lane.sent
        lane.toTake += taken - lane.taken
        lane.sent = sent
        lane.taken = taken
      }
      // A poison message or a blocked duplicate gets a box of its own, which the owner deals with next.
      if (lane.deadLettered !== null) for (let i = lane.deadLettered; i < p.dead_lettered && lane.specials.length < MAX_SPECIALS; i++) lane.specials.push({ kind: 'poison' })
      if (lane.duplicates !== null && p.duplicates_blocked >= lane.duplicates) {
        for (let i = lane.duplicates; i < p.duplicates_blocked && lane.specials.length < MAX_SPECIALS; i++) lane.specials.push({ kind: 'duplicate' })
      }
      lane.deadLettered = p.dead_lettered
      lane.duplicates = p.duplicates_blocked // counted per round: it goes back to zero when a round starts
    }

    state.consumers.slice(0, LANES.length).forEach((c, i) => {
      const r = w.robots[i], down = !c.process_up
      if (first) {
        r.fall = down ? 1 : 0
        r.away = down
        const home = w.owner.indexOf(i)
        r.z = LANES[home === -1 ? i : home]
      } else if (down && !r.down) {
        r.away = true
        if (r.load) { deliver(r, r.load); r.load = null } // it was already done with: the group had committed it
        if (r.killedBy === null || w.now - r.killedBy > 3) w.notify(`Consumer ${i + 1} caiu`)
      } else if (r.away && !down && c.in_group) {
        r.away = false
        w.notify(`Consumer ${i + 1} voltou`)
      }
      r.down = down
    })

    w.lag = state.partitions.reduce((a, p) => a + p.lag, 0)
    if (first) { w.shownLag = w.lag; w.shownProcessed = state.processed; w.quarantined = state.dlq_total }
    if (state.processed < w.shownProcessed - 1) w.shownProcessed = state.processed // a new round started
  }

  function deliver(r, box) {
    if (box.kind === 'poison') toQuarantine(w, r, box, '5 tentativas, foi para a quarentena')
    else if (box.kind === 'duplicate') discard(w, r, box)
    else toBank(w, r, box)
  }

  /** Keeps each lane honest when the animation falls behind the real system. */
  function settle(id) {
    const lane = lanes[id], queue = w.queues[id]
    // Consumed before its box even reached the belt (normal pace: a box lives a fraction of a second).
    while (lane.toTake > 0 && !queue.length && !lane.arriving && (lane.hidden || lane.toLaunch)) {
      if (lane.hidden) lane.hidden--
      else lane.toLaunch--
      lane.toTake--
    }
    // Far behind (a draining burst, an owner the state has not caught up with): boxes leave on their own.
    while (lane.toTake > MAX_OWED) {
      if (lane.hidden) lane.hidden--
      else if (queue.length) queue.shift()
      else if (lane.toLaunch) lane.toLaunch--
      else break // the rest is still flying in
      lane.toTake--
    }
    if (lane.toTake > 0 && !queue.length && !lane.arriving && !lane.toLaunch && !lane.hidden) lane.toTake = 0
    while (lane.toLaunch > MAX_UNLAUNCHED) { lane.toLaunch--; lane.hidden++ }
    while (lane.hidden && queue.length + lane.arriving < MAX_BOXES_PER_LANE) {
      queue.push({ kind: 'normal', x: TUNNEL_EXIT_X, y: 0.45 })
      lane.hidden--
    }
  }

  w.step = (dt) => {
    w.now += dt
    launchIn = Math.max(-LAUNCH_GAP, launchIn - dt)
    while (launchIn <= 0) {
      const id = [0, 1, 2].filter((i) => lanes[i].toLaunch > 0).sort((a, b) => lanes[b].toLaunch - lanes[a].toLaunch)[0]
      if (id === undefined) break
      const lane = lanes[id]
      lane.toLaunch--
      if (w.queues[id].length + lane.arriving >= MAX_BOXES_PER_LANE) lane.hidden++
      else { lane.arriving++; launch(w, { kind: 'normal' }, id, () => lane.arriving--) }
      launchIn += LAUNCH_GAP
    }
    for (let id = 0; id < lanes.length; id++) settle(id)
    moveFlights(w, dt)
    moveQueues(w, dt)

    for (const r of w.robots) {
      r.walking = false
      if (r.down) { r.fall = Math.min(1, r.fall + dt * 3); continue }
      r.fall = Math.max(0, r.fall - dt * 3)
      if (r.load) {
        r.wait -= dt
        if (r.wait > 0) continue
        deliver(r, r.load)
        r.load = null
        continue
      }
      // Each partition has a single owner. An idle consumer does not help its neighbour.
      const mine = [0, 1, 2].filter((id) => w.owner[id] === r.id)
      const work = (id) => lanes[id].specials.length + (w.queues[id].length ? lanes[id].toTake : 0)
      const busy = mine.filter((id) => work(id) > 0).sort((a, b) => work(b) - work(a))
      // with nothing to carry yet, it waits by its longest queue, or at home
      const waiting = mine.filter((id) => w.queues[id].length).sort((a, b) => w.queues[b].length - w.queues[a].length)
      const id = busy[0] ?? waiting[0] ?? (mine.includes(r.id) ? r.id : mine[0])
      if (id === undefined || !walkTo(r, id, dt)) continue
      const lane = lanes[id], box = w.queues[id][0]
      if (lane.specials.length) {
        r.load = lane.specials.shift()
        r.wait = r.load.kind === 'poison' ? POISON_SECONDS : HANDLE_SECONDS
      } else if (lane.toTake > 0 && box && box.x >= PICKUP_X - 0.06) {
        w.queues[id].shift()
        lane.toTake--
        r.load = box
        r.wait = HANDLE_SECONDS / Math.min(3, 1 + lane.toTake / 4) // hurries when the group is ahead of it
      }
    }

    w.shownLag = ease(w.shownLag, w.lag, dt, 4)
    if (w.state) w.shownProcessed = ease(w.shownProcessed, w.state.processed, dt, 4)
  }

  w.status = () => {
    if (!w.connected) return 'Reconectando ao servidor…'
    if (!w.state) return 'Carregando…'
    if (!w.healthy) return 'Sem leitura do sistema: mostrando a última'
    const down = w.robots.filter((r) => r.down).length, lag = Math.round(w.shownLag)
    if (down === LANES.length) return 'A produção quebrou!'
    if (w.now < w.noticeUntil) return w.notice
    return `${down ? 'Consumer caído' : lag > 150 ? 'Fila crescendo' : 'Tudo no ar'} · ${lag} na fila`
  }
  w.screens = () => ({ queue: `${Math.round(w.shownLag)}`, processed: Math.round(w.shownProcessed), quarantined: w.quarantined })
  // For tests: the bookkeeping of one lane.
  w.lane = (id) => ({ ...lanes[id], specials: lanes[id].specials.length })
  return w
}

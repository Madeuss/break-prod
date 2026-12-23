// The conveyor mechanics both worlds share, the simulated one and the live one: where things
// are, how boxes move, and where a robot sends the box it picked up. No Three.js here.
export const LANES = [-2.4, 0, 2.4] // z position of each partition
export const PICKUP_X = 2.3 // where the consumer picks the box up
export const PER_LAYER = 11
// a box leaves the store's door, goes into the hub's wall and comes back out at the far end of its partition's tunnel (x = TUNNEL_EXIT_X)
export const PATH = { store: [-4.6, 0.45, 7], overhead: [-4, 1.8, 5.8], kafka: [-5.2, 0.9, 3.4], bank: [6.1, 1.5, 0], quarantine: [0.4, 1.1, 5.4] }
export const TUNNEL_EXIT_X = -5.6

/** Where the i-th box of a lane rests: a row along the belt, stacked in layers once the row is full. */
export const slot = (i) => ({ x: PICKUP_X - (i % PER_LAYER) * 0.5, y: 0.45 + Math.floor(i / PER_LAYER) * 0.42 })

/** World fields used here: now, queues, flying, lidOpenUntil, quarantined, notice, noticeUntil. */
export function createWorld(extra) {
  const w = { now: 0, queues: [[], [], []], flying: [], lidOpenUntil: 0, quarantined: 0, notice: '', noticeUntil: 0, ...extra }
  w.notify = (text, seconds = 3) => { w.notice = text; w.noticeUntil = w.now + seconds }
  w.total = () => w.queues.reduce((a, q) => a + q.length, 0)
  return w
}

export function moveQueues(w, dt) {
  for (const queue of w.queues) queue.forEach((b, i) => {
    const { x, y } = slot(i)
    b.x = b.x < x ? Math.min(x, b.x + dt * 4) : x
    b.y += (y - b.y) * Math.min(1, dt * 9)
  })
}

export function moveFlights(w, dt) {
  for (const f of w.flying) { f.t += dt * f.speed; if (f.t >= 1) f.done?.() }
  w.flying = w.flying.filter((f) => f.t < 1)
}

/** From the store's door, through the hub, onto the belt of `lane`. */
export function launch(w, box, lane, landed) {
  w.flying.push({ box, lane, from: PATH.store, via: PATH.overhead, to: PATH.kafka, t: 0, speed: 1.1, arc: 0,
    done: () => { w.queues[lane].push(Object.assign(box, { x: TUNNEL_EXIT_X, y: 0.45 })); landed?.() } })
}

/** Moves the robot toward the lane; true once it is standing there. */
export function walkTo(r, lane, dt) {
  const dz = LANES[lane] - r.z
  if (Math.abs(dz) > 0.04) { r.z += Math.sign(dz) * Math.min(Math.abs(dz), dt * 5.5); r.walking = true; return false }
  return true
}

const hands = (r) => [2.75, 0.8, r.z] // in the robot's hands, in front of it

export function toQuarantine(w, r, box, notice) {
  const speed = 0.9 // the trip takes 1 / speed seconds: the lid waits for the box and closes half a second later
  w.lidOpenUntil = w.now + 1 / speed + 0.5
  w.notify(notice, 3.5)
  w.flying.push({ box, from: hands(r), to: PATH.quarantine, t: 0, speed, arc: 1.6, done: () => w.quarantined++ })
}

export function discard(w, r, box) {
  w.notify('Duplicate: already charged, skipped')
  w.flying.push({ box, from: hands(r), to: [2.75, 2.6, r.z], t: 0, speed: 1.8, arc: 0, fades: true })
}

export function toBank(w, r, box) {
  w.flying.push({ box, from: hands(r), to: PATH.bank, via: [2.75, 4.2, r.z], t: 0, speed: 1.3, arc: 0 })
}

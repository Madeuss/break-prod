// node --test web/tests   (Node 22+, no dependencies)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createLiveWorld, MAX_BOXES_PER_LANE } from '../live-world.js'
import { LANES } from '../belt.js'

const NAMES = ['consumer-1', 'consumer-2', 'consumer-3']

/** A state shaped like the game server's, with offsets in messages (10 per box). */
function state({ ends = [0, 0, 0], commits = ends, owners = NAMES, up = [true, true, true], inGroup = up,
  dead = [0, 0, 0], dups = [0, 0, 0], events = [], processed = 0, dlq = 0 } = {}) {
  return {
    type: 'state', healthy: true, processed, dlq_total: dlq, events,
    round: { number: 1, phase: 'playing', ends_in_ms: 60000 },
    partitions: [0, 1, 2].map((id) => ({ id, owner: owners[id], end_offset: ends[id], committed_offset: commits[id],
      lag: ends[id] - commits[id], dead_lettered: dead[id], duplicates_blocked: dups[id] })),
    consumers: NAMES.map((name, i) => ({ name, process_up: up[i], in_group: inGroup[i], partitions: [] })),
  }
}

function run(world, seconds) {
  for (let i = 0; i < seconds * 30; i++) world.step(1 / 30)
}

function live(first) {
  const world = createLiveWorld()
  world.connected = true
  world.apply(first)
  return world
}

/** queue + hidden + arriving + toLaunch - toTake must always equal what Kafka says is waiting. */
function assertBooks(world, backlogs) {
  backlogs.forEach((backlog, id) => {
    const lane = world.lane(id)
    assert.equal(world.queues[id].length + lane.hidden + lane.arriving + lane.toLaunch - lane.toTake, backlog, `lane ${id}`)
  })
}

test('the first state puts the lag on the belts, one box per ten messages, without animating it', () => {
  const world = live(state({ ends: [1000, 1250, 980], commits: [1000, 1200, 900] }))
  assert.deepEqual(world.queues.map((q) => q.length), [0, 5, 8])
  assert.equal(world.flying.length, 0)
  assert.equal(world.status(), 'Tudo no ar · 130 na fila')
})

test('written messages fly in from the store, committed ones go to the bank in the owner\'s hands', () => {
  const world = live(state({ ends: [100, 100, 100] }))
  world.apply(state({ ends: [100, 150, 100], commits: [100, 100, 100] }))
  run(world, 3)
  assert.equal(world.queues[1].length, 5)
  assertBooks(world, [0, 5, 0])

  world.apply(state({ ends: [100, 150, 100], commits: [100, 130, 100] }))
  let toBank = 0
  for (let i = 0; i < 90; i++) {
    world.step(1 / 30)
    toBank = Math.max(toBank, world.flying.filter((f) => f.to[0] > 6).length)
  }
  assert.equal(world.queues[1].length, 2)
  assert.ok(toBank >= 1, 'a box was carried to the bank')
  assertBooks(world, [0, 2, 0])
})

test('a fallen consumer falls on screen, its partition moves on, and it comes back', () => {
  const world = live(state({ ends: [100, 100, 100] }))
  world.apply(state({ ends: [100, 100, 100], up: [true, false, true] }))
  assert.equal(world.status(), 'Consumer 2 caiu')
  run(world, 0.5)
  assert.equal(world.robots[1].fall, 1)

  world.apply(state({ ends: [100, 180, 100], commits: [100, 100, 100], owners: ['consumer-1', 'consumer-1', 'consumer-3'], up: [true, false, true] }))
  assert.equal(world.status(), 'Consumer 1 assumiu a partição 2')
  run(world, 4)
  assert.ok(Math.abs(world.robots[0].z - LANES[1]) < 0.05, 'consumer 1 walked over to the belt that piled up')

  world.apply(state({ ends: [100, 180, 100], commits: [100, 180, 100], owners: ['consumer-1', 'consumer-2', 'consumer-3'] }))
  assert.equal(world.status(), 'Consumer 2 voltou')
  run(world, 1)
  assert.equal(world.robots[1].fall, 0)
})

test('a kill from a player is told by name, and the fall does not hide it', () => {
  const world = live(state({ events: [{ id: 7, kind: 'burst', nickname: 'Antiga', count: 600 }] }))
  assert.notEqual(world.status(), 'Antiga mandou 600 pedidos de uma vez', 'events from before the page opened stay quiet')
  world.apply(state({ events: [{ id: 8, kind: 'kill_consumer', nickname: 'Capivara Audaz', target: 'consumer-3' }] }))
  world.apply(state({ up: [true, true, false] }))
  assert.equal(world.status(), 'Capivara Audaz derrubou o consumer 3')
})

test('a poison message goes to the quarantine and a blocked duplicate vanishes', () => {
  const world = live(state({ ends: [10, 10, 10], dlq: 4 }))
  assert.equal(world.quarantined, 4)
  world.apply(state({ ends: [10, 10, 10], dead: [0, 0, 1], dlq: 5 }))
  run(world, 0.2)
  assert.equal(world.robots[2].load?.kind, 'poison')
  run(world, 1.6)
  assert.equal(world.status(), '5 tentativas, foi para a quarentena')
  run(world, 1.5)
  assert.equal(world.quarantined, 5)

  world.apply(state({ ends: [10, 10, 10], dead: [0, 0, 1], dups: [1, 0, 0] }))
  run(world, 0.6)
  assert.equal(world.status(), 'Repetido: já foi cobrado, ignorado')
})

test('duplicates going back to zero at a new round add no boxes', () => {
  const world = live(state({ dups: [3, 0, 0] }))
  world.apply(state({ dups: [0, 0, 0] }))
  world.apply(state({ dups: [1, 0, 0] }))
  assert.equal(world.lane(0).specials, 1)
})

test('a burst drained faster than the robots can carry keeps the belts true to the lag', () => {
  const world = live(state({ ends: [0, 0, 0] }))
  world.apply(state({ ends: [200, 200, 200], commits: [0, 0, 0] }))
  run(world, 1)
  for (let commit = 20; commit <= 200; commit += 20) {
    world.apply(state({ ends: [200, 200, 200], commits: [commit, commit, commit] }))
    run(world, 0.5)
    const backlog = (200 - commit) / 10
    assertBooks(world, [backlog, backlog, backlog])
  }
  run(world, 3)
  assert.deepEqual(world.queues.map((q) => q.length), [0, 0, 0])
})

test('updates that piled up while the tab was hidden do not replay as hundreds of flights', () => {
  const world = live(state({ ends: [0, 0, 0] }))
  for (let end = 100; end <= 3000; end += 100) world.apply(state({ ends: [end, end, end], commits: [0, 0, 0] }))
  run(world, 0.1)
  assert.ok(world.flying.length < 10)
  assertBooks(world, [300, 300, 300])
  run(world, 3)
  assert.equal(world.queues[0].length, MAX_BOXES_PER_LANE)
})

test('offsets that go backwards (the topic was recreated) start the lane over', () => {
  const world = live(state({ ends: [500, 500, 500], commits: [400, 400, 400] }))
  world.apply(state({ ends: [30, 0, 0], commits: [0, 0, 0] }))
  assert.deepEqual(world.queues.map((q) => q.length), [3, 0, 0])
  assertBooks(world, [3, 0, 0])
})

test('without a connection the page says so instead of pretending', () => {
  const world = live(state())
  world.connected = false
  assert.equal(world.status(), 'Reconectando ao servidor…')
  world.connected = true
  world.apply(state({ up: [false, false, false] }))
  assert.equal(world.status(), 'A produção quebrou!')
})

import * as T from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { LANES } from './belt.js'
import { createSimulation } from './simulation.js'
import { createLiveWorld } from './live-world.js'
import { startSession, streamState, sabotage } from './live.js'
import { createHud, refusal } from './hud.js'

// Live by default, against the game server that served this page. ?offline runs the simulation,
// and so does ?manual, which moves the clock by hand. If there is no server the page says so on screen:
// a robot that falls in live mode is a consumer that fell on the server, never a made-up one.
const params = new URLSearchParams(location.search)
async function chooseMode() {
  if (params.has('offline') || params.has('manual')) return { live: false }
  try {
    return { live: true, player: await startSession() }
  } catch {
    return { live: false, reason: 'servidor fora do ar' }
  }
}
const choosingMode = chooseMode()

const COLORS = { cream: '#e9dfc8', teal: '#7eb1a5', orange: '#e87b2e', dark: '#39424d', screen: '#17202b', light: '#6fe3f0', purple: '#9b7cc0', box: '#d9a35c' }
const $ = (id) => document.getElementById(id)
const renderer = new T.WebGLRenderer({ antialias: true })
renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
renderer.shadowMap.enabled = true
renderer.shadowMap.type = T.PCFSoftShadowMap
document.body.prepend(renderer.domElement)

const scene = new T.Scene()
scene.background = new T.Color('#e6ebe6')
const camera = new T.PerspectiveCamera(30, 1, 0.1, 100)
const orbit = new OrbitControls(camera, renderer.domElement)
orbit.enablePan = false
orbit.maxPolarAngle = 1.35
orbit.target.set(-1.2, 1, 1.4)
scene.add(new T.HemisphereLight('#ffffff', '#c9bda8', 2.1))
const sun = new T.DirectionalLight('#fff3df', 2.2)
sun.position.set(5, 12, 8)
sun.castShadow = true
sun.shadow.mapSize.set(2048, 2048)
sun.shadow.normalBias = 0.02
Object.assign(sun.shadow.camera, { left: -12, right: 12, top: 12, bottom: -12 })
scene.add(sun)

const material = (color) => new T.MeshStandardMaterial({ color, roughness: 0.8 })
function block(w, h, d, color, x, y, z, parent = scene) {
  const m = new T.Mesh(new T.BoxGeometry(w, h, d), material(color))
  m.position.set(x, y, z)
  m.castShadow = m.receiveShadow = true
  parent.add(m)
  return m
}
const ground = new T.Mesh(new T.CylinderGeometry(11.5, 11.5, 0.5, 64), material('#d3dccf'))
ground.position.y = -0.25
ground.receiveShadow = true
scene.add(ground)

// ---------- screens drawn in code ----------
function screen(width, height, draw) {
  const c = Object.assign(document.createElement('canvas'), { width, height })
  const tex = new T.CanvasTexture(c)
  tex.colorSpace = T.SRGBColorSpace
  tex.flipY = false // glTF UV convention
  let previous
  const mat = new T.MeshBasicMaterial({ map: tex })
  mat.show = (...v) => {
    if (previous === v.join()) return
    previous = v.join()
    const x = c.getContext('2d')
    x.fillStyle = COLORS.screen
    x.fillRect(0, 0, width, height)
    x.fillStyle = x.strokeStyle = COLORS.light
    x.textAlign = 'center'
    x.lineCap = 'round'
    draw(x, ...v)
    tex.needsUpdate = true
  }
  return mat
}
const text = (x, t, px, y, width) => { x.font = `bold ${px}px system-ui`; x.fillText(t, width / 2, y) }
const face = screen.bind(null, 512, 340, (x, mood) => {
  if (mood === 'down') x.strokeStyle = '#ff7a6b'
  x.lineWidth = 20
  for (const X of [160, 352]) {
    x.beginPath()
    if (mood === 'down') { x.moveTo(X - 34, 115); x.lineTo(X + 34, 183); x.moveTo(X + 34, 115); x.lineTo(X - 34, 183); x.stroke() }
    else { x.ellipse(X, 150, 32, mood === 'panic' ? 54 : mood === 'blinking' ? 5 : 44, 0, 0, 7); x.fill() }
  }
  x.beginPath()
  if (mood === 'down') { x.moveTo(216, 255); x.quadraticCurveTo(256, 225, 296, 255) }
  else if (mood === 'panic') x.ellipse(256, 245, 16, 20, 0, 0, 7)
  else x.arc(256, 215, 36, 0.3, 2.84)
  x.stroke()
})
const numberScreen = screen.bind(null, 512, 300, (x, t) => text(x, t, 200, 222, 512))
const panel = screen.bind(null, 1024, 476, (x, a, b) => { text(x, a, 230, 265, 1024); text(x, b, 90, 395, 1024) })

// ---------- models ----------
// The asset files and the node names inside them ('tela', 'tampa', 'bracoE'…) are still in Portuguese:
// they come from the Tripo pipeline in ferramentas/ and change together with it.
const loader = new GLTFLoader()
async function loadModel(name) {
  try {
    const { scene: model } = await loader.loadAsync(`../assets/modelos/${name}.glb`)
    model.traverse((o) => { if (o.isMesh && !o.name.startsWith('contorno')) o.castShadow = o.receiveShadow = true })
    return model
  } catch { return null } // piece not generated yet: a block stands in for it
}
const [mRobot, mStore, mBank, mKafka, mStation, mQuarantine, mBug] =
  await Promise.all(['robo', 'loja', 'banco', 'kafka', 'estacao', 'quarentena', 'bug'].map(loadModel))

function place(obj, x, z, scale, turn) { obj.position.set(x, 0, z); obj.scale.setScalar(scale); obj.rotation.y = turn; scene.add(obj); return obj }

const storeScreen = panel(), bankScreen = panel(), kafkaScreen = panel(), quarantineScreen = numberScreen()
// the store sits next to the hub, with its door facing the game
place(mStore, -6.4, 7, 3, Math.PI / 2).getObjectByName('tela').material = storeScreen
place(mBank, 7.1, 0, 2.3, -0.75).getObjectByName('tela').material = bankScreen
const bankLights = ['luz1', 'luz2', 'luz3'].map((n) => (mBank.getObjectByName(n).material = new T.MeshBasicMaterial()))

// hub: its three front doors, 2.4 m apart, face +x and sit at the end of the belts.
// In the model the doors are 0.274 apart and the tunnel runs from z 0.33 (mouth) to 0.04 (far end).
const KAFKA = { x: -6.2, scale: 2.4 / 0.274 }
place(mKafka, KAFKA.x, 0, KAFKA.scale, Math.PI / 2).getObjectByName('tela').material = kafkaScreen
// the belts start at the far end of the tunnels: the box comes out of the hub
const BELT = { from: KAFKA.x + 0.05 * KAFKA.scale, to: 2.5 }
for (const z of LANES) {
  const length = BELT.to - BELT.from, x = (BELT.from + BELT.to) / 2
  block(length, 0.2, 1, COLORS.cream, x, 0.1, z)
  block(length, 0.04, 0.8, COLORS.dark, x, 0.22, z)
}
let lid
if (mQuarantine) {
  place(mQuarantine, 0.4, 5.5, 1.5, 0)
  lid = mQuarantine.getObjectByName('tampa')
  const t = mQuarantine.getObjectByName('tela'); if (t) t.material = quarantineScreen
} else {
  block(1.6, 0.8, 1, COLORS.purple, 0.4, 0.45, 5.5)
  const hinge = new T.Group(); hinge.position.set(0.4, 0.87, 5); scene.add(hinge)
  block(1.75, 0.2, 1.15, COLORS.cream, 0, 0.1, 0.5, hinge)
  lid = hinge
}
// each robot stands on its station's base, back to the tower and facing the belt
const ROBOT_X = 3.3, STATION = { x: 3.63, scale: 1.5, floor: 0.139 * 1.5, half: 0.73 } // half: half the width of the base
const FALLEN = { x: 1.9, z: 1.2 } // where a knocked-down robot lies: x in the scene, z from its own belt
for (const z of LANES) {
  if (mStation) place(mStation.clone(true), STATION.x, z, STATION.scale, -Math.PI / 2)
  else { const b = new T.Mesh(new T.CylinderGeometry(0.62, 0.7, 0.1, 32), material(COLORS.teal)); b.position.set(ROBOT_X, 0.05, z); b.receiveShadow = true; scene.add(b) }
}
const bug = mBug ?? new T.Group()
if (!mBug) { block(0.5, 0.6, 0.45, COLORS.purple, 0, 0.35, 0, bug) }
bug.visible = false
scene.add(bug)
if (mBug) bug.scale.setScalar(0.9)
const BUG = { from: [1.6, 5.2], to: [5.6, 3.2] } // x and z where the run starts and ends

const robots = LANES.map((z, i) => {
  const pivot = new T.Group(), body = mRobot.clone(true)
  pivot.add(body)
  pivot.scale.setScalar(1.35)
  const node = (n) => body.getObjectByName(n)
  const r = { pivot, body, face: face(), number: numberScreen(), head: node('cabeca'), visor: node('visor'), armL: node('bracoE'), armR: node('bracoD'), legL: node('pernaE'), legR: node('pernaD'), turn: -Math.PI / 2 }
  r.visor.material = r.face
  node('telaMochila').material = r.number
  r.number.show(i + 1)
  r.box = new T.Mesh(new T.BoxGeometry(0.28, 0.28, 0.28), material(COLORS.box))
  r.box.position.set(0, 0.38, 0.36)
  r.box.castShadow = true
  body.add(r.box)
  scene.add(pivot)
  return r
})

// ---------- boxes: a single InstancedMesh, to handle hundreds ----------
const MAX = 400
const boxes = new T.InstancedMesh(new T.BoxGeometry(0.4, 0.38, 0.4), material('#ffffff'), MAX)
boxes.castShadow = boxes.receiveShadow = true
boxes.frustumCulled = false
scene.add(boxes)
const colorOf = { normal: new T.Color(COLORS.box), poison: new T.Color(COLORS.purple), duplicate: new T.Color(COLORS.teal) }
const dummy = new T.Object3D()

const mode = await choosingMode
const world = mode.live ? createLiveWorld() : createSimulation()
const OFFLINE_ACTIONS = { kill_consumer: 'killConsumer', burst: 'burst', poison: 'poison', duplicate: 'duplicate' }
let reconnect
async function playLive(kind) {
  let result = await sabotage(kind)
  if (!result.ok && result.code === 'no_session') { // the server forgot this player: idle for hours, or restarted
    const player = await startSession().catch(() => null)
    if (player) { hud.setPlayer(player); reconnect(); result = await sabotage(kind) }
  }
  if (!result.ok) world.notify(refusal(result.code, result.retryAfterMs), 3)
}
const hud = createHud({ live: mode.live, offlineReason: mode.reason,
  onSabotage: mode.live ? playLive : (kind) => world.actions[OFFLINE_ACTIONS[kind]]() })
if (mode.live) {
  hud.setPlayer(mode.player)
  reconnect = streamState({
    onState: (state) => { world.apply(state); hud.apply(state) },
    onConnection: (up) => { world.connected = up },
  })
}
window.world = world

const ease = (a, b, dt, v = 10) => a + (b - a) * Math.min(1, dt * v)
function update(dt) {
  world.step(dt)
  let n = 0
  const placeBox = (b, x, y, z, s = 1) => {
    if (n >= MAX) return
    dummy.position.set(x, y, z); dummy.scale.setScalar(s); dummy.updateMatrix()
    boxes.setMatrixAt(n, dummy.matrix); boxes.setColorAt(n++, colorOf[b.kind])
  }
  world.queues.forEach((q, i) => q.forEach((b) => placeBox(b, b.x, b.y, LANES[i])))
  for (const f of world.flying) {
    // with f.via, a curve that rises before moving on, to pass over the robot and the tower
    const p = (k) => f.via ? (1 - f.t) ** 2 * f.from[k] + 2 * f.t * (1 - f.t) * f.via[k] + f.t ** 2 * f.to[k] : f.from[k] + (f.to[k] - f.from[k]) * f.t
    placeBox(f.box, p(0), p(1) + f.arc * 4 * f.t * (1 - f.t), p(2), f.fades ? 1 - f.t : 1)
  }
  boxes.count = n
  boxes.instanceMatrix.needsUpdate = true
  if (boxes.instanceColor) boxes.instanceColor.needsUpdate = true

  const t = world.now, total = world.total()
  world.robots.forEach((e, i) => {
    const r = robots[i], carrying = !!e.load, poison = e.load?.kind === 'poison'
    const panic = !e.down && !carrying && world.queues[i].length > 16
    // stands on the base while at a station and steps down to the floor to walk to another one
    const away = Math.min(...LANES.map((z) => Math.abs(e.z - z)))
    const floor = mStation ? STATION.floor * (1 - T.MathUtils.smoothstep(away, STATION.half - 0.1, STATION.half + 0.2)) : 0
    // knocked down, it is thrown into the gap between the belts: the base is free for whoever takes over the partition
    const q = T.MathUtils.smoothstep(e.fall, 0, 1)
    r.pivot.position.set(T.MathUtils.lerp(ROBOT_X, FALLEN.x, q) + (poison ? Math.sin(t * 45) * 0.04 : 0), floor * (1 - q) + Math.sin(Math.PI * q) * 0.7, e.z + FALLEN.z * q)
    // facing the belt; holding a box it turns a little toward the camera, otherwise the arm goes into the tower
    r.turn = ease(r.turn, e.down ? 0 : -Math.PI / 2 + (carrying ? 0.3 : 0), dt, 9)
    r.pivot.rotation.y = r.turn
    r.body.rotation.z = -1.45 * e.fall
    r.body.position.set(-0.45 * e.fall, 0.235 * e.fall, 0)
    const stride = e.walking ? Math.sin(t * 16) * 0.6 : 0
    r.legL.rotation.x = ease(r.legL.rotation.x, stride, dt, 20)
    r.legR.rotation.x = ease(r.legR.rotation.x, -stride, dt, 20)
    const ax = carrying ? -1.15 : -stride * 0.6, az = panic ? 1.9 + Math.sin(t * 14) * 0.25 : 0
    r.armL.rotation.x = ease(r.armL.rotation.x, ax, dt); r.armR.rotation.x = ease(r.armR.rotation.x, carrying ? ax : -ax, dt)
    r.armL.rotation.z = ease(r.armL.rotation.z, az, dt); r.armR.rotation.z = ease(r.armR.rotation.z, -az, dt)
    r.face.show(e.down ? 'down' : panic || poison ? 'panic' : (t + i * 1.3) % 4 < 0.12 ? 'blinking' : 'happy')
    r.box.visible = carrying
    if (carrying) r.box.material.color.copy(colorOf[e.load.kind])
  })
  const open = t < world.lidOpenUntil
  lid.rotation.x = ease(lid.rotation.x, open ? -1.1 : 0, dt, 8)
  const left = world.lidOpenUntil + 3 - t // once the lid closes, the bug comes out and runs
  bug.visible = world.quarantined > 0 && left > 0 && left < 3 // only after a poison message went in
  if (bug.visible) { // runs diagonally to the gap between the stations and the bank, away from the buttons
    const k = 1 - left / 3
    bug.position.set(T.MathUtils.lerp(BUG.from[0], BUG.to[0], k), Math.abs(Math.sin(t * 12)) * 0.25, T.MathUtils.lerp(BUG.from[1], BUG.to[1], k))
    bug.rotation.y = Math.atan2(BUG.to[0] - BUG.from[0], BUG.to[1] - BUG.from[1]); bug.rotation.z = Math.sin(t * 12) * 0.12
  }

  const screens = world.screens()
  storeScreen.show('loja', 'pedidos'); kafkaScreen.show(screens.queue, 'na fila'); bankScreen.show(screens.processed, 'gravados'); quarantineScreen.show(screens.quarantined)
  const down = world.robots.filter((r) => r.down).length
  bankLights.forEach((m, i) => m.color.set(down > i ? '#ff7a6b' : total > 20 ? '#ffd166' : '#7be38b'))
  hud.update(world)
}

// ?view=top and ?view=close open with another camera, to check the scene
const VIEWS = { top: { target: [-1.4, 0, 1.6], direction: [0.02, 1, 0.12], distance: 30 }, close: { target: [3.4, 0.8, 0.6], direction: [-0.55, 0.5, 0.9], distance: 9 } }
const view = VIEWS[params.get('view')]
if (view) orbit.target.set(...view.target)

function resize() {
  renderer.setSize(innerWidth, innerHeight)
  camera.aspect = innerWidth / innerHeight
  const distance = view?.distance ?? Math.max(25, 40 / camera.aspect)
  camera.position.set(...(view?.direction ?? [0.36, 0.56, 0.75])).normalize().multiplyScalar(distance).add(orbit.target)
  camera.updateProjectionMatrix()
}
addEventListener('resize', resize)
resize()

const clock = new T.Clock()
const manual = params.has('manual') // ?manual: time only moves through window.advance(seconds)
const drawFrame = () => { orbit.update(); renderer.render(scene, camera) }
window.advance = (seconds) => { for (let i = 0; i < seconds * 30; i++) update(1 / 30); drawFrame(); return world.status() }
if (!manual) renderer.setAnimationLoop(() => { update(Math.min(0.05, clock.getDelta())); drawFrame() })
window.ready = true

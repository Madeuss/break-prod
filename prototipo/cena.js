import * as T from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { criarSimulacao, FAIXAS } from './simulacao.js'

const CORES = { creme: '#e9dfc8', teal: '#7eb1a5', laranja: '#e87b2e', escuro: '#39424d', tela: '#17202b', luz: '#6fe3f0', roxo: '#9b7cc0', caixa: '#d9a35c' }
const $ = (id) => document.getElementById(id)
const render = new T.WebGLRenderer({ antialias: true })
render.setPixelRatio(Math.min(devicePixelRatio, 2))
render.shadowMap.enabled = true
render.shadowMap.type = T.PCFSoftShadowMap
document.body.prepend(render.domElement)

const cena = new T.Scene()
cena.background = new T.Color('#e6ebe6')
const camera = new T.PerspectiveCamera(30, 1, 0.1, 100)
const orbita = new OrbitControls(camera, render.domElement)
orbita.enablePan = false
orbita.maxPolarAngle = 1.35
orbita.target.set(-1.2, 1, 1.4)
cena.add(new T.HemisphereLight('#ffffff', '#c9bda8', 2.1))
const sol = new T.DirectionalLight('#fff3df', 2.2)
sol.position.set(5, 12, 8)
sol.castShadow = true
sol.shadow.mapSize.set(2048, 2048)
sol.shadow.normalBias = 0.02
Object.assign(sol.shadow.camera, { left: -12, right: 12, top: 12, bottom: -12 })
cena.add(sol)

const material = (cor) => new T.MeshStandardMaterial({ color: cor, roughness: 0.8 })
function bloco(w, h, d, cor, x, y, z, pai = cena) {
  const m = new T.Mesh(new T.BoxGeometry(w, h, d), material(cor))
  m.position.set(x, y, z)
  m.castShadow = m.receiveShadow = true
  pai.add(m)
  return m
}
const chao = new T.Mesh(new T.CylinderGeometry(11.5, 11.5, 0.5, 64), material('#d3dccf'))
chao.position.y = -0.25
chao.receiveShadow = true
cena.add(chao)

// ---------- telas desenhadas em código ----------
function tela(larg, alt, desenhar) {
  const c = Object.assign(document.createElement('canvas'), { width: larg, height: alt })
  const tex = new T.CanvasTexture(c)
  tex.colorSpace = T.SRGBColorSpace
  tex.flipY = false // convenção de UV do glTF
  let antes
  const mat = new T.MeshBasicMaterial({ map: tex })
  mat.mostrar = (...v) => {
    if (antes === v.join()) return
    antes = v.join()
    const x = c.getContext('2d')
    x.fillStyle = CORES.tela
    x.fillRect(0, 0, larg, alt)
    x.fillStyle = x.strokeStyle = CORES.luz
    x.textAlign = 'center'
    x.lineCap = 'round'
    desenhar(x, ...v)
    tex.needsUpdate = true
  }
  return mat
}
const texto = (x, t, px, y, larg) => { x.font = `bold ${px}px system-ui`; x.fillText(t, larg / 2, y) }
const rosto = tela.bind(null, 512, 340, (x, humor) => {
  if (humor === 'caido') x.strokeStyle = '#ff7a6b'
  x.lineWidth = 20
  for (const X of [160, 352]) {
    x.beginPath()
    if (humor === 'caido') { x.moveTo(X - 34, 115); x.lineTo(X + 34, 183); x.moveTo(X + 34, 115); x.lineTo(X - 34, 183); x.stroke() }
    else { x.ellipse(X, 150, 32, humor === 'panico' ? 54 : humor === 'piscando' ? 5 : 44, 0, 0, 7); x.fill() }
  }
  x.beginPath()
  if (humor === 'caido') { x.moveTo(216, 255); x.quadraticCurveTo(256, 225, 296, 255) }
  else if (humor === 'panico') x.ellipse(256, 245, 16, 20, 0, 0, 7)
  else x.arc(256, 215, 36, 0.3, 2.84)
  x.stroke()
})
const numero = tela.bind(null, 512, 300, (x, t) => texto(x, t, 200, 222, 512))
const painel = tela.bind(null, 1024, 476, (x, a, b) => { texto(x, a, 230, 265, 1024); texto(x, b, 90, 395, 1024) })

// ---------- modelos ----------
const loader = new GLTFLoader()
async function modelo(nome) {
  try {
    const { scene } = await loader.loadAsync(`../assets/modelos/${nome}.glb`)
    scene.traverse((o) => { if (o.isMesh && !o.name.startsWith('contorno')) o.castShadow = o.receiveShadow = true })
    return scene
  } catch { return null } // peça ainda não gerada: entra um bloco no lugar
}
const [mRobo, mLoja, mBanco, mKafka, mEstacao, mQuarentena, mBug] =
  await Promise.all(['robo', 'loja', 'banco', 'kafka', 'estacao', 'quarentena', 'bug'].map(modelo))

function por(obj, x, z, escala, giro) { obj.position.set(x, 0, z); obj.scale.setScalar(escala); obj.rotation.y = giro; cena.add(obj); return obj }

const tLoja = painel(), tBanco = painel(), tKafka = painel(), tQuar = numero()
// a loja fica ao lado da central, com a porta virada para o jogo
por(mLoja, -6.4, 7, 3, Math.PI / 2).getObjectByName('tela').material = tLoja
por(mBanco, 7.1, 0, 2.3, -0.75).getObjectByName('tela').material = tBanco
const luzes = ['luz1', 'luz2', 'luz3'].map((n) => (mBanco.getObjectByName(n).material = new T.MeshBasicMaterial()))

// central: as três portas da frente, a 2,4 m uma da outra, olham para +x e ficam na ponta das esteiras.
// No modelo, as portas estão a 0,274 uma da outra e o túnel vai de z 0,33 (boca) a 0,04 (fundo).
const KAFKA = { x: -6.2, escala: 2.4 / 0.274 }
por(mKafka, KAFKA.x, 0, KAFKA.escala, Math.PI / 2).getObjectByName('tela').material = tKafka
// as esteiras começam no fundo dos túneis: a caixa sai de dentro da central
const ESTEIRA = { de: KAFKA.x + 0.05 * KAFKA.escala, ate: 2.5 }
for (const z of FAIXAS) {
  const c = ESTEIRA.ate - ESTEIRA.de, x = (ESTEIRA.de + ESTEIRA.ate) / 2
  bloco(c, 0.2, 1, CORES.creme, x, 0.1, z)
  bloco(c, 0.04, 0.8, CORES.escuro, x, 0.22, z)
}
let tampa
if (mQuarentena) {
  por(mQuarentena, 0.4, 5.5, 1.5, 0)
  tampa = mQuarentena.getObjectByName('tampa')
  const t = mQuarentena.getObjectByName('tela'); if (t) t.material = tQuar
} else {
  bloco(1.6, 0.8, 1, CORES.roxo, 0.4, 0.45, 5.5)
  const eixo = new T.Group(); eixo.position.set(0.4, 0.87, 5); cena.add(eixo)
  bloco(1.75, 0.2, 1.15, CORES.creme, 0, 0.1, 0.5, eixo)
  tampa = eixo
}
// cada robô fica em pé na base da sua estação, de costas para a torre e de frente para a esteira
const ROBO_X = 3.3, ESTACAO = { x: 3.63, escala: 1.5, piso: 0.139 * 1.5, meia: 0.73 } // meia: metade da largura da base
const CAIDO = { x: 1.9, z: 1.2 } // onde o robô derrubado fica: x na cena, z a partir da esteira dele
for (const z of FAIXAS) {
  if (mEstacao) por(mEstacao.clone(true), ESTACAO.x, z, ESTACAO.escala, -Math.PI / 2)
  else { const b = new T.Mesh(new T.CylinderGeometry(0.62, 0.7, 0.1, 32), material(CORES.teal)); b.position.set(ROBO_X, 0.05, z); b.receiveShadow = true; cena.add(b) }
}
const bug = mBug ?? new T.Group()
if (!mBug) { bloco(0.5, 0.6, 0.45, CORES.roxo, 0, 0.35, 0, bug) }
bug.visible = false
cena.add(bug)
if (mBug) bug.scale.setScalar(0.9)
const BUG = { de: [1.6, 5.2], ate: [5.6, 3.2] } // x e z do começo e do fim da corrida

const robos = FAIXAS.map((z, i) => {
  const eixo = new T.Group(), corpo = mRobo.clone(true)
  eixo.add(corpo)
  eixo.scale.setScalar(1.35)
  const no = (n) => corpo.getObjectByName(n)
  const r = { eixo, corpo, rosto: rosto(), num: numero(), cabeca: no('cabeca'), visor: no('visor'), bE: no('bracoE'), bD: no('bracoD'), pE: no('pernaE'), pD: no('pernaD'), giro: -Math.PI / 2 }
  r.visor.material = r.rosto
  no('telaMochila').material = r.num
  r.num.mostrar(i + 1)
  r.caixa = new T.Mesh(new T.BoxGeometry(0.28, 0.28, 0.28), material(CORES.caixa))
  r.caixa.position.set(0, 0.38, 0.36)
  r.caixa.castShadow = true
  corpo.add(r.caixa)
  cena.add(eixo)
  return r
})

// ---------- caixas: um InstancedMesh só, para aguentar centenas ----------
const MAX = 400
const caixas = new T.InstancedMesh(new T.BoxGeometry(0.4, 0.38, 0.4), material('#ffffff'), MAX)
caixas.castShadow = caixas.receiveShadow = true
caixas.frustumCulled = false
cena.add(caixas)
const corDe = { normal: new T.Color(CORES.caixa), podre: new T.Color(CORES.roxo), duplicado: new T.Color(CORES.teal) }
const aux = new T.Object3D()

const sim = criarSimulacao()
for (const a of ['consumer', 'pico', 'podre', 'duplicar']) $(a).onclick = sim.acoes[a]

const suave = (a, b, dt, v = 10) => a + (b - a) * Math.min(1, dt * v)
function atualizar(dt) {
  sim.passo(dt)
  let n = 0
  const por1 = (c, x, y, z, e = 1) => {
    if (n >= MAX) return
    aux.position.set(x, y, z); aux.scale.setScalar(e); aux.updateMatrix()
    caixas.setMatrixAt(n, aux.matrix); caixas.setColorAt(n++, corDe[c.tipo])
  }
  sim.filas.forEach((f, i) => f.forEach((c) => por1(c, c.x, c.y, FAIXAS[i])))
  for (const v of sim.voando) {
    // com v.via, curva que sobe antes de avançar, para passar por cima do robô e da torre
    const p = (k) => v.via ? (1 - v.t) ** 2 * v.de[k] + 2 * v.t * (1 - v.t) * v.via[k] + v.t ** 2 * v.para[k] : v.de[k] + (v.para[k] - v.de[k]) * v.t
    por1(v.caixa, p(0), p(1) + v.arco * 4 * v.t * (1 - v.t), p(2), v.some ? 1 - v.t : 1)
  }
  caixas.count = n
  caixas.instanceMatrix.needsUpdate = true
  if (caixas.instanceColor) caixas.instanceColor.needsUpdate = true

  const t = sim.agora, total = sim.total()
  sim.robos.forEach((e, i) => {
    const r = robos[i], carrega = !!e.carga, podre = e.carga?.tipo === 'podre'
    const panico = !e.caido && !carrega && sim.filas[i].length > 16
    // sobe na base quando está numa estação e desce ao chão para ir até outra
    const longe = Math.min(...FAIXAS.map((z) => Math.abs(e.z - z)))
    const piso = mEstacao ? ESTACAO.piso * (1 - T.MathUtils.smoothstep(longe, ESTACAO.meia - 0.1, ESTACAO.meia + 0.2)) : 0
    // derrubado, ele é jogado no vão entre as esteiras: a base fica livre para quem assumir a partição
    const q = T.MathUtils.smoothstep(e.tombo, 0, 1)
    r.eixo.position.set(T.MathUtils.lerp(ROBO_X, CAIDO.x, q) + (podre ? Math.sin(t * 45) * 0.04 : 0), piso * (1 - q) + Math.sin(Math.PI * q) * 0.7, e.z + CAIDO.z * q)
    // de frente para a esteira; com a caixa na mão, vira só um pouco para a câmera, senão o braço entra na torre
    r.giro = suave(r.giro, e.caido ? 0 : -Math.PI / 2 + (carrega ? 0.3 : 0), dt, 9)
    r.eixo.rotation.y = r.giro
    r.corpo.rotation.z = -1.45 * e.tombo
    r.corpo.position.set(-0.45 * e.tombo, 0.235 * e.tombo, 0)
    const passo = e.andando ? Math.sin(t * 16) * 0.6 : 0
    r.pE.rotation.x = suave(r.pE.rotation.x, passo, dt, 20)
    r.pD.rotation.x = suave(r.pD.rotation.x, -passo, dt, 20)
    const bx = carrega ? -1.15 : -passo * 0.6, bz = panico ? 1.9 + Math.sin(t * 14) * 0.25 : 0
    r.bE.rotation.x = suave(r.bE.rotation.x, bx, dt); r.bD.rotation.x = suave(r.bD.rotation.x, carrega ? bx : -bx, dt)
    r.bE.rotation.z = suave(r.bE.rotation.z, bz, dt); r.bD.rotation.z = suave(r.bD.rotation.z, -bz, dt)
    r.rosto.mostrar(e.caido ? 'caido' : panico || podre ? 'panico' : (t + i * 1.3) % 4 < 0.12 ? 'piscando' : 'feliz')
    r.caixa.visible = carrega
    if (carrega) r.caixa.material.color.copy(corDe[e.carga.tipo])
  })
  const aberta = t < sim.lixeiraAbertaAte
  tampa.rotation.x = suave(tampa.rotation.x, aberta ? -1.1 : 0, dt, 8)
  const resto = sim.lixeiraAbertaAte + 3 - t // depois que a tampa fecha, o bug sai e corre
  bug.visible = sim.quarentena > 0 && resto > 0 && resto < 3 // só depois que uma mensagem podre entrou
  if (bug.visible) { // corre na diagonal até o vão entre as estações e o banco, longe dos botões
    const k = 1 - resto / 3
    bug.position.set(T.MathUtils.lerp(BUG.de[0], BUG.ate[0], k), Math.abs(Math.sin(t * 12)) * 0.25, T.MathUtils.lerp(BUG.de[1], BUG.ate[1], k))
    bug.rotation.y = Math.atan2(BUG.ate[0] - BUG.de[0], BUG.ate[1] - BUG.de[1]); bug.rotation.z = Math.sin(t * 12) * 0.12
  }

  tLoja.mostrar('loja', 'pedidos'); tKafka.mostrar(total + ' mil', 'na fila'); tBanco.mostrar(sim.processados, 'gravados'); tQuar.mostrar(sim.quarentena)
  const caidos = sim.robos.filter((r) => r.caido).length
  luzes.forEach((m, i) => m.color.set(caidos > i ? '#ff7a6b' : total > 20 ? '#ffd166' : '#7be38b'))
  $('estado').textContent = sim.estado()
  $('pontos').textContent = `${sim.pontos} pts`
}

// ?vista=cima e ?vista=perto abrem com outra câmera, para conferir a cena
const VISTAS = { cima: { alvo: [-1.4, 0, 1.6], de: [0.02, 1, 0.12], dist: 30 }, perto: { alvo: [3.4, 0.8, 0.6], de: [-0.55, 0.5, 0.9], dist: 9 } }
const vista = VISTAS[new URLSearchParams(location.search).get('vista')]
if (vista) orbita.target.set(...vista.alvo)

function tamanho() {
  render.setSize(innerWidth, innerHeight)
  camera.aspect = innerWidth / innerHeight
  const dist = vista?.dist ?? Math.max(25, 40 / camera.aspect)
  camera.position.set(...(vista?.de ?? [0.36, 0.56, 0.75])).normalize().multiplyScalar(dist).add(orbita.target)
  camera.updateProjectionMatrix()
}
addEventListener('resize', tamanho)
tamanho()

const relogio = new T.Clock()
const manual = new URLSearchParams(location.search).has('manual') // ?manual: avança só por window.avancar(segundos)
const quadro = () => { orbita.update(); render.render(cena, camera) }
window.avancar = (seg) => { for (let i = 0; i < seg * 30; i++) atualizar(1 / 30); quadro(); return sim.estado() }
if (!manual) render.setAnimationLoop(() => { atualizar(Math.min(0.05, relogio.getDelta())); quadro() })
window.pronto = true

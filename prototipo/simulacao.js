// Regras do jogo sem nada de Three.js. No produto final, quem manda é o Kafka
// de verdade: este módulo vira o estado recebido por WebSocket.
export const FAIXAS = [-2.4, 0, 2.4] // posição z de cada partição
export const FIM = 2.3 // onde o consumer pega a caixa
export const POR_ANDAR = 11
// a caixa sai da porta da loja, entra pela parede da central e reaparece no fundo do túnel da sua partição (x = SAIDA)
export const CAMINHO = { loja: [-4.6, 0.45, 7], porCima: [-4, 1.8, 5.8], kafka: [-5.2, 0.9, 3.4], banco: [6.1, 1.5, 0], quarentena: [0.4, 1.1, 5.4] }
export const SAIDA = -5.6

export function criarSimulacao() {
  const s = {
    agora: 0, filas: [[], [], []], voando: [], dono: [0, 1, 2], pontos: 0, processados: 0, quarentena: 0,
    robos: FAIXAS.map((z, i) => ({ id: i, z, caido: 0, tombo: 0, espera: 0, carga: null, andando: false })),
    aviso: '', avisoAte: 0, lixeiraAbertaAte: 0,
  }
  let pico = 0, proximo = 0, turno = 0, podres = 0, chave = 0
  const cobrados = new Set()

  const avisar = (texto, seg = 3) => { s.aviso = texto; s.avisoAte = s.agora + seg }

  function enviar({ tipo = 'normal', id = ++chave, faixa = turno++ % 3 } = {}) {
    const caixa = { tipo, id }
    s.voando.push({ caixa, de: CAMINHO.loja, via: CAMINHO.porCima, para: CAMINHO.kafka, t: 0, v: 1.1, arco: 0,
      fim: () => s.filas[faixa].push(Object.assign(caixa, { x: SAIDA, y: 0.45 })) })
  }

  s.acoes = {
    consumer() {
      const r = [1, 0, 2].map((i) => s.robos[i]).find((x) => !x.caido)
      if (!r) return
      if (r.carga) { s.filas[r.id].unshift(Object.assign(r.carga, { x: FIM, y: 0.45 })); r.carga = null }
      r.caido = 10
      s.dono = s.dono.map((d, f) => (d === r.id ? f : d))
      avisar(`Consumer ${r.id + 1} caiu`, 3)
      s.pontos += 50
    },
    pico() { pico = Math.min(100, pico + 50); avisar('50 mil pedidos chegando'); s.pontos += 30 },
    podre() { podres++; avisar('Mensagem podre a caminho'); s.pontos += 20 },
    duplicar() {
      const id = ++chave, faixa = turno++ % 3 // mesma chave cai sempre na mesma partição
      for (let i = 0; i < 5; i++) setTimeout(() => enviar({ tipo: 'duplicado', id, faixa }), i * 180)
      avisar('O mesmo pedido chegou 5 vezes'); s.pontos += 20
    },
  }

  s.passo = (dt) => {
    s.agora += dt
    proximo -= dt
    if (proximo <= 0) {
      proximo = pico > 0 ? 0.05 : 0.8
      if (pico > 0) pico--
      enviar({ tipo: podres > 0 ? 'podre' : 'normal' })
      if (podres > 0) podres--
    }
    for (const v of s.voando) { v.t += dt * v.v; if (v.t >= 1) v.fim?.() }
    s.voando = s.voando.filter((v) => v.t < 1)

    for (const fila of s.filas) fila.forEach((c, i) => {
      const x = FIM - (i % POR_ANDAR) * 0.5, y = 0.45 + Math.floor(i / POR_ANDAR) * 0.42
      c.x = c.x < x ? Math.min(x, c.x + dt * 4) : x
      c.y += (y - c.y) * Math.min(1, dt * 9)
    })

    for (const r of s.robos) {
      r.andando = false
      if (r.caido) {
        r.tombo = Math.min(1, r.tombo + dt * 3)
        r.caido -= dt
        // O broker só percebe a queda depois do tempo limite. Aqui são 3 s, no Kafka o padrão é bem maior.
        if (r.caido < 7 && s.dono[r.id] === r.id) {
          const vivo = s.robos.filter((x) => !x.caido).sort((a, b) => Math.abs(a.id - r.id) - Math.abs(b.id - r.id))[0]
          if (vivo) { s.dono[r.id] = vivo.id; avisar(`Consumer ${vivo.id + 1} assumiu a partição ${r.id + 1}`, 3.5) }
        }
        if (r.caido <= 0) { r.caido = 0; s.dono[r.id] = r.id; avisar(`Consumer ${r.id + 1} voltou`) }
        continue
      }
      r.tombo = Math.max(0, r.tombo - dt * 3)
      if (r.carga) {
        r.espera -= dt
        if (r.espera > 0) continue
        const c = r.carga
        r.carga = null
        const de = [2.75, 0.8, r.z] // nas mãos do robô, na frente dele
        if (c.tipo === 'podre') {
          const v = 0.9 // a viagem dura 1 / v segundos: a tampa espera a caixa chegar e fecha meio segundo depois
          s.lixeiraAbertaAte = s.agora + 1 / v + 0.5
          avisar('3 tentativas, foi para a quarentena', 3.5)
          s.voando.push({ caixa: c, de, para: CAMINHO.quarentena, t: 0, v, arco: 1.6, fim: () => s.quarentena++ })
        } else if (c.tipo === 'duplicado' && cobrados.has(c.id)) {
          avisar('Repetido: já foi cobrado, ignorado')
          s.voando.push({ caixa: c, de, para: [2.75, 2.6, r.z], t: 0, v: 1.8, arco: 0, some: true })
        } else {
          cobrados.add(c.id); s.processados++
          s.voando.push({ caixa: c, de, para: CAMINHO.banco, via: [2.75, 4.2, r.z], t: 0, v: 1.3, arco: 0 })
        }
        continue
      }
      // Cada partição tem um dono só. O consumer ocioso não ajuda o vizinho.
      const minhas = [0, 1, 2].filter((f) => s.dono[f] === r.id).sort((a, b) => s.filas[b].length - s.filas[a].length)
      if (!minhas.length) continue
      const f = s.filas[minhas[0]].length ? minhas[0] : r.id
      const dz = FAIXAS[f] - r.z
      if (Math.abs(dz) > 0.04) { r.z += Math.sign(dz) * Math.min(Math.abs(dz), dt * 5.5); r.andando = true; continue }
      const c = s.filas[f][0]
      if (c && c.x >= FIM - 0.06) { s.filas[f].shift(); r.carga = c; r.espera = c.tipo === 'podre' ? 1.6 : 0.45 }
    }
  }
  s.total = () => s.filas.reduce((a, q) => a + q.length, 0)
  s.estado = () => {
    const caidos = s.robos.filter((r) => r.caido).length, n = s.total()
    if (caidos === 3) return 'Você quebrou a produção!'
    if (s.agora < s.avisoAte) return s.aviso
    return `${caidos ? 'Consumer caído' : n > 14 ? 'Fila crescendo' : 'Tudo no ar'} · ${n} mil na fila`
  }
  return s
}

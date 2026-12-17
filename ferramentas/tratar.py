"""Uso: python ferramentas/tratar.py <peca>
Lê assets/tripo/<peca>/malha.glb e textura.glb, grava assets/modelos/<peca>.glb
Robô, loja e quarentena já foram validados. kafka, bug e estacao são um ponto de
partida: confira o resultado na primeira vez e ajuste a função da peça."""
import sys
from pathlib import Path
import networkx as nx
import numpy as np
from nucleo import achar_tela, componentes, fechar_abertura, montar, soldar, tampao

RAIZ = Path(__file__).resolve().parent.parent


def so_tela(nome, y=(0, 1)):
    def f(m, t):
        g = np.array([nome] * len(t.faces), dtype=object)
        g[achar_tela(t, y)] = "tela"
        return g, {}
    return f


def robo(m, t):
    """Específico da malha atual: usa a posição e o número de faces de cada uma das 55 peças."""
    g = np.empty(len(m.faces), object)
    for q in componentes(m):
        p = m.vertices[np.unique(m.faces[q])]
        lo, hi, n = p.min(0), p.max(0), len(q)
        x = (lo[0] + hi[0]) / 2
        lado = "E" if x > 0 else "D"
        if lo[1] > 0.48: nome = "cabeca"
        elif hi[1] < 0.215 and abs(x) > 0.02: nome = "perna" + lado
        elif abs(x) > 0.145 or (abs(x) > 0.1 and n in (470, 472)): nome = "braco" + lado
        else: nome = "corpo"
        g[q] = nome
        if n == 2696:  # casco da cabeça: o visor é a região de 321 faces cercada por vinco
            h = m.submesh([q], append=True, repair=False)
            grafo = nx.Graph(h.face_adjacency[h.face_adjacency_angles < 0.5].tolist())
            for r in nx.connected_components(grafo):
                if len(r) == 321:
                    g[q[list(r)]] = "visor"
        if n == 148:
            g[q] = "telaMochila"
    cab = (0, 0.49, 0.02)
    return g, dict(cabeca=cab, visor=cab, bracoE=(0.155, 0.42, 0.015), bracoD=(-0.155, 0.42, 0.015),
                   pernaE=(0.085, 0.2, 0.03), pernaD=(-0.085, 0.2, 0.03))


def quarentena(m, t):
    """Tampa = pedaços soltos que começam acima da linha entre os dois frisos (68,8% da altura).
    Usa a malha pintada: no MCP ela vem com as faces em outra ordem."""
    g, _ = so_tela("corpo", (0.1, 0.65))(m, t)
    s = soldar(t)
    y = lambda q: s.vertices[np.unique(s.faces[q])][:, 1]
    piso, alt = s.bounds[0, 1], np.ptp(s.bounds[:, 1])
    pinos = []
    for q in componentes(s):
        if y(q).min() > piso + 0.68 * alt:
            g[q] = "tampa"
        elif y(q).max() > piso + 0.70 * alt:  # passa da linha entre os frisos e não gira: dobradiça
            g[q] = "dobradicas"
            pinos.append(s.vertices[np.unique(s.faces[q])])
    pinos = np.vstack(pinos)
    eixo = (pinos.min(0) + pinos.max(0)) / 2
    return g, dict(tampa=(0, eixo[1], eixo[2]))  # gira no eixo das dobradiças, atrás


def fechar_dobradicas(t):
    """As dobradiças vêm abertas no lado da tampa, que aparece quando ela levanta."""
    s = soldar(t)
    alt, piso = np.ptp(s.bounds[:, 1]), s.bounds[0, 1]
    for q in componentes(s):
        y = s.vertices[np.unique(s.faces[q])][:, 1]
        if piso + 0.6 * alt < y.min() < piso + 0.68 * alt and y.max() > piso + 0.70 * alt and len(q) > 100:  # os pinos, menores, já são fechados
            t = fechar_abertura(t, q)
    return t


def fundos_quarentena(t, nos):
    """A caixa é oca: fecha o corpo logo abaixo da borda e a tampa logo acima da dela."""
    s = soldar(t)
    linha = s.vertices[np.unique(s.faces[nos == "tampa"])][:, 1].min()
    frisos = [q for q in componentes(s) if np.ptp(s.vertices[np.unique(s.faces[q])][:, 0]) > 0.98 * np.ptp(s.bounds[:, 0])]
    cima = next(q for q in frisos if nos[q[0]] == "tampa")
    baixo = next(q for q in frisos if nos[q[0]] == "corpo")
    return dict(fundo=("corpo", tampao(s, baixo, linha - 0.008, True)),
                fundoTampa=("tampa", tampao(s, cima, linha + 0.008, False)))


PECAS = {
    "robo": dict(separar=robo, telas=("visor", "telaMochila"), saturacao=1.28, normais="malha", creme=False),
    "loja": dict(separar=so_tela("loja", (0.6, 0.85)), telas=("tela",)),
    "kafka": dict(separar=so_tela("kafka", (0.5, 0.9)), telas=("tela",)),
    "estacao": dict(separar=so_tela("estacao", (0.6, 0.95)), telas=("tela",)),
    "quarentena": dict(separar=quarentena, telas=("tela",), giro=-90, tampoes=fundos_quarentena,
                       roxo=True, preparar=fechar_dobradicas,
                       cores=dict(dobradicas="856AA1")),
    "bug": dict(separar=lambda m, t: (np.array(["bug"] * len(t.faces), dtype=object), {}), creme=False),
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in PECAS:
        raise SystemExit("uso: python ferramentas/tratar.py " + "|".join(PECAS))
    nome = sys.argv[1]
    orig = RAIZ / "assets/tripo" / nome
    montar(orig / "malha.glb", orig / "textura.glb", str(RAIZ / "assets/modelos" / f"{nome}.glb"), **PECAS[nome])

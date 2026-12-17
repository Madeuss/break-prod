"""Uso: python ferramentas/tratar.py <peca>
Lê assets/tripo/<peca>/malha.glb e textura.glb, grava assets/modelos/<peca>.glb
Robô e loja já foram validados. kafka, bug, estacao e quarentena são um ponto de
partida: confira o resultado na primeira vez e ajuste a função da peça."""
import sys
from pathlib import Path
import networkx as nx
import numpy as np
from nucleo import achar_tela, componentes, montar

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
    """Tampa = pedaços soltos acima da linha entre os dois frisos (cerca de 70% da altura)."""
    g, _ = so_tela("corpo", (0.1, 0.65))(m, t)
    alt = np.ptp(m.bounds[:, 1])
    corte = m.bounds[0, 1] + 0.70 * alt
    for q in componentes(m):
        if m.vertices[np.unique(m.faces[q])][:, 1].min() > corte - 0.02 * alt:
            g[q] = "tampa"
    return g, dict(tampa=(0, corte, m.bounds[0, 2]))  # gira na dobradiça, atrás


PECAS = {
    "robo": dict(separar=robo, telas=("visor", "telaMochila"), saturacao=1.28, normais="malha", creme=False),
    "loja": dict(separar=so_tela("loja", (0.6, 0.85)), telas=("tela",)),
    "kafka": dict(separar=so_tela("kafka", (0.5, 0.9)), telas=("tela",)),
    "estacao": dict(separar=so_tela("estacao", (0.6, 0.95)), telas=("tela",)),
    "quarentena": dict(separar=quarentena, telas=("tela",)),
    "bug": dict(separar=lambda m, t: (np.array(["bug"] * len(t.faces), dtype=object), {}), creme=False),
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in PECAS:
        raise SystemExit("uso: python ferramentas/tratar.py " + "|".join(PECAS))
    nome = sys.argv[1]
    orig = RAIZ / "assets/tripo" / nome
    montar(orig / "malha.glb", orig / "textura.glb", str(RAIZ / "assets/modelos" / f"{nome}.glb"), **PECAS[nome])

"""Uso: python ferramentas/tratar.py <peca>
Lê assets/tripo/<peca>/malha.glb e textura.glb, grava assets/modelos/<peca>.glb
Todas as peças foram validadas. Se gerar uma malha nova, as medidas escritas
nas funções da peça deixam de valer: meça de novo."""
import sys
from pathlib import Path
from scipy.spatial import ConvexHull
import cv2
import networkx as nx
import numpy as np
import trimesh
from ai_label import copy_ai_label, tripo_sources
from nucleo import COR_CREME, COR_TELA, achar_tela, bloco, componentes, fechar_abertura, montar, pintar, soldar, tampao, texels_3d, textura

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
    return dict(fundo=("corpo", tampao(s, baixo, linha - 0.008, True), COR_TELA),
                fundoTampa=("tampa", tampao(s, cima, linha + 0.008, False), COR_TELA))


def bug(m, t):
    """A carapaça é o pedaço solto que fica atrás do corpo. Vira o nó "casco", com o pivô
    no meio da área em que ela encosta nas costas, para poder balançar."""
    s = soldar(t)
    v = lambda q: s.vertices[np.unique(s.faces[q])]
    casco = min(componentes(s), key=lambda q: v(q)[:, 2].max())
    g = np.array(["bug"] * len(t.faces), dtype=object)
    g[casco] = "casco"
    p = v(casco)
    encosto = p[p[:, 2] > p[:, 2].max() - 0.015]
    return g, dict(casco=(0, encosto[:, 1].mean(), p[:, 2].max()))


def rosto_bug(t, img):
    """O Tripo projetou os olhos e as bochechas das vistas de lado também na frente: ficam olhos
    fantasmas, claros e meio transparentes, do lado de fora dos verdadeiros. Limpa pela posição 3D
    de cada texel, protege o olho verdadeiro com um anel fino e deixa as bochechas 30% menores, de
    borda definida e na mesma cor."""
    pos = texels_3d(t, img.shape)
    lab = cv2.cvtColor(img.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    ok = ~np.isnan(pos[..., 0])
    P = np.nan_to_num(pos)
    L, B = lab[..., 0], lab[..., 2]
    rosto = ok & (P[..., 2] > 0.05) & (P[..., 1] > 0.5)
    pele = np.median(lab[rosto & (L > 45) & (B < -15)], axis=0)
    A = lab[..., 1]
    rosa = np.clip((B - pele[2] - 3) / 12, 0, 1) * np.clip((A - pele[1] - 2) / 6, 0, 1) * (L > 50) * rosto  # bochecha: lilás para rosa
    boca = rosto & (np.abs(P[..., 0]) < 0.085) & (P[..., 1] > 0.57) & (P[..., 1] < 0.65)
    dif = np.linalg.norm(lab - pele, axis=-1)
    novo = lab.copy()
    for lado in (1, -1):
        # olho verdadeiro: o miolo escuro; o raio vai até onde o escuro acaba
        c = np.array([0.11 * lado, 0.68, 0.23])
        for _ in range(4):
            d = np.linalg.norm(P - c, axis=-1)
            c = P[rosto & (L < 32) & (d < 0.05)].mean(0)
        d = np.linalg.norm(P - c, axis=-1)
        r = next(k for k in np.arange(0.01, 0.08, 0.002) if np.mean(L[ok & (d >= k) & (d < k + 0.004)] < 32) < 0.3)
        anel = r + 0.007  # protege a borda clara e o contorno do olho
        # bochecha: centro pelo miolo rosado, tamanho onde o rosa cai à metade
        perto = ok & (P[..., 0] * lado > 0.08) & (P[..., 1] > 0.5) & (P[..., 1] < c[1]) & (d > anel)
        w2 = rosa * perto * (rosa > 0.6)
        cb = (P * w2[..., None]).sum((0, 1)) / w2.sum()
        db = np.linalg.norm(P - cb, axis=-1)
        rb = next(k for k in np.arange(0.005, 0.08, 0.002) if np.median(rosa[ok & (db >= k) & (db < k + 0.004)]) < 0.25)
        cor = np.median(lab[ok & (db < 0.5 * rb)], axis=0)
        print(f"bug lado {lado:+d}: olho em {c.round(3)}, raio {r:.3f} | bochecha em {cb.round(3)}, raio {rb:.3f} -> {0.7 * rb:.3f}")
        # olhos fantasmas: perto do olho, do lado de fora, o que não é pele vira pele
        fora = (P[..., 0] - c[0]) * lado > -0.3 * r
        borda = np.clip((3.0 * r - d) / (0.6 * r), 0, 1)
        zona = ok & fora & ~boca & (d > anel) & (rosa < 0.08)
        w = zona * borda * np.maximum(np.clip((dif - 2) / 4, 0, 1), 0.5)
        novo = novo * (1 - w[..., None]) + pele * w[..., None]
        # bochecha 30% menor, borda definida, mesma cor; o rosa de fora vira pele
        nova = 0.7 * rb
        dentro = np.clip((nova - db) / 0.004 + 0.5, 0, 1)
        area = ok & (db < 0.1) & (d > anel) & ~boca & (L > 50)
        alvo = pele * (1 - dentro[..., None]) + cor * dentro[..., None]
        m = area & ((rosa > 0.04) | (dentro > 0))
        novo = np.where(m[..., None], alvo, novo)
        # rastro da bochecha fantasma, do lado de fora: vira pele, com a beira suave
        rastro = area & ~m & ((P[..., 0] - cb[0]) * lado > -0.3 * rb) & (db < 0.1)
        w = rastro * np.clip((0.1 - db) / 0.02, 0, 1) * np.maximum(np.clip((dif - 2) / 4, 0, 1), 0.5)
        novo = novo * (1 - w[..., None]) + pele * w[..., None]
    return (np.clip(cv2.cvtColor(novo.astype(np.float32), cv2.COLOR_LAB2RGB), 0, 1) * 255).round().astype(np.uint8)


VERDE_ESTACAO = "7CA194"  # o das cantoneiras


def piso_verde(t, borda=0.018):
    """O Tripo pintou o piso de marrom. No desenho ele é verde-água, com uma borda laranja fina."""
    s = soldar(t)
    v = lambda q: s.vertices[np.unique(s.faces[q])]
    alt, piso = np.ptp(s.bounds[:, 1]), s.bounds[0, 1]
    # a base é a peça mais larga que começa acima do rodapé
    base = max((q for q in componentes(s) if v(q)[:, 1].min() > piso + 0.02 * alt), key=lambda q: np.ptp(v(q)[:, 0]))
    topo = v(base)
    topo = topo[topo[:, 1] > topo[:, 1].max() - 0.003 * alt][:, [0, 2]]
    lados = ConvexHull(topo).equations  # distância até a beira do topo, negativa para dentro
    dentro = lambda p: (p[:, [0, 2]] @ lados[:, :2].T + lados[:, 2]).max(1) < -borda
    return pintar(t, base[s.face_normals[base][:, 1] > 0.7], VERDE_ESTACAO, dentro)


def dentro_da_vala(t):
    """Faces da vala que existe no piso da estação, na frente da torre (ver blocos_estacao)."""
    c = t.triangles_center
    h = (c[:, 1] - t.bounds[0, 1]) / np.ptp(t.bounds[:, 1])
    return (abs(c[:, 0]) < 0.31) & (c[:, 2] > -0.108) & (c[:, 2] < -0.012) & (h > 0.04) & (h < 0.1385)


def blocos_estacao(t, nos):
    """A torre veio com buracos ao lado das cantoneiras. Um bloco creme tapa os de baixo e entra um pouco na base;
    o outro tapa os de cima e termina antes da curva das cantoneiras. Os limites ficam uns 0,004 para dentro da
    superfície mais recuada de cada lado, medida nesta malha: se gerar outra, meça de novo."""
    s = soldar(t)
    alt, piso = np.ptp(s.bounds[:, 1]), s.bounds[0, 1]
    y = lambda h: piso + h * alt
    v = lambda q: s.vertices[np.unique(s.faces[q])]
    # a torre é a peça mais alta que vai da base ao topo
    torre = max(componentes(s), key=lambda q: np.ptp(v(q)[:, 1]))
    # o piso tem uma vala na frente da torre, com 0,09 de fundo: a placa cobre na cor do piso
    vala = trimesh.creation.box(bounds=[[-0.303, y(0.12), -0.16], [0.303, y(0.1375), -0.012]])
    vala = trimesh.Trimesh(vala.triangles.reshape(-1, 3), np.arange(36).reshape(-1, 3), process=False)
    return dict(pisoVala=("estacao", vala, VERDE_ESTACAO),
                blocoBaixo=("estacao", bloco(s, torre, y(0.26), y(0.09), y(0.30), 0.300, -0.113, -0.395), COR_CREME),
                blocoCima=("estacao", bloco(s, torre, y(0.26), y(0.78), y(0.905), 0.290, -0.113, -0.398), COR_CREME))


# Medidas desta malha da central, com a frente em +z: se gerar outra, meça de novo.
PORTAS_KAFKA = ((-0.3567, -0.1868), (-0.0891, 0.0935), (0.1917, 0.3611))  # batentes de cada porta da frente, em x
VERGA_KAFKA = 0.191  # altura da parte de baixo da verga
BOCA_KAFKA = 0.33  # a moldura das portas vai de z 0,305 a 0,365: o túnel começa dentro dela
PLACA_KAFKA = (-0.308, 0.018)  # placa que fecha a porta de trás: z e a altura em que ela começa


def caixa_aberta(x0, x1, y0, y1, z0, z1):
    """Piso, teto, duas paredes e o fundo (em z0), sem a frente. As faces olham para dentro."""
    c = np.array([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2])
    v = np.array([[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)])
    tri = []
    for a, b, d, e in ((0, 1, 3, 2), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)):
        for p in ((a, b, d), (a, d, e)):
            q = v[list(p)]
            n = np.cross(q[1] - q[0], q[2] - q[0])
            tri.append(q if n @ (c - q.mean(0)) > 0 else q[::-1])
    tri = np.array(tri)
    return trimesh.Trimesh(tri.reshape(-1, 3), np.arange(3 * len(tri)).reshape(-1, 3), process=False)


def tuneis_kafka(t, nos):
    """As portas da frente são buracos e a parte de baixo é oca: por elas se via o outro lado da peça.
    Atrás de cada uma entra um túnel escuro, com 40% da profundidade da peça e uns 0,003 mais largo que os
    batentes, para a borda ficar escondida na moldura. Atrás, uma faixa na cor da placa fecha a fresta
    de 1,8 cm entre ela e o chão."""
    s = soldar(t)
    piso, fundo = s.bounds[0, 1], BOCA_KAFKA - 0.4 * np.ptp(s.bounds[:, 2])
    pecas = {f"tunel{i + 1}": ("kafka", caixa_aberta(x0 - 0.003, x1 + 0.003, piso + 0.002, VERGA_KAFKA + 0.003, fundo, BOCA_KAFKA), COR_TELA)
             for i, (x0, x1) in enumerate(PORTAS_KAFKA)}
    # a cor da placa, lida na textura
    z, y = PLACA_KAFKA
    c, n = t.triangles_center, t.face_normals
    placa = (abs(c[:, 2] - z) < 0.004) & (abs(c[:, 0]) < 0.15) & (c[:, 1] < 0.19) & (n[:, 2] < -0.9)
    img = textura(t)
    h, w = img.shape[:2]
    uv = np.array(t.visual.uv)[t.faces[placa]].mean(1)
    cor = np.median(img[((1 - uv[:, 1]) * h).astype(int).clip(0, h - 1), (uv[:, 0] * w).astype(int).clip(0, w - 1)], axis=0)
    p = s.vertices[np.unique(s.faces[placa])]
    x0, x1 = p[:, 0].min() - 0.006, p[:, 0].max() + 0.006
    faixa = np.array([[x0, piso, z + 0.0005], [x1, piso, z + 0.0005], [x1, y + 0.004, z + 0.0005], [x0, y + 0.004, z + 0.0005]])
    faixa = trimesh.Trimesh(faixa[[0, 2, 1, 0, 3, 2]], np.arange(6).reshape(-1, 3), process=False)  # virada para trás (-z)
    pecas["faixaPorta"] = ("kafka", faixa, "%02X%02X%02X" % tuple(int(round(k)) for k in cor))
    return pecas


PECAS = {
    "robo": dict(separar=robo, telas=("visor", "telaMochila"), saturacao=1.28, normais="malha", creme=False),
    "loja": dict(separar=so_tela("loja", (0.6, 0.85)), telas=("tela",)),
    "kafka": dict(separar=so_tela("kafka", (0.5, 0.9)), telas=("tela",), giro=-90, tampoes=tuneis_kafka),
    "estacao": dict(separar=so_tela("estacao", (0.6, 0.95)), telas=("tela",), giro=-90, tampoes=blocos_estacao,
                    sem_contorno=dentro_da_vala, preparar=piso_verde),
    "quarentena": dict(separar=quarentena, telas=("tela",), giro=-90, tampoes=fundos_quarentena,
                       roxo=True, preparar=fechar_dobradicas,
                       cores=dict(dobradicas="856AA1")),
    "bug": dict(separar=bug, giro=-90, creme=False, roxo=True, retocar=rosto_bug),
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in PECAS:
        raise SystemExit("uso: python ferramentas/tratar.py " + "|".join(PECAS))
    nome = sys.argv[1]
    orig = RAIZ / "assets/tripo" / nome
    saida = RAIZ / "assets/modelos" / f"{nome}.glb"
    montar(orig / "malha.glb", orig / "textura.glb", str(saida), **PECAS[nome])
    # trimesh drops Tripo's AI-generated content label on export; its terms require keeping it.
    copy_ai_label(tripo_sources(nome), saida)

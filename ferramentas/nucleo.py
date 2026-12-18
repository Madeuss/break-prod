"""Tratamento dos modelos do Tripo: cor, emendas, contorno e separação em nós."""
import io
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
import cv2
import networkx as nx
import numpy as np
import trimesh
from PIL import Image, ImageEnhance
from scipy.ndimage import binary_opening, distance_transform_edt, label
from scipy.spatial import ConvexHull, cKDTree

COR_CONTORNO = "33291F"
COR_TELA = "17202B"
COR_CREME = "E8DCC0"  # o mesmo de CREME_LAB
CREME_LAB = np.array([88.1, -0.7, 15.2])  # creme do robô, referência das outras peças
ROXO_LAB = np.array([64.3, 20.2, -30.1])  # #A592D2: sob a luz quente da cena aparece perto de #AD90C5, o roxo das referências


def linear(hexa):
    f = lambda c: ((c / 255 + 0.055) / 1.055) ** 2.4 if c / 255 > 0.04045 else c / 255 / 12.92
    return [int(round(255 * f(c))) for c in bytes.fromhex(hexa)] + [255]


def carregar(caminho, sem_contorno=False):
    """Abre o GLB. O MCP do Tripo exporta com meshopt, que o trimesh não lê: decodifica uma cópia temporária.
    sem_contorno: deixa de fora os nós contorno_* de um modelo pronto, que são do avesso de propósito."""
    dados = Path(caminho).read_bytes()
    cabecalho = json.loads(dados[20:20 + struct.unpack("<I", dados[12:16])[0]])
    if "EXT_meshopt_compression" not in cabecalho.get("extensionsUsed", []):
        cena = trimesh.load(caminho)
        if sem_contorno and isinstance(cena, trimesh.Scene):
            cena.delete_geometry([g for g in cena.geometry if g.startswith("contorno_")])
        return cena.to_geometry()
    npx = shutil.which("npx")
    if not npx:
        raise SystemExit(f"{caminho} usa EXT_meshopt_compression: instale o Node.js para decodificar com gltf-transform")
    with tempfile.TemporaryDirectory() as pasta:
        copia = Path(pasta) / "decodificado.glb"
        subprocess.run([npx, "--yes", "@gltf-transform/cli@4", "dequantize", str(Path(caminho).resolve()), str(copia)],
                       check=True, capture_output=True)
        return trimesh.load(copia).to_geometry()


def do_mcp(caminho):
    """O MCP do Tripo exporta com meshopt e com a frente em +x; o site, sem meshopt e com a frente em +z."""
    return b"EXT_meshopt_compression" in Path(caminho).read_bytes()[:20000]


def ver_avesso(malha, direcao, pixels=320):
    """Olha a malha de uma direção e marca os pixels em que a primeira superfície visível é um avesso."""
    d = np.array(direcao, float) / np.linalg.norm(direcao)
    lado = np.cross([0, 1, 0], d)
    lado = lado / np.linalg.norm(lado) if np.linalg.norm(lado) > 1e-6 else np.array([1.0, 0, 0])
    cima = np.cross(d, lado)
    meio, raio = malha.bounds.mean(0), np.linalg.norm(np.ptp(malha.bounds, axis=0)) / 2
    passo = 2 * raio / pixels
    tri = malha.triangles - meio
    # pontos a menos de meio pixel um do outro em cada triângulo
    n = np.maximum(1, np.ceil(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2).max(1) / (passo * 0.45))).astype(int)
    prof = np.full(pixels * pixels, -np.inf)
    avesso = np.zeros(pixels * pixels, bool)
    frente = malha.face_normals @ d
    for avessos in (False, True):
        z = np.full(pixels * pixels, -np.inf)
        for k in np.unique(n):
            f = np.where((n == k) & ((frente < -0.02) if avessos else (frente > 0)))[0]
            if not len(f):
                continue
            i, j = np.meshgrid(np.arange(k + 1), np.arange(k + 1))
            i, j = i[i + j <= k] / k, j[i + j <= k] / k
            p = (tri[f, 0][:, None] * (1 - i - j)[:, None] + tri[f, 1][:, None] * i[:, None] + tri[f, 2][:, None] * j[:, None]).reshape(-1, 3)
            px = ((p @ lado + raio) / passo).astype(int).clip(0, pixels - 1)
            py = ((raio - p @ cima) / passo).astype(int).clip(0, pixels - 1)
            np.maximum.at(z, py * pixels + px, p @ d)
        if avessos:
            avesso = z > prof + 0.004
        else:
            prof = z
    return avesso.reshape(pixels, pixels), (prof > -np.inf).reshape(pixels, pixels) | avesso.reshape(pixels, pixels)


def buracos(malha, minimo=12):
    """Aberturas que deixam ver por dentro, olhando de lado e de cima (por baixo não conta: a peça fica no chão).
    Devolve [(pixels, vista, altura de 0 a 1 na imagem)], da maior para a menor."""
    nomes = ["frente", "frente-esquerda", "esquerda", "costas-esquerda", "costas", "costas-direita", "direita", "frente-direita"]
    achados = []
    for grau, sufixo in ((0, ""), (35, ", de cima")):
        for i, nome in enumerate(nomes):
            a, e = np.radians(45 * i), np.radians(grau)
            avesso, peca = ver_avesso(malha, (np.sin(a) * np.cos(e), np.sin(e), np.cos(a) * np.cos(e)))
            grupos, total = label(binary_opening(avesso, np.ones((2, 2))), np.ones((3, 3)))
            linhas = np.where(peca.any(1))[0]
            for g in range(1, total + 1):
                y = np.where(grupos == g)[0]
                if len(y) >= minimo:
                    achados.append((len(y), nome + sufixo, 1 - (y.mean() - linhas[0]) / np.ptp(linhas)))
    return sorted(achados, reverse=True)


def soldar(malha):
    """Cópia com as emendas de UV unidas e as faces na mesma ordem, para separar os pedaços da malha pintada."""
    s = trimesh.Trimesh(malha.vertices, malha.faces, process=False)
    s.merge_vertices(merge_tex=True, merge_norm=True)
    return s


def fechar_abertura(malha, faces):
    """Fecha a abertura de um pedaço solto voltada para a frente (+z), sem mover nenhum vértice."""
    s = soldar(malha)
    f = s.faces[faces]
    arestas, vezes = np.unique(np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0, return_counts=True)
    laco = [a for a, _ in nx.find_cycle(nx.Graph(arestas[vezes == 1].tolist()))]
    if len(laco) != (vezes == 1).sum():
        raise SystemExit("o pedaço tem mais de uma abertura")
    p = s.vertices[laco]
    cruz = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if sum(cruz((0, 0), p[i - 1], p[i]) for i in range(len(p))) < 0:
        p = p[::-1]
    resto, novas = list(range(len(p))), []
    while len(resto) > 2:  # recorta uma orelha por vez
        for i in range(len(resto)):
            a, b, c = resto[i - 1], resto[i], resto[(i + 1) % len(resto)]
            dentro = any(min(cruz(p[a], p[b], p[k]), cruz(p[b], p[c], p[k]), cruz(p[c], p[a], p[k])) >= 0 for k in resto if k not in (a, b, c))
            if cruz(p[a], p[b], p[c]) > 1e-12 and not dentro:
                break
        else:
            raise SystemExit("não consegui fechar a abertura")
        novas.append((a, b, c))
        resto.pop(i)
    uv = np.array(malha.visual.uv)
    return trimesh.Trimesh(np.vstack([malha.vertices, p]), np.vstack([malha.faces, np.array(novas) + len(malha.vertices)]),
                           vertex_normals=np.vstack([malha.vertex_normals, np.tile([0.0, 0.0, 1.0], (len(p), 1))]),
                           visual=trimesh.visual.TextureVisuals(uv=np.vstack([uv, np.tile(uv[malha.faces[faces[0], 0]], (len(p), 1))]), material=malha.visual.material),
                           process=False)


def bloco(malha, faces, altura, y0, y1, lado, frente, costas):
    """Bloco que tapa buracos por dentro: segue o contorno da parede na altura dada, até os limites
    lado (x, dos dois lados), frente e costas (z)."""
    p = malha.vertices[np.unique(malha.faces[faces])]
    p = p[abs(p[:, 1] - altura) < 0.01][:, [0, 2]]
    borda = p[ConvexHull(p).vertices]
    borda = np.c_[np.interp(borda[:, 0], [p[:, 0].min(), p[:, 0].max()], [-lado, lado]),
                  np.interp(borda[:, 1], [p[:, 1].min(), p[:, 1].max()], [costas, frente])]
    n = len(borda)
    v = np.vstack([np.insert(borda, 1, y0, axis=1), np.insert(borda, 1, y1, axis=1)])
    f = [x for i in range(n) for x in ([i, (i + 1) % n, n + i], [(i + 1) % n, n + (i + 1) % n, n + i])]
    f += [x for i in range(1, n - 1) for x in ([0, i, i + 1], [n, n + i + 1, n + i])]
    b = trimesh.Trimesh(v, f, process=False)
    b.fix_normals()
    return trimesh.Trimesh(b.triangles.reshape(-1, 3), np.arange(3 * len(b.faces)).reshape(-1, 3), process=False)


def tampao(malha, faces, y, para_cima, folga=0.93):
    """Placa horizontal que fecha um pedaço oco: contorno das faces visto de cima, encolhido para não vazar."""
    p = malha.vertices[np.unique(malha.faces[faces])][:, [0, 2]]
    borda = p[ConvexHull(p).vertices]
    meio = (p.min(0) + p.max(0)) / 2
    borda = meio + (borda - meio) * folga
    v = np.insert(np.vstack([meio, borda]), 1, y, axis=1)
    n = len(borda)
    f = np.array([[0, 1 + i, 1 + (i + 1) % n] for i in range(n)])
    placa = trimesh.Trimesh(v, f, process=False)
    if (placa.face_normals[0, 1] > 0) != para_cima:
        placa = trimesh.Trimesh(v, f[:, ::-1], process=False)
    return placa


def componentes(malha):
    """Pedaços soltos da malha, do maior para o menor (índices das faces)."""
    r = trimesh.graph.connected_component_labels(malha.face_adjacency, node_count=len(malha.faces))
    return sorted((np.where(r == i)[0] for i in range(r.max() + 1)), key=lambda q: -len(q))


def textura(malha):
    return np.array(malha.visual.material.baseColorTexture.convert("RGB"))


def corrigir_emendas(malha, img):
    """Estende a cor para fora das ilhas de UV, senão o fundo preto vaza nas emendas."""
    h, w = img.shape[:2]
    uv = np.array(malha.visual.uv)
    px = np.c_[uv[:, 0] * w, (1 - uv[:, 1]) * h]
    m = np.zeros((h, w), np.uint8)
    for f in malha.faces:
        cv2.fillConvexPoly(m, np.round((px[f] - 0.5) * 16).astype(np.int32), 1, shift=4)
    m &= ((img.max(2) > 14) | (cv2.erode(m, np.ones((9, 9))) > 0)).astype(np.uint8)
    m = cv2.erode(m, np.ones((3, 3)))
    i = distance_transform_edt(m == 0, return_distances=False, return_indices=True)
    return img[i[0], i[1]]


def texels_3d(malha, forma):
    """Posição 3D de cada texel da textura (NaN fora das ilhas de UV), para retocar a pintura pela forma."""
    h, w = forma[:2]
    uv = np.array(malha.visual.uv)
    px = np.c_[uv[:, 0] * w, (1 - uv[:, 1]) * h] - 0.5
    pos = np.full((h, w, 3), np.nan, np.float32)
    for f in malha.faces:
        q = px[f]
        x0, y0 = np.maximum(np.floor(q.min(0)).astype(int) - 1, 0)
        x1, y1 = np.minimum(np.ceil(q.max(0)).astype(int) + 2, [w, h])
        base = np.c_[q, np.ones(3)].T
        if x1 <= x0 or y1 <= y0 or abs(np.linalg.det(base)) < 1e-9:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
        b = np.linalg.solve(base, np.stack([xs.ravel(), ys.ravel(), np.ones(xs.size)]))
        ok = (b > -0.02).all(0)
        pos[ys.ravel()[ok], xs.ravel()[ok]] = b[:, ok].T @ malha.vertices[f]
    return pos


def pintar(malha, faces, cor, dentro):
    """Repinta na textura os pontos das faces em que dentro(posições 3D) é verdadeiro. Devolve outra malha."""
    img = textura(malha)
    h, w = img.shape[:2]
    for f in malha.faces[faces]:
        px = np.c_[np.array(malha.visual.uv)[f, 0] * w, (1 - np.array(malha.visual.uv)[f, 1]) * h] - 0.5
        x0, y0 = np.maximum(np.floor(px.min(0)).astype(int) - 1, 0)
        x1, y1 = np.minimum(np.ceil(px.max(0)).astype(int) + 2, [w, h])
        xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
        base = np.c_[px, np.ones(3)].T
        if abs(np.linalg.det(base)) < 1e-9:
            continue
        b = np.linalg.solve(base, np.stack([xs.ravel(), ys.ravel(), np.ones(xs.size)]))
        ok = (b > -0.02).all(0)
        ok[ok] = dentro(b[:, ok].T @ malha.vertices[f])
        img[ys.ravel()[ok], xs.ravel()[ok]] = list(bytes.fromhex(cor))
    material = malha.visual.material.copy()
    material.baseColorTexture = Image.fromarray(img)
    return trimesh.Trimesh(malha.vertices, malha.faces, vertex_normals=malha.vertex_normals, process=False,
                           visual=trimesh.visual.TextureVisuals(uv=np.array(malha.visual.uv), material=material))


def igualar_creme(img, alvo=CREME_LAB):
    lab = cv2.cvtColor(img.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    p = np.clip((lab[..., 0] - 76) / 8, 0, 1) * np.clip((14 - np.abs(lab[..., 1])) / 6, 0, 1) * np.clip((lab[..., 2] - 2) / 5, 0, 1)
    if (p > 0.9).sum() < 500:
        return img
    med = np.array([np.median(lab[..., k][p > 0.9]) for k in range(3)])
    novo = lab.copy()
    novo[..., 0] += (alvo[0] - med[0]) * 0.6
    novo[..., 1:] = alvo[1:] + np.clip(lab[..., 1:] - med[1:], -12, 12) * np.float32([0.12, 0.25])
    p = p[..., None]
    rgb = cv2.cvtColor((lab * (1 - p) + novo * p).astype(np.float32), cv2.COLOR_LAB2RGB)
    return (np.clip(rgb, 0, 1) * 255).round().astype(np.uint8)


def igualar_roxo(img, alvo=ROXO_LAB):
    """Leva o tom médio do roxo para o das referências, mantendo luz e sombra. Creme, verde-água e linhas escuras ficam de fora."""
    lab = cv2.cvtColor(img.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    p = np.clip((lab[..., 1] - 8) / 10, 0, 1) * np.clip((-lab[..., 2] - 6) / 10, 0, 1) * np.clip((lab[..., 0] - 26) / 10, 0, 1)
    if (p > 0.3).sum() < 500:
        return img
    med = np.array([np.median(lab[..., k][p > 0.3]) for k in range(3)])
    novo = lab.copy()
    novo[..., 0] += alvo[0] - med[0]
    novo[..., 1:] = alvo[1:] + (lab[..., 1:] - med[1:]) * 0.4
    p = p[..., None]
    rgb = cv2.cvtColor((lab * (1 - p) + novo * p).astype(np.float32), cv2.COLOR_LAB2RGB)
    return (np.clip(rgb, 0, 1) * 255).round().astype(np.uint8)


def achar_tela(malha, y=(0, 1)):
    """Superfície plana, grande, escura e virada para a frente (+z), na faixa de altura y (0 a 1).
    Entre as grandes vale a mais à frente: atrás da tela pode haver um painel escondido, também escuro."""
    c, n = malha.triangles_center, malha.face_normals
    img = textura(malha)
    h, w = img.shape[:2]
    uv = np.array(malha.visual.uv)[malha.faces].mean(1)
    cor = img[((1 - uv[:, 1]) * h).astype(int).clip(0, h - 1), (uv[:, 0] * w).astype(int).clip(0, w - 1)]
    alt = (c[:, 1] - malha.bounds[0, 1]) / np.ptp(malha.bounds[:, 1])
    i = np.where((n[:, 2] > 0.95) & (cor.max(1) < 75) & (alt > y[0]) & (alt < y[1]))[0]
    if not len(i):
        return i
    area, z = malha.area_faces[i], c[i, 2]
    planos = {v: area[abs(z - v) < 0.004].sum() for v in np.unique(z.round(3))}
    melhor = max(v for v, a in planos.items() if a > 0.5 * max(planos.values()))
    return i[abs(z - melhor) < 0.004]


def montar(malha_cinza, malha_pintada, saida, separar, telas=(), contorno=0.0035,
           creme=True, saturacao=1.0, normais="textura", giro=0, tampoes=None,
           roxo=False, preparar=None, cores=None, sem_contorno=None, retocar=None):
    """separar(malha) -> (nome do nó de cada face, {nó: pivô}).
    giro: graus em torno de y para a frente ficar em +z (o MCP exporta virado para +x: use -90).
    cores: {nó: cor em hexa} para nós de cor lisa, sem a pintura do Tripo.
    sem_contorno(malha) -> faces (verdadeiro ou falso) que não ganham contorno, por ficarem cobertas.
    preparar(malha pintada) -> malha: consertos de geometria antes de separar.
    tampoes(malha, nós) -> {nó: (nó pai, malha, cor)}, peças lisas e sem contorno que fecham vazios e buracos.
    retocar(malha pintada, imagem) -> imagem: consertos na pintura, depois de acertar as cores."""
    m, t = carregar(malha_cinza), carregar(malha_pintada)
    for x in (m, t):
        x.apply_transform(trimesh.transformations.rotation_matrix(np.radians(giro), [0, 1, 0]))
    if len(m.faces) != len(t.faces):
        raise SystemExit("malha e textura têm número de faces diferente: são de gerações distintas?")
    if preparar:
        t = preparar(t)
    v, f, uv = t.vertices, t.faces, np.array(t.visual.uv)
    nv = t.vertex_normals.copy() if normais == "textura" else m.vertex_normals[cKDTree(m.vertices).query(v)[1]]
    img = corrigir_emendas(t, textura(t))
    if saturacao != 1:
        img = np.array(ImageEnhance.Contrast(ImageEnhance.Color(Image.fromarray(img)).enhance(saturacao)).enhance(1.06))
    if creme:
        img = igualar_creme(img)
    if roxo:
        img = igualar_roxo(img)
    if retocar:
        img = retocar(t, img)
    b = io.BytesIO()
    Image.fromarray(img).save(b, "JPEG", quality=90)
    b.seek(0)
    Mat, Vis = trimesh.visual.material.PBRMaterial, trimesh.visual.TextureVisuals
    pintura = Mat(name="pintura", baseColorTexture=Image.open(b), metallicFactor=0.0, roughnessFactor=0.75)
    traco = Mat(name="contorno", baseColorFactor=linear(COR_CONTORNO), metallicFactor=0.0, roughnessFactor=1.0)
    nos, pivos = separar(m, t)
    cena, nomes = trimesh.Scene(), list(dict.fromkeys(nos))
    for g in nomes:
        p = np.array(pivos.get(g, (0, 0, 0)), float)
        u, inv = np.unique(f[nos == g], return_inverse=True)
        vv, tuv, mat = v[u] - p, uv[u], pintura
        if g in telas:  # UV próprio de 0 a 1, para desenhar com CanvasTexture
            tuv = (vv[:, :2] - vv[:, :2].min(0)) / np.ptp(vv[:, :2], axis=0)
            if g == "telaMochila":
                tuv[:, 0] = 1 - tuv[:, 0]
            mat = Mat(name=g, baseColorFactor=linear(COR_TELA), metallicFactor=0.0, roughnessFactor=0.75)
        elif cores and g in cores:
            mat = Mat(name=g, baseColorFactor=linear(cores[g]), metallicFactor=0.0, roughnessFactor=0.75)
        cena.add_geometry(trimesh.Trimesh(vv, inv.reshape(-1, 3), vertex_normals=nv[u], visual=Vis(uv=tuv, material=mat), process=False),
                          node_name=g, geom_name=g, transform=trimesh.transformations.translation_matrix(p))
    for g in nomes:
        if g in telas or not contorno:
            continue
        p = np.array(pivos.get(g, (0, 0, 0)), float)
        c = trimesh.Trimesh(v, f[nos == g], process=False)
        c.remove_unreferenced_vertices()
        c.merge_vertices(merge_tex=True, merge_norm=True)
        n = c.vertex_normals
        vv = c.vertices + n * contorno - p
        fc = c.faces[~sem_contorno(t)[nos == g]] if sem_contorno else c.faces
        cena.add_geometry(trimesh.Trimesh(vv, fc[:, ::-1], vertex_normals=-n, visual=Vis(uv=np.zeros((len(vv), 2)), material=traco), process=False),
                          node_name="contorno_" + g, geom_name="contorno_" + g, parent_node_name=g)
    for g, (pai, placa, cor) in (tampoes(t, nos) if tampoes else {}).items():
        placa.apply_translation(-np.array(pivos.get(pai, (0, 0, 0)), float))
        liso = Mat(name=g, baseColorFactor=linear(cor), metallicFactor=0.0, roughnessFactor=1.0 if cor == COR_TELA else 0.75)
        placa = trimesh.Trimesh(placa.vertices, placa.faces, vertex_normals=placa.vertex_normals,
                                visual=Vis(uv=np.zeros((len(placa.vertices), 2)), material=liso), process=False)
        cena.add_geometry(placa, node_name=g, geom_name=g, parent_node_name=pai)
    cena.export(saida, include_normals=True)
    total = sum(len(x.faces) for k, x in cena.geometry.items() if not k.startswith("contorno_"))
    print(f"{saida}: nós {nomes}, {total} triângulos (mais o contorno)")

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
from scipy.ndimage import distance_transform_edt
from scipy.spatial import ConvexHull, cKDTree

COR_CONTORNO = "33291F"
COR_TELA = "17202B"
CREME_LAB = np.array([88.1, -0.7, 15.2])  # creme do robô, referência das outras peças
ROXO_LAB = np.array([64.3, 20.2, -30.1])  # #A592D2: sob a luz quente da cena aparece perto de #AD90C5, o roxo das referências


def linear(hexa):
    f = lambda c: ((c / 255 + 0.055) / 1.055) ** 2.4 if c / 255 > 0.04045 else c / 255 / 12.92
    return [int(round(255 * f(c))) for c in bytes.fromhex(hexa)] + [255]


def carregar(caminho):
    """Abre o GLB. O MCP do Tripo exporta com meshopt, que o trimesh não lê: decodifica uma cópia temporária."""
    dados = Path(caminho).read_bytes()
    cabecalho = json.loads(dados[20:20 + struct.unpack("<I", dados[12:16])[0]])
    if "EXT_meshopt_compression" not in cabecalho.get("extensionsUsed", []):
        return trimesh.load(caminho).to_geometry()
    npx = shutil.which("npx")
    if not npx:
        raise SystemExit(f"{caminho} usa EXT_meshopt_compression: instale o Node.js para decodificar com gltf-transform")
    with tempfile.TemporaryDirectory() as pasta:
        copia = Path(pasta) / "decodificado.glb"
        subprocess.run([npx, "--yes", "@gltf-transform/cli@4", "dequantize", str(Path(caminho).resolve()), str(copia)],
                       check=True, capture_output=True)
        return trimesh.load(copia).to_geometry()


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
           roxo=False, preparar=None, cores=None):
    """separar(malha) -> (nome do nó de cada face, {nó: pivô}).
    giro: graus em torno de y para a frente ficar em +z (o MCP exporta virado para +x: use -90).
    cores: {nó: cor em hexa} para nós de cor lisa, sem a pintura do Tripo.
    preparar(malha pintada) -> malha: consertos de geometria antes de separar.
    tampoes(malha, nós) -> {nó: (nó pai, placa)}, fundos escuros para peças ocas que abrem."""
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
        cena.add_geometry(trimesh.Trimesh(vv, c.faces[:, ::-1], vertex_normals=-n, visual=Vis(uv=np.zeros((len(vv), 2)), material=traco), process=False),
                          node_name="contorno_" + g, geom_name="contorno_" + g, parent_node_name=g)
    for g, (pai, placa) in (tampoes(t, nos) if tampoes else {}).items():
        placa.apply_translation(-np.array(pivos.get(pai, (0, 0, 0)), float))
        escuro = Mat(name=g, baseColorFactor=linear(COR_TELA), metallicFactor=0.0, roughnessFactor=1.0)
        placa = trimesh.Trimesh(placa.vertices, placa.faces, vertex_normals=np.repeat(placa.face_normals[:1], len(placa.vertices), 0),
                                visual=Vis(uv=np.zeros((len(placa.vertices), 2)), material=escuro), process=False)
        cena.add_geometry(placa, node_name=g, geom_name=g, parent_node_name=pai)
    cena.export(saida, include_normals=True)
    total = sum(len(x.faces) for k, x in cena.geometry.items() if not k.startswith("contorno_"))
    print(f"{saida}: nós {nomes}, {total} triângulos (mais o contorno)")

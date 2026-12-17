"""Tratamento dos modelos do Tripo: cor, emendas, contorno e separação em nós."""
import io
import cv2
import numpy as np
import trimesh
from PIL import Image, ImageEnhance
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree

COR_CONTORNO = "33291F"
COR_TELA = "17202B"
CREME_LAB = np.array([88.1, -0.7, 15.2])  # creme do robô, referência das outras peças


def linear(hexa):
    f = lambda c: ((c / 255 + 0.055) / 1.055) ** 2.4 if c / 255 > 0.04045 else c / 255 / 12.92
    return [int(round(255 * f(c))) for c in bytes.fromhex(hexa)] + [255]


def carregar(caminho):
    return trimesh.load(caminho).to_geometry()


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


def achar_tela(malha, y=(0, 1)):
    """Maior superfície plana, escura e virada para a frente (+z), na faixa de altura y (0 a 1)."""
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
    melhor = max(np.unique(z.round(3)), key=lambda v: area[abs(z - v) < 0.004].sum())
    return i[abs(z - melhor) < 0.004]


def montar(malha_cinza, malha_pintada, saida, separar, telas=(), contorno=0.0035,
           creme=True, saturacao=1.0, normais="textura"):
    """separar(malha) -> (nome do nó de cada face, {nó: pivô})."""
    m, t = carregar(malha_cinza), carregar(malha_pintada)
    if len(m.faces) != len(t.faces):
        raise SystemExit("malha e textura têm número de faces diferente: são de gerações distintas?")
    v, f, uv = t.vertices, t.faces, np.array(t.visual.uv)
    nv = t.vertex_normals.copy() if normais == "textura" else m.vertex_normals[cKDTree(m.vertices).query(v)[1]]
    img = corrigir_emendas(t, textura(t))
    if saturacao != 1:
        img = np.array(ImageEnhance.Contrast(ImageEnhance.Color(Image.fromarray(img)).enhance(saturacao)).enhance(1.06))
    if creme:
        img = igualar_creme(img)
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
    cena.export(saida, include_normals=True)
    total = sum(len(x.faces) for k, x in cena.geometry.items() if not k.startswith("contorno_"))
    print(f"{saida}: nós {nomes}, {total} triângulos (mais o contorno)")

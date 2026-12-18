"""Uso: python ferramentas/inspecionar.py arquivo.glb
Rode na malha cinza ANTES de pagar pela textura, e no modelo pronto depois do tratar.py
(o contorno fica de fora: ele é do avesso de propósito)."""
import sys
import numpy as np
import trimesh
from nucleo import buracos, carregar, componentes, do_mcp, soldar

m = carregar(sys.argv[1], sem_contorno=True)
if do_mcp(sys.argv[1]):  # frente de +x para +z, para os nomes das vistas saírem certos
    m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [0, 1, 0]))
p = componentes(soldar(m))  # soldado: no modelo pronto as emendas da textura separariam os pedaços
tam = np.ptp(m.bounds, axis=0)
print(f"triângulos: {len(m.faces)}\npedaços soltos: {len(p)}\nlargura x altura x profundidade: {tam.round(3)}")
for q in p[:15]:
    v = m.vertices[np.unique(m.faces[q])]
    print(f"  {len(q):6d} faces  y {v[:, 1].min():.2f} a {v[:, 1].max():.2f}")
if len(p) > 120:
    print("ALERTA: malha muito picada. O banco no P1.0 veio com 293 pedaços e a pintura borrou. Não pague a textura.")
else:
    print("Contagem dentro do esperado (loja 24, robô 55). Confira também a forma visualmente.")

achados = buracos(m)
if achados:
    print(f"ALERTA: há buracos que deixam ver por dentro, em {len({v for _, v, _ in achados})} de 16 vistas. Veja a malha de perto antes de pagar a textura. Os maiores:")
    for pixels, vista, altura in achados[:8]:
        print(f"  {vista}: a {altura:.0%} da altura da imagem, {pixels} pixels")
else:
    print("Nenhum buraco que deixe ver por dentro, em 16 vistas. Não detecta valas no piso nem vãos que atravessam a peça.")

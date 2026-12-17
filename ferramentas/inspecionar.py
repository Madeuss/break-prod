"""Uso: python ferramentas/inspecionar.py arquivo.glb
Rode na malha cinza ANTES de pagar pela textura."""
import sys
import numpy as np
from nucleo import carregar, componentes

m = carregar(sys.argv[1])
p = componentes(m)
tam = np.ptp(m.bounds, axis=0)
print(f"triângulos: {len(m.faces)}\npedaços soltos: {len(p)}\nlargura x altura x profundidade: {tam.round(3)}")
for q in p[:15]:
    v = m.vertices[np.unique(m.faces[q])]
    print(f"  {len(q):6d} faces  y {v[:, 1].min():.2f} a {v[:, 1].max():.2f}")
if len(p) > 120:
    print("ALERTA: malha muito picada. O banco no P1.0 veio com 293 pedaços e a pintura borrou. Não pague a textura.")
else:
    print("Contagem dentro do esperado (loja 24, robô 55). Confira também a forma visualmente.")

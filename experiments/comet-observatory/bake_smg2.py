"""Galaxy 2 Comet Observatory (DemoAstroPlanet, ending model, already ~29k triangles): bake TEV colours per corner.
Additive glow/light effects are left out. out: bake/smg2-observatory.npz (same layout as decimate_blender output)."""
from pathlib import Path
import numpy as np
import assemble as A, bake as B
A.OBJ = Path('F:/claude/mkwii-globe/inputs/smg2-mini/DATA/files/ObjectData')
ARC = 'DemoAstroPlanet'
B.ANIMS[ARC] = ('DemoEnding3rdLoop.brk',)
groups = [{**g, 'part': ARC} for g in A.model(ARC)]
additive = lambda g: g['mat']['blend'][0] == 1 and g['mat']['blend'][2] == 1
for g in groups:
    if additive(g): print('skip', g['name'], len(g['P']) // 3)
B.bake(groups, 'bake/smg2-observatory-tris.npz', additive)
d = np.load(Path(__file__).parent / 'bake/smg2-observatory-tris.npz'); P = d['P'].astype(np.float64); C = d['C']
flat = P.reshape(-1, 3); key = np.round(flat * 4).astype(np.int64)
uniq, inv = np.unique(key, axis=0, return_inverse=True); inv = inv.reshape(-1)
V = np.zeros((len(uniq), 3)); cnt = np.zeros(len(uniq)); np.add.at(V, inv, flat); np.add.at(cnt, inv, 1); V /= cnt[:, None]
np.savez_compressed(Path(__file__).parent / 'bake/smg2-observatory.npz', P=P.astype(np.float32), C=C, V=V.astype(np.float32), F=inv.reshape(-1, 3))
print('triangles', len(P), 'vertices', len(V), 'extent', V.min(0).round(0), V.max(0).round(0))

"""Fix materials my TEV approximation gets too dark, using the game's own 1/20 miniature as colour reference.

The miniature (AstroDomeDemoAstroGalaxy) is the hub scaled ~1/20 (per-axis fit below). For every full-model
material group, compare the mean luminance of the bake with the miniature colour at the nearest miniature
surface point; groups baked much darker than the miniature take the miniature colours (per corner).
in: bake/observatory-full.npz -> out: bake/observatory-full-fixed.npz
"""
import sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent
import build_obs as O, assemble as A

FIT = np.array([[20.0, -8.0], [20.3, 1617.0], [19.99, 8.0]])     # full = a * mini + b, per axis


def mini_samples():
    m, jm, parts = O.load_model()
    tex = []
    for t in m.textures:
        tex.append(np.asarray(A.tpldec.decode(m.d, t['data'], t['w'], t['h'], t['fmt']).convert('RGBA')).astype(np.float32) / 255)
    pts, cols = [], []
    bary = np.array([(a, b, 1 - a - b) for a in (0.1, 0.33, 0.6) for b in (0.1, 0.33, 0.6) if a + b < 0.95])
    for mi, lst in parts.items():
        T = tex[jm[mi]['tex'][0]]
        P = np.array([c[0] for c in lst]).reshape(-1, 3, 3); C = np.array([c[2] for c in lst]).reshape(-1, 3, 4); U = np.array([c[3] for c in lst]).reshape(-1, 3, 2)
        sp = np.einsum('kj,tjd->tkd', bary, P).reshape(-1, 3); sc = np.einsum('kj,tjd->tkd', bary, C).reshape(-1, 4); su = np.einsum('kj,tjd->tkd', bary, U).reshape(-1, 2)
        col = sc[:, :3] * A.sample(T, su[:, 0], su[:, 1])[:, :3]
        pts.append(sp); cols.append(col)
    P = np.concatenate(pts); C = np.concatenate(cols)
    return P * FIT[:, 0] + FIT[:, 1], C


class Grid:
    def __init__(self, P, cell):
        self.P, self.cell = P, cell; self.k = np.floor(P / cell).astype(np.int64); self.map = {}
        for i, key in enumerate(map(tuple, self.k)): self.map.setdefault(key, []).append(i)
    def nearest(self, Q):
        out = np.zeros(len(Q), np.int64); qk = np.floor(Q / self.cell).astype(np.int64)
        for j, (q, k) in enumerate(zip(Q, qk)):
            best, bd = -1, np.inf
            for r in (1, 2, 4):
                cand = [i for dx in range(-r, r + 1) for dy in range(-r, r + 1) for dz in range(-r, r + 1) for i in self.map.get((k[0] + dx, k[1] + dy, k[2] + dz), ())]
                if cand:
                    c = np.array(cand); dd = ((self.P[c] - q) ** 2).sum(1); i = dd.argmin(); best = c[i]; break
            out[j] = best
        return out


if __name__ == '__main__':
    d = np.load(HERE / 'bake/observatory-full.npz'); P = d['P'].astype(np.float64); C = d['C'].astype(np.float64); names = d['names']
    MP, MC = mini_samples(); print('miniature samples', len(MP))
    g = Grid(MP, 150.0)
    near = g.nearest(P.reshape(-1, 3)).reshape(-1, 3)
    ref = MC[near]                                          # (n,3,3)
    lum = lambda x: x.mean(-1)
    fixed = C.copy(); report = []
    for nm in np.unique(names):
        sel = names == nm
        b, r = lum(C[sel]).mean(), lum(ref[sel]).mean()
        if b < 0.6 * r:
            fixed[sel] = ref[sel]; report.append((nm, round(b, 2), round(r, 2), int(sel.sum())))
    for x in sorted(report, key=lambda x: -x[3]): print('recoloured', *x)
    np.savez_compressed(HERE / 'bake/observatory-full-fixed.npz', P=P.astype(np.float32), C=fixed.astype(np.float32), names=names)

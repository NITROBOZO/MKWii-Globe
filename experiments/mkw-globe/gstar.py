"""Super Mario Galaxy Grand Star (ObjectData/GrandStar.arc -> grandstar.bdl), rendered with its own J3D materials.

Shapes: 1 = body (FooMat), 2 = eyes (Eye), 0 = GrandStarEmpty (translucent 'not collected' shell, skipped).
FooMat: PREV = C0 gold + 1/4 * IndDummy(env) ; PREV += HiLight3(env)      (stage 2 subtracts noise * K0.a = 0)
Eye:    PREV = C0 + RASC(mat 91 grey) * IndDummy(env) ; PREV += C1 (128,180,200) * HiLight(env)
Env texgens: view-space normal, texmtx mode 6: uv = 0.5 + 0.5 * scale * (n.x, -n.y) + trans.
usage: python gstar.py  -> gstar-preview.png
"""
import sys, math
from pathlib import Path
import numpy as np
from PIL import Image

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / 'tools'))
import j3d
from luma import sample

SRC = Path(str(Path(__file__).resolve().parents[2] / 'inputs/smg-disc/grandstar.d'))


def load():
    m = j3d.J3D((SRC / 'grandstar.bdl').read_bytes())
    tex = {t['name']: np.asarray(Image.open(SRC / 'tex' / f"{t['name']}.png").convert('L'), np.float64) / 255 for t in m.textures}
    mats = j3d.materials(m)
    return m, mats, tex


def env_uv(n, tm):
    sx, sy = tm['scale']; tx, ty = tm['trans']
    return 0.5 + 0.5 * sx * n[:, 0] + tx, 0.5 - 0.5 * sy * n[:, 1] + ty


def shade(mat, mats_tex, n, tex):
    name = mat['name']; tm = mat['texmtx']
    if name == 'FooMat':
        u0, v0 = env_uv(n, tm[0]); u1, v1 = env_uv(n, tm[1])
        c0 = np.array(mat['tevcolor'][0][:3]) / 255
        d = sample(tex['IndDummy'][..., None], u0, v0, False)
        h = sample(tex['GroundStarHiLight3'][..., None], u1, v1, False)
        return np.clip(c0 + 0.25 * d, 0, 1) + h
    if name == 'Eye':
        u0, v0 = env_uv(n, tm[0]); u1, v1 = env_uv(n, tm[1])
        ras = np.array(mat['matcolor'][0][:3]) / 255; c1 = np.array(mat['tevcolor'][1][:3]) / 255
        d = sample(tex['IndDummy'][..., None], u0, v0, False)
        h = sample(tex['GroundStarHiLight'][..., None], u1, v1, False)
        return np.clip(ras * d, 0, 1) + c1 * h
    return None


def render(model, yaw=0.0, pitch=0.0, size=256, ss=2, shapes=(1, 2)):
    m, mats, tex = model
    P = m.arrays['pos']; N = m.arrays['nrm']
    S = size * ss
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    R = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    c = (P.max(0) + P.min(0)) / 2; ext = (P.max(0) - P.min(0)).max()
    Pv = (P - c) @ R.T; Nv = N @ R.T; Nv /= np.linalg.norm(Nv, axis=1, keepdims=True)
    scale = S * 0.85 / ext
    X = S / 2 + Pv[:, 0] * scale; Y = S / 2 - Pv[:, 1] * scale; Z = Pv[:, 2]
    zbuf = np.full((S, S), -np.inf); out = np.zeros((S, S, 4))
    s2m = dict(j3d.hierarchy(m))
    for si in shapes:
        mat = mats[s2m[si]]
        for tri in m.shapes[si]['tris']:
            pi = [v['pos'] for v in tri]; ni = [v['nrm'] for v in tri]
            xs, ys = X[pi], Y[pi]
            if (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0]) > 0 and mat['cull'] == 2: continue
            x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), S - 1))
            y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), S - 1))
            if x1 < x0 or y1 < y0: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-12: continue
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
            w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            W = np.stack([w0, w1, 1 - w0 - w1], -1)
            inside = (W >= -1e-9).all(-1)
            if not inside.any(): continue
            zz = W @ Z[pi]; sub = zbuf[y0:y1 + 1, x0:x1 + 1]
            hit = inside & (zz > sub)
            if not hit.any(): continue
            n = W[hit] @ Nv[ni]; n /= np.linalg.norm(n, axis=1, keepdims=True)
            rgb = np.clip(shade(mat, None, n, tex), 0, 1)
            sub[hit] = zz[hit]
            blk = out[y0:y1 + 1, x0:x1 + 1]; blk[hit] = np.concatenate([rgb, np.ones((len(rgb), 1))], 1)
    return out.reshape(size, ss, size, ss, 4).mean((1, 3))


if __name__ == '__main__':
    model = load(); m = model[0]
    P = m.arrays['pos']
    print('bbox', P.min(0).round(1), P.max(0).round(1), 'triangles', [len(s['tris']) for s in m.shapes])
    bg = np.array([0.05, 0.07, 0.2])
    views = [render(model, yaw) for yaw in (0, 35, 90, 180)]
    tiles = [v[..., :3] * v[..., 3:] + bg * (1 - v[..., 3:]) for v in views]
    Image.fromarray((np.concatenate(tiles, 1) * 255).round().astype(np.uint8)).save(HERE / 'gstar-preview.png')
    print('saved gstar-preview.png')

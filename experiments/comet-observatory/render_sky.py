"""Render a J3D sky model (SMG2 WorldMap01Sky) from the origin into a 512x384 menu board image (shown at 16:9).
usage: render_sky.py out.png yaw pitch vfov  -> also writes out.npy (float RGB)"""
import sys, math
from pathlib import Path
import numpy as np
from PIL import Image
import assemble as A, bake as B
A.OBJ = Path('F:/claude/mkwii-globe/inputs/smg2-mini/DATA/files/ObjectData')
ARC = 'WorldMap01Sky'
out, yaw, pitch, vfov = sys.argv[1], *map(float, sys.argv[2:5])
SS = 3; W, H = 512 * SS, 384 * SS
groups = A.model(ARC)
f = A.S.rarc((A.OBJ / (ARC + '.arc')).read_bytes())
jm = A.j3d.J3D(next(v for k, v in f.items() if k.lower().endswith('.bdl')))
texs = {}
for i, t in enumerate(jm.textures):
    texs[i] = np.asarray(A.tpldec.decode(jm.d, t['data'], t['w'], t['h'], t['fmt']).convert('RGBA')).astype(np.float32) / 255
cy_, sy_ = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)); cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
R = np.array([[1, 0, 0], [0, cp, sp], [0, -sp, cp]]) @ np.array([[cy_, 0, -sy_], [0, 1, 0], [sy_, 0, cy_]])   # world -> camera (looks +z)
fy = (H / 2) / math.tan(math.radians(vfov) / 2); fx = fy * (W / H) / (16 / 9) * (4 / 3) / (4 / 3) * (9 / 16) * (16 / 9)
fx = fy * (3 / 4)                                   # board pixels are 4/3 wider than tall on a 16:9 screen
img = np.zeros((H, W, 3)); zb = np.full((H, W), np.inf)
order = sorted(groups, key=lambda g: g['mat']['blend'][0] == 1)       # opaque first, then blended (horizon rim)
for g in order:
    P = g['P']; C = g['C']; U = g['U'] if g.get('U') is not None and len(g['U']) else np.zeros((len(P), 2)); N = g['N']
    V = P @ R.T
    nt = len(P) // 3
    buf = {k: [] for k in ('pix', 'p', 'u', 'n', 'c', 'z')}
    for t in range(nt):
        v = V[3 * t:3 * t + 3]
        if (v[:, 2] < 1).any(): continue
        xs = W / 2 + fx * v[:, 0] / v[:, 2]; ys = H / 2 - fy * v[:, 1] / v[:, 2]
        x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, W - 1); y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, H - 1)
        if x1 < x0 or y1 < y0: continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-9: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
        w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den; w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        Wt = np.stack([w0, w1, 1 - w0 - w1], -1); ins = (Wt >= -1e-6).all(-1)
        if not ins.any(): continue
        Wt = Wt[ins] / v[:, 2]; Wt /= Wt.sum(1, keepdims=True)          # perspective-correct
        sl = slice(3 * t, 3 * t + 3)
        buf['pix'].append(np.stack([gy[ins].astype(int), gx[ins].astype(int)], -1)); buf['z'].append(Wt @ v[:, 2])
        buf['p'].append(Wt @ P[sl]); buf['u'].append(Wt @ U[sl]); buf['n'].append(Wt @ N[sl]); buf['c'].append(Wt @ C[sl])
    if not buf['pix']: continue
    pix, z, p, u, n, c = (np.concatenate(buf[k]) for k in ('pix', 'z', 'p', 'u', 'n', 'c'))
    g['umat'] = g['mat']
    col, al = B.shade(g, texs, u, n, p, c)
    yy, xx = pix.T
    if g['mat']['blend'][0] == 1:
        img[yy, xx] = img[yy, xx] * (1 - al[:, None]) + col * al[:, None]
    else:
        o = np.argsort(-z); yy, xx, z, col = yy[o], xx[o], z[o], col[o]      # nearest written last
        keep = z < zb[yy, xx]; img[yy[keep], xx[keep]] = col[keep]; zb[yy[keep], xx[keep]] = z[keep]
    print(g['name'], 'pixels', len(pix), 'mean', col.mean(0).round(2))
img = img.reshape(384, SS, 512, SS, 3).mean((1, 3))
np.save(out.replace('.png', '.npy'), img)
Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).resize((683, 384), Image.LANCZOS).save(out); print('saved', out)

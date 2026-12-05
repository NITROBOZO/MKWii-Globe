"""Software simulation of sky3d's GX draw (decodes the encoded textures, uses the same matrices). usage: sim_sky3d.py out.png t..."""
import sys, os, numpy as np
from PIL import Image
import sky3d, assemble as A
S = sky3d.prepare()
T = {n: np.asarray(A.tpldec.decode(d, 0, w, h, f).convert('RGBA')).astype(np.float64) / 255 for n, (d, w, h, f) in S['texs'].items()}
def tex(n, st):
    t = T[n]; h, w = t.shape[:2]
    x = np.floor(st[:, 0] * w).astype(int) % w; y = np.floor(st[:, 1] * h).astype(int) % h; return t[y, x]
import struct
def tris(key):
    d = S['dls'][key]; n = struct.unpack_from('>H', d, 1)[0]; ix = np.frombuffer(d[3:3 + 6 * n], '>u2').reshape(-1, 3)
    pos = np.frombuffer(S['arrays']['pos'], '>i2').reshape(-1, 3).astype(float); clr = np.frombuffer(S['arrays']['clr'], np.uint8).reshape(-1, 4) / 255
    uv = np.frombuffer(S['arrays']['uv'], '>f4').reshape(-1, 2).astype(float)
    return pos[ix[:, 0]], clr[ix[:, 1]], uv[ix[:, 2]]
V = S['view']; Pm = np.array(S['proj'])
tiles = []
for tt in map(float, sys.argv[2:]):
    M = {k: b + tt * kt for k, (b, kt) in S['mats'].items()}
    img = np.zeros((384, 512, 3))
    for key in ('sky_planet', 'sky_universe', 'sky_rim'):
        P, C, U = tris(key); E = np.c_[P, np.ones(len(P))] @ V.T; clip = np.c_[E, np.ones(len(E))] @ Pm.T
        w = clip[:, 3]; X = (clip[:, 0] / w + 1) * 256; Y = (1 - clip[:, 1] / w) * 192
        pix, att = [], []
        for t in range(0, len(P), 3):
            if (w[t:t + 3] < 1).any(): continue
            xs, ys = X[t:t + 3], Y[t:t + 3]
            x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, 511); y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, 383)
            if x1 < x0 or y1 < y0: continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-9: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den; w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            Wt = np.stack([w0, w1, 1 - w0 - w1], -1); ins = (Wt >= -1e-6).all(-1)
            if not ins.any(): continue
            Wt = Wt[ins] / w[t:t + 3]; Wt /= Wt.sum(1, keepdims=True); sl = slice(t, t + 3)
            pix.append(np.stack([gy[ins].astype(int), gx[ins].astype(int)], -1)); att.append(np.c_[Wt @ P[sl], Wt @ C[sl], Wt @ U[sl]])
        pix = np.concatenate(pix); a = np.concatenate(att); p, c, u = a[:, :3], a[:, 3:7], a[:, 7:9]
        ph = np.c_[p, np.ones(len(p))]; uv1 = np.c_[u, np.zeros(len(u)), np.ones(len(u))]
        proj = lambda m: (lambda q: q[:, :2] / q[:, 2:3])(ph @ m.T)
        if key == 'sky_planet':
            col = np.clip(2 * (c[:, :3] + tex('p_cloud', proj(M['p0']))[:, :3] - 0.5), 0, 1)
            col = np.clip(col + tex('p_sun', uv1 @ M['p1'][:2].T)[:, :3], 0, 1); al = None
        elif key == 'sky_universe':
            st0 = uv1 @ M['u0'][:2].T; cp = tex('u_col', st0)[:, :3]; ap = np.clip(2 * tex('u_a', st0)[:, 0] * c[:, 3], 0, 1)
            far = tex('u_far', proj(M['u1']))[:, :3]
            col = np.clip(c[:, :3] + (1 - ap[:, None]) * far + ap[:, None] * cp, 0, 1); al = None
        else:
            col = c[:, :3]; al = c[:, 3]
        yy, xx = pix.T
        if al is None: img[yy, xx] = col
        else: img[yy, xx] = img[yy, xx] * (1 - al[:, None]) + col * al[:, None]
    if os.environ.get('SIM_NPY'): np.save(os.environ['SIM_NPY'], img)
    tiles.append(np.asarray(Image.fromarray((img * 255).astype(np.uint8)).resize((683, 384))))
Image.fromarray(np.concatenate(tiles, 0)).save(sys.argv[1]); print('ok')

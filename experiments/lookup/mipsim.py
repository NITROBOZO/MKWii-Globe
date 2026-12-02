"""GX-style trilinear mip sampling simulation for the GPU globe (mesh UV, per-2x2-quad LOD)."""
import sys, numpy as np
sys.path[:0] = ['.']
import intmodel as I
a8, b8, U, V, mp, M = I.load_model(); gu, gv = I.grid_uv(U, V, M, 2)
base = I.expand(mp).astype(np.float64)
levels = [base]
while levels[-1].shape[0] > 1:
    l = levels[-1]; levels.append(l.reshape(l.shape[0] // 2, 2, l.shape[1] // 2, 2, 3).mean((1, 3)))
Uu = np.unwrap(gu.astype(float) / 65536 * 2 * np.pi, axis=1) / (2 * np.pi) * 65536

def lod_map(bias, uu=Uu, vv=gv):
    x = uu / 128.0; y = vv / 256.0
    dxx = np.diff(x, axis=1, append=x[:, -1:]); dxy = np.diff(x, axis=0, append=x[-1:, :])
    dyx = np.diff(y, axis=1, append=y[:, -1:]); dyy = np.diff(y, axis=0, append=y[-1:, :])
    rho = np.maximum(np.hypot(dxx, dyx), np.hypot(dxy, dyy))
    q = rho.reshape(152, 2, 112, 2).max((1, 3)).repeat(2, 0).repeat(2, 1)
    return np.clip(np.log2(np.maximum(q, 1e-6)) + bias, 0, len(levels) - 1)

def bil(lv, x, y):
    h, w = lv.shape[:2]; x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int); fx = (x - x0)[..., None]; fy = (y - y0)[..., None]
    g = lambda yy, xx: lv[np.clip(yy, 0, h - 1), xx % w]
    return (g(y0, x0) * (1 - fx) + g(y0, x0 + 1) * fx) * (1 - fy) + (g(y0 + 1, x0) * (1 - fx) + g(y0 + 1, x0 + 1) * fx) * fy

def sample(phase, lod, uu=gu, vv=gv):
    u = ((uu - phase) & 0xFFFF).astype(float); x = u / 128.0; y = vv / 256.0
    l0 = np.floor(lod).astype(int); f = (lod - l0)[..., None]; out = np.zeros(x.shape + (3,))
    for L in range(len(levels)):
        m = (l0 == L)
        if not m.any(): continue
        s = 2.0 ** L
        a = bil(levels[L], (x + 0.5) / s - 0.5, (y + 0.5) / s - 0.5)
        b = bil(levels[min(L + 1, len(levels) - 1)], (x + 0.5) / (2 * s) - 0.5, (y + 0.5) / (2 * s) - 0.5)
        out[m] = (a * (1 - f) + b * f)[m]
    return out

def render(phase, lod, gain=a8, off=b8):
    return np.clip(((gain * np.round(sample(phase, lod))) / 128).astype(int) + 2 * off, 0, 255)

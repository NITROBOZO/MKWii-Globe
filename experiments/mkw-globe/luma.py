"""Luma (tico.brres from Mario Kart Wii's Common.szs): parse and render with its own material.

Material lambert64 (3 TEV stages, from the MDL0):
  texgen0 = TEX0 -> Tico (32x16 colour, wrap)        texgen1/2 = view normal (sphere map) -> lm_0 / lm_1
  S0: C = RASC + lm_0 * RASA                           (vertex colour + diffuse light map x vertex alpha)
  S1: C = C * Tico ; A = Tico.a * RASA
  S2: C = C + lm_1 * A                                 (highlight map); A = 1
usage: python luma.py   -> writes luma-preview.png (turntable views)
"""
import sys, math, struct
from pathlib import Path
import numpy as np
from PIL import Image

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / 'tools'))
import mdl0

SRC = Path(str(Path(__file__).resolve().parents[2] / 'inputs/mkwii-disc/common.d/tico.d'))


def load():
    d = (SRC / '3DModels(NW4R)/tico').read_bytes(); m = mdl0.MDL0(d)
    P = mdl0.array_group(m, 'vertices', 0, {0: 2, 1: 3})[1].astype(np.float64)
    N = mdl0.array_group(m, 'normals', 0, {0: 3, 1: 3})[1].astype(np.float64)
    UV = mdl0.array_group(m, 'uvs', 0, {0: 1, 1: 2})[1].astype(np.float64)
    name, o = m.sections['colors'][0]
    data_off = struct.unpack('>i', d[o + 8:o + 12])[0]; count = struct.unpack('>H', d[o + 0x1E:o + 0x20])[0]
    C = np.frombuffer(d[o + data_off:o + data_off + 4 * count], np.uint8).reshape(count, 4).astype(np.float64) / 255
    # triangles with (pos, nrm, clr0, tex0) indices: all index8 (vtx desc 0x5400 / 0x2)
    _, o = m.sections['objects'][0]
    psize, _b, poff = struct.unpack('>IIi', d[o + 0x24:o + 0x30]); p = o + 0x24 + poff; end = p + psize
    tris = []
    while p < end:
        cmd = d[p]
        if cmd == 0: p += 1; continue
        prim = cmd & 0xF8; n = struct.unpack('>H', d[p + 1:p + 3])[0]; p += 3
        v = [tuple(d[p + 4 * i:p + 4 * i + 4]) for i in range(n)]; p += 4 * n
        if prim == 0x90: tris += [v[i:i + 3] for i in range(0, n, 3)]
        elif prim == 0x98: tris += [(v[i], v[i + 1], v[i + 2]) if i % 2 == 0 else (v[i + 1], v[i], v[i + 2]) for i in range(n - 2)]
        elif prim == 0xA0: tris += [(v[0], v[i], v[i + 1]) for i in range(1, n - 1)]
        else: raise ValueError(hex(cmd))
    T = np.array(tris, np.int32)                     # (n, 3, 4): pos, nrm, clr, uv
    tex = {k: np.asarray(Image.open(SRC / 'png' / f'{k}.png').convert('RGBA'), np.float64) / 255 for k in ('Tico', 'lm_0', 'lm_1')}
    return P, N, C, UV, T, tex


def sample(t, u, v, wrap):
    h, w = t.shape[:2]
    x = u * w - 0.5; y = v * h - 0.5
    x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int); fx = (x - x0)[..., None]; fy = (y - y0)[..., None]
    def at(xx, yy):
        xx = xx % w if wrap else np.clip(xx, 0, w - 1); yy = yy % h if wrap else np.clip(yy, 0, h - 1)
        return t[yy, xx]
    return (at(x0, y0) * (1 - fx) * (1 - fy) + at(x0 + 1, y0) * fx * (1 - fy) +
            at(x0, y0 + 1) * (1 - fx) * fy + at(x0 + 1, y0 + 1) * fx * fy)


def render(model, yaw=0.0, pitch=8.0, size=256, ss=2):
    P, N, C, UV, T, tex = model
    S = size * ss
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    R = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    c = (P.max(0) + P.min(0)) / 2; ext = (P.max(0) - P.min(0)).max()
    Pv = (P - c) @ R.T; Nv = N @ R.T; Nv /= np.linalg.norm(Nv, axis=1, keepdims=True)
    scale = S * 0.85 / ext
    sx = S / 2 + Pv[:, 0] * scale; sy_ = S / 2 - Pv[:, 1] * scale; z = Pv[:, 2]
    zbuf = np.full((S, S), -np.inf); out = np.zeros((S, S, 4))
    for tri in T:
        pi, ni, ci, ti = tri[:, 0], tri[:, 1], tri[:, 2], tri[:, 3]
        xs, ys = sx[pi], sy_[pi]
        x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), S - 1))
        y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), S - 1))
        if x1 < x0 or y1 < y0: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-12: continue
        w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
        w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not inside.any(): continue
        W = np.stack([w0, w1, w2], -1)
        zz = W @ z[pi]
        sub = zbuf[y0:y1 + 1, x0:x1 + 1]
        hit = inside & (zz > sub)
        if not hit.any(): continue
        Wh = W[hit]
        n = Wh @ Nv[ni]; n /= np.linalg.norm(n, axis=1, keepdims=True)
        col = Wh @ C[ci]; uv = Wh @ UV[ti]
        su, sv = 0.5 + 0.5 * n[:, 0], 0.5 - 0.5 * n[:, 1]        # sphere map from the view normal
        lm0 = sample(tex['lm_0'], su, sv, False)[:, :3]; lm1 = sample(tex['lm_1'], su, sv, False)[:, :3]
        tc = sample(tex['Tico'], uv[:, 0], uv[:, 1], True)
        rgb = np.clip(col[:, :3] + lm0 * col[:, 3:4], 0, 1)
        rgb = rgb * tc[:, :3]; a = tc[:, 3:4] * col[:, 3:4]
        rgb = np.clip(rgb + lm1 * a, 0, 1)
        sub[hit] = zz[hit]
        blk = out[y0:y1 + 1, x0:x1 + 1]; blk[hit] = np.concatenate([rgb, np.ones((len(rgb), 1))], 1)
    img = out.reshape(size, ss, size, ss, 4).mean((1, 3))
    return img


if __name__ == '__main__':
    model = load()
    P, N, C, UV, T, tex = model
    print('vertices', len(P), 'triangles', len(T), 'colours', len(C), 'bbox', P.min(0).round(1), P.max(0).round(1))
    views = [render(model, yaw) for yaw in (0, 45, 90, 180)]
    bg = np.array([0.05, 0.07, 0.2])
    tiles = [(v[..., :3] * v[..., 3:] + bg * (1 - v[..., 3:])) for v in views]
    Image.fromarray((np.concatenate(tiles, 1) * 255).round().astype(np.uint8)).save(HERE / 'luma-preview.png')
    print('saved luma-preview.png')

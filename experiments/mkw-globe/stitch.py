"""Stitch MKW's 28 earth tiles (CMPR colour 1024^2 + IA8 emboss 256^2) into equirectangular maps.

Map convention (shared with the GPU mesh): direction d = (cos(lat) sin(lon), sin(lat), cos(lat) cos(lon))
in the model frame; s = lon / 2pi + 0.5 (lon 0 = +z at s 0.5), t = (pi/2 - lat) / pi (north pole t = 0).
Each map texel is found by casting a ray from the centre through the MKW mesh, so tile UVs, patch
borders and the emboss SRT (scale 0.979 about the tile centre) are exactly the game's.
Rasterised at 2x and box-filtered, colour tiles pre-shrunk to match.
usage: python render... -> python stitch.py [width]   (writes maps/earth_<w>.png, maps/emboss_<w>.png)
"""
import sys, math
from pathlib import Path
import numpy as np
from PIL import Image
import render_mkw as R

HERE = Path(__file__).parent
OUT = HERE / 'maps'


def dirs(s, t):
    lon = (s - 0.5) * 2 * math.pi; lat = (0.5 - t) * math.pi
    return np.stack([np.cos(lat) * np.sin(lon), np.sin(lat), np.cos(lat) * np.cos(lon)], -1)


def stitch(W):
    Ws, Hs = 2 * W, W                       # rasterise at 2x
    patches = R.load_model()
    tile = np.full((Hs, Ws), -1, np.int32); UV = np.zeros((Hs, Ws, 2), np.float64)
    for pi, p in enumerate(patches):
        P = p['P'].astype(np.float64); T = p['UV'].astype(np.float64)
        for k in range(len(P)):
            a, b, c = P[k]; ua, ub, uc = T[k]
            V = P[k] / np.linalg.norm(P[k], axis=1, keepdims=True)
            lon = np.arctan2(V[:, 0], V[:, 2]); lat = np.arcsin(np.clip(V[:, 1], -1, 1))
            if lon.max() - lon.min() > math.pi: lon = np.where(lon < 0, lon + 2 * math.pi, lon)
            lat0, lat1 = lat.min(), lat.max(); lon0, lon1 = lon.min(), lon.max()
            for pole in (1.0, -1.0):          # triangle containing a pole: full longitude range
                n = np.cross(b - a, c - a); d = np.array([0, pole, 0.0])
                if abs(n @ d) > 1e-12:
                    tt = (n @ a) / (n @ d)
                    if tt > 0:
                        q = d * tt
                        w = [np.cross(c - b, q - b) @ n, np.cross(a - c, q - c) @ n, np.cross(b - a, q - a) @ n]
                        if min(w) >= 0 or max(w) <= 0:
                            lon0, lon1 = -math.pi, math.pi
                            lat0, lat1 = (lat0, math.pi / 2) if pole > 0 else (-math.pi / 2, lat1)
            pad = 2 * math.pi / Ws
            x0 = int(math.floor(((lon0 - pad) / (2 * math.pi) + 0.5) * Ws)); x1 = int(math.ceil(((lon1 + pad) / (2 * math.pi) + 0.5) * Ws))
            y0 = max(int(math.floor((0.5 - (lat1 + pad) / math.pi) * Hs)), 0); y1 = min(int(math.ceil((0.5 - (lat0 - pad) / math.pi) * Hs)), Hs - 1)
            xs = np.arange(x0, x1 + 1); ys = np.arange(y0, y1 + 1)
            gx, gy = np.meshgrid(xs, ys)
            D = dirs((gx + 0.5) / Ws, (gy + 0.5) / Hs)
            e1, e2 = b - a, c - a; pv = np.cross(D, e2); det = pv @ e1
            inv = 1 / np.where(np.abs(det) > 1e-15, det, 1e-15)
            tv = -a; bu = (pv @ tv) * inv; qv = np.cross(tv, e1); bv = (D @ qv) * inv; dist = (qv @ e2) * inv
            hit = (bu >= -1e-9) & (bv >= -1e-9) & (bu + bv <= 1 + 1e-9) & (dist > 0)
            if not hit.any(): continue
            X = gx[hit] % Ws; Y = gy[hit]
            tile[Y, X] = pi
            for j in range(2):
                UV[Y, X, j] = (ua[j] * (1 - bu - bv) + ub[j] * bu + uc[j] * bv)[hit]
    assert (tile >= 0).all(), f'{(tile < 0).sum()} map texels not covered'
    col = np.zeros((Hs, Ws, 3), np.float32); emb = np.zeros((Hs, Ws, 2), np.float32)
    shrink = max(1, round(1024 / (Ws / 8)))  # colour tiles cover ~45 deg of longitude
    for pi, p in enumerate(patches):
        m = tile == pi
        u, v = UV[..., 0][m], UV[..., 1][m]
        ct = Image.open(R.TEX / f'{p["color"]}.png').convert('RGB')
        if shrink > 1: ct = ct.resize((1024 // shrink, 1024 // shrink), Image.Resampling.BOX)
        col[m] = R.sample(np.asarray(ct, np.float32) / 255, u, v, wrap=True)
        emb[m] = R.sample(R.load_la(p['emboss']), 0.5 + (u - 0.5) * 0.979, 0.5 + (v - 0.5) * 0.979)
    box = lambda a: a.reshape(Hs // 2, 2, Ws // 2, 2, -1).mean((1, 3))
    return box(col), box(emb), tile


if __name__ == '__main__':
    W = int(sys.argv[1]) if len(sys.argv) > 1 else 1024
    OUT.mkdir(exist_ok=True)
    col, emb, tile = stitch(W)
    Image.fromarray((np.clip(col, 0, 1) * 255 + 0.5).astype(np.uint8)).save(OUT / f'earth_{W}.png')
    e8 = (np.clip(emb, 0, 1) * 255 + 0.5).astype(np.uint8)
    Image.fromarray(e8, 'LA').save(OUT / f'emboss_{W}.png')
    np.save(OUT / f'emboss_{W}.npy', emb.astype(np.float32))
    print('saved', W, 'emboss I/A mean', e8[..., 0].mean().round(2), e8[..., 1].mean().round(2))

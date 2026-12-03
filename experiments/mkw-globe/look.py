"""GPU design of the MKW look + an exact numpy simulation of it (board space, 512x384 anamorphic).

Everything the Wii draws is defined here once; build_look.py serialises it.
  Pass 1  galaxy : screen grid (8 px) with per-vertex dome UV; 6 texgens from TEX0 with animated
                   SRT matrices (galaxy time T, 400 s loop); 7 TEV stages, indirect warp (kumot).
  Pass 2  earth  : disc grid (2 px), per-vertex map ST (TEX0) + normal (NRM); texgens: earth/emboss
                   (rotating matrix), light (normal -> EnvLight), edge (normal -> EnvCamera),
                   coverage (position); 7 TEV stages, indirect bump; alpha-blended by coverage.
  Pass 3  halo   : 256-segment fan, luminous texture (alpha pre-scaled by 220/255), blended.
TEV programs only use PREV (no C0-C2/K registers): constants come from tiny textures.
"""
import math
from pathlib import Path
import numpy as np
from PIL import Image
import render_mkw as R
import scene as S

HERE = Path(__file__).parent
BW, BH = 512, 384                    # board (wallpaper) size; displayed as 16:9
SW, SH = 1024, 576                   # virtual 16:9 screen used by the reference camera
CAM = dict(dist=67.95, fovy=7.3)     # fitted to the in-game screenshot (see galaxy-fit.txt)
LIGHT = dict(az=-35.0, el=22.0)      # fitted earlier (light from upper left)
GALAXY_T_REF = 0.015
EARTH_MAP = 1024                     # equirect width (height = width / 2)
GLOBE_STEP = 2
GALAXY_STEP = 8


def camera():
    return S.Camera(SW, SH, CAM['dist'], CAM['fovy'], 1.0)


def screen_rays(cam, bx, by):
    sx, sy = bx * (SW / BW), by * (SH / BH)
    D = np.stack([(sx - SW / 2) / cam.fy, -(sy - SH / 2) / cam.fy, -np.ones_like(sx)], -1)
    return np.array([0, 0, cam.d]), D


def silhouette(cam):
    """Board-space ellipse of the sphere's outline: centre, radii."""
    rs = cam.fy * math.tan(math.asin(3 / cam.d))
    return (BW / 2, BH / 2), (rs * BW / SW, rs * BH / SH)


# ------------------------------------------------------------------ globe mesh
def globe_grid(cam, step=GLOBE_STEP, margin=2):
    (cx, cy), (rx, ry) = silhouette(cam)
    x0 = int(math.floor((cx - rx - margin) / step)) * step; x1 = int(math.ceil((cx + rx + margin) / step)) * step
    y0 = int(math.floor((cy - ry - margin) / step)) * step; y1 = int(math.ceil((cy + ry + margin) / step)) * step
    xs = np.arange(x0, x1 + 1, step, dtype=np.float64); ys = np.arange(y0, y1 + 1, step, dtype=np.float64)
    gx, gy = np.meshgrid(xs, ys)
    O, D = screen_rays(cam, gx, gy)
    Dn = D / np.linalg.norm(D, axis=-1, keepdims=True)
    b = Dn @ O; c = O @ O - 9.0; disc = b * b - c
    t = -b - np.sqrt(np.maximum(disc, 0))
    P = O + Dn * t[..., None]
    # outside the outline: nearest point of the outline (continuous extrapolation)
    closest = O + Dn * (-b)[..., None]
    rim = closest / np.maximum(np.linalg.norm(closest, axis=-1, keepdims=True), 1e-9) * 3
    P = np.where((disc > 0)[..., None], P, rim)
    N = P / 3
    lon = np.arctan2(N[..., 0], N[..., 2]); lat = np.arcsin(np.clip(N[..., 1], -1, 1))
    s = lon / (2 * math.pi) + 0.5; t_ = 0.5 - lat / math.pi
    s = np.unwrap(s * 2 * math.pi, axis=1) / (2 * math.pi)          # continuous along rows
    col = s[:, s.shape[1] // 2]; shift = np.round(col - col[len(col) // 2])
    s = s - shift[:, None]                                          # rows aligned to the centre row
    s = s - math.floor(s.min())                                     # s >= 0
    # rows above/below the outline: copy nearest covered row (no cross-map interpolation)
    inside = ((gx - cx) / rx) ** 2 + ((gy - cy) / ry) ** 2 <= 1
    rows = np.nonzero(inside.any(1))[0]
    for j in range(len(ys)):
        if not inside[j].any():
            src = rows[np.argmin(np.abs(rows - j))]; s[j] = s[src]; t_[j] = t_[src]
    # keep only cells that touch the (outline + margin) ellipse
    rxm, rym = rx + margin + step, ry + margin + step
    keep = ((gx - cx) / rxm) ** 2 + ((gy - cy) / rym) ** 2 <= 1
    return dict(x=gx, y=gy, s=s, t=t_, N=N, keep=keep, step=step, origin=(x0, y0))


def light_basis():
    l = S.light_dir(**LIGHT)
    lx, ly, _ = R.basis_towards(l * 7)
    return lx, ly


def light_mtx():
    lx, ly = light_basis()
    return np.array([[*(0.475 * lx), 0.5], [*(-0.475 * ly), 0.5], [0, 0, 0, 1]])


EDGE_MTX = np.array([[0.5, 0, 0, 0.5], [0, -0.5, 0, 0.5], [0, 0, 0, 1]])


def coverage_tex(cam, ss=8):
    """I8 coverage of the outline over its bounding box (+2 px), board pixels."""
    (cx, cy), (rx, ry) = silhouette(cam)
    x0, y0 = int(math.floor(cx - rx)) - 2, int(math.floor(cy - ry)) - 2
    w = -(-(int(math.ceil(cx + rx)) + 2 - x0) // 8) * 8; h = -(-(int(math.ceil(cy + ry)) + 2 - y0) // 4) * 4
    sub = (np.arange(ss) + 0.5) / ss
    X = (np.arange(w)[:, None] + sub[None, :] + x0)[None, :, None, :]
    Y = (np.arange(h)[:, None] + sub[None, :] + y0)[:, None, :, None]
    cov = ((((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2) <= 1).mean((2, 3))
    mtx = np.array([[1 / w, 0, 0, -x0 / w], [0, 1 / h, 0, -y0 / h], [0, 0, 1, 0]])
    return cov, mtx, (x0, y0, w, h)


# ------------------------------------------------------------------ galaxy mesh
def dome_uv(cam, bx, by):
    import sys
    sys.path.insert(0, str(HERE / 'tools')); import mdl0
    m = mdl0.MDL0((HERE / 'x-earth/galaxy.d/3DModels(NW4R)/ef_galaxy').read_bytes())
    P = mdl0.array_group(m, 'vertices', 0, {0: 2, 1: 3})[1].astype(np.float64)
    UV = mdl0.array_group(m, 'uvs', 0, {0: 1, 1: 2})[1].astype(np.float64)
    tri = mdl0.objects(m)[0][5]
    O, D = screen_rays(cam, bx, by)
    best = np.full(bx.shape, -np.inf); uv = np.zeros(bx.shape + (2,))
    for t in tri:
        a, b, c = P[t[:, 0]]; ua, ub, uc = UV[t[:, 2]]
        e1, e2 = b - a, c - a; pv = np.cross(D, e2); det = pv @ e1
        ok = np.abs(det) > 1e-12; inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        tv = O - a; bu = (pv @ tv) * inv; qv = np.cross(tv, e1); bv = (D @ qv) * inv; dist = (qv @ e2) * inv
        hit = ok & (bu >= -1e-6) & (bv >= -1e-6) & (bu + bv <= 1 + 1e-6) & (dist > 0) & (dist > best)
        best = np.where(hit, dist, best)
        for k in range(2):
            uv[..., k] = np.where(hit, ua[k] * (1 - bu - bv) + ub[k] * bu + uc[k] * bv, uv[..., k])
    assert np.isfinite(best).all(), 'galaxy dome does not cover the screen'
    return uv


def galaxy_grid(cam, step=GALAXY_STEP):
    xs = np.arange(0, BW + 1, step, dtype=np.float64); ys = np.arange(0, BH + 1, step, dtype=np.float64)
    gx, gy = np.meshgrid(xs, ys)
    uv = dome_uv(cam, gx, gy)
    u = np.unwrap(uv[..., 0] * 2 * math.pi, axis=1) / (2 * math.pi)
    colu = u[:, u.shape[1] // 2]; u = u - np.round(colu - colu[len(colu) // 2])[:, None]
    u = u - math.floor(u.min())
    return dict(x=gx, y=gy, u=u, v=uv[..., 1], step=step)


def galaxy_layer_mtx(k, T):
    """Texgen matrix (3x4) for galaxy layer k at galaxy time T: Max-mode SRT on the dome UV."""
    name, wrap, (sx, sy), (tx0, ty0), (rx, ry) = S.GALAXY_LAYERS[k]
    tx, ty = tx0 + rx * T, ty0 + ry * T
    return np.array([[sx, 0, 0, 0.5 - sx * (tx + 0.5)], [0, sy, 0, 0.5 + sy * (ty - 0.5)], [0, 0, 1, 0]])


# ------------------------------------------------------------------ halo
HALO_SEGMENTS = 256


def halo_fan(cam):
    (cx, cy), _ = silhouette(cam)
    R_px = cam.fy * R.R_HALO / cam.d                                 # disc in the centre plane (depth = d)
    a = np.arange(HALO_SEGMENTS + 1) * 2 * math.pi / HALO_SEGMENTS
    x = np.concatenate([[cx], cx + R_px * np.cos(a) * BW / SW]); y = np.concatenate([[cy], cy - R_px * np.sin(a) * BH / SH])
    u = np.concatenate([[-3.921], np.full(len(a), 0.973)])
    return x, y, u


# ------------------------------------------------------------------ textures (float, 0..1)
def textures():
    tx = {}
    tx['earth'] = np.asarray(Image.open(HERE / f'maps/earth_{EARTH_MAP}.png').convert('RGB'), np.float32) / 255
    em = np.asarray(Image.open(HERE / f'maps/emboss_{EARTH_MAP}.png').convert('LA'), np.float32) / 255
    tx['emboss'] = em.reshape(em.shape[0] // 2, 2, em.shape[1] // 2, 2, 2).mean((1, 3))   # 512x256 on the Wii
    li = R.load_la('emboss_lighting').copy(); li[..., 1] = np.round(li[..., 1] * 255 * S.SPEC_K) / 255
    tx['light'] = li                                                 # I = diffuse, A = spec * 77/255
    tx['edge'] = np.asarray(Image.open(R.TEX / 'emboss_edge_mask.png').convert('L'), np.float32)[..., None] / 255
    lum = np.asarray(Image.open(R.TEX / 'luminous.png').convert('RGBA'), np.float32) / 255
    lum[..., 3] = np.round(lum[..., 3] * 255 * S.HALO_RASA) / 255
    tx['luminous'] = lum
    for n in ('galaxy3_2s', 'galaxy3_3s', 'kumot', 'gradI'):
        tx[n] = S.gtex(n)
    g = tx['gradI'][..., 0]
    tx['glow'] = np.round(g[..., None] * S.K0 * 255) / 255           # gradI * K0 (RGB)
    tx['c0'] = np.round(S.C0 * 255) / 255; tx['c1'] = np.round(S.C1 * 255) / 255
    return tx


# ------------------------------------------------------------------ simulation
def interp_grid(G, keys, W=BW, H=BH):
    """Per-pixel attributes from a strip grid (cells split along the bottom-left/top-right diagonal)."""
    step = G['step']; x0, y0 = G['x'][0, 0], G['y'][0, 0]
    px, py = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    fx = (px - x0) / step; fy = (py - y0) / step
    i = np.clip(np.floor(fx).astype(int), 0, G['x'].shape[1] - 2); j = np.clip(np.floor(fy).astype(int), 0, G['x'].shape[0] - 2)
    ax = fx - i; ay = fy - j; lower = ax + ay > 1
    out = {}
    for k in keys:
        A = G[k]
        v00, v10, v01, v11 = A[j, i], A[j, i + 1], A[j + 1, i], A[j + 1, i + 1]
        ex = lambda q: q[..., None] if A.ndim == 3 else q
        upper_v = v00 + ex(ax) * (v10 - v00) + ex(ay) * (v01 - v00)
        lower_v = v11 + ex(1 - ax) * (v01 - v11) + ex(1 - ay) * (v10 - v11)
        out[k] = np.where(ex(lower), lower_v, upper_v)
    inside = (fx >= 0) & (fy >= 0) & (fx <= G['x'].shape[1] - 1) & (fy <= G['x'].shape[0] - 1)
    return out, inside


def sim_galaxy(G, T, tx):
    A, _ = interp_grid(G, ['u', 'v'])
    u, v = A['u'], A['v']
    c = []
    for k in range(6):
        M = galaxy_layer_mtx(k, T); c.append((M[0, 0] * u + M[0, 3], M[1, 1] * v + M[1, 3]))
    ind = R.sample(tx['kumot'], *c[5], wrap=True)[..., 0] * 255 - 128
    off = S.IND_GAIN * np.round(ind)
    k2 = R.sample(tx['kumot'], *c[2], wrap=True)[..., 0]
    k3 = R.sample(tx['kumot'], c[3][0] + off / 256, c[3][1] + off / 256, wrap=True)[..., 0]
    m = (1 - k2) * k3
    col = tx['c0'] * (1 - m[..., None]) + tx['c1'] * m[..., None]
    g2 = R.sample(tx['galaxy3_2s'], *c[0], wrap=True)[..., 0]
    g3 = R.sample(tx['galaxy3_3s'], *c[1], wrap=True)[..., 0]
    col = np.clip(col + (g2 * g3)[..., None], 0, 1)
    glow = R.sample(tx['glow'], c[4][0] + off / 16, c[4][1] + off / 32, wrap=False)
    return np.clip(col + glow, 0, 1)


def sim_earth(G, phase, tx, cov_tex, cov_mtx):
    A, inside = interp_grid(G, ['s', 't', 'N'])
    s = A['s'] - phase; t = A['t']; N = A['N']
    lm = light_mtx()
    ls = N @ lm[0, :3] + lm[0, 3]; lt = N @ lm[1, :3] + lm[1, 3]
    es = 0.5 + 0.5 * N[..., 0]; et = 0.5 - 0.5 * N[..., 1]
    edge = R.sample(tx['edge'], es, et)[..., 0]
    em = R.sample(tx['emboss'], s, t, wrap=True)
    ds = np.round(em[..., 1] * 255) - 128; dt = np.round(em[..., 0] * 255) - 128        # 0.5 * 2^(18-17) = 1 texel
    lit_b = R.sample(tx['light'], ls + ds / 64, lt + dt / 64)
    lit = R.sample(tx['light'], ls, lt)
    C = lit_b[..., 0] * (1 - edge) + lit[..., 0] * edge
    earth = R.sample(tx['earth'], s, t, wrap=True)
    C = earth * C[..., None]
    ocean = np.clip(4 * (1 - np.clip(4 * earth[..., 0], 0, 1)), 0, 1)
    C = np.clip(C + (ocean * lit[..., 1])[..., None], 0, 1)
    px, py = np.meshgrid(np.arange(BW) + 0.5, np.arange(BH) + 0.5)
    cs = cov_mtx[0, 0] * px + cov_mtx[0, 3]; ct = cov_mtx[1, 1] * py + cov_mtx[1, 3]
    cov = R.sample(cov_tex[..., None], cs, ct)[..., 0] * inside
    return C, cov


def sim_halo(cam, tx):
    (cx, cy), _ = silhouette(cam)
    R_px = cam.fy * R.R_HALO / cam.d
    px, py = np.meshgrid(np.arange(BW) + 0.5, np.arange(BH) + 0.5)
    r = np.hypot((px - cx) * SW / BW, (py - cy) * SH / BH) / R_px
    u = -3.921 + (0.973 + 3.921) * r
    h = R.sample(tx['luminous'], u, np.full_like(u, 0.5))
    return h[..., :3], h[..., 3] * (r <= 1)


def simulate(phase, T, cache={}):
    if 'cam' not in cache:
        cam = camera(); cache.update(cam=cam, G=globe_grid(cam), GG=galaxy_grid(cam), tx=textures(), cov=coverage_tex(cam))
    cam, G, GG, tx, (cov_tex, cov_mtx, _) = cache['cam'], cache['G'], cache['GG'], cache['tx'], cache['cov']
    out = sim_galaxy(GG, T, tx)
    e, a = sim_earth(G, phase, tx, cov_tex, cov_mtx)
    out = e * a[..., None] + out * (1 - a[..., None])
    hc, ha = sim_halo(cam, tx)
    return hc * ha[..., None] + out * (1 - ha[..., None])


def truth(phase, T, ss=2):
    """Reference render (MKW mesh + tiles) resized to the board. phase = fraction of a turn."""
    cam = S.Camera(SW * ss, SH * ss, CAM['dist'], CAM['fovy'], 1.0)
    out = S.render(cam, phase * 360.0, T, light=S.light_dir(**LIGHT))
    img = S.to_img(out, (SW, SH))
    return np.asarray(img.resize((BW, BH), Image.Resampling.BOX), np.float32) / 255

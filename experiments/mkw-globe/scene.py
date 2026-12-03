"""Reference ("truth") renderer of the whole Mario Kart Wii globe scene, from the game's own data.

Camera  : Earth.szs AnmScn camera0 = (0,0,80) looking at the origin, fovy 5 deg (framing is
          adjustable: the in-menu globe is smaller than the AnmScn camera frames it).
Galaxy  : Earth.szs ef_galaxy (dome r~9.94 behind the earth), material m_galaxy, 5 TEV stages,
          AnmTexSrt (24000 frames), steady-state colours C0 (10,0,18), C1 (0,77,221), K0 (0,204,255).
Earth   : globe.arc earth (28 CMPR tiles + IA8 emboss), 6 TEV stages + indirect bump.
Halo    : luminous disc (r 3.53, billboard), alpha = TEXA * 220/255, no depth test, blended last.
All TEV maths per render_mkw.py; texture sampling bilinear.
"""
import math
from pathlib import Path
import numpy as np
from PIL import Image
import render_mkw as R

HERE = Path(__file__).parent
GTEX = HERE / 'png-earth'
C0 = np.array([10, 0, 18]) / 255; C1 = np.array([0, 77, 221]) / 255; K0 = np.array([0, 204, 255]) / 255
HALO_RASA = 220 / 255
SPEC_K = 77 / 255
# galaxy texgens: (texture, wrap, scale s/t, static translate s/t, translate per unit T (=24000 frames) s/t)
GALAXY_LAYERS = [('galaxy3_2s', True, (12, 10), (0, 0), (0, 0)),
                 ('galaxy3_3s', True, (10, 8), (0, 0), (0.5, 0)),
                 ('kumot', True, (5, 3), (0, 0), (1.0, 0)),
                 ('kumot', True, (2, 1), (0, 0), (-0.5, -1.0)),
                 ('gradI', False, (1, 8.74), (0, -0.079), (0, 0)),
                 ('kumot', True, (2, 1), (0, 0), (1.0, 8.0))]
IND_GAIN = 0.783203125 / 8          # galaxy indirect matrix (s.10 0x322) * 2^(14-17), texels per unit


def gtex(name):
    return np.asarray(Image.open(GTEX / f'galaxy.d-{name}.png').convert('L'), np.float32)[..., None] / 255


def srt_max(s, t, scale, trans):
    """NW4R 3ds Max texture SRT (rotation 0): scale about the centre, V translation flipped."""
    sx, sy = scale; tx, ty = trans
    return sx * (s - tx - 0.5) + 0.5, sy * (t + ty - 0.5) + 0.5


class Camera:
    def __init__(self, W=1024, H=576, dist=80.0, fovy=5.0, earth_scale=1.0):
        self.W, self.H, self.d, self.s = W, H, dist, earth_scale
        self.fy = (H / 2) / math.tan(math.radians(fovy) / 2)      # pixels per unit at depth 1

    @staticmethod
    def for_fraction(frac_v, W=1024, H=576, dist=80.0, fovy=None, earth_scale=None):
        """Globe diameter = frac_v of the height: fix either fovy (solve scale) or scale (solve fovy)."""
        if fovy is None:
            s = earth_scale or 1.0
            fovy = math.degrees(2 * math.asin(3 * s / dist)) / frac_v
            return Camera(W, H, dist, fovy, s)
        ang = math.radians(fovy) * frac_v / 2
        return Camera(W, H, dist, fovy, dist * math.sin(ang) / 3)

    def project(self, P):
        depth = self.d - P[..., 2]
        return self.W / 2 + self.fy * P[..., 0] / depth, self.H / 2 - self.fy * P[..., 1] / depth, depth

    def rays(self):
        gx, gy = np.meshgrid(np.arange(self.W) + 0.5, np.arange(self.H) + 0.5)
        D = np.stack([(gx - self.W / 2) / self.fy, -(gy - self.H / 2) / self.fy, -np.ones_like(gx)], -1)
        return np.array([0, 0, self.d], np.float64), D


def galaxy_uv(cam):
    """Ray-cast the dome mesh: per-pixel (u, v), and a hit mask."""
    import sys
    sys.path.insert(0, str(HERE / 'tools')); import mdl0
    m = mdl0.MDL0((HERE / 'x-earth/galaxy.d/3DModels(NW4R)/ef_galaxy').read_bytes())
    P = mdl0.array_group(m, 'vertices', 0, {0: 2, 1: 3})[1].astype(np.float64)
    UV = mdl0.array_group(m, 'uvs', 0, {0: 1, 1: 2})[1].astype(np.float64)
    tri = mdl0.objects(m)[0][5]
    O, D = cam.rays(); H, W = D.shape[:2]
    best = np.full((H, W), -np.inf); uv = np.zeros((H, W, 2))
    for t in tri:
        a, b, c = P[t[:, 0]]; ua, ub, uc = UV[t[:, 2]]
        e1, e2 = b - a, c - a; pv = np.cross(D, e2); det = pv @ e1
        ok = np.abs(det) > 1e-12; inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        tv = O - a; bu = (pv @ tv) * inv; qv = np.cross(tv, e1); bv = (D @ qv) * inv; dist = (qv @ e2) * inv
        hit = ok & (bu >= -1e-6) & (bv >= -1e-6) & (bu + bv <= 1 + 1e-6) & (dist > 0) & (dist > best)
        best = np.where(hit, dist, best)
        for k in range(2):
            uv[..., k] = np.where(hit, ua[k] * (1 - bu - bv) + ub[k] * bu + uc[k] * bv, uv[..., k])
    return uv, np.isfinite(best)


def render_galaxy(cam, T, uv=None):
    if uv is None:
        uv, _ = galaxy_uv(cam)
    u, v = uv[..., 0], uv[..., 1]
    coords = []
    for name, wrap, sc, tr, rate in GALAXY_LAYERS:
        coords.append(srt_max(u, v, sc, (tr[0] + rate[0] * T, tr[1] + rate[1] * T)))
    tex = {n: gtex(n) for n in ('galaxy3_2s', 'galaxy3_3s', 'kumot', 'gradI')}
    ind = R.sample(tex['kumot'], *coords[5], wrap=True)[..., 0] * 255 - 128       # S = T = intensity (I8)
    off = IND_GAIN * ind
    g2 = R.sample(tex['galaxy3_2s'], *coords[0], wrap=True)[..., 0]
    g3 = R.sample(tex['galaxy3_3s'], *coords[1], wrap=True)[..., 0]
    k2 = R.sample(tex['kumot'], *coords[2], wrap=True)[..., 0]
    k3 = R.sample(tex['kumot'], coords[3][0] + off / 256, coords[3][1] + off / 256, wrap=True)[..., 0]
    glow = R.sample(tex['gradI'], coords[4][0] + off / 16, coords[4][1] + off / 32, wrap=False)[..., 0]
    m = ((1 - k2) * k3)[..., None]
    out = np.clip(C0 * (1 - m) + C1 * m + (g2 * g3)[..., None], 0, 1)
    return np.clip(out + K0 * glow[..., None], 0, 1)


def light_dir(az=-35.0, el=22.0):
    a, e = math.radians(az), math.radians(el)
    return np.array([math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)])


def render_earth(cam, angle_deg, light=None, bump=1.0):
    """Rasterise the MKW earth mesh (scaled) and run its TEV. Returns colour, coverage (0/1)."""
    light = light_dir() if light is None else light
    patches = R.load_model()
    W, H = cam.W, cam.H
    a = math.radians(angle_deg); rot = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    zbuf = np.full((H, W), np.inf, np.float32); mat_id = np.full((H, W), -1, np.int32); att = np.zeros((H, W, 5), np.float32)
    for pi, p in enumerate(patches):
        P = (p['P'] @ rot.T) * cam.s; N = p['N'] @ rot.T; UV = p['UV']
        sx, sy, depth = cam.project(P)
        for t in range(len(P)):
            if P[t, :, 2].max() < -0.2 * cam.s: continue
            xs, ys = sx[t], sy[t]
            x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, W - 1); y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, H - 1)
            if x0 > x1 or y0 > y1: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            d = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(d) < 1e-9: continue
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / d
            w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / d
            w2 = 1 - w0 - w1; inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not inside.any(): continue
            z = w0 * depth[t, 0] + w1 * depth[t, 1] + w2 * depth[t, 2]
            sub = zbuf[y0:y1 + 1, x0:x1 + 1]; win = inside & (z < sub)
            if not win.any(): continue
            sub[win] = z[win]; mat_id[y0:y1 + 1, x0:x1 + 1][win] = pi
            A = att[y0:y1 + 1, x0:x1 + 1]
            for k, val in enumerate((UV[t, :, 0], UV[t, :, 1], N[t, :, 0], N[t, :, 1], N[t, :, 2])):
                A[..., k][win] = (w0 * val[0] + w1 * val[1] + w2 * val[2])[win]
    covered = mat_id >= 0
    Nn = att[..., 2:5] / np.maximum(np.linalg.norm(att[..., 2:5], axis=-1, keepdims=True), 1e-6)
    return shade_earth(Nn, att[..., 0], att[..., 1], mat_id, patches, light, bump), covered


def light_uv(Nn, light):
    lx, ly, _ = R.basis_towards(light * 7)
    return 0.5 + 0.5 * 0.95 * (Nn @ lx), 0.5 - 0.5 * 0.95 * (Nn @ ly)


def shade_earth(Nn, U, V, mat_id, patches, light, bump):
    H, W = mat_id.shape
    light_tex = R.load_la('emboss_lighting')
    edge_tex = np.asarray(Image.open(R.TEX / 'emboss_edge_mask.png').convert('L'), np.float32)[..., None] / 255
    edge = R.sample(edge_tex, 0.5 + 0.5 * Nn[..., 0], 0.5 - 0.5 * Nn[..., 1])[..., 0]
    ls, lt = light_uv(Nn, light)
    lit0 = R.sample(light_tex, ls, lt)
    bumped = np.zeros((H, W), np.float32); earth = np.zeros((H, W, 3), np.float32)
    for pi, p in enumerate(patches):
        msk = mat_id == pi
        if not msk.any(): continue
        u, v = U[msk], V[msk]
        earth[msk] = R.sample(R.load_rgb(p['color']), u, v, wrap=True)
        em = R.sample(R.load_la(p['emboss']), 0.5 + (u - 0.5) * 0.979, 0.5 + (v - 0.5) * 0.979)
        ds = (em[..., 1] * 255 - 128) * bump / 64.0; dt = (em[..., 0] * 255 - 128) * bump / 64.0
        bumped[msk] = R.sample(light_tex, ls[msk] + ds, lt[msk] + dt)[..., 0]
    C = bumped * (1 - edge) + lit0[..., 0] * edge
    C = earth * C[..., None]
    ocean = np.clip(4 * (1 - np.clip(4 * earth[..., 0], 0, 1)), 0, 1)
    return np.clip(C + (ocean * lit0[..., 1] * SPEC_K)[..., None], 0, 1)


def halo(cam):
    lum = np.asarray(Image.open(R.TEX / 'luminous.png').convert('RGBA'), np.float32) / 255
    gx, gy = np.meshgrid(np.arange(cam.W) + 0.5, np.arange(cam.H) + 0.5)
    r = np.hypot(gx - cam.W / 2, gy - cam.H / 2) * cam.d / cam.fy / cam.s          # model units in the centre plane
    u = -3.921 + (0.973 + 3.921) * r / R.R_HALO
    h = R.sample(lum, u, np.full_like(u, 0.5))
    return h[..., :3], h[..., 3] * HALO_RASA * (r <= R.R_HALO)


def render(cam, angle_deg, T, light=None, bump=1.0, parts=False):
    g = render_galaxy(cam, T)
    e, cov = render_earth(cam, angle_deg, light, bump)
    out = np.where(cov[..., None], e, g)
    hc, ha = halo(cam)
    out = hc * ha[..., None] + out * (1 - ha[..., None])
    if parts:
        return out, g, e, cov, (hc, ha)
    return out


def to_img(a, size=None):
    im = Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))
    return im.resize(size, Image.Resampling.BOX) if size else im

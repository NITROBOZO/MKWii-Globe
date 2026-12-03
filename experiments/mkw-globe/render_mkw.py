"""Software render of Mario Kart Wii's globe model with its own materials (TEV), for comparison.

Model/textures: globe.arc -> earth.brres (MDL0 'earth', 28 Earth patches + 'luminous' halo).
Scene light: Earth.szs -> AnmScn 'earth', light0 at (4,4,4) aiming at the origin.

Earth material, 6 TEV stages (decoded from the MDL0 shader/material display lists):
  coord0 = tile UV                       -> earth tile colour (map0)
  coord1 = normal, EnvLight(light0), x0.95-> emboss_lighting (map1): I = diffuse, A = specular core
  coord2 = tile UV x0.979                -> <tile>_emboss (map2), used as indirect bump (offset coord1)
  coord3 = normal, EnvCamera             -> emboss_edge_mask (map3), 1 at the rim
  S0: A = edge                           S1: C = light(I), R0.a = light(A) * 77/255
  S2: C = mix(light_bumped(I), light(I), edge)
  S3: C = earth * C ; A = clamp(4 * earth.R)          (swap table 1: alpha <- red)
  S4: A = clamp(4 * (1 - A))                          (ocean/specular mask)
  S5: C = C + A * R0.a                                (specular highlight on water)
Luminous: camera-facing disc r=3.53, u = -3.921 .. 0.973 from centre to edge (clamped ramp),
  colour = luminous.rgb, alpha = luminous.a; no depth test, alpha-blended over everything.
usage: python -I render_mkw.py <angle_deg> <out.png> [--size 1024x576] [--ss 2]
"""
import os, sys, math, struct
from pathlib import Path
import numpy as np
from PIL import Image
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / 'tools'))
import mdl0

TEX = HERE / 'png-globe'
BACKGROUND = Path(os.environ.get('MKWII_HELPERS', str(HERE.parents[2] / 'private-inputs/helpers'))) / 'tests/clean-globe/blender-source/master/background.png'
R_EARTH = 3.0; R_HALO = 3.53
LIGHT_POS = np.array([4.0, 4.0, 4.0])


def load_rgb(name):
    return np.asarray(Image.open(TEX / f'{name}.png').convert('RGB'), np.float32) / 255


def load_la(name):
    return np.asarray(Image.open(TEX / f'{name}.png').convert('LA'), np.float32) / 255


def sample(tex, s, t, wrap=False):
    """Bilinear sample at texture coords (s, t) in [0,1] (t down), clamp or repeat."""
    h, w = tex.shape[:2]
    x = s * w - 0.5; y = t * h - 0.5
    x0 = np.floor(x).astype(np.int64); y0 = np.floor(y).astype(np.int64)
    fx = (x - x0)[..., None]; fy = (y - y0)[..., None]
    def g(yy, xx):
        if wrap: xx = xx % w; yy = yy % h
        else: xx = np.clip(xx, 0, w - 1); yy = np.clip(yy, 0, h - 1)
        return tex[yy, xx]
    return (g(y0, x0) * (1 - fx) + g(y0, x0 + 1) * fx) * (1 - fy) + (g(y0 + 1, x0) * (1 - fx) + g(y0 + 1, x0 + 1) * fx) * fy


def basis_towards(zdir, up=np.array([0.0, 1.0, 0.0])):
    z = zdir / np.linalg.norm(zdir); x = np.cross(up, z); x /= np.linalg.norm(x); y = np.cross(z, x)
    return x, y, z


def load_model():
    m = mdl0.MDL0((HERE / 'x-globe/earth.d/3DModels(NW4R)/earth').read_bytes())
    pos = [mdl0.array_group(m, 'vertices', i, {0: 2, 1: 3})[1] for i in range(len(m.sections['vertices']))]
    nrm = [mdl0.array_group(m, 'normals', i, {0: 3, 1: 3})[1] for i in range(len(m.sections['normals']))]
    uv = [mdl0.array_group(m, 'uvs', i, {0: 1, 1: 2})[1] for i in range(len(m.sections['uvs']))]
    objs = {o[1]: o for o in mdl0.objects(m)}
    mats = {}
    for name, off in m.sections['materials']:
        idx = struct.unpack_from('>I', m.d, off + 0x0C)[0]
        nl, lo = struct.unpack_from('>Ii', m.d, off + 0x2C)
        layers = [mdl0.name_at(m.d, off + lo + 0x34 * i + struct.unpack_from('>i', m.d, off + lo + 0x34 * i)[0]) for i in range(nl)]
        mats[idx] = (name, layers)
    patches = []
    for mat, obj, bone in mdl0.draw_list(m, 'DrawOpa'):
        name, layers = mats[mat]; o = objs[obj]
        tri = o[5]
        patches.append({'material': name, 'color': layers[0], 'emboss': layers[2],
                        'P': pos[o[2]][tri[:, :, 0]], 'N': nrm[o[3]][tri[:, :, 1]], 'UV': uv[o[4]][tri[:, :, 2]]})
    return patches


def render(angle_deg, W=1024, H=576, ss=2, lens=100.0, sensor=36.0, fraction=0.39, bump_texels=1.0, debug=None):
    patches = load_model()
    Ws, Hs = W * ss, H * ss
    D = math.sqrt((2 * R_EARTH * lens / (sensor * fraction)) ** 2 + R_EARTH ** 2)
    f = (lens / sensor) * Ws                                  # pixels per unit at depth 1
    cx, cy = Ws / 2, Hs / 2
    a = math.radians(angle_deg); rot = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    zbuf = np.full((Hs, Ws), np.inf, np.float32)
    mat_id = np.full((Hs, Ws), -1, np.int32)
    att = np.zeros((Hs, Ws, 5), np.float32)                   # u, v, nx, ny, nz
    for pi, p in enumerate(patches):
        P = p['P'] @ rot.T; N = p['N'] @ rot.T; UV = p['UV']
        depth = D - P[..., 2]
        sx = cx + f * P[..., 0] / depth; sy = cy - f * P[..., 1] / depth
        for t in range(len(P)):
            if (N[t].sum(0) @ np.array([0, 0, 1.0])) < -0.5 and P[t, :, 2].max() < 0: continue
            xs, ys = sx[t], sy[t]
            x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, Ws - 1)
            y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, Hs - 1)
            if x0 > x1 or y0 > y1: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            d = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(d) < 1e-9: continue
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / d
            w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / d
            w2 = 1 - w0 - w1
            inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not inside.any(): continue
            z = w0 * depth[t, 0] + w1 * depth[t, 1] + w2 * depth[t, 2]
            sub = zbuf[y0:y1 + 1, x0:x1 + 1]
            win = inside & (z < sub)
            if not win.any(): continue
            sub[win] = z[win]
            mat_id[y0:y1 + 1, x0:x1 + 1][win] = pi
            A = att[y0:y1 + 1, x0:x1 + 1]
            for k, val in enumerate((UV[t, :, 0], UV[t, :, 1], N[t, :, 0], N[t, :, 1], N[t, :, 2])):
                A[..., k][win] = (w0 * val[0] + w1 * val[1] + w2 * val[2])[win]
    # ---- shading (TEV)
    out = np.zeros((Hs, Ws, 3), np.float32)
    covered = mat_id >= 0
    Nn = att[..., 2:5] / np.maximum(np.linalg.norm(att[..., 2:5], axis=-1, keepdims=True), 1e-6)
    light_tex = load_la('emboss_lighting'); edge_tex = load_la('emboss_edge_mask')[..., :1] if False else np.asarray(Image.open(TEX / 'emboss_edge_mask.png').convert('L'), np.float32)[..., None] / 255
    # EnvCamera: view-space normal (camera looks down -z, up +y)
    es = 0.5 + 0.5 * Nn[..., 0]; et = 0.5 - 0.5 * Nn[..., 1]
    edge = sample(edge_tex, es, et)[..., 0]
    # EnvLight: normal in light0's look-at frame; texture SRT scale 0.95 about the centre
    lx, ly, lz = basis_towards(LIGHT_POS)
    ls = 0.5 + 0.5 * 0.95 * (Nn @ lx); lt = 0.5 - 0.5 * 0.95 * (Nn @ ly)
    lit0 = sample(light_tex, ls, lt)
    spec = lit0[..., 1] * (77 / 255)
    bumped_I = np.zeros((Hs, Ws), np.float32); earth = np.zeros((Hs, Ws, 3), np.float32)
    for pi, p in enumerate(patches):
        msk = mat_id == pi
        if not msk.any(): continue
        u, v = att[..., 0][msk], att[..., 1][msk]
        earth[msk] = sample(load_rgb(p['color']), u, v, wrap=True)
        em = sample(load_la(p['emboss']), 0.5 + (u - 0.5) * 0.979, 0.5 + (v - 0.5) * 0.979)
        ds = (em[..., 1] * 255 - 128) * bump_texels / 64.0     # S <- alpha, T <- intensity
        dt = (em[..., 0] * 255 - 128) * bump_texels / 64.0
        bumped_I[msk] = sample(light_tex, ls[msk] + ds, lt[msk] + dt)[..., 0]
    C = bumped_I * (1 - edge) + lit0[..., 0] * edge                     # S2
    C = earth * C[..., None]                                            # S3
    A3 = np.clip(4 * earth[..., 0], 0, 1)
    A4 = np.clip(4 * (1 - A3), 0, 1)                                    # S4
    C = np.clip(C + (A4 * spec)[..., None], 0, 1)                       # S5
    # background plate (same as the Blender scene), then the earth
    bg = np.asarray(Image.open(BACKGROUND).convert('RGB').resize((Ws, Hs), Image.Resampling.LANCZOS), np.float32) / 255
    out = np.where(covered[..., None], C, bg)
    # luminous halo: camera-facing disc in the globe-centre plane, alpha blended, no depth test
    lum = np.asarray(Image.open(TEX / 'luminous.png').convert('RGBA'), np.float32) / 255
    gx, gy = np.meshgrid(np.arange(Ws) + 0.5, np.arange(Hs) + 0.5)
    r = np.hypot(gx - cx, gy - cy) * D / f                            # world units in the centre plane
    inside = r <= R_HALO
    u = -3.921 + (0.973 + 3.921) * r / R_HALO
    halo = sample(lum, u, np.full_like(u, 0.5))
    ha = (halo[..., 3] * inside)[..., None]
    out = halo[..., :3] * ha + out * (1 - ha)
    if debug:
        dbg = {'edge': edge, 'light': lit0[..., 0], 'bumped': bumped_I, 'spec_mask': A4 * spec * 3, 'earth': earth}
        return {k: Image.fromarray((np.clip(v, 0, 1) * 255).astype(np.uint8)).resize((W, H), Image.Resampling.BOX) for k, v in dbg.items()}
    img = Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)).resize((W, H), Image.Resampling.BOX)
    return img


if __name__ == '__main__':
    ang = float(sys.argv[1]); outp = sys.argv[2]
    size = sys.argv[sys.argv.index('--size') + 1] if '--size' in sys.argv else '1024x576'
    W, H = map(int, size.split('x'))
    ss = int(sys.argv[sys.argv.index('--ss') + 1]) if '--ss' in sys.argv else 2
    render(ang, W, H, ss).save(outp); print('saved', outp)

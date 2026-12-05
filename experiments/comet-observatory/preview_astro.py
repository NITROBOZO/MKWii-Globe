"""Preview: Super Mario Galaxy Comet Observatory miniature (AstroDomeDemoAstroGalaxy.bdl) on the MKW Look galaxy."""
import sys, math
from pathlib import Path
import numpy as np
from PIL import Image
R = Path(__file__).resolve().parents[2]; HERE = Path(__file__).parent
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'experiments' / 'smg-wii-theme'), str(R / 'experiments/mkw-globe'), str(R / 'experiments/mkw-globe/tools')]
import extra_models as X, j3d, tpldec, look as L
from luma import sample
ARC = R / 'inputs/smg-astro/DATA/files/ObjectData' / ((sys.argv[1] if len(sys.argv) > 1 else 'AstroDomeDemoAstroGalaxy') + '.arc')

def load():
    e = X.unpack(ARC.read_bytes())
    m = j3d.J3D(next(v for k, v in e.items() if k.lower().endswith(('.bdl', '.bmd'))))
    tex = []
    for t in m.textures:
        im = tpldec.decode(m.d, t['data'], t['w'], t['h'], t['fmt'])
        tex.append(np.asarray(im.convert('RGBA')).astype(float) / 255)
    world, _ = j3d.joints(m); mats_ = j3d.draw_matrices(m, world); tables = j3d.shape_vertex_matrices(m)
    P = []; N = []
    for si, s in enumerate(m.shapes):
        s['tris'] = [[dict(v) for v in tri] for tri in s['tris']]
        for tri in s['tris']:
            for v in tri:
                M = mats_[tables[si][v['pkt']][v.get('pnmtx', 0) // 3]]
                p = M @ np.append(m.arrays['pos'][v['pos']], 1); n = np.linalg.inv(M[:3, :3]).T @ m.arrays['nrm'][v['nrm']]
                v['pos'] = v['nrm'] = len(P); P.append(p[:3]); N.append(n / max(np.linalg.norm(n), 1e-12))
    m.arrays['pos'] = np.asarray(P); m.arrays['nrm'] = np.asarray(N)
    return m, j3d.materials(m), tex

def render(model, yaw, pitch, size, ss=2, fill=0.85):
    m, mats, tex = model; s2m = dict(j3d.hierarchy(m))
    P = m.arrays['pos']; N = m.arrays['nrm']; S = size * ss
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)); cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    Rm = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    c = (P.max(0) + P.min(0)) / 2; ext = np.linalg.norm(P - c, axis=1).max() * 2
    Pv = (P - c) @ Rm.T; Nv = N @ Rm.T
    sc = S * fill / ext; X_ = S / 2 + Pv[:, 0] * sc; Y_ = S / 2 - Pv[:, 1] * sc; Z = Pv[:, 2]
    zb = np.full((S, S), -np.inf); out = np.zeros((S, S, 4)); light = np.array([-0.35, 0.55, 0.75]); light /= np.linalg.norm(light)
    has_c = 'clr0' in m.arrays; has_t = 'tex0' in m.arrays
    for si, shape in enumerate(m.shapes):
        mat = mats[s2m[si]]; ti = [t for t in mat.get('tex', []) if t is not None and t != 0xFFFF] if isinstance(mat.get('tex'), list) else []
        T = tex[ti[0]] if ti and ti[0] < len(tex) else (tex[min(si, len(tex) - 1)] if tex else None)
        for tri in shape['tris']:
            pi = [v['pos'] for v in tri]; xs, ys = X_[pi], Y_[pi]
            x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), S - 1)); y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), S - 1))
            if x1 < x0 or y1 < y0: continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-12: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
            w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            W = np.stack([w0, w1, 1 - w0 - w1], -1); inside = (W >= -1e-9).all(-1)
            zz = W @ Z[pi]; sub = zb[y0:y1 + 1, x0:x1 + 1]; hit = inside & (zz > sub)
            if not hit.any(): continue
            n = W[hit] @ Nv[pi]; n /= np.linalg.norm(n, axis=1, keepdims=True)
            col = W[hit] @ m.arrays['clr0'][[v['clr0'] for v in tri]] if has_c else np.ones((hit.sum(), 4))
            rgb = col[:, :3]
            if T is not None and has_t:
                uv = W[hit] @ m.arrays['tex0'][[v['tex0'] for v in tri]]
                rgb = rgb * sample(T, uv[:, 0], uv[:, 1], False)[:, :3]
            rgb = rgb * (0.55 + 0.6 * np.clip(np.abs(n @ light), 0, 1))[:, None]
            sub[hit] = zz[hit]; blk = out[y0:y1 + 1, x0:x1 + 1]; blk[hit] = np.concatenate([np.clip(rgb, 0, 1), np.ones((len(rgb), 1))], 1)
    return out.reshape(size, ss, size, ss, 4).mean((1, 3))

if __name__ == '__main__':
    model = load(); m, mats, tex = model
    print('triangles', sum(len(s['tris']) for s in m.shapes), 'materials', [(x['name'], x.get('tex')) for x in mats])
    cam = L.camera(); bg = L.sim_galaxy(L.galaxy_grid(cam), 0.0, L.textures())
    out = HERE / 'preview'; out.mkdir(exist_ok=True)
    tiles = []
    for yaw, pitch in ((0, 20), (60, 20), (140, 25), (220, 15)):
        img = render(model, yaw, pitch, 300)
        canvas = Image.fromarray((bg * 255).round().astype(np.uint8)).convert('RGBA')
        canvas.alpha_composite(Image.fromarray((np.clip(img, 0, 1) * 255).round().astype(np.uint8), 'RGBA'), ((512 - 300) // 2, (384 - 300) // 2))
        tiles.append(canvas.convert('RGB').resize((854, 480), Image.Resampling.LANCZOS))
    sheet = Image.new('RGB', (854 * 2, 480 * 2))
    for i, t in enumerate(tiles): sheet.paste(t, ((i % 2) * 854, (i // 2) * 480))
    sheet.save(out / (ARC.stem + '-sheet.png')); print('saved', out / (ARC.stem + '-sheet.png'))

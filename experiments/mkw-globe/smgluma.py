"""Galaxy Luma preview from Tico.bdl with bind-pose skinning and approximate scene lighting."""
import sys, math
from pathlib import Path
import numpy as np
from PIL import Image

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / 'tools'))
import j3d
from luma import sample

SRC = Path(str(Path(__file__).resolve().parents[2] / 'inputs/smg-disc/Tico.d'))


def load():
    import subprocess
    m = j3d.J3D((SRC / 'tico.bdl').read_bytes())
    folder = SRC / 'tex'
    folder.mkdir(exist_ok=True)
    tex = {}
    for i, t in enumerate(m.textures):
        bti = folder / (t['name'] + '.bti')
        png = folder / (t['name'] + '.png')
        m.write_bti(i, bti)
        raw = m.d[t['data']:]
        w, h = t['w'], t['h']
        pixels = np.zeros((h, w, 4), dtype=np.uint8)
        offset = 0
        if t['fmt'] == 1:  # GX I8, 8 by 4 tiles
            for y in range(0, h, 4):
                for x in range(0, w, 8):
                    tile = np.frombuffer(raw[offset:offset+32], np.uint8).reshape(4, 8)
                    pixels[y:y+4, x:x+8, :3] = tile[..., None]
                    pixels[y:y+4, x:x+8, 3] = tile
                    offset += 32
        elif t['fmt'] == 14:  # GX CMPR, four DXT1 blocks per 8 by 8 tile
            def rgb565(value):
                return np.array([((value >> 11) & 31)*255/31, ((value >> 5) & 63)*255/63, (value & 31)*255/31, 255])
            for y in range(0, h, 8):
                for x in range(0, w, 8):
                    for dy, dx in ((0,0), (0,4), (4,0), (4,4)):
                        c0, c1, bits = j3d.be('HHI', raw, offset)
                        offset += 8
                        a, b = rgb565(c0), rgb565(c1)
                        palette = [a, b, (2*a+b)/3, (a+2*b)/3] if c0>c1 else [a, b, (a+b)/2, np.zeros(4)]
                        for row in range(4):
                            for col in range(4):
                                pixels[y+dy+row, x+dx+col] = palette[(bits >> (30-2*(row*4+col))) & 3]
        else:
            raise ValueError(('Unsupported Luma texture', t['fmt']))
        Image.fromarray(pixels).save(png)
        tex[t['name']] = pixels.astype(np.float64) / 255
    world, parents = j3d.joints(m)
    matrices = j3d.draw_matrices(m, world)
    tables = j3d.shape_vertex_matrices(m)
    positions, normals = [], []
    for shape in m.shapes:
        shape['tris'] = [[dict(v) for v in tri] for tri in shape['tris']]
    for si, shape in enumerate(m.shapes):
        for tri in shape['tris']:
            for v in tri:
                matrix = matrices[tables[si][v['pkt']][v.get('pnmtx', 0) // 3]]
                position = matrix @ np.append(m.arrays['pos'][v['pos']], 1)
                normal = np.linalg.inv(matrix[:3, :3]).T @ m.arrays['nrm'][v['nrm']]
                v['pos'] = v['nrm'] = len(positions)
                positions.append(position[:3])
                normals.append(normal / max(np.linalg.norm(normal), 1e-12))
    m.arrays['pos'] = np.asarray(positions)
    m.arrays['nrm'] = np.asarray(normals)
    return m, j3d.materials(m), tex


def env_uv(n, tm):
    sx, sy = tm['scale']; tx, ty = tm['trans']
    return 0.5 + 0.5 * sx * n[:, 0] + tx, 0.5 - 0.5 * sy * n[:, 1] + ty


def shade(mat, color_uv, n, tex):
    color, uv = color_uv
    texture = sample(tex['TicoBody' if mat['name'].startswith('Body') else 'TicoEye'], uv[:, 0], uv[:, 1], False)
    # Preview lighting approximates Galaxy's scene lights; use the original vertex colors and TEV constants.
    raster = color[:, :3] * (0.65 + 0.35 * np.clip(n @ np.array([-0.3, 0.5, 0.8]), 0, 1))[:, None]
    c0 = np.asarray(mat['tevcolor'][0][:3]) / 255
    c2 = np.asarray(mat['tevcolor'][2][:3]) / 255
    previous = np.clip(texture[:, :3] * raster + c0, 0, 1)
    if mat['name'].startswith('Body'):
        alpha = np.clip(texture[:, 3:4] * (1 - color[:, 3:4]) + color[:, 3:4] + mat['tevcolor'][0][3] / 255, 0, 1)
        previous = np.clip((previous + raster * alpha * (1 - alpha)) * 4, 0, 1)
        return np.clip(c2 * previous * previous, 0, 1)
    previous = np.clip(previous + raster * color[:, 3:4], 0, 1)
    u, v = env_uv(n, mat['texmtx'][1])
    highlight = sample(tex['Env00'], u, v, False)[:, :3]
    return np.clip(previous + highlight * raster, 0, 1)


def render(model, yaw=0.0, pitch=0.0, size=256, ss=2, shapes=(0, 1)):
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
            if (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0]) < 0 and mat['cull'] == 2: continue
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
            color = W[hit] @ m.arrays['clr0'][[v['clr0'] for v in tri]]
            uv = W[hit] @ m.arrays['tex0'][[v['tex0'] for v in tri]]
            rgb = np.clip(shade(mat, (color, uv), n, tex), 0, 1)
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
    Image.fromarray((np.concatenate(tiles, 1) * 255).round().astype(np.uint8)).save(HERE / 'smg-luma-preview.png')
    print('saved smg-luma-preview.png')

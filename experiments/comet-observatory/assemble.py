"""Assemble the real Comet Observatory hub exterior from Super Mario Galaxy's AstroGalaxy placement.

parts() -> list of (archive, 4x4 world matrix); load_all() -> merged triangles per (part, material)
with world-space positions/normals, vertex colours, uvs and the material's first texture (RGBA float).
Preview: python -B assemble.py -> preview/astro-full-*.png
"""
import sys, math
from pathlib import Path
import numpy as np
from PIL import Image
HERE = Path(__file__).parent; ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'experiments/mkw-globe/tools'), str(ROOT / 'experiments/mkw-globe'), str(Path(__file__).resolve().parents[2] / 'experiments' / 'smg-wii-theme')]
import j3d, tpldec, smgstage as S
OBJ = ROOT / 'inputs/smg-astro/DATA/files/ObjectData'
DOMES = {1: 'Observatory', 2: 'Well', 3: 'Kitchen', 4: 'BedRoom', 5: 'Machine', 6: 'Tower'}
STRUCTURE = {'AstroBaseA', 'AstroBaseB', 'AstroBaseC', 'AstroCore', 'AstroBaseCenterA', 'AstroBaseCenterB', 'AstroBaseCenterTop',
             'AstroLibrary', 'AstroChildRoom', 'AstroParking', 'AstroBaseKitchen', 'AstroDecoratePartsGearA',
             'AstroRotateStepA', 'AstroRotateStepB', 'AstroDecoratePartsA'}


def matrix(r):
    rx, ry, rz = (math.radians(r[k]) for k in ('dir_x', 'dir_y', 'dir_z'))
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]]); Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]); Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    M = np.eye(4); M[:3, :3] = Rz @ Ry @ Rx @ np.diag([r['scale_x'], r['scale_y'], r['scale_z']]); M[:3, 3] = [r['pos_x'], r['pos_y'], r['pos_z']]
    return M


def parts():
    f = S.rarc((ROOT / 'inputs/smg-astro/DATA/files/StageData/AstroGalaxy.arc').read_bytes())
    rows = S.bcsv(f['jmp/placement/common/objinfo']) + S.bcsv(f['jmp/mapparts/common/mappartsinfo'])
    out = []
    for r in rows:
        n = r['name']
        if n in STRUCTURE: out.append((n, matrix(r)))
        elif n == 'AstroDomeEntrance': out.append(('AstroDomeEntrance' + DOMES[r['Obj_arg0']], matrix(r)))
        elif n == 'AstroStarPlate': out.append(('AstroStarPlate' + DOMES[r['Obj_arg0']], matrix(r)))
    return out


_cache = {}
def model(arc):
    if arc in _cache: return _cache[arc]
    files = S.rarc((OBJ / (arc + '.arc')).read_bytes())
    raw = next(v for k, v in files.items() if k.lower().split('/')[-1] in (arc.lower() + '.bdl', arc.lower() + '.bmd'))
    m = j3d.J3D(raw); mats = j3d.materials(m); s2m = dict(j3d.hierarchy(m))
    world, _ = j3d.joints(m); dm = j3d.draw_matrices(m, world); tables = j3d.shape_vertex_matrices(m)
    tex = []
    for t in m.textures:
        try: tex.append(np.asarray(tpldec.decode(m.d, t['data'], t['w'], t['h'], t['fmt']).convert('RGBA')).astype(np.float32) / 255)
        except Exception: tex.append(None)
    groups = {}
    for si, shape in enumerate(m.shapes):
        mat = mats[s2m[si]]
        key = s2m[si]; g = groups.setdefault(key, dict(P=[], N=[], C=[], U=[], mat=mat))
        for tri in shape['tris']:
            for v in tri:
                M = dm[tables[si][v['pkt']][v.get('pnmtx', 0) // 3]]
                g['P'].append((M @ np.append(m.arrays['pos'][v['pos']], 1))[:3])
                n = np.linalg.inv(M[:3, :3]).T @ (m.arrays['nrm'][v['nrm']] if 'nrm' in m.arrays and 'nrm' in v else np.array([0, 1, 0]))
                g['N'].append(n / max(np.linalg.norm(n), 1e-9))
                g['C'].append(m.arrays['clr0'][v['clr0']] if 'clr0' in m.arrays and 'clr0' in v else np.ones(4))
                g['U'].append(m.arrays['tex0'][v['tex0']] if 'tex0' in m.arrays and 'tex0' in v else np.zeros(2))
    out = []
    for key, g in groups.items():
        ti = [t for t in g['mat'].get('tex', []) if t is not None and 0 <= t < len(tex)]
        out.append(dict(name=f"{arc}/{g['mat']['name']}", P=np.array(g['P']), N=np.array(g['N']), C=np.array(g['C']), U=np.array(g['U']),
                        tex=tex[ti[0]] if ti else None, texinfo=m.textures[ti[0]] if ti else None, mat=g['mat']))
    _cache[arc] = out
    return out


def load_all():
    groups = []
    for arc, W in parts():
        for g in model(arc):
            P = (np.c_[g['P'], np.ones(len(g['P']))] @ W.T)[:, :3]; N = g['N'] @ np.linalg.inv(W[:3, :3])
            N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
            groups.append({**g, 'P': P, 'N': N, 'part': arc})
    return groups


def sample(tex, u, v):
    h, w = tex.shape[:2]
    x = (np.floor(u * w).astype(int)) % w; y = (np.floor(v * h).astype(int)) % h
    return tex[y, x]


def render(groups, yaw, pitch, S_=700):
    allP = np.concatenate([g['P'] for g in groups]); c = (allP.max(0) + allP.min(0)) / 2; r = np.linalg.norm(allP - c, axis=1).max()
    cy, sy, cp, sp = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    R = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    img = np.zeros((S_, S_, 3)) + [0.03, 0.04, 0.12]; zb = np.full((S_, S_), -np.inf); L = np.array([-0.35, 0.55, 0.76]); L /= np.linalg.norm(L)
    for g in groups:
        V = (g['P'] - c) @ R.T; Nv = g['N'] @ R.T
        X = S_ / 2 + V[:, 0] * S_ * 0.48 / r; Y = S_ / 2 - V[:, 1] * S_ * 0.48 / r; Z = V[:, 2]
        for t in range(len(V) // 3):
            i = slice(3 * t, 3 * t + 3); xs, ys = X[i], Y[i]
            x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, S_ - 1); y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, S_ - 1)
            if x1 < x0 or y1 < y0: continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-9: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den; w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            W_ = np.stack([w0, w1, 1 - w0 - w1], -1); ins = (W_ >= -1e-6).all(-1)
            zz = W_ @ Z[i]; sub = zb[y0:y1 + 1, x0:x1 + 1]; hit = ins & (zz > sub)
            if not hit.any(): continue
            col = W_[hit] @ g['C'][i][:, :3]
            if g['tex'] is not None:
                uv = W_[hit] @ g['U'][i]; tx = sample(g['tex'], uv[:, 0], uv[:, 1]); col = col * tx[:, :3]
            n = W_[hit] @ Nv[i]; n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
            col = col * (0.55 + 0.6 * np.abs(n @ L))[:, None]
            sub[hit] = zz[hit]; img[y0:y1 + 1, x0:x1 + 1][hit] = np.clip(col, 0, 1)
    return img


if __name__ == '__main__':
    groups = load_all()
    tris = sum(len(g['P']) // 3 for g in groups)
    texpx = {}
    for g in groups:
        if g['texinfo']: texpx[(g['part'].split('/')[0], g['texinfo']['name'])] = g['texinfo']['w'] * g['texinfo']['h']
    print('parts', len(parts()), 'groups', len(groups), 'triangles', tris, 'textures', len(texpx), 'texture pixels', sum(texpx.values()))
    from collections import Counter
    per = Counter()
    for g in groups: per[g['part']] += len(g['P']) // 3
    print(per.most_common())
    out = HERE / 'preview'; out.mkdir(exist_ok=True)
    for yaw in (30, 210):
        Image.fromarray((render(groups, yaw, 22) * 255).astype(np.uint8)).save(out / f'astro-full-{yaw}.png'); print('saved', yaw)

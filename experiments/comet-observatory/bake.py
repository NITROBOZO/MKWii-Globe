"""Bake the assembled Comet Observatory materials (J3D TEV, approximated) into per-corner colours.

For every triangle a 4x4 barycentric grid is shaded with the material's TEV stages; each corner gets
the barycentric-weighted mean, so its colour is the local average of the texture/material.
Output: bake/observatory-full.npz  (P: (n,3,3) world positions, C: (n,3,3) colours 0..1, part names)
"""
import sys, math
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent
import assemble as A, brkanim, copy

ANIMS = {'AstroCore': ('revival6.brk',)}                    # fully restored observatory: last revival stage
_anim = {}
def unlocked(arc, name, mat):
    """Material with the final frame of the part's revival (and dome 'open') colour animations applied."""
    if arc not in _anim:
        f = A.S.rarc((A.OBJ / (arc + '.arc')).read_bytes())
        lst = ANIMS.get(arc, ('revival.brk', 'open.brk'))
        _anim[arc] = [brkanim.final(f[n]) for n in lst if n in f]
    m = copy.deepcopy(mat); mname = name.split('/', 1)[1]
    for an in _anim[arc]:
        for kind, key in (('reg', 'tevcolor'), ('konst', 'kcolor')):
            for cid, col in an[kind].get(mname, {}).items():
                old = list(m[key][cid] or (0, 0, 0, 0))
                m[key][cid] = tuple(o if v is None else v for o, v in zip(old, col))
    return m

KC = [1, 7 / 8, 6 / 8, 5 / 8, 4 / 8, 3 / 8, 2 / 8, 1 / 8]
GRID = np.array([(a, b) for a in np.linspace(0.02, 0.96, 4) for b in np.linspace(0.02, 0.96, 4) if a + b <= 0.98])
BARY = np.c_[GRID, 1 - GRID.sum(1)]                            # (k,3)
VIEW = np.array([-0.2, 0.45, 0.87]); VIEW /= np.linalg.norm(VIEW)   # env maps: as seen from the menu camera


def konst_c(mat, sel):
    if sel < 8: return np.full(3, KC[sel])
    k = mat['kcolor']
    if 0x0C <= sel <= 0x0F: c = k[sel - 0x0C]; return np.array(c[:3]) / 255 if c else np.ones(3)
    if sel >= 0x10:
        ch = (sel - 0x10) // 4; ki = (sel - 0x10) % 4; c = k[ki]
        return np.full(3, (c[ch] if c else 255) / 255)
    return np.ones(3)


def konst_a(mat, sel):
    if sel < 8: return KC[sel]
    if sel >= 0x10:
        ch = (sel - 0x10) // 4; ki = (sel - 0x10) % 4; c = mat['kcolor'][ki]
        return (c[ch] if c else 255) / 255
    return 1.0


def texcoord(mat, gen_i, uv, n, p):
    typ, src, mtx = mat['texgens'][gen_i]
    if src == 0 and mtx != 60:                         # position, projected through the texture matrix (J3D projmap)
        t = mat['texmtx'][(mtx - 30) // 3]; E = np.array(t['effect']).reshape(4, 4)
        q = (np.c_[p, np.ones(len(p))] @ E.T)[:, :3]
        (sx, sy), (tx, ty), (cx, cy) = t['scale'], t['trans'], t['center'][:2]
        w = q[:, 2] if typ == 0 else np.ones(len(q)); w = np.where(np.abs(w) < 1e-9, 1e-9, w)
        return np.stack([(sx * (q[:, 0] - cx * w) + (cx + tx) * w) / w, (sy * (q[:, 1] - cy * w) + (cy + ty) * w) / w], -1)
    if src == 4: st = uv.copy()
    elif src == 1:                                        # normal: sphere/env map from a fixed menu view
        # view basis: camera looks along -VIEW; up ~ +y
        r = np.cross([0, 1, 0], VIEW); r /= np.linalg.norm(r); u = np.cross(VIEW, r)
        st = np.stack([n @ r, n @ u], -1)
    else:
        st = np.stack([p[:, 0], p[:, 2]], -1) * 0.001
    if mtx != 60:
        k = (mtx - 30) // 3
        if k < len(mat['texmtx']):
            t = mat['texmtx'][k]; sx, sy = t['scale']; tx, ty = t['trans']
            if src == 1 or t['mode'] in (6, 7, 8, 9):
                st = np.stack([0.5 + 0.5 * st[:, 0] * sx + tx, 0.5 - 0.5 * st[:, 1] * sy + ty], -1)
            else:
                st = np.stack([st[:, 0] * sx + tx, st[:, 1] * sy + ty], -1)
    return st


def shade(g, texs, uv, n, p, clr):
    mat = g['umat']; N = len(uv)
    regs = {}
    tc = mat['tevcolor']
    for i, nm in enumerate(('C0', 'C1', 'C2', 'CPREV')):
        c = tc[i] if i < len(tc) and tc[i] else (0, 0, 0, 0)
        regs[nm] = np.tile(np.array(c[:3], float) / 255, (N, 1)); regs[nm.replace('C', 'A', 1) if nm != 'CPREV' else 'APREV'] = np.full(N, c[3] / 255)
    ch = mat['chan'][0] or (0, 1, 0, 2, 1, 0); cha = mat['chan'][1] or ch
    mc = np.array((mat['matcolor'][0] or (255, 255, 255, 255)), float) / 255
    ras = clr[:, :3] if ch[1] == 1 else np.tile(mc[:3], (N, 1))
    rasa = clr[:, 3] if cha[1] == 1 else np.full(N, mc[3])
    if ch[0]: ras = ras * 0.95                           # lit channel: assume a bright, near-white light
    last_c, last_a = 'CPREV', 'APREV'
    for s in mat['stages']:
        coord, tmap, _ = s['order']
        if tmap != 255 and tmap < len(mat['tex']) and coord != 255 and coord < len(mat['texgens']):
            t = texs.get(mat['tex'][tmap])
            st = texcoord(mat, coord, uv, n, p)
            tx = A.sample(t, st[:, 0], st[:, 1]) if t is not None else np.ones((N, 4))
        else:
            tx = np.ones((N, 4))
        kc = konst_c(mat, s['kcsel']); ka = konst_a(mat, s['kasel'])
        src = {'CPREV': regs['CPREV'], 'APREV': np.repeat(regs['APREV'][:, None], 3, 1), 'C0': regs['C0'], 'A0': np.repeat(regs['A0'][:, None], 3, 1),
               'C1': regs['C1'], 'A1': np.repeat(regs['A1'][:, None], 3, 1), 'C2': regs['C2'], 'A2': np.repeat(regs['A2'][:, None], 3, 1),
               'TEXC': tx[:, :3], 'TEXA': np.repeat(tx[:, 3:4], 3, 1), 'RASC': ras, 'RASA': np.repeat(rasa[:, None], 3, 1),
               'ONE': np.ones((N, 3)), 'HALF': np.full((N, 3), 0.5), 'KONST': np.tile(kc, (N, 1)), 'ZERO': np.zeros((N, 3))}
        srca = {'APREV': regs['APREV'], 'A0': regs['A0'], 'A1': regs['A1'], 'A2': regs['A2'], 'TEXA': tx[:, 3], 'RASA': rasa,
                'KONST': np.full(N, ka), 'ZERO': np.zeros(N)}
        (ci, op, bias, scale, clamp, reg) = s['color']; (ai, aop, abias, ascale, aclamp, areg) = s['alpha']
        def tev(a, b, c, d, op, bias, scale, clamp):
            v = (1 - c) * a + c * b
            v = d - v if op == 1 else d + v
            v = v + (0.5 if bias == 1 else -0.5 if bias == 2 else 0)
            v = v * (1, 2, 4, 0.5)[scale] if scale < 4 else v
            return np.clip(v, 0, 1) if clamp else np.clip(v, -1, 2)
        if op <= 1: col = tev(*(src[x] for x in ci), op, bias, scale, clamp)
        else: col = src[ci[3]]
        if aop <= 1: al = tev(*(srca[x] for x in ai), aop, abias, ascale, aclamp)
        else: al = srca[ai[3]]
        cname = ('CPREV', 'C0', 'C1', 'C2')[reg]; aname = ('APREV', 'A0', 'A1', 'A2')[areg]
        regs[cname] = col; regs[aname] = al; last_c, last_a = cname, aname
    return np.clip(regs[last_c], 0, 1), np.clip(regs[last_a], 0, 1)


def alpha_pass(mat, a):
    comp0, ref0, op, comp1, ref1 = mat['alphacomp']
    def cmp(c, r):
        r = r / 255
        return [np.zeros_like(a, bool), a < r, a == r, a <= r, a > r, a != r, a >= r, np.ones_like(a, bool)][c]
    p0, p1 = cmp(comp0, ref0), cmp(comp1, ref1)
    return [p0 & p1, p0 | p1, p0 ^ p1, ~(p0 ^ p1)][op]


def bake(groups=None, out='bake/observatory-full.npz', skip=lambda g: False):
    groups = A.load_all() if groups is None else groups
    outP, outC, names = [], [], []
    for g in groups:
        if skip(g): continue
        g['umat'] = unlocked(g['part'], g['name'], g['mat']); mat = g['umat']; nt = len(g['P']) // 3
        # textures referenced by the material (index into the model's texture list)
        arc = g['part']; texs = {}
        m = A._cache[arc]
        model_tex = getattr(bake, '_tex', {})
        files = A.S.rarc((A.OBJ / (arc + '.arc')).read_bytes())
        if arc not in model_tex:
            raw = next(v for k, v in files.items() if k.lower().split('/')[-1] in (arc.lower() + '.bdl', arc.lower() + '.bmd'))
            jm = A.j3d.J3D(raw); lst = []
            for t in jm.textures:
                try: lst.append(np.asarray(A.tpldec.decode(jm.d, t['data'], t['w'], t['h'], t['fmt']).convert('RGBA')).astype(np.float32) / 255)
                except Exception: lst.append(None)
            model_tex[arc] = lst; bake._tex = model_tex
        lst = model_tex[arc]
        texs = {i: t for i, t in enumerate(lst)}
        P = g['P'].reshape(nt, 3, 3); Nn = g['N'].reshape(nt, 3, 3); Cc = g['C'].reshape(nt, 3, 4); U = g['U'].reshape(nt, 3, 2)
        k = len(BARY)
        sp = np.einsum('kj,tjd->tkd', BARY, P).reshape(-1, 3)
        sn = np.einsum('kj,tjd->tkd', BARY, Nn).reshape(-1, 3); sn /= np.linalg.norm(sn, axis=1, keepdims=True) + 1e-12
        sc = np.einsum('kj,tjd->tkd', BARY, Cc).reshape(-1, 4); su = np.einsum('kj,tjd->tkd', BARY, U).reshape(-1, 2)
        col, al = shade(g, texs, su, sn, sp, sc)
        keep = alpha_pass(mat, al).reshape(nt, k).mean(1) >= 0.5
        if mat['blend'][0] == 1: keep &= al.reshape(nt, k).mean(1) >= 0.35       # mostly transparent glass/glow
        col = col.reshape(nt, k, 3)
        corner = np.einsum('kj,tkd->tjd', BARY, col) / BARY.sum(0)[None, :, None]
        outP.append(P[keep]); outC.append(corner[keep]); names += [g['name']] * int(keep.sum())
    P = np.concatenate(outP); C = np.concatenate(outC)
    (HERE / 'bake').mkdir(exist_ok=True)
    np.savez_compressed(HERE / out, P=P.astype(np.float32), C=C.astype(np.float32), names=np.array(names))
    print('baked triangles', len(P))


if __name__ == '__main__':
    bake()

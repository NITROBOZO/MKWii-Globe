"""Minimal J3D (BMD/BDL) reader: vertex arrays (VTX1), shapes/display lists (SHP1), textures (TEX1),
joint/draw tables, and MAT3 material essentials. Enough to render static single-joint models.
"""
import struct
from pathlib import Path
import numpy as np

be = lambda f, d, o: struct.unpack_from('>' + f, d, o)
ATTR = {0: 'pnmtx', 9: 'pos', 10: 'nrm', 11: 'clr0', 12: 'clr1', **{13 + i: f'tex{i}' for i in range(8)}}
VTX_SLOT = {9: 0, 10: 1, 25: 2, 11: 3, 12: 4, **{13 + i: 5 + i for i in range(8)}}   # VTX1 offset slots


class J3D:
    def __init__(self, d):
        assert d[:4] == b'J3D2', d[:8]
        self.d = d; self.sec = {}
        o = 0x20
        while o < len(d):
            tag = d[o:o + 4].decode(); size = be('I', d, o + 4)[0]
            if size == 0: break
            self.sec[tag] = o; o += size
        self._vtx(); self._shp(); self._tex()

    # ---- VTX1 ----
    def _vtx(self):
        d = self.d; o = self.sec['VTX1']; fmt_off = be('I', d, o + 8)[0]
        offs = be('13I', d, o + 0xC)
        self.fmt = {}; p = o + fmt_off
        while True:
            attr, cnt, typ, frac = be('IIIB', d, p); p += 16
            if attr == 0xFF: break
            self.fmt[attr] = (cnt, typ, frac)
        size = be('I', d, o + 4)[0]
        present = sorted((offs[VTX_SLOT[a]], a) for a in self.fmt if offs[VTX_SLOT[a]])
        bounds = [x for x, _ in present] + [size]
        self.arrays = {}
        for i, (off, attr) in enumerate(present):
            cnt, typ, frac = self.fmt[attr]; raw = d[o + off:o + bounds[i + 1]]
            if attr in (11, 12):                       # colours
                assert typ == 5, ('colour format', typ)   # RGBA8
                a = np.frombuffer(raw[:len(raw) // 4 * 4], np.uint8).reshape(-1, 4).astype(np.float64) / 255
            else:
                n = {9: 2 + cnt, 10: 3}.get(attr, 1 + cnt) if attr != 10 else 3
                code, w = {0: ('B', 1), 1: ('b', 1), 2: ('H', 2), 3: ('h', 2), 4: ('f', 4)}[typ]
                v = np.frombuffer(raw[:len(raw) // (w * n) * w * n], '>' + code if w > 1 else code).astype(np.float64)
                a = v.reshape(-1, n)
                if typ != 4: a /= float(1 << frac)
            self.arrays[ATTR[attr]] = a

    # ---- SHP1 ----
    def _shp(self):
        d = self.d; o = self.sec['SHP1']
        count = be('H', d, o + 8)[0]
        init, remap, _names, attr_off, mtx_tbl, prim_off, mtx_data, pkt_loc = be('8I', d, o + 0xC)
        self.shapes = []
        for s in range(count):
            si = o + init + 0x28 * be('H', d, o + remap + 2 * s)[0]
            mtype, npkt, a_off, first_mtx, first_pkt = be('BxHHHH', d, si)
            attrs = []; p = o + attr_off + a_off
            while True:
                at, ty = be('II', d, p); p += 8
                if at == 0xFF: break
                attrs.append((ATTR.get(at, at), ty))
            tris = []
            for k in range(npkt):
                size, off = be('II', d, o + pkt_loc + 8 * (first_pkt + k))
                p = o + prim_off + off; end = p + size
                while p < end:
                    cmd = d[p]
                    if cmd == 0: p += 1; continue
                    prim = cmd & 0xF8; n = be('H', d, p + 1)[0]; p += 3
                    verts = []
                    for _ in range(n):
                        v = {'pkt': k}
                        for nm, ty in attrs:
                            if ty == 1: v[nm] = d[p]; p += 1            # direct (only pnmtx expected)
                            elif ty == 2: v[nm] = d[p]; p += 1
                            elif ty == 3: v[nm] = be('H', d, p)[0]; p += 2
                        verts.append(v)
                    if prim == 0x90: tris += [verts[i:i + 3] for i in range(0, n - 2, 3)]
                    elif prim == 0x98: tris += [(verts[i], verts[i + 1], verts[i + 2]) if i % 2 == 0 else (verts[i + 1], verts[i], verts[i + 2]) for i in range(n - 2)]
                    elif prim == 0xA0: tris += [(verts[0], verts[i], verts[i + 1]) for i in range(1, n - 1)]
                    else: raise ValueError(f'primitive {cmd:#x}')
            self.shapes.append({'mtype': mtype, 'attrs': attrs, 'tris': tris})

    # ---- TEX1 ----
    def _tex(self):
        d = self.d; o = self.sec['TEX1']
        count = be('H', d, o + 8)[0]; hdr, names = be('II', d, o + 0xC)
        nn = o + names; n_cnt = be('H', d, nn)[0]
        self.tex_names = [d[nn + be('H', d, nn + 4 + 4 * i + 2)[0]:].split(b'\0')[0].decode() for i in range(n_cnt)]
        self.textures = []
        for i in range(count):
            h = o + hdr + 0x20 * i
            fmt, alpha, w, hgt, ws, wt = be('BBHHBB', d, h)
            mips = d[h + 0x18]; data_off = be('I', d, h + 0x1C)[0]
            self.textures.append({'name': self.tex_names[i] if i < len(self.tex_names) else f'tex{i}', 'fmt': fmt,
                                  'w': w, 'h': hgt, 'wrap': (ws, wt), 'mips': mips, 'hdr': h, 'data': h + data_off})

    def write_bti(self, i, path):
        """Standalone .bti (header + image data, data offset rebased to 0x20)."""
        t = self.textures[i]; d = self.d
        end = len(d)
        for u in self.textures:
            if u['data'] > t['data']: end = min(end, u['data'])
        end = min(end, self.sec['TEX1'] + be('I', d, self.sec['TEX1'] + 4)[0])
        h = bytearray(d[t['hdr']:t['hdr'] + 0x20]); struct.pack_into('>I', h, 0x1C, 0x20)
        Path(path).write_bytes(bytes(h) + d[t['data']:end])

    def triangles(self):
        """All shapes -> list of (shape index, (n,3) dicts)."""
        return [(i, s['tris']) for i, s in enumerate(self.shapes)]


# ---- INF1 hierarchy + MAT3 materials ----
CIN = ['CPREV', 'APREV', 'C0', 'A0', 'C1', 'A1', 'C2', 'A2', 'TEXC', 'TEXA', 'RASC', 'RASA', 'ONE', 'HALF', 'KONST', 'ZERO']
AIN = ['APREV', 'A0', 'A1', 'A2', 'TEXA', 'RASA', 'KONST', 'ZERO']


def hierarchy(m):
    d = m.d; o = m.sec['INF1']; p = o + be('I', d, o + 0x14)[0]; out = []; mat = None
    while True:
        t, i = be('HH', d, p); p += 4
        if t == 0: break
        if t == 0x11: mat = i
        if t == 0x12: out.append((i, mat))
    return out                                        # [(shape, material)]


def materials(m):
    d = m.d; o = m.sec['MAT3']; count = be('H', d, o + 8)[0]
    off = be('30I', d, o + 0xC)
    tbl = lambda k: o + off[k]
    names_at = tbl(2); n_cnt = be('H', d, names_at)[0]
    names = [d[names_at + be('H', d, names_at + 4 + 4 * i + 2)[0]:].split(b'\0')[0].decode() for i in range(n_cnt)]
    remap = [be('H', d, tbl(1) + 2 * i)[0] for i in range(count)]
    out = []
    for mi in range(count):
        e = tbl(0) + 0x14C * remap[mi]
        u8 = lambda x: d[e + x]; u16s = lambda x, n: be(f'{n}H', d, e + x)
        ntev = d[tbl(19) + u8(4)]; ntg = d[tbl(10) + u8(3)]
        mat = {'name': names[mi], 'flag': u8(0), 'stages': [], 'texgens': [], 'tex': [], 'kcolor': [], 'tevcolor': [], 'matcolor': [], 'chan': []}
        for k in range(ntg):
            gi = u16s(0x28, 8)[k]; mat['texgens'].append(tuple(d[tbl(11) + 4 * gi:tbl(11) + 4 * gi + 3]))
        mat['texmtx'] = []
        for k in range(10):
            ti = u16s(0x48, 10)[k]
            if ti != 0xFFFF:
                t = tbl(13) + 0x64 * ti
                mat['texmtx'].append({'proj': d[t], 'mode': d[t + 1], 'center': be('3f', d, t + 4), 'scale': be('2f', d, t + 0x10),
                                      'rot': be('h', d, t + 0x18)[0], 'trans': be('2f', d, t + 0x1C), 'effect': be('16f', d, t + 0x24)})
        for k in range(8):
            ti = u16s(0x84, 8)[k]
            if ti != 0xFFFF: mat['tex'].append(be('H', d, tbl(15) + 2 * ti)[0])
        for k in range(4):
            ki = u16s(0x94, 4)[k]
            mat['kcolor'].append(tuple(d[tbl(18) + 4 * ki:tbl(18) + 4 * ki + 4]) if ki != 0xFFFF else None)
            ci = u16s(0xDC, 4)[k]
            mat['tevcolor'].append(be('4h', d, tbl(17) + 8 * ci) if ci != 0xFFFF else None)
        for k in range(2):
            ci = u16s(0x08, 2)[k]
            mat['matcolor'].append(tuple(d[tbl(5) + 4 * ci:tbl(5) + 4 * ci + 4]) if ci != 0xFFFF else None)
        for k in range(4):
            ci = u16s(0x0C, 4)[k]
            mat['chan'].append(tuple(d[tbl(7) + 8 * ci:tbl(7) + 8 * ci + 6]) if ci != 0xFFFF else None)
        mat['nchan'] = d[tbl(6) + u8(2)]
        ksel = d[e + 0x9C:e + 0xAC]; kasel = d[e + 0xAC:e + 0xBC]
        for k in range(ntev):
            oi = u16s(0xBC, 16)[k]; order = tuple(d[tbl(16) + 4 * oi:tbl(16) + 4 * oi + 3])
            si = u16s(0xE4, 16)[k]; s = tbl(20) + 0x14 * si; v = d[s:s + 0x14]
            mat['stages'].append({'order': order, 'kcsel': ksel[k], 'kasel': kasel[k],
                                  'color': ([CIN[x] for x in v[1:5]], v[5], v[6], v[7], v[8], v[9]),
                                  'alpha': ([AIN[x] for x in v[10:14]], v[14], v[15], v[16], v[17], v[18])})
        bi = be('H', d, e + 0x148)[0]; mat['blend'] = tuple(d[tbl(25) + 4 * bi:tbl(25) + 4 * bi + 4])
        zi = d[e + 6]; mat['zmode'] = tuple(d[tbl(26) + 4 * zi:tbl(26) + 4 * zi + 3])
        ai = be('H', d, e + 0x146)[0]; mat['alphacomp'] = tuple(d[tbl(24) + 8 * ai:tbl(24) + 8 * ai + 5])
        ci = d[e + 1]; mat['cull'] = be('I', d, tbl(4) + 4 * ci)[0]
        ind = tbl(3) + 0x138 * mi
        mat['ind'] = {'enabled': d[ind], 'nstages': d[ind + 1],
                      'order': [tuple(d[ind + 4 + 4 * k:ind + 6 + 4 * k]) for k in range(4)],
                      'mtx': [be('6f', d, ind + 0x14 + 0x1C * k) + (be('b', d, ind + 0x14 + 0x1C * k + 0x18)[0],) for k in range(3)],
                      'scale': [tuple(d[ind + 0x68 + 4 * k:ind + 0x6A + 4 * k]) for k in range(4)],
                      'stages': [tuple(d[ind + 0x78 + 0xC * k:ind + 0x84 + 0xC * k]) for k in range(16)]}
        out.append(mat)
    return out


# ---- skeleton (INF1/JNT1/DRW1/EVP1) and posed vertex positions ----
def _rot(rx, ry, rz):
    cx, sx, cy, sy, cz, sz = np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry), np.cos(rz), np.sin(rz)
    X = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]]); Y = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Z = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Z @ Y @ X


def joints(m):
    d = m.d; o = m.sec['JNT1']; n = be('H', d, o + 8)[0]; ent, remap = be('II', d, o + 0xC)
    local = []
    for i in range(n):
        e = o + ent + 0x40 * be('H', d, o + remap + 2 * i)[0]
        s = be('3f', d, e + 4); r = np.array(be('3h', d, e + 0x10)) * np.pi / 0x8000; t = be('3f', d, e + 0x18)
        M = np.eye(4); M[:3, :3] = _rot(*r) * np.array(s); M[:3, 3] = t; local.append(M)
    # parents from INF1 (0x10 = joint, 0x01 = down, 0x02 = up)
    p = m.sec['INF1'] + be('I', d, m.sec['INF1'] + 0x14)[0]; stack = [-1]; last = -1; parent = [-1] * n
    while True:
        t, i = be('HH', d, p); p += 4
        if t == 0: break
        if t == 1: stack.append(last)
        elif t == 2: stack.pop()
        elif t == 0x10: parent[i] = stack[-1]; last = i
    world = [None] * n
    def w(i):
        if world[i] is None: world[i] = local[i] if parent[i] < 0 else w(parent[i]) @ local[i]
        return world[i]
    return [w(i) for i in range(n)], parent


def draw_matrices(m, W):
    """DRW1 entry -> 4x4 matrix (rigid: joint world; weighted: sum w * world * invbind)."""
    d = m.d; o = m.sec['DRW1']; n = be('H', d, o + 8)[0]; wo, io = be('II', d, o + 0xC)
    e = m.sec.get('EVP1'); env = []
    if e is not None:
        ne = be('H', d, e + 8)[0]; co, ixo, wto, ibo = be('4I', d, e + 0xC); k = 0
        cnts = [d[e + co + i] for i in range(ne)]
        for c in cnts:
            mats = []
            for j in range(c):
                ji = be('H', d, e + ixo + 2 * (k + j))[0]; wt = be('f', d, e + wto + 4 * (k + j))[0]
                ib = np.eye(4); ib[:3] = np.array(be('12f', d, e + ibo + 48 * ji)).reshape(3, 4)
                mats.append(wt * (W[ji] @ ib))
            env.append(sum(mats)); k += c
    out = []
    for i in range(n):
        weighted = d[o + wo + i]; idx = be('H', d, o + io + 2 * i)[0]
        out.append(env[idx] if weighted else W[idx])
    return out


def shape_vertex_matrices(m):
    """Re-parse SHP1 packets tracking per-packet matrix tables -> per shape, list of per-triangle-vertex DRW1 index."""
    d = m.d; o = m.sec['SHP1']; count = be('H', d, o + 8)[0]
    init, remap, _n, attr_off, mtx_tbl, prim_off, mtx_data, pkt_loc = be('8I', d, o + 0xC)
    res = []
    for s in range(count):
        si = o + init + 0x28 * be('H', d, o + remap + 2 * s)[0]
        mtype, npkt, a_off, first_mtx, first_pkt = be('BxHHHH', d, si)
        cur = [0] * 10; per_vertex = []
        for k in range(npkt):
            unk, cnt, first = be('HHI', d, o + mtx_data + 8 * (first_mtx + k))
            for j in range(cnt):
                v = be('H', d, o + mtx_tbl + 2 * (first + j))[0]
                if v != 0xFFFF: cur[j] = v
            per_vertex.append(list(cur))
        res.append(per_vertex)
    return res

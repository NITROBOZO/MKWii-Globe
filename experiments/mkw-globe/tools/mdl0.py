"""Minimal MDL0 (v8) reader: sections, materials/shaders (raw GX display lists), geometry.

Built for the Mario Kart Wii globe model; asserts on anything unexpected.
"""
import struct

be = lambda fmt, d, o: struct.unpack_from('>' + fmt, d, o)
SECTIONS_V8 = ['links', 'bones', 'vertices', 'normals', 'colors', 'uvs', 'materials', 'shaders', 'objects', 'texlinks', 'pallinks']
SECTIONS_V11 = ['links', 'bones', 'vertices', 'normals', 'colors', 'uvs', 'furvec', 'furpos', 'materials', 'shaders', 'objects', 'texlinks', 'pallinks']


def cstr(d, o):
    return d[o:d.index(b'\0', o)].decode('latin-1')


def name_at(d, o):
    """BRRES-style name pointer: length-prefixed string; the pointer addresses the characters."""
    return cstr(d, o)


def index_group(d, off):
    """Returns [(name, data_offset_absolute)] for a BRRES index group at off."""
    size, count = be('II', d, off)
    out = []
    for i in range(1, count + 1):
        e = off + 8 + 16 * i
        _id, _flag, _l, _r, noff, doff = be('HHHHii', d, e)
        out.append((name_at(d, off + noff), off + doff))
    return out


class MDL0:
    def __init__(self, d):
        assert d[:4] == b'MDL0'
        self.d = d
        self.size, self.version = be('II', d, 4)
        assert self.version in (8, 11), self.version
        names = SECTIONS_V8 if self.version == 8 else SECTIONS_V11
        offs = be(f'{len(names)}i', d, 0x10)
        self.sections = {n: (index_group(d, o) if o else []) for n, o in zip(names, offs)}

    def summary(self):
        return {k: [n for n, _ in v] for k, v in self.sections.items()}


if __name__ == '__main__':
    import sys, json
    m = MDL0(open(sys.argv[1], 'rb').read())
    print(json.dumps(m.summary(), indent=1))


# ---------------------------------------------------------------- GX display-list decoding
TEV_C = ['CPREV', 'APREV', 'C0', 'A0', 'C1', 'A1', 'C2', 'A2', 'TEXC', 'TEXA', 'RASC', 'RASA', 'ONE', 'HALF', 'KONST', 'ZERO']
TEV_A = ['APREV', 'A0', 'A1', 'A2', 'TEXA', 'RASA', 'KONST', 'ZERO']
BIAS = ['0', '+0.5', '-0.5', 'compare']
SCALE = ['x1', 'x2', 'x4', '/2']
DEST = ['PREV', 'R0', 'R1', 'R2']


def gx_stream(d, o, end):
    """Yield ('BP', reg, value) / ('XF', addr, [values]) from a GX display list."""
    while o < end:
        c = d[o]
        if c == 0x00:
            o += 1; continue
        if c == 0x61:
            yield ('BP', d[o + 1], int.from_bytes(d[o + 2:o + 5], 'big')); o += 5; continue
        if c == 0x10:
            n, addr = be('HH', d, o + 1); vals = list(be(f'{n + 1}I', d, o + 5))
            yield ('XF', addr, vals); o += 5 + 4 * (n + 1); continue
        break


def tev_color(v):
    return (f"d={TEV_C[v & 15]} c={TEV_C[v >> 4 & 15]} b={TEV_C[v >> 8 & 15]} a={TEV_C[v >> 12 & 15]} "
            f"bias={BIAS[v >> 16 & 3]} {'SUB' if v >> 18 & 1 else 'ADD'} clamp={v >> 19 & 1} scale={SCALE[v >> 20 & 3]} -> {DEST[v >> 22 & 3]}")


def tev_alpha(v):
    return (f"d={TEV_A[v >> 4 & 7]} c={TEV_A[v >> 7 & 7]} b={TEV_A[v >> 10 & 7]} a={TEV_A[v >> 13 & 7]} "
            f"bias={BIAS[v >> 16 & 3]} {'SUB' if v >> 18 & 1 else 'ADD'} clamp={v >> 19 & 1} scale={SCALE[v >> 20 & 3]} -> {DEST[v >> 22 & 3]} "
            f"rswap={v & 3} tswap={v >> 2 & 3}")


def decode_bp(reg, v):
    if 0xC0 <= reg <= 0xDF:
        stage = (reg - 0xC0) // 2
        return f'TEV{stage} {"COLOR" if reg % 2 == 0 else "ALPHA"}: ' + (tev_color(v) if reg % 2 == 0 else tev_alpha(v))
    if 0x28 <= reg <= 0x2F:
        s = (reg - 0x28) * 2
        chans = ['COLOR0', 'COLOR1', '?', '?', '?', 'ALPHA_BUMP', 'ALPHA_BUMP_N', 'ZERO']
        def half(h):
            return f"map={h & 7} coord={h >> 3 & 7} enable={h >> 6 & 1} chan={chans[h >> 7 & 7]}"
        return f'TREF stages {s},{s + 1}: [{half(v & 0xFFF)}] [{half(v >> 12 & 0xFFF)}]'
    if 0xF6 <= reg <= 0xFD:
        s = (reg - 0xF6) * 2
        return f'KSEL stages {s},{s + 1}: swap={v & 15:#x} kc0={v >> 4 & 31} ka0={v >> 9 & 31} kc1={v >> 14 & 31} ka1={v >> 19 & 31}'
    if 0x10 <= reg <= 0x1F:
        return (f'IND_CMD stage {reg - 0x10}: indstage={v & 3} fmt={v >> 2 & 3} bias={v >> 4 & 7} alpha={v >> 7 & 3} '
                f'mtx={v >> 9 & 15} wrapS={v >> 13 & 7} wrapT={v >> 16 & 7} utclod={v >> 19 & 1} addprev={v >> 20 & 1}')
    if 0xE0 <= reg <= 0xE7:
        r = (reg - 0xE0) // 2
        kind = 'KONST' if v >> 23 & 1 else 'REG'
        lo = v & 0x7FF; hi = v >> 12 & 0x7FF
        return f'TEV {kind}{r} {"RA" if reg % 2 == 0 else "BG"}: {lo},{hi}'
    names = {0xF3: 'ALPHA_COMPARE', 0x40: 'ZMODE', 0x41: 'BLEND/CMODE0', 0x42: 'CMODE1 (const alpha)', 0x27: 'IREF',
             0x25: 'IND_SCALE0', 0x26: 'IND_SCALE1', 0xFE: 'MASK'}
    if 0x06 <= reg <= 0x0E:
        return f'IND_MTX reg {reg:#x}: {v:#08x}'
    return f'{names.get(reg, "BP")} reg {reg:#04x} = {v:#08x}'


TG_PROJ = ['ST (2x4)', 'STQ (3x4)']
TG_SRC = ['POS', 'NRM', 'COLORS', 'BINRM', 'TANGENT', 'TEX0', 'TEX1', 'TEX2', 'TEX3', 'TEX4', 'TEX5', 'TEX6', 'TEX7']
TG_TYPE = ['REGULAR', 'EMBOSS (bump)', 'COLOR0 strgb', 'COLOR1 strgb']


def decode_xf(addr, vals):
    out = []
    for k, v in enumerate(vals):
        a = addr + k
        if 0x1040 <= a <= 0x1047:
            out.append(f'TEXGEN{a - 0x1040}: proj={TG_PROJ[v >> 1 & 1]} inform={"ABC1" if v >> 2 & 1 else "AB11"} '
                       f'type={TG_TYPE[v >> 4 & 7]} src={TG_SRC[v >> 7 & 31] if (v >> 7 & 31) < 13 else v >> 7 & 31} '
                       f'emboss_src={v >> 12 & 7} emboss_light={v >> 15 & 7}')
        elif 0x1050 <= a <= 0x1057:
            out.append(f'POSTTEX{a - 0x1050}: mtx={v & 63} normalize={v >> 8 & 1}')
        elif a == 0x103F:
            out.append(f'NUM_TEXGENS = {v}')
        elif 0x100E <= a <= 0x1011:
            names = {0x100E: 'COLOR0 CTRL', 0x100F: 'COLOR1 CTRL', 0x1010: 'ALPHA0 CTRL', 0x1011: 'ALPHA1 CTRL'}
            out.append(f'{names[a]}: matsrc={"VTX" if v & 1 else "REG"} light={v >> 1 & 1} lights={(v >> 2 & 15) | (v >> 11 & 15) << 4:08b} '
                       f'ambsrc={"VTX" if v >> 6 & 1 else "REG"} diffuse={["NONE", "SIGN", "CLAMP"][v >> 7 & 3]} attn={v >> 9 & 3}')
        else:
            out.append(f'XF {a:#06x} = {v:#010x}')
    return out


def find_dls(d, start, end):
    """Every GX display list inside [start, end): runs of BP/XF commands of length >= 2."""
    runs, o = [], start
    while o < end - 5:
        if d[o] in (0x61, 0x10):
            cmds = []; p = o
            for cmd in gx_stream(d, o, end):
                cmds.append(cmd)
            if len(cmds) >= 2:
                # recompute where the stream stopped
                q = o
                for kind, a, b in cmds:
                    q += 5 if kind == 'BP' else 5 + 4 * len(b)
                    while q < end and d[q] == 0: q += 1
                runs.append((o, cmds)); o = q; continue
        o += 1
    return runs


def describe_material(m, name):
    d = m.d
    off = dict(m.sections['materials'])[name]
    size = be('I', d, off)[0]
    hdr = be('IiiiIBBBBI', d, off)
    lines = [f'MATERIAL {name}: size={size} flags={hdr[4]:#x} texgens={hdr[5]} lightchans={hdr[6]} stages={hdr[7]} indstages={hdr[8]} cull={hdr[9]}']
    nlayers, layeroff = be('Ii', d, off + 0x2C)
    for i in range(nlayers):
        lo = off + layeroff + 0x34 * i
        noff = be('i', d, lo)[0]
        texmap, tlut, wraps, wrapt, minf, magf = be('IIIIII', d, lo + 0x10)
        lines.append(f'  layer {i}: {name_at(d, lo + noff)} map={texmap} wrap={wraps},{wrapt} filter={minf},{magf}')
    for o, cmds in find_dls(d, off, off + size):
        for kind, a, b in cmds:
            if kind == 'BP':
                lines.append('  ' + decode_bp(a, b))
            else:
                lines += ['  ' + x for x in decode_xf(a, b)]
    return lines


def describe_shader(m, name):
    d = m.d
    off = dict(m.sections['shaders'])[name]
    size = be('I', d, off)[0]
    lines = [f'SHADER {name}: size={size} stages={d[off + 0xC]}']
    for o, cmds in find_dls(d, off, off + size):
        for kind, a, b in cmds:
            if kind == 'BP':
                lines.append('  ' + decode_bp(a, b))
    return lines


# ---------------------------------------------------------------- geometry
import numpy as np
FMT = {0: ('B', 1), 1: ('b', 1), 2: ('H', 2), 3: ('h', 2), 4: ('f', 4)}


def array_group(m, section, idx, comps_by_type):
    """Decode VTX0/NRM0/TEX0 array number idx -> float32 (count, ncomp)."""
    d = m.d; name, o = m.sections[section][idx]
    size, _m, data_off, _n, index, ctype, fmt = be('IiiiIII', d, o)
    divisor, stride, count = d[o + 0x1C], d[o + 0x1D], be('H', d, o + 0x1E)[0]
    ncomp = comps_by_type[ctype]; code, w = FMT[fmt]
    raw = np.frombuffer(d[o + data_off:o + data_off + stride * count], dtype='>' + code if w > 1 else code)
    a = raw.reshape(count, stride // w)[:, :ncomp].astype(np.float32)
    if fmt != 4:
        a /= float(1 << divisor)
    return name, a


def objects(m):
    """[(object name, index, pos idx, nrm idx, uv idx, triangles (n,3,3) of (pos,nrm,uv) indices)]"""
    d = m.d; out = []
    for name, o in m.sections['objects']:
        vlo, vhi = be('II', d, o + 0x0C)
        psize, _buf, poff = be('IIi', d, o + 0x24)
        index = be('I', d, o + 0x3C)[0]
        vgrp, ngrp, c0, c1 = be('hhhh', d, o + 0x48)
        uv0 = be('h', d, o + 0x50)[0]
        attrs = []                                    # (attribute, size in bytes) in GX order
        if vlo & 1: attrs.append(('pnmtx', 1))
        for t in range(8):
            if vlo >> (1 + t) & 1: attrs.append((f'tex{t}mtx', 1))
        for nm, sh in (('pos', 9), ('nrm', 11), ('clr0', 13), ('clr1', 15)):
            mode = vlo >> sh & 3
            if mode: attrs.append((nm, {1: 0, 2: 1, 3: 2}[mode]))
        for t in range(8):
            mode = vhi >> (2 * t) & 3
            if mode: attrs.append((f'tex{t}', {1: 0, 2: 1, 3: 2}[mode]))
        assert all(s > 0 for _, s in attrs), ('direct attributes not supported', attrs)
        p = o + 0x24 + poff; end = p + psize; tris = []          # offset is relative to the {size, buf, off} struct
        while p < end:
            cmd = d[p]
            if cmd == 0: p += 1; continue
            prim = cmd & 0xF8; n = be('H', d, p + 1)[0]; p += 3
            verts = []
            for _ in range(n):
                v = {}
                for nm, s in attrs:
                    v[nm] = d[p] if s == 1 else be('H', d, p)[0]; p += s
                verts.append((v.get('pos'), v.get('nrm', 0), v.get('tex0', 0)))
            if prim == 0x90:
                tris += [verts[i:i + 3] for i in range(0, n, 3)]
            elif prim == 0x98:
                tris += [(verts[i], verts[i + 1], verts[i + 2]) if i % 2 == 0 else (verts[i + 1], verts[i], verts[i + 2]) for i in range(n - 2)]
            elif prim == 0xA0:
                tris += [(verts[0], verts[i], verts[i + 1]) for i in range(1, n - 1)]
            else:
                raise ValueError(f'primitive {cmd:#x}')
        out.append((name, index, vgrp, ngrp, uv0, np.array(tris, np.int32)))
    return out


def draw_list(m, which='DrawOpa'):
    """[(material index, object index, bone index)] from the DrawOpa/DrawXlu byte code."""
    d = m.d; o = dict(m.sections['links'])[which]; out = []
    while d[o] == 0x04:
        mat, obj, bone = be('HHH', d, o + 1); out.append((mat, obj, bone)); o += 8
    return out

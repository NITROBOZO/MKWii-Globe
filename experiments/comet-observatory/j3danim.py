"""J3D animation readers for the planet pool: BCK (ANK1 joints), BTK (TTK1 texture SRT), BRK (TRK1 colours),
BVA (VAF1 shape visibility). Each returns functions of the frame number, evaluated with J3D's Hermite keys.
Track = (count, index, tangent mode): count 1 = constant, else keys of [time, value, tangent(s)] (3 or 4 floats)."""
import struct
import numpy as np


def be(f, d, o): return struct.unpack_from('>' + f, d, o)


def names(d, off):
    n = be('H', d, off)[0]; out = []
    for i in range(n):
        so = be('H', d, off + 6 + 4 * i)[0]
        e = d.index(b'\0', off + so); out.append(d[off + so:e].decode('shift_jis', 'replace'))
    return out


def track(table, count, index, tangent, scale=1.0):
    """-> f(frame)."""
    if count == 0: return lambda f: None
    if count == 1:
        v = table[index] * scale; return lambda f: v
    st = 4 if tangent == 1 else 3
    k = np.array([table[index + i * st:index + i * st + st] for i in range(count)], float)
    if st == 3: k = np.c_[k, k[:, 2]]                       # in = out tangent
    k[:, 1:] *= scale
    def f(x):
        if x <= k[0, 0]: return k[0, 1]
        if x >= k[-1, 0]: return k[-1, 1]
        i = int(np.searchsorted(k[:, 0], x, 'right')) - 1
        t0, p0, _, s0 = k[i]; t1, p1, s1, _ = k[i + 1]
        L = t1 - t0
        if L <= 0: return p1
        t = (x - t0) / L; t2, t3 = t * t, t * t * t
        return (2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * s0 * L + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * s1 * L
    return f


def srt_tracks(d, e, tabs, rscale):
    """9 tracks at e (x: scale rot trans, y: ..., z: ...) -> [(s, r, t) for x, y, z]."""
    out = []
    for ax in range(3):
        s = track(tabs[0], *be('3H', d, e + ax * 18))
        r = track(tabs[1], *be('3H', d, e + ax * 18 + 6), scale=rscale)
        t = track(tabs[2], *be('3H', d, e + ax * 18 + 12))
        out.append((s, r, t))
    return out


def tables(d, s, offs, counts):
    return (list(be(f'{counts[0]}f', d, s + offs[0])), list(be(f'{counts[1]}h', d, s + offs[1])),
            list(be(f'{counts[2]}f', d, s + offs[2])))


def bck(data):
    """-> dict(duration, loop, local(frame) -> list of 4x4 joint local matrices)."""
    s = 0x20; assert data[s:s + 4] == b'ANK1'
    loop, dec = data[s + 8], data[s + 9]
    dur, nj, ns, nr, nt = be('5H', data, s + 0xA)
    janim, so, ro, to = be('4I', data, s + 0x14)
    tabs = tables(data, s, (so, ro, to), (ns, nr, nt))
    rscale = (2 ** dec) / 0x7FFF * np.pi
    J = [srt_tracks(data, s + janim + 0x36 * j, tabs, rscale) for j in range(nj)]
    def local(f):
        out = []
        for (sx, rx, tx), (sy, ry, ty), (sz, rz, tz) in J:
            a, b_, c = rx(f), ry(f), rz(f)
            ca, sa, cb, sb, cc, sc = np.cos(a), np.sin(a), np.cos(b_), np.sin(b_), np.cos(c), np.sin(c)
            X = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]]); Y = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
            Z = np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]])
            M = np.eye(4); M[:3, :3] = Z @ Y @ X @ np.diag([sx(f), sy(f), sz(f)]); M[:3, 3] = [tx(f), ty(f), tz(f)]
            out.append(M)
        return out
    return dict(duration=dur, loop=loop, joints=nj, local=local)


def btk(data):
    """-> dict(duration, loop, entries=[(material name, texmtx index, center, f(frame) -> (sS, sT, rot, tS, tT))])."""
    s = 0x20; assert data[s:s + 4] == b'TTK1'
    loop, dec = data[s + 8], data[s + 9]
    dur, cnt, ns, nr, nt = be('5H', data, s + 0xA)
    an, remap, nameo, idxo, ceno, so, ro, to = be('8I', data, s + 0x14)
    tabs = tables(data, s, (so, ro, to), (ns, nr, nt))
    rscale = (2 ** dec) / 0x7FFF * np.pi
    nm = names(data, s + nameo); out = []
    for i in range(cnt // 3):
        (sS, rS, tS), (sT, rT, tT), (sQ, rQ, tQ) = srt_tracks(data, s + an + 0x36 * i, tabs, rscale)
        idx = data[s + idxo + i]; cen = be('3f', data, s + ceno + 12 * i)
        out.append((nm[i], idx, cen, lambda f, a=(sS, sT, rQ, tS, tT): tuple(x(f) for x in a)))
    return dict(duration=dur, loop=loop, entries=out)


def brk(data):
    """-> dict(duration, loop, reg/konst = [(material name, colour id, f(frame) -> [r,g,b,a] or None per channel)])."""
    s = 0x20; assert data[s:s + 4] == b'TRK1'
    loop = data[s + 8]; dur = be('H', data, s + 0xA)[0]
    nreg, nk = be('HH', data, s + 0xC)
    cnt = be('8H', data, s + 0x10)
    o = be('16I', data, s + 0x20)
    reg_tab, k_tab, _, _, reg_names, k_names = o[:6]; voffs = o[6:14]
    vals = [list(be(f'{c}h', data, s + voffs[i])) for i, c in enumerate(cnt)]
    out = dict(duration=dur, loop=loop)
    for kind, n, tab, nmo, base in (('reg', nreg, reg_tab, reg_names, 0), ('konst', nk, k_tab, k_names, 4)):
        nm = names(data, s + nmo) if n else []; res = []
        for i in range(n):
            e = s + tab + 28 * i
            tr = [track(vals[base + c], *be('3H', data, e + 6 * c)) for c in range(4)]
            res.append((nm[i], data[e + 24], lambda f, tr=tr: [t(f) for t in tr]))
        out[kind] = res
    return out


def bva(data):
    """-> dict(duration, loop, shapes = {shape index: f(frame) -> visible})."""
    s = 0x20; assert data[s:s + 4] == b'VAF1'
    loop = data[s + 8]; dur, nsh = be('2H', data, s + 0xA)
    sht, vis = be('2I', data, s + 0x10)
    out = {}
    for i in range(nsh):
        c, ix = be('2H', data, s + sht + 4 * i)
        if c == 0: continue
        v = [data[s + vis + ix + k] for k in range(c)]
        if len(set(v)) > 1: out[i] = lambda f, v=v: bool(v[min(int(f), len(v) - 1)])
    return dict(duration=dur, loop=loop, shapes=out)


def frames(anim, samples_max=None):
    """Sample times for one loop: [0, duration] inclusive (mirror loops play forward then back)."""
    d = max(int(anim['duration']), 1); mirror = anim['loop'] in (3, 4)
    total = 2 * d if mirror else d
    n = total if samples_max is None else min(total, samples_max)
    ts = np.linspace(0, total, n + 1)
    return total, [t if t <= d else 2 * d - t for t in ts]


def texmtx_basic(sS, sT, r, tS, tT, cS, cT):
    c, s = np.cos(r), np.sin(r)
    m0, m4, m1, m5 = sS * c, -sS * s, sT * s, sT * c
    return [[m0, m4, 0, tS + cS - (m0 * cS + m4 * cT)], [m1, m5, 0, tT + cT - (m1 * cS + m5 * cT)]]


def texmtx_maya(sS, sT, r, tS, tT):
    c, s = np.cos(r), np.sin(r)
    return [[sS * c, sT * -s, 0, sS * ((-0.5 * c) - (0.5 * s - 0.5) - tS)],
            [sS * s, sT * c, 0, sT * ((-0.5 * c) + (0.5 * s - 0.5) + tT) + 1]]

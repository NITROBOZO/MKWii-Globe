"""J3D BRK (TRK1, TEV register/konst colour animation) reader: final-frame colours per material.

final(data) -> {'reg': {material: {colorId: [r,g,b,a]}}, 'konst': {...}, 'duration': n}
Channels without animation in a table keep None (caller keeps the material's value).
"""
import struct


def _names(d, off):
    n = struct.unpack_from('>H', d, off)[0]; out = []
    for i in range(n):
        _, so = struct.unpack_from('>HH', d, off + 4 + 4 * i)
        e = d.index(b'\0', off + so); out.append(d[off + so:e].decode('shift_jis', 'replace'))
    return out


def _value(vals, count, index, tangent, frame):
    if count == 0: return None
    if count == 1: return vals[index]
    stride = 4 if tangent == 1 else 3
    keys = [vals[index + k * stride: index + k * stride + stride] for k in range(count)]
    keys.sort(key=lambda k: k[0])
    if frame >= keys[-1][0]: return keys[-1][1]
    if frame <= keys[0][0]: return keys[0][1]
    for a, b in zip(keys, keys[1:]):                       # linear between keys (good enough for a still)
        if a[0] <= frame <= b[0]:
            t = (frame - a[0]) / (b[0] - a[0]); return a[1] + (b[1] - a[1]) * t


def final(data, frame=None):
    assert data[:8] == b'J3D1brk1', data[:8]
    s = 0x20
    assert data[s:s + 4] == b'TRK1'
    duration = struct.unpack_from('>H', data, s + 0x0A)[0]
    frame = duration if frame is None else frame
    nreg, nk = struct.unpack_from('>HH', data, s + 0x0C)
    cnt = struct.unpack_from('>8H', data, s + 0x10)
    o = struct.unpack_from('>16I', data, s + 0x20)
    reg_tab, k_tab, _, _, reg_names, k_names = o[:6]
    voffs = o[6:14]
    def table(n, chans): return [list(struct.unpack_from(f'>{c}h', data, s + voffs[chans + i])) for i, c in enumerate(cnt[chans:chans + 4])]
    rv, kv = table(4, 0), table(4, 4)
    out = {'duration': duration}
    for kind, n, tab, names, vals in (('reg', nreg, reg_tab, reg_names, rv), ('konst', nk, k_tab, k_names, kv)):
        nm = _names(data, s + names) if n else []
        res = {}
        for i in range(n):
            e = s + tab + 28 * i
            comp = [struct.unpack_from('>3H', data, e + 6 * c) for c in range(4)]
            cid = data[e + 24]
            col = [_value(vals[c], *comp[c], frame) for c in range(4)]
            res.setdefault(nm[i], {})[cid] = [None if v is None else int(round(v)) for v in col]
        out[kind] = res
    return out


if __name__ == '__main__':
    import sys, json
    print(json.dumps(final(open(sys.argv[1], 'rb').read()), indent=1)[:3000])

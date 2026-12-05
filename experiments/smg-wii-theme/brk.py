"""Minimal J3D BRK (TRK1) reader: TEV register / konst colour animations per material."""
import struct


def _names(d, o):
    n = struct.unpack_from('>H', d, o)[0]
    out = []
    for i in range(n):
        off = struct.unpack_from('>H', d, o + 4 + 4 * i + 2)[0]
        out.append(d[o + off:d.index(b'\0', o + off)].decode())
    return out


def _value(vals, count, index, tangent, frame):
    if count == 1:
        return vals[index]
    step = 4 if tangent else 3
    keys = [vals[index + k * step:index + k * step + 2] for k in range(count)]
    if frame <= keys[0][0]: return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if frame <= t1:
            return v0 + (v1 - v0) * (frame - t0) / max(t1 - t0, 1e-9)
    return keys[-1][1]


def load(d):
    o = 0x20
    assert d[o:o + 4] == b'TRK1'
    duration = struct.unpack_from('>H', d, o + 10)[0]
    nreg, nkon = struct.unpack_from('>HH', d, o + 12)
    counts = struct.unpack_from('>8H', d, o + 16)
    offs = struct.unpack_from('>14I', d, o + 32)
    vals = []
    for i in range(8):
        vals.append(struct.unpack_from(f'>{counts[i]}h', d, o + offs[6 + i]))
    def anims(table, names_off, n, base):
        names = _names(d, o + names_off) if n else []
        out = []
        for i in range(n):
            e = o + table + 28 * i
            ch = [struct.unpack_from('>3H', d, e + 6 * c) for c in range(4)]
            reg = d[e + 24]
            out.append((names[i], reg, ch, base))
        return out
    return duration, anims(offs[0], offs[4], nreg, 0) + anims(offs[1], offs[5], nkon, 4), vals


def colors_at(brk, frame):
    duration, anims, vals = brk
    out = {}
    for name, reg, ch, base in anims:
        rgba = tuple(_value(vals[base + c], *ch[c], frame) for c in range(4))
        out[(name, 'konst' if base else 'reg', reg)] = rgba
    return out

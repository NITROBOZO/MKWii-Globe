import struct


def resize(rgba, w, h, nw, nh, ch=4):
    """Box/bilinear-ish downscale (area average) for RGBA or RGB bytes."""
    out = bytearray(nw * nh * ch)
    for y in range(nh):
        y0, y1 = y * h // nh, max(y * h // nh + 1, (y + 1) * h // nh)
        for x in range(nw):
            x0, x1 = x * w // nw, max(x * w // nw + 1, (x + 1) * w // nw)
            acc = [0] * ch; n = 0
            for yy in range(y0, y1):
                row = (yy * w) * ch
                for xx in range(x0, x1):
                    p = row + xx * ch
                    for c in range(ch):
                        acc[c] += rgba[p + c]
                    n += 1
            o = (y * nw + x) * ch
            for c in range(ch):
                out[o + c] = acc[c] // n
    return bytes(out)


def _to565(r, g, b):
    return ((r * 31 + 127) // 255) << 11 | ((g * 63 + 127) // 255) << 5 | ((b * 31 + 127) // 255)


def _from565(c):
    return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def _cmpr_block(px):
    """px: 16 (r,g,b,a). Returns 8 bytes big-endian GX CMPR sub-block."""
    opaque = [p for p in px if p[3] >= 128]
    has_alpha = len(opaque) < 16
    if not opaque:
        return struct.pack(">HHI", 0, 0, 0xFFFFFFFF)
    lum = [p[0] * 299 + p[1] * 587 + p[2] * 114 for p in opaque]
    lo, hi = opaque[lum.index(min(lum))], opaque[lum.index(max(lum))]
    c0, c1 = _to565(*hi[:3]), _to565(*lo[:3])
    if has_alpha:
        if c0 > c1:
            c0, c1 = c1, c0
        a, b = _from565(c0), _from565(c1)
        pal = [a, b, tuple((x + y) // 2 for x, y in zip(a, b))]
    else:
        if c0 == c1:
            if c0 > 0:
                c1 = c0 - 1
            else:
                c0 = 1
        if c0 < c1:
            c0, c1 = c1, c0
        a, b = _from565(c0), _from565(c1)
        pal = [a, b, tuple((2 * x + y) // 3 for x, y in zip(a, b)), tuple((x + 2 * y) // 3 for x, y in zip(a, b))]
    bits = 0
    for i, p in enumerate(px):
        if has_alpha and p[3] < 128:
            idx = 3
        else:
            idx = min(range(len(pal)), key=lambda k: sum((p[c] - pal[k][c]) ** 2 for c in range(3)))
        bits |= idx << (30 - 2 * i)
    return struct.pack(">HHI", c0, c1, bits)


def cmpr_encode(rgba, w, h):
    assert w % 8 == 0 and h % 8 == 0
    out = bytearray()
    for ty in range(0, h, 8):
        for tx in range(0, w, 8):
            for sub in range(4):
                sx, sy = tx + (sub & 1) * 4, ty + (sub >> 1) * 4
                px = []
                for i in range(16):
                    o = ((sy + (i >> 2)) * w + sx + (i & 3)) * 4
                    px.append(tuple(rgba[o:o + 4]))
                out += _cmpr_block(px)
    return bytes(out)


def rgb5a3_encode(rgba, w, h):
    assert w % 4 == 0 and h % 4 == 0
    out = bytearray()
    for ty in range(0, h, 4):
        for tx in range(0, w, 4):
            for i in range(16):
                o = ((ty + (i >> 2)) * w + tx + (i & 3)) * 4
                r, g, b, a = rgba[o:o + 4]
                if a >= 0xE0:
                    v = 0x8000 | (r >> 3) << 10 | (g >> 3) << 5 | (b >> 3)
                else:
                    v = (a >> 5) << 12 | (r >> 4) << 8 | (g >> 4) << 4 | (b >> 4)
                out += struct.pack(">H", v)
    return bytes(out)


def make_tpl(template, w, h, fmt, data):
    """Single-image TPL reusing the template's sampler settings."""
    n, tab = struct.unpack(">II", template[4:12])
    ih = struct.unpack(">I", template[tab:tab + 4])[0]
    hdr = bytearray(template[ih:ih + 0x24])
    struct.pack_into(">HHII", hdr, 0, h, w, fmt, 0x40)
    out = bytearray(b"\x00\x20\xaf\x30" + struct.pack(">II", 1, 0x0C) + struct.pack(">II", 0x14, 0))
    out += hdr
    out += b"\0" * (0x40 - len(out))
    return bytes(out) + data

import struct


def u8_list(d, base=0):
    assert d[base:base + 4] == b"\x55\xaa\x38\x2d", "not U8"
    root, hsize, data_off = struct.unpack(">III", d[base + 4:base + 16])
    n0 = base + root
    total = struct.unpack(">I", d[n0 + 8:n0 + 12])[0]
    strtab = n0 + total * 12
    out, stack = [], []
    for i in range(total):
        typ_name, off, size = struct.unpack(">III", d[n0 + 12 * i:n0 + 12 * i + 12])
        typ, noff = typ_name >> 24, typ_name & 0xFFFFFF
        name = d[strtab + noff:d.index(b"\0", strtab + noff)].decode("latin1")
        while stack and stack[-1][1] <= i:
            stack.pop()
        path = "/".join([s[0] for s in stack] + [name]) if i else ""
        if typ == 1:
            if i:
                stack.append((name, size))
            out.append((path, None, None, i))
        else:
            out.append((path, base + off, size, i))
    return out


def u8_rebuild(d, replace, align=0x20):
    """Rebuild a U8 archive keeping its node layout; replace = {path: new_bytes}."""
    root, hsize, data_off = struct.unpack(">III", d[4:16])
    total = struct.unpack(">I", d[root + 8:root + 12])[0]
    header = bytearray(d[:data_off])
    entries = u8_list(d)
    body = bytearray()
    for path, off, size, i in sorted((e for e in entries if e[1] is not None), key=lambda e: e[1]):
        blob = replace.get(path, d[off:off + size])
        pad = (-(data_off + len(body))) % align
        body += b"\0" * pad
        new_off = data_off + len(body)
        body += blob
        struct.pack_into(">II", header, root + 12 * i + 4, new_off, len(blob))
    missing = set(replace) - {e[0] for e in entries}
    assert not missing, missing
    return bytes(header) + bytes(body)


def lz77_decompress(d):
    """Nintendo LZ77 (type 0x10 / 0x11), with optional 'LZ77' magic prefix."""
    if d[:4] == b"LZ77":
        d = d[4:]
    typ = d[0]
    size = d[1] | d[2] << 8 | d[3] << 16
    p = 4
    if size == 0:
        size = struct.unpack("<I", d[4:8])[0]; p = 8
    out = bytearray()
    while len(out) < size:
        flags = d[p]; p += 1
        for b in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> b):
                if typ == 0x10:
                    x = d[p] << 8 | d[p + 1]; p += 2
                    n, disp = (x >> 12) + 3, (x & 0xFFF) + 1
                else:
                    ind = d[p] >> 4
                    if ind == 0:
                        n = ((d[p] & 0xF) << 4 | d[p + 1] >> 4) + 0x11
                        disp = ((d[p + 1] & 0xF) << 8 | d[p + 2]) + 1; p += 3
                    elif ind == 1:
                        n = ((d[p] & 0xF) << 12 | d[p + 1] << 4 | d[p + 2] >> 4) + 0x111
                        disp = ((d[p + 2] & 0xF) << 8 | d[p + 3]) + 1; p += 4
                    else:
                        n = ind + 1
                        disp = ((d[p] & 0xF) << 8 | d[p + 1]) + 1; p += 2
                for _ in range(n):
                    out.append(out[-disp])
            else:
                out.append(d[p]); p += 1
    return bytes(out)

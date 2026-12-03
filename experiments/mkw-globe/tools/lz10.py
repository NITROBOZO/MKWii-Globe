"""Nintendo LZ10 (header 0x10) decompressor, including the extended 4-byte size field."""
import sys, struct

def decompress(d):
    assert d[0] == 0x10, 'not LZ10'
    size = d[1] | d[2] << 8 | d[3] << 16; p = 4
    if size == 0:
        size = struct.unpack_from('<I', d, 4)[0]; p = 8
    out = bytearray()
    while len(out) < size:
        flags = d[p]; p += 1
        for bit in range(8):
            if len(out) >= size: break
            if flags & (0x80 >> bit):
                b1, b2 = d[p], d[p + 1]; p += 2
                n = (b1 >> 4) + 3; disp = ((b1 & 15) << 8 | b2) + 1
                for _ in range(n): out.append(out[-disp])
            else:
                out.append(d[p]); p += 1
    return bytes(out)

if __name__ == '__main__':
    data = open(sys.argv[1], 'rb').read(); out = decompress(data)
    open(sys.argv[2], 'wb').write(out); print(len(data), '->', len(out), out[:4])

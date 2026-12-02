"""Minimal BRFNT reader/writer: glyph sheets (TGLP), widths (CWDH), maps (CMAP).

Glyph cells are addressed as (sheet, row, col). Pixel data stays in the native
GX texture format; cells are copied tile-wise, which is exact when two fonts
share texture format and cell geometry.
"""
import struct

FORMAT_BPP = {0: 4, 1: 8, 2: 8, 3: 16, 4: 16, 5: 16, 8: 4, 9: 8}  # I4 I8 IA4 IA8 RGB565 RGB5A3
TILE = {4: (8, 8), 8: (8, 4), 16: (4, 4)}


class Font:
    def __init__(self, data):
        assert data[:4] == b'RFNT', 'not a BRFNT'
        self.data = bytearray(data)
        hsize, nsec = struct.unpack_from('>HH', data, 12)
        self.sections = {}
        p = hsize
        while p < len(data):
            magic = bytes(data[p:p + 4]); size, = struct.unpack_from('>I', data, p + 4)
            if size == 0:
                break
            self.sections.setdefault(magic, []).append(p)
            p += size
        t = self.sections[b'TGLP'][0]
        (self.cell_w, self.cell_h, self.baseline, self.max_w, self.sheet_size,
         self.sheet_count, self.fmt, self.cols, self.rows, self.sheet_w, self.sheet_h,
         self.sheet_off) = struct.unpack_from('>BBbBIHHHHHHI', data, t + 8)
        # sheet_off is an absolute file offset of the first sheet's pixel data.
        self.bpp = FORMAT_BPP[self.fmt]
        self.cmap = self._cmap()
        self.widths = self._widths()

    def _cmap(self):
        out = {}
        for p in self.sections.get(b'CMAP', []):
            lo, hi, method, _, _ = struct.unpack_from('>HHHHI', self.data, p + 8)
            if method == 0:  # direct
                first, = struct.unpack_from('>H', self.data, p + 20)
                for c in range(lo, hi + 1):
                    out[c] = first + c - lo
            elif method == 1:  # table
                for i, c in enumerate(range(lo, hi + 1)):
                    g, = struct.unpack_from('>H', self.data, p + 20 + 2 * i)
                    if g != 0xFFFF:
                        out[c] = g
            else:  # scan
                n, = struct.unpack_from('>H', self.data, p + 20)
                for i in range(n):
                    c, g = struct.unpack_from('>HH', self.data, p + 22 + 4 * i)
                    out[c] = g
        return out

    def _widths(self):
        out = {}
        for p in self.sections.get(b'CWDH', []):
            first, last = struct.unpack_from('>HH', self.data, p + 8)
            for g in range(first, last + 1):
                out[g] = bytes(self.data[p + 16 + 3 * (g - first):p + 19 + 3 * (g - first)])
        return out

    def _sheet_base(self, sheet):
        return self.sheet_off + sheet * self.sheet_size

    def cell_location(self, glyph):
        per_sheet = self.cols * self.rows
        sheet, i = divmod(glyph, per_sheet)
        return sheet, i // self.cols, i % self.cols

    def cell_pixels_offsets(self, glyph):
        """Byte ranges (tile-granular) covering one glyph cell, in raster order of tiles."""
        sheet, r, c = self.cell_location(glyph)
        tw, th = TILE[self.bpp]
        tile_bytes = 32
        tiles_x = self.sheet_w // tw
        x0, y0 = c * (self.cell_w + 1), r * (self.cell_h + 1)
        x1, y1 = x0 + self.cell_w + 1, y0 + self.cell_h + 1
        base = self._sheet_base(sheet)
        out = []
        for ty in range(y0 // th, -(-y1 // th)):
            for tx in range(x0 // tw, -(-x1 // tw)):
                o = base + (ty * tiles_x + tx) * tile_bytes
                out.append((o, tx, ty))
        return out

    def pixel(self, sheet, x, y):
        tw, th = TILE[self.bpp]
        tiles_x = self.sheet_w // tw
        o = self._sheet_base(sheet) + ((y // th) * tiles_x + x // tw) * 32
        i = (y % th) * tw + x % tw
        if self.bpp == 8:
            return self.data[o + i]
        if self.bpp == 4:
            b = self.data[o + i // 2]
            return b >> 4 if i % 2 == 0 else b & 15
        return struct.unpack_from('>H', self.data, o + 2 * i)[0]

    def set_pixel(self, sheet, x, y, v):
        tw, th = TILE[self.bpp]
        tiles_x = self.sheet_w // tw
        o = self._sheet_base(sheet) + ((y // th) * tiles_x + x // tw) * 32
        i = (y % th) * tw + x % tw
        if self.bpp == 8:
            self.data[o + i] = v
        elif self.bpp == 4:
            b = self.data[o + i // 2]
            self.data[o + i // 2] = (v << 4 | b & 15) if i % 2 == 0 else (b & 0xF0 | v)
        else:
            struct.pack_into('>H', self.data, o + 2 * i, v)

    def glyph_bitmap(self, glyph):
        sheet, r, c = self.cell_location(glyph)
        x0, y0 = c * (self.cell_w + 1), r * (self.cell_h + 1)
        return tuple(self.pixel(sheet, x0 + x, y0 + y)
                     for y in range(self.cell_h) for x in range(self.cell_w))

    def set_glyph_bitmap(self, glyph, bitmap):
        sheet, r, c = self.cell_location(glyph)
        x0, y0 = c * (self.cell_w + 1), r * (self.cell_h + 1)
        it = iter(bitmap)
        for y in range(self.cell_h):
            for x in range(self.cell_w):
                self.set_pixel(sheet, x0 + x, y0 + y, next(it))

    def set_width(self, glyph, value):
        for p in self.sections.get(b'CWDH', []):
            first, last = struct.unpack_from('>HH', self.data, p + 8)
            if first <= glyph <= last:
                self.data[p + 16 + 3 * (glyph - first):p + 19 + 3 * (glyph - first)] = value
                self.widths[glyph] = bytes(value)
                return
        raise KeyError(glyph)

    def finf(self):
        p = self.sections[b'FINF'][0]
        return bytes(self.data[p:p + 0x20])

    def summary(self):
        return {'cell': (self.cell_w, self.cell_h), 'baseline': self.baseline, 'max_w': self.max_w,
                'format': self.fmt, 'sheets': self.sheet_count, 'grid': (self.cols, self.rows),
                'sheet_px': (self.sheet_w, self.sheet_h), 'sheet_size': self.sheet_size,
                'codepoints': len(self.cmap), 'glyphs': len(self.widths)}

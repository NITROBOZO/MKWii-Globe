"""Build a BRFNT (I4) from MARIO_Font_v3_Solid.otf, to replace the theme's DB_48 font.

Every menu text pane is pointed at this font (see build_live.py), so the charset covers
ASCII, Latin-1 and the punctuation/arrows the European message files use. Code points the
OTF does not draw (e.g. the Wii-button private-use icons U+E045/E046) are left out.
Layout: RFNT 1.4 / FINF / TGLP (I4 sheets) / CWDH / CMAP (scan), as in the stock fonts.
"""
from pathlib import Path
import os
import struct
import numpy as np
from PIL import Image, ImageDraw, ImageFont

OTF = os.environ.get('MARIO_FONT', str(Path(__file__).resolve().parents[2] / 'private-inputs/MARIO_Font_v3_Solid.otf'))
CELL_W, CELL_H = 40, 44
SHEET_W, SHEET_H = 512, 512
EXTRA = [0x2018, 0x2019, 0x201C, 0x201D, 0x2026, 0x2013, 0x2014, 0x20AC, 0x2022, 0x2190, 0x2191, 0x2192, 0x2193, 0x2122]
CHARSET = list(range(0x20, 0x7F)) + list(range(0xA0, 0x100)) + EXTRA


def _render(font, ch, size):
    img = Image.new('L', size, 0)
    ImageDraw.Draw(img).text((0, 0), ch, font=font, fill=255)
    return img


def build(size_px=32, baseline=None, squeeze=0.86):
    # Sized so text runs as wide as the system Rodin font (wbf1): MARIO Font is ~26% wider per height.
    font = ImageFont.truetype(OTF, size_px)
    ascent, descent = font.getmetrics()
    base = baseline if baseline is not None else min(ascent, CELL_H - 4)
    notdef = np.asarray(_render(font, '\uffff', (CELL_W * 2, CELL_H * 2)))
    glyphs = []            # (codepoint, bitmap CELL_HxCELL_W, left, glyph width, advance)
    for cp in CHARSET:
        ch = chr(cp)
        if cp != 0x20:
            probe = np.asarray(_render(font, ch, (CELL_W * 2, CELL_H * 2)))
            if not probe.any() and cp not in (0xA0,):
                continue
            if probe.shape == notdef.shape and np.array_equal(probe, notdef):
                continue
        left, top, right, bottom = font.getbbox(ch)
        advance = int(round(font.getlength(ch) * squeeze))
        wide = Image.new('L', (CELL_W * 2, CELL_H), 0)
        x0 = -min(left, 0)
        ImageDraw.Draw(wide).text((x0, base - ascent), ch, font=font, fill=255)
        wide = wide.resize((int(round(CELL_W * 2 * squeeze)), CELL_H), Image.Resampling.LANCZOS)
        img = Image.new('L', (CELL_W, CELL_H), 0); img.paste(wide.crop((0, 0, CELL_W, CELL_H)), (0, 0))
        left = int(round(left * squeeze))
        bmp = np.asarray(img)
        cols = np.nonzero(bmp.max(0) > 24)[0]
        if len(cols):
            lo, hi = int(cols[0]), int(cols[-1]) + 1
            bmp = np.roll(bmp, -lo, axis=1); width = min(hi - lo, CELL_W)
            lead = left if left > 0 else 0
        else:
            width = 0; lead = 0
        glyphs.append((cp, bmp, lead, max(width, 1), max(advance, width + lead, 1)))

    cols = SHEET_W // (CELL_W + 1); rows = SHEET_H // (CELL_H + 1); per = cols * rows
    nsheets = -(-len(glyphs) // per)
    sheet_size = SHEET_W * SHEET_H // 2
    sheets = np.zeros((nsheets, SHEET_H, SHEET_W), np.uint8)
    for gi, (_, bmp, *_r) in enumerate(glyphs):
        s, i = divmod(gi, per); r, c = divmod(i, cols)
        sheets[s, r * (CELL_H + 1):r * (CELL_H + 1) + CELL_H, c * (CELL_W + 1):c * (CELL_W + 1) + CELL_W] = bmp
    pix = b''
    for s in range(nsheets):
        v = (sheets[s].astype(np.uint16) * 15 + 127) // 255
        t = v.reshape(SHEET_H // 8, 8, SHEET_W // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 64)
        pix += ((t[:, 0::2] << 4) | t[:, 1::2]).astype(np.uint8).tobytes()

    finf_at, tglp_at = 0x10, 0x30
    sheet_off = 0x60
    cwdh_at = sheet_off + len(pix)
    cw = b''.join(bytes([lead & 0xff, min(w, 255), min(adv, 255)]) for _, _, lead, w, adv in glyphs)
    cwdh = struct.pack('>4sIHHI', b'CWDH', 0, 0, len(glyphs) - 1, 0) + cw
    cwdh += bytes(-len(cwdh) % 4); cwdh = cwdh[:4] + struct.pack('>I', len(cwdh)) + cwdh[8:]
    cmap_at = cwdh_at + len(cwdh)
    pairs = b''.join(struct.pack('>HH', cp, gi) for gi, (cp, *_r) in enumerate(glyphs))
    cmap = struct.pack('>4sIHHHHI', b'CMAP', 0, 0, 0xFFFF, 2, 0, 0) + struct.pack('>H', len(glyphs)) + pairs
    cmap += bytes(-len(cmap) % 4); cmap = cmap[:4] + struct.pack('>I', len(cmap)) + cmap[8:]
    total = cmap_at + len(cmap)

    space = next(gi for gi, g in enumerate(glyphs) if g[0] == 0x20)
    alter = next((gi for gi, g in enumerate(glyphs) if g[0] == ord('?')), 0)
    max_w = max(g[3] for g in glyphs)
    head = struct.pack('>4sHHIHH', b'RFNT', 0xFEFF, 0x0104, total, 0x10, 4)
    finf = struct.pack('>4sIBbHbBbBIIIBBBB', b'FINF', 0x20, 1, CELL_H + 4, alter, 0, CELL_W // 2, CELL_W // 2, 1,
                       tglp_at + 8, cwdh_at + 8, cmap_at + 8, CELL_H, CELL_W, base, 0)
    tglp = struct.pack('>4sIBBbBIHHHHHHI', b'TGLP', sheet_off - tglp_at + len(pix), CELL_W, CELL_H, base, max_w,
                       sheet_sizeV(sheet_size), nsheets, 0, cols, rows, SHEET_W, SHEET_H, sheet_off)
    out = head + finf + tglp
    out += bytes(sheet_off - len(out)) + pix + cwdh + cmap
    assert len(out) == total
    return out, [g[0] for g in glyphs]


def sheetSizeV(n):
    return n


sheet_sizeV = sheetSizeV

if __name__ == '__main__':
    import sys
    data, cps = build()
    open(sys.argv[1] if len(sys.argv) > 1 else 'mario.brfnt', 'wb').write(data)
    print(len(data), 'bytes', len(cps), 'glyphs')

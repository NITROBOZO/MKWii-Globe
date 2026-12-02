"""Port the theme's restyled DB_48 glyphs into a font with different metrics.

Used for Korea 4.3K, whose DB_48 font is a separate 21-glyph I4 file with
45x47 cells. Only code points restyled by the theme AND present in the target
font are replaced; all other target glyphs (Hangul) keep their original bitmaps.

Per glyph, the affine box transform mapping the ORIGINAL source glyph's ink
extents onto the ORIGINAL target glyph's ink extents is measured, then applied
to the RESTYLED source glyph. Widths are scaled by the same horizontal factor.
"""
import numpy as np
from PIL import Image
from brfnt import Font

SS = 8


def alpha(f, g):
    a = np.array(f.glyph_bitmap(g), float).reshape(f.cell_h, f.cell_w)
    if f.fmt == 2:      # IA4: high nibble alpha
        a = a // 16
    elif f.fmt != 0:    # I4 handled as-is
        raise ValueError(f'unsupported glyph format {f.fmt}')
    return a / 15


def extents(a):
    def ext(p):
        c = np.cumsum(p) / p.sum()
        return np.interp(.02, c, np.arange(len(p))), np.interp(.98, c, np.arange(len(p)))
    return ext(a.sum(0)), ext(a.sum(1))


def warp(src, sx, ox, sy, oy, w, h):
    im = Image.fromarray((src * 255).round().astype(np.uint8))
    big = im.transform((w * SS, h * SS), Image.Transform.AFFINE,
                       (1 / (sx * SS), 0, -ox / sx, 0, 1 / (sy * SS), -oy / sy), Image.Resampling.BICUBIC)
    return np.asarray(big.resize((w, h), Image.Resampling.BOX), float) / 255


def port(source_original, source_restyled, target_original):
    """Returns (new target font bytes, report)."""
    so, sr, t = Font(source_original), Font(source_restyled), Font(target_original)
    assert so.cmap == sr.cmap
    out = Font(bytes(t.data))
    restyled = {c for c, g in sr.cmap.items() if sr.glyph_bitmap(g) != so.glyph_bitmap(g) or sr.widths[g] != so.widths[g]}
    report = {'replaced': [], 'kept_original': [], 'fit_error_vs_original': {}}
    for c, tg in sorted(t.cmap.items()):
        if c not in restyled:
            report['kept_original'].append(f'U+{c:04X}')
            continue
        a_o, a_r, b_o = alpha(so, so.cmap[c]), alpha(sr, sr.cmap[c]), alpha(t, tg)
        if a_o.sum() == 0 or b_o.sum() == 0:          # space: widths only
            sx, ox, sy, oy = t.cell_w / so.cell_w, 0, 1, 0
            pixels = np.zeros((t.cell_h, t.cell_w))
            err = 0.0
        else:
            (ax0, ax1), (ay0, ay1) = extents(a_o)
            (bx0, bx1), (by0, by1) = extents(b_o)
            sx, sy = (bx1 - bx0) / (ax1 - ax0), (by1 - by0) / (ay1 - ay0)
            ox, oy = bx0 - ax0 * sx, by0 - ay0 * sy
            err = float(np.abs(np.round(warp(a_o, sx, ox, sy, oy, t.cell_w, t.cell_h) * 15) / 15 - b_o).sum() / b_o.sum())
            pixels = warp(a_r, sx, ox, sy, oy, t.cell_w, t.cell_h)
        q = np.clip(np.round(pixels * 15), 0, 15).astype(int)
        out.set_glyph_bitmap(tg, [int(v) for v in q.ravel()])     # I4: intensity = coverage
        left, gw, cw = sr.widths[sr.cmap[c]]
        left = left - 256 if left > 127 else left
        nl, ngw, ncw = round(left * sx - ox), max(1, min(t.cell_w, round(gw * sx))), round(cw * sx)
        out.set_width(tg, bytes([nl & 0xFF, ngw, ncw]))
        report['replaced'].append(f'U+{c:04X}')
        report['fit_error_vs_original'][f'U+{c:04X}'] = round(err, 3)
    # Untouched glyphs must be bit-identical.
    for c, tg in t.cmap.items():
        if f'U+{c:04X}' in report['kept_original']:
            assert out.glyph_bitmap(tg) == t.glyph_bitmap(tg) and out.widths[tg] == t.widths[tg]
    assert len(out.data) == len(t.data)
    return bytes(out.data), report

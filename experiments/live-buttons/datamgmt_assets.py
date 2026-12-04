'''Data Management screen art: Save Data / Channels cards become a green and a red SMG Grand Star,
and the channel frame/base plates in the Channels list become semi-transparent.'''
import sys, struct, copy, math
import numpy as np
from PIL import Image, ImageDraw

GREEN = (30, 160, 30)
RED = (190, 15, 15)
CARD_W, CARD_H = 256, 200


def card(color=None):
    """256x200 static part: transparent top (the live Power Star is copied into rows 0..143 every
    frame) and a translucent white plate behind the label text."""
    im = Image.new('RGBA', (CARD_W, CARD_H), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((8, 148, 247, 194), radius=14, fill=(0, 0, 0, 110))
    return im


def rgb5a3(im):
    a = np.asarray(im.convert('RGBA')).astype(np.int32); h, w = a.shape[:2]; out = bytearray()
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            for y in range(by, by + 4):
                for x in range(bx, bx + 4):
                    r, g, b, al = a[y, x] if y < h and x < w else (0, 0, 0, 0)
                    if al >= 0xF0:
                        v = 0x8000 | (r >> 3) << 10 | (g >> 3) << 5 | b >> 3
                    else:
                        v = (al >> 5) << 12 | (r >> 4) << 8 | (g >> 4) << 4 | b >> 4
                    out += struct.pack('>H', v)
    return bytes(out)


def tpl_image(d, index=0):
    n, table = struct.unpack_from('>II', d, 4)
    header = struct.unpack_from('>I', d, table + 8 * index)[0]
    h, w, fmt, off = struct.unpack_from('>HHII', d, header)
    return w, h, fmt, off


def replace_card(d, color=None):
    """New TPL: one RGB5A3 256x200 image, header at 0x14, data at +64 (what setup.c checks)."""
    w, h, fmt, off = tpl_image(d)
    assert (w, h, fmt) == (CARD_W, CARD_H, 5), (w, h, fmt)
    header = struct.unpack_from('>36s', d, tpl_header_offset(d))[0]   # keep wrap/filter/LOD fields
    out = bytearray(64)
    struct.pack_into('>III', out, 0, 0x0020AF30, 1, 0x0C)
    struct.pack_into('>II', out, 0x0C, 0x14, 0)
    out[0x14:0x14 + 36] = header
    struct.pack_into('>HHII', out, 0x14, CARD_H, CARD_W, 5, 64)
    return bytes(out) + rgb5a3(card(color))


def tpl_header_offset(d):
    table = struct.unpack_from('>I', d, 8)[0]
    return struct.unpack_from('>I', d, table)[0]


def fade_ia8(d, factor=0.5):
    d = bytearray(d); w, h, fmt, off = tpl_image(d)
    assert fmt == 3, fmt
    for i in range(off, off + w * h * 2, 2):          # IA8 pixel = [alpha, intensity]
        d[i] = int(d[i] * factor + 0.5)
    return bytes(d)


CARDS = {'it_Savedata_a.tpl': GREEN, 'it_Channel_a.tpl': RED,
         'it_DataManage_a.tpl': None, 'it_Setting_a.tpl': None,   # Wii-only top Settings menu: blue / pink Luma
         'it_DataWii_a.tpl': None, 'it_DataCube_a.tpl': None}     # Wii-only Save Data page: green / red Luma
FADED = ('it_CnlApriCover4x3_a.tpl', 'it_CnlApriCover16x9_a.tpl', 'it_CnlApriBase4x3_a.tpl', 'it_CnlApriBase16x9_a.tpl')

if __name__ == '__main__':
    bg = Image.new('RGBA', (2 * CARD_W + 40, CARD_H + 20), (10, 20, 50, 255))
    bg.alpha_composite(card(GREEN), (10, 10)); bg.alpha_composite(card(RED), (CARD_W + 30, 10))
    bg.save(sys.argv[1] if len(sys.argv) > 1 else 'cards.png')


def decode_rgb5a3(d, off, w, h):
    v = np.frombuffer(d, '>u2', w * h, off).astype(np.int32).reshape(h // 4, w // 4, 4, 4).transpose(0, 2, 1, 3).reshape(h, w)
    out = np.zeros((h, w, 4), np.int32); hi = (v & 0x8000) != 0
    out[..., 0] = np.where(hi, (v >> 10 & 31) * 255 // 31, (v >> 8 & 15) * 17)
    out[..., 1] = np.where(hi, (v >> 5 & 31) * 255 // 31, (v >> 4 & 15) * 17)
    out[..., 2] = np.where(hi, (v & 31) * 255 // 31, (v & 15) * 17)
    out[..., 3] = np.where(hi, 255, (v >> 12 & 7) * 255 // 7)
    return out


BANNERS = ('it_Channel_d.tpl', 'it_DataCube_d.tpl', 'it_DataManage_d.tpl', 'it_DataWii_d.tpl', 'it_Savedata_d.tpl')


def banner_clear(d):
    '''Top-left title tab: removed entirely (fully transparent); the title text stays.'''
    d = bytearray(d); w, h, fmt, off = tpl_image(d)
    assert fmt == 5, fmt
    d[off:off + w * h * 2] = bytes(w * h * 2)          # RGB5A3 0x0000 = alpha 0
    return bytes(d)


def banner_white(d):
    '''Top-left title tab: drop the white tab and the black bar, keep the icons as white.'''
    d = bytearray(d); w, h, fmt, off = tpl_image(d)
    assert fmt == 5, fmt
    px = decode_rgb5a3(bytes(d), off, w, h)
    lum = px[..., :3].mean(-1); alpha = px[..., 3] / 255
    black = (lum < 24) & (alpha > 0.5)
    near_black = np.zeros_like(black)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            near_black |= np.roll(np.roll(black, dy, 0), dx, 1)
    a = np.clip((215 - lum) / 125, 0, 1) * alpha
    a[black | near_black] = 0
    a[h - 3:] = 0                                      # underline below the tab
    rgba = np.zeros((h, w, 4), np.uint8); rgba[..., :3] = 255; rgba[..., 3] = (a * 255).round().astype(np.uint8)
    data = rgb5a3(Image.fromarray(rgba, 'RGBA'))
    d[off:off + len(data)] = data
    return bytes(d)

"""Channel slot layout for the channel-select screen (chanSel.ash, arc/blyt/my_IplTop_a.brlyt).

The 12 slots of each page are panes N_Ch_<page><nn> (page a..e, nn 01..12), 128x96, children of N_Ch_<page>
(page x offsets -1280..1280, step 640). Layout space is 608x456 (4:3; on 16:9 the menu stretches it to the full
width). Pane record: +0x24 translate (3 f32), +0x30 rotate, +0x3c scale (2 f32), +0x44 size (2 f32).

The menu (decomp: ChannelObj::calcNormal) places a thumbnail at the centre of its slot pane, but its size is fixed
in code (pane scale is ignored, hardware/Dolphin test 'scaletest'); obs.c shrinks thumbnails by THUMB
(OBS_THUMB_SCALE). Slot size is set to match, for the pointer hit areas.

mode 'sides': 2 columns x 3 rows on each side of the planet (grid columns 1-2 left, 3-4 right, so the channel order
reads the same), on a gentle arc: the middle row bulges outwards around the planet. The frame mask
(Picture_00..04, rounded-corner grid for the 4x4 layout) is hidden.
mode 'scaletest': every slot keeps its place, scale 0.7.
mode 'json:<file>' (or 'editor' = the Slot Editor's saved layout): slots from experiments/slot-editor (schema
mkwii-globe-slot-layout: 608x456, centre origin, y up; slot id n -> menu slot n-1). Thumbnail scale = slot width/128
(one value for all slots: the menu has one clip size); the planet box is the editor's globe circle.
"""
import struct, re, json
from pathlib import Path
EDITOR = (Path(__file__).resolve().parents[2] / 'experiments' / 'slot-editor' / 'mkwii-globe-slot-layout-balanced.json')


def editor(mode):
    """mode -> (slots {index: (x, y)}, thumb scale, planet box in 512x384 space) or None"""
    if not (mode == 'editor' or mode.startswith('json:')): return None
    d = json.loads((EDITOR if mode == 'editor' else Path(mode[5:])).read_text())
    assert d['schema'] == 'mkwii-globe-slot-layout' and d['coordinateSystem']['width'] == 608 and len(d['slots']) == 12
    ws = {round(s['width'] / 128, 4) for s in d['slots']} | {round(s['height'] / 96, 4) for s in d['slots']}
    assert len(ws) == 1, ('one thumbnail size for all slots', ws)
    g = d['globeReference']; k = 512 / 608
    r = g['diameterFractionOfScreenWidth'] * 608 / 2 * k; cx = g['centerNormalized']['x'] * 512; cy = g['centerNormalized']['y'] * 384
    return {s['id'] - 1: (float(s['channelAnchor']['x']), float(s['channelAnchor']['y'])) for s in d['slots']}, ws.pop(), (cx - r, cy - r, cx + r, cy + r)

SLOT = re.compile(rb'N_Ch_[a-e](0[1-9]|1[0-2])$')
MASK = re.compile(rb'Picture_0[0-4]$')
THUMB = 0.5                                  # thumbnail scale (obs.c OBS_THUMB_SCALE)
ROWS = (112.0, 36.0, -40.0)                  # row centres (y up)
COLS = (-252.0, -178.0, 178.0, 252.0)        # column centres, top/bottom rows
BULGE = 10.0                                 # middle row: columns pushed outwards


def slot_pos(i):
    """centre of slot i (0..11, row-major 4x3) relative to its page"""
    r, c = divmod(i, 4)
    x = COLS[c] + (BULGE if r == 1 else 0.0) * (1 if COLS[c] > 0 else -1)
    return x, ROWS[r]


def panes(d):
    o = struct.unpack('>H', d[12:14])[0]
    while o < len(d):
        mg = d[o:o + 4]; sz = struct.unpack('>I', d[o + 4:o + 8])[0]
        if mg in (b'pan1', b'pic1', b'txt1', b'wnd1', b'bnd1'):
            yield o, d[o + 12:o + 28].split(b'\0')[0]
        o += sz


FRAMES = re.compile(rb'(BaseMask[0-4]|Picture_0[0-4]|Edge[0-4])$')


def slot_frames(d, slots, s):
    """Rounded corners / frame per slot. BaseMask0-4 (drawn before the thumbnails), Picture_00-04 (frame, after them)
    and Edge0-4 are one 512x288(294) pane per page whose corner texture repeats once per 128x96 grid cell (UV0: 2x2
    units per cell, mirrored). Each gets 12 children, one per slot: the same record, centred on the slot (local to the
    parent: slot - (0, 79)), size and corners scaled by the thumbnail scale s, UV0 = one cell, UV1 (page background
    for Picture_0x) the matching part of the parent's; the parent itself is set to size 0 (draws nothing)."""
    out = bytearray(d[:struct.unpack('>H', d[12:14])[0]]); ns = struct.unpack('>H', d[14:16])[0]; o = len(out); added = 0
    for _ in range(ns):
        mg = d[o:o + 4]; sz = struct.unpack('>I', d[o + 4:o + 8])[0]; rec = bytearray(d[o:o + sz])
        name = rec[12:28].split(b'\0')[0]
        if mg == b'pic1' and FRAMES.match(name):
            W, H = struct.unpack('>2f', rec[0x44:0x4C]); px, py = struct.unpack('>2f', rec[0x24:0x2C])
            nt = rec[0x5E]; uv = list(struct.unpack('>%df' % (8 * nt), rec[0x60:0x60 + 32 * nt]))
            kids = []
            if name.startswith(b'Edge'):   # neighbour-page edge tint: nothing peeks in from the next page in a
                struct.pack_into('>2f', rec, 0x44, 0.0, 0.0); out += rec; o += sz; continue   # ring; copies showed as boxes when scrolling
            for i in sorted(slots):
                x, y = slots[i]; x, y = x, y - py                        # parent-local centre (pages share x)
                k = bytearray(rec); nm = (name + b'_%02d' % (i + 1))[:15]
                k[12:28] = nm + bytes(16 - len(nm))
                w, h = 128 * s, H * 96 / 288 * s                         # cell 128 x 96 (Picture: 98 with margin)
                struct.pack_into('>2f', k, 0x24, x, y); struct.pack_into('>2f', k, 0x44, w, h)
                v0 = uv[1]                                               # UV0: one cell, same vertical margin
                cell = [0.0, v0, 2.0, v0, 0.0, 2.0 - v0, 2.0, 2.0 - v0]
                t = cell[:]
                if nt > 1:                                               # UV1: part of the parent's mapping
                    a = uv[8:16]
                    fu = lambda lx: a[0] + (lx + W / 2) / W * (a[2] - a[0])
                    fv = lambda ly: a[1] + (H / 2 - ly) / H * (a[5] - a[1])
                    l, r, tp, bt = x - w / 2, x + w / 2, y + h / 2, y - h / 2
                    t += [fu(l), fv(tp), fu(r), fv(tp), fu(l), fv(bt), fu(r), fv(bt)]
                    t += uv[16:]
                struct.pack_into('>%df' % len(t), k, 0x60, *t)
                kids.append(bytes(k))
            struct.pack_into('>2f', rec, 0x44, 0.0, 0.0)
            out += rec + b'pas1' + struct.pack('>I', 8) + b''.join(kids) + b'pae1' + struct.pack('>I', 8)
            added += len(kids) + 2
        else:
            out += rec
        o += sz
    assert o == len(d), (o, len(d))
    struct.pack_into('>I', out, 8, len(out)); struct.pack_into('>H', out, 14, ns + added)
    return bytes(out)


def apply(d, mode):
    d = bytearray(d); n = m = 0; ed = editor(mode)
    for o, name in panes(d):
        if mode == 'sides' and MASK.match(name):
            d[o + 8] &= ~1; m += 1                       # flags bit 0: visible
        if not SLOT.match(name): continue
        if mode == 'scaletest':
            struct.pack_into('>2f', d, o + 0x3c, 0.7, 0.7)
        elif ed:
            x, y = ed[0][int(name[-2:]) - 1]
            struct.pack_into('>2f', d, o + 0x24, x, y)
            struct.pack_into('>2f', d, o + 0x44, 128 * ed[1], 96 * ed[1])
        elif mode == 'sides':
            x, y = slot_pos(int(name[-2:]) - 1)
            struct.pack_into('>2f', d, o + 0x24, x, y)
            struct.pack_into('>2f', d, o + 0x44, 128 * THUMB, 96 * THUMB)
        else:
            raise ValueError(mode)
        n += 1
    assert n >= 42, n                        # 3 slots of pages a and e are used, b..d all 12
    assert mode != 'sides' or m == 5, m
    if ed: return slot_frames(d, ed[0], ed[1])
    return bytes(d)

"""Build the "MKW look" GPU theme CSM for one profile (no audio; build_stream.py adds the r3 stream).

Asset = board TPL (RGBA8 512x384 initial frame) + GLBG v2 block:
  header(64): 'GLBG' '0002' 1, init(off,size), draw(off,size), anim(off,count)
  textures, texture objects, matrices, display lists, scripts (calls by per-profile address).
The scene itself is defined in experiments/mkw-globe/look.py.
usage: python -B build_look.py <profile> [...]
"""
import sys, json, struct, subprocess, shutil, hashlib, math
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]; E = ROOT / 'experiments'; HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / 'tools'), str(E / 'gpu-menu'), str(E / 'lookup'), str(E / 'mkw-globe')]
sys.dont_write_bytecode = True
import numpy as np
from PIL import Image as PI
import build_profile as bp
import build_gpu as G
from ppcmatch import Image, find_unique
import look as L, scene as S, render_mkw as R

EXTRA610 = {'GXSetTevIndirect': 0x81547DD0, 'GXSetIndTexMtx': 0x81547E38, 'GXSetIndTexCoordScale': 0x81547F8C,
            'GXSetIndTexOrder': 0x81548090, 'GXSetTevSwapModeTable': 0x815485DC}
HEAP_OTHER = 3067572 - 2056328          # board heap use besides the asset (measured with the r3 GPU asset)
HEAP_SPARE = 0x48000                   # r3 ran with ~340 KB spare
BOARD_HEAP = 0x340000                 # r3 board heap (Retro Rewind etc. need the rest of MEM2)
OUT_ROOT = HERE / 'gpu'
EARTH_LOD_BIAS = -1.5             # board is stretched 4:3 -> 16:9; GX picks LOD from the wider axis
CMPR_EXE = (bp.MASTER / 'cmpr_hq.exe').resolve()


def gx_addresses(profile):
    gx, frame_end, gxdata = G.gx_addresses(profile)
    ref, img = Image('vwii-610-eur'), Image(profile)
    for n, a in EXTRA610.items():
        gx[n] = find_unique(ref, a, img)[0]
    return gx, frame_end, gxdata


# ------------------------------------------------------------------ texture encoders (GX tiled)
def i8_tiles(a):
    h, w = a.shape; assert w % 8 == 0 and h % 4 == 0
    return np.ascontiguousarray(a.reshape(h // 4, 4, w // 8, 8).transpose(0, 2, 1, 3)).astype(np.uint8).tobytes()


def ia8_tiles(i, a):
    h, w = i.shape; assert w % 4 == 0 and h % 4 == 0
    t = np.stack([a, i], -1).astype(np.uint8)                       # high byte alpha, low byte intensity
    return np.ascontiguousarray(t.reshape(h // 4, 4, w // 4, 4, 2).transpose(0, 2, 1, 3, 4)).tobytes()


def rgba8_tiles(rgba):
    h, w = rgba.shape[:2]; assert w % 4 == 0 and h % 4 == 0
    t = rgba.astype(np.uint8).reshape(h // 4, 4, w // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(h // 4, w // 4, 16, 4)
    ar = t[..., [3, 0]].reshape(h // 4, w // 4, 32); gb = t[..., [1, 2]].reshape(h // 4, w // 4, 32)
    return np.concatenate([ar, gb], -1).tobytes()


def cmpr(rgb):
    h, w = rgb.shape[:2]                                            # encoder: RGBA input, 8..1024 px
    rgba = np.concatenate([np.asarray(rgb, np.uint8), np.full((h, w, 1), 255, np.uint8)], -1)
    return subprocess.check_output([str(CMPR_EXE), str(w), str(h), '1'], input=np.ascontiguousarray(rgba).tobytes())


def q8(x):
    return np.clip(np.round(np.asarray(x, np.float64) * 255), 0, 255).astype(np.uint8)


def mips(img, levels):
    out = [np.asarray(img, np.float64)]
    for _ in range(levels - 1):
        a = out[-1]; h, w = a.shape[:2]
        out.append(a.reshape(h // 2, 2, w // 2, 2, *a.shape[2:]).mean((1, 3)))
    return out


def tex0_raw(path):
    d = Path(path).read_bytes()
    off, = struct.unpack_from('>I', d, 0x10); w, h, fmt = struct.unpack_from('>HHI', d, 0x1C)
    assert fmt == 1, fmt
    return d[off:off + w * h], w, h


# ------------------------------------------------------------------ asset
class Blob:
    def __init__(self, base):
        self.base, self.body, self.offs = base, bytearray(), {}

    def add(self, name, data, align=32):
        self.body += bytes(-(self.base + len(self.body)) % align)
        self.offs[name] = self.base + len(self.body); self.body += data
        return self.offs[name]


def f32s(m):
    return b''.join(struct.pack('>f', float(v)) for v in np.asarray(m, np.float64).ravel())


def F(x):
    bits = struct.unpack('>I', struct.pack('>f', x))[0]
    assert bits >> 28 != 0xA, 'float word would be read as an asset pointer'
    return bits


A = lambda off: 0xA0000000 | off


def strips_globe(Gd):
    keep = Gd['keep']; rows, cols = keep.shape; dl = bytearray()
    def vtx(j, i):
        n = np.clip(np.round(Gd['N'][j, i] * 16384), -32768, 32767).astype(int)
        return struct.pack('>hhhhhhh', int(round(Gd['x'][j, i] * 16)), int(round(Gd['y'][j, i] * 16)), *n,
                           int(round(Gd['s'][j, i] * 8192)), int(round(Gd['t'][j, i] * 8192)))
    assert Gd['s'].max() * 8192 < 32767 and Gd['t'].max() * 8192 < 32767
    for j in range(rows - 1):
        cells = np.nonzero(keep[j, :-1] | keep[j + 1, :-1] | keep[j, 1:] | keep[j + 1, 1:])[0]
        if not len(cells): continue
        i0, i1 = cells[0], cells[-1] + 1
        dl += bytes([0x98 | 7]) + struct.pack('>H', 2 * (i1 - i0 + 1))
        for i in range(i0, i1 + 1):
            dl += vtx(j, i) + vtx(j + 1, i)
    return bytes(dl)


def strips_galaxy(GG):
    rows, cols = GG['x'].shape; dl = bytearray()
    assert GG['u'].max() * 8192 < 32767 and GG['u'].min() >= 0
    for j in range(rows - 1):
        dl += bytes([0x98 | 7]) + struct.pack('>H', 2 * cols)
        for i in range(cols):
            for jj in (j, j + 1):
                dl += struct.pack('>hhhh', int(round(GG['x'][jj, i] * 16)), int(round(GG['y'][jj, i] * 16)),
                                  int(round(GG['u'][jj, i] * 8192)), int(round(GG['v'][jj, i] * 8192)))
    return bytes(dl)


def fan_halo(x, y, u):
    dl = bytearray([0xA0 | 7]) + struct.pack('>H', len(x))
    for xx, yy, uu in zip(x, y, u):
        dl += struct.pack('>hhhh', int(round(xx * 16)), int(round(yy * 16)), int(round(uu * 4096)), 2048)
    return bytes(dl)


def dl_pad(b):
    return b + bytes(-len(b) % 32)


# TEV helpers -------------------------------------------------------------
CPREV, APREV, TEXC, TEXA, ONE, ZERO = 0, 1, 8, 9, 12, 15
A_PREV, A_TEXA, A_KONST, A_ZERO = 0, 4, 6, 7


def tev(s, coord, tmap, color, alpha, aop=(0, 0, 0), swap=(0, 0), ind=None):
    """color/alpha = (a, b, c, d); aop = (op, scale, bias) for alpha; colour op ADD x1."""
    c = [('GXSetTevOrder', s, coord, tmap, 0xFF), ('GXSetTevSwapMode', s, *swap),
         ('GXSetTevColorIn', s, *color), ('GXSetTevColorOp', s, 0, 0, 0, 1, 0),
         ('GXSetTevAlphaIn', s, *alpha), ('GXSetTevKAlphaSel', s, 0),
         ('GXSetTevAlphaOp', s, aop[0], aop[2], aop[1], 1, 0)]
    if ind is None:
        c.append(('GXSetTevDirect', s))
    else:
        c.append(('GXSetTevIndirect', s, 0, 0, 7, 1, 0, 0, 0, 0, 0))   # ind stage 0, 8-bit, bias STU, ITM_0
    return c


def build_asset(tpl_len, first_rgb):
    cam = L.camera(); Gd = L.globe_grid(cam); GG = L.galaxy_grid(cam)
    cov, cov_mtx, (cx0, cy0, cw, ch) = L.coverage_tex(cam)
    b = Blob(tpl_len + 64); tex = {}
    # textures --------------------------------------------------------
    W = L.EARTH_MAP
    earth = np.asarray(PI.open(L.HERE / f'maps/earth_{W}.png').convert('RGB'), np.float64)
    lv = mips(earth, 7); tex['earth'] = (b.add('earth', b''.join(cmpr(q8(l / 255)) for l in lv)), W, W // 2, 14, (1, 0), 7)
    em = np.asarray(PI.open(L.HERE / f'maps/emboss_{W}.png').convert('LA'), np.float64)
    lv = mips(em, 7)[1:]                                            # 512x256 bump map (memory: same heap as r3)
    tex['emboss'] = (b.add('emboss', b''.join(ia8_tiles(q8(l[..., 0] / 255), q8(l[..., 1] / 255)) for l in lv)), W // 2, W // 4, 3, (1, 0), 6)
    T = L.textures()
    tex['light'] = (b.add('light', ia8_tiles(q8(T['light'][..., 0]), q8(T['light'][..., 1]))), 64, 64, 3, (0, 0), 1)
    tex['edge'] = (b.add('edge', i8_tiles(q8(T['edge'][..., 0]))), 64, 64, 1, (0, 0), 1)
    tex['cov'] = (b.add('cov', i8_tiles(q8(cov))), cw, ch, 1, (0, 0), 1)
    lum = np.concatenate([q8(T['luminous'][..., :3]), q8(T['luminous'][..., 3:])], -1)
    tex['luminous'] = (b.add('luminous', rgba8_tiles(lum)), 64, 8, 6, (0, 0), 1)
    for n in ('galaxy3_2s', 'galaxy3_3s', 'kumot'):
        raw, w, h = tex0_raw(L.HERE / f'x-earth/galaxy.d/Textures(NW4R)/{n}')
        tex[n] = (b.add(n, raw), w, h, 1, (1, 1), 1)
    glow = np.concatenate([q8(T['glow']), np.full(T['glow'].shape[:2] + (1,), 255, np.uint8)], -1)
    tex['glow'] = (b.add('glow', rgba8_tiles(glow)), 16, 32, 6, (0, 0), 1)
    for n in ('c0', 'c1'):
        px = np.broadcast_to(np.concatenate([q8(T[n]), [255]]).astype(np.uint8), (4, 4, 4))
        tex[n] = (b.add(n, rgba8_tiles(np.array(px))), 4, 4, 6, (0, 0), 1)
    # texture objects -------------------------------------------------
    init = []
    for n, (off, w, h, fmt, (ws, wt), lvls) in tex.items():
        o = b.add('obj_' + n, bytes(32))
        init.append(('GXInitTexObj', A(o), A(off), w, h, fmt, ws, wt, int(lvls > 1)))
        if lvls > 1:
            init.append(('GXInitTexObjLOD', A(o), 5, 1, 0, 0, 0, F(lvls - 1), F(EARTH_LOD_BIAS)))
        else:
            init.append(('GXInitTexObjLOD', A(o), 1, 1, 0, 0, 0))
    obj = lambda n: A(b.offs['obj_' + n])
    # matrices ----------------------------------------------------------
    mt = {'proj': [[2 / 512, 0, 0, -1], [0, -2 / 384, 0, 1], [0, 0, -1, -0.5], [0, 0, 0, 1]],
          'ident': [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]],
          'light': L.light_mtx()[:3], 'edge': L.EDGE_MTX[:3], 'cov': cov_mtx,
          'ind_earth': [[0.5, 0, 0], [0, 0.5, 0]], 'ind_galaxy': [[0.783203125, 0, 0], [0, 0.783203125, 0]]}
    for n, m in mt.items():
        b.add('m_' + n, f32s(m), 4)
    m = lambda n: A(b.offs['m_' + n])
    # animated matrices: earth rotation (phase) and the six galaxy layers (galaxy time)
    anims = []
    rot0 = np.array(mt['ident'], np.float64); kp = np.zeros((3, 4)); kp[0, 3] = -1
    anims.append(('rot', rot0, kp, np.zeros((3, 4))))
    for k in range(6):
        g0 = L.galaxy_layer_mtx(k, 0.0); g1 = L.galaxy_layer_mtx(k, 1.0)
        anims.append((f'gal{k}', g0, np.zeros((3, 4)), g1 - g0))
    for n, base, p_, t_ in anims:
        b.add('d_' + n, f32s(base), 4)
    table = b''.join(struct.pack('>I', b.offs['d_' + n]) + f32s(base) + f32s(p_) + f32s(t_) for n, base, p_, t_ in anims)
    anim_off = b.add('anim', table, 4)
    d = lambda n: A(b.offs['d_' + n])
    # display lists -----------------------------------------------------
    dls = {'galaxy': dl_pad(strips_galaxy(GG)), 'globe': dl_pad(strips_globe(Gd)), 'halo': dl_pad(fan_halo(*L.halo_fan(cam)))}
    for n, dl in dls.items():
        b.add('dl_' + n, dl)
    dl = lambda n: (A(b.offs['dl_' + n]), len(dls[n]))
    # draw script ---------------------------------------------------------
    draw = [('GXSetScissor', 0, 0, 512, 384), ('GXSetProjection', m('proj'), 1),
            ('GXLoadPosMtxImm', m('ident'), 27), ('GXSetCurrentMtx', 27),
            ('GXSetNumChans', 0), ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0),
            ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1)]
    # pass 1: galaxy
    draw += [('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 13, 1),
             ('GXSetVtxAttrFmt', 7, 9, 0, 3, 4), ('GXSetVtxAttrFmt', 7, 13, 1, 3, 13), ('GXSetNumTexGens', 7)]
    for k in range(6):
        draw += [('GXSetTexCoordGen2', k, 1, 4, 42 + 3 * k, 0, 125), ('GXLoadTexMtxImm', d(f'gal{k}'), 42 + 3 * k, 1)]
    draw += [('GXSetTexCoordGen2', 6, 1, 4, 60, 0, 125)]
    for n, mp in (('galaxy3_2s', 0), ('galaxy3_3s', 1), ('kumot', 2), ('glow', 3), ('c0', 4), ('c1', 5)):
        draw.append(('GXLoadTexObj', obj(n), mp))
    draw += [('GXSetNumIndStages', 1), ('GXSetIndTexOrder', 0, 5, 2), ('GXSetIndTexCoordScale', 0, 0, 0),
             ('GXSetIndTexMtx', 1, m('ind_galaxy'), 0xFFFFFFFD), ('GXSetNumTevStages', 7)]
    draw += tev(0, 2, 2, (ZERO, ZERO, ZERO, ZERO), (A_KONST, A_ZERO, A_TEXA, A_ZERO))              # A = 1 - k2
    draw += tev(1, 3, 2, (ZERO, ZERO, ZERO, ZERO), (A_ZERO, A_TEXA, A_PREV, A_ZERO), ind=1)         # A = k3w * (1-k2) = m
    draw += tev(2, 6, 4, (TEXC, ZERO, APREV, ZERO), (A_ZERO, A_ZERO, A_ZERO, A_PREV))               # C = C0 (1-m)
    draw += tev(3, 6, 5, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))              # C += C1 m
    draw += tev(4, 0, 0, (ZERO, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_TEXA))               # A = stars 1
    draw += tev(5, 1, 1, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))              # C += stars1*stars2
    draw += tev(6, 4, 3, (TEXC, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_KONST), ind=1)       # C += glow (warped)
    draw += [('GXCallDisplayList', *dl('galaxy'))]
    # pass 2: earth
    draw += [('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 10, 1), ('GXSetVtxDesc', 13, 1),
             ('GXSetVtxAttrFmt', 7, 9, 0, 3, 4), ('GXSetVtxAttrFmt', 7, 10, 0, 3, 14), ('GXSetVtxAttrFmt', 7, 13, 1, 3, 13),
             ('GXSetNumTexGens', 5),
             ('GXSetTexCoordGen2', 0, 1, 4, 30, 0, 125), ('GXSetTexCoordGen2', 1, 1, 4, 30, 0, 125),
             ('GXSetTexCoordGen2', 2, 1, 1, 33, 0, 125), ('GXSetTexCoordGen2', 3, 1, 1, 36, 0, 125),
             ('GXSetTexCoordGen2', 4, 1, 0, 39, 0, 125),
             ('GXLoadTexMtxImm', d('rot'), 30, 1), ('GXLoadTexMtxImm', m('light'), 33, 1),
             ('GXLoadTexMtxImm', m('edge'), 36, 1), ('GXLoadTexMtxImm', m('cov'), 39, 1)]
    for n, mp in (('earth', 0), ('emboss', 1), ('light', 2), ('edge', 3), ('cov', 4)):
        draw.append(('GXLoadTexObj', obj(n), mp))
    draw += [('GXSetIndTexOrder', 0, 1, 1), ('GXSetIndTexCoordScale', 0, 0, 0), ('GXSetIndTexMtx', 1, m('ind_earth'), 1),
             ('GXSetTevSwapModeTable', 1, 0, 1, 2, 0)]                                              # swap 1 = R G B R
    draw += tev(0, 3, 3, (ZERO, ZERO, ZERO, ZERO), (A_ZERO, A_ZERO, A_ZERO, A_TEXA))               # A = edge
    draw += tev(1, 2, 2, (TEXC, ZERO, APREV, ZERO), (A_ZERO, A_ZERO, A_ZERO, A_PREV), ind=1)        # C = bumped (1-edge)
    draw += tev(2, 2, 2, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))              # C += light * edge
    draw += tev(3, 0, 0, (ZERO, TEXC, CPREV, ZERO), (A_ZERO, A_ZERO, A_ZERO, A_TEXA), aop=(0, 2, 0), swap=(0, 1))  # C = earth*C; A = 4R
    draw += tev(4, 2, 2, (ZERO, ZERO, ZERO, CPREV), (A_PREV, A_ZERO, A_ZERO, A_KONST), aop=(1, 2, 0))  # A = 4 (1 - A)
    draw += tev(5, 2, 2, (ZERO, TEXA, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))              # C += ocean * spec
    draw += tev(6, 4, 4, (ZERO, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_TEXA))               # A = coverage
    draw += [('GXSetBlendMode', 1, 4, 5, 0), ('GXSetAlphaUpdate', 0), ('GXCallDisplayList', *dl('globe')),
             ('GXSetTevSwapModeTable', 1, 0, 0, 0, 3), ('GXSetTevSwapMode', 3, 0, 0)]                  # restore SDK default
    # pass 3: halo
    draw += [('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 13, 1),
             ('GXSetVtxAttrFmt', 7, 9, 0, 3, 4), ('GXSetVtxAttrFmt', 7, 13, 1, 3, 12),
             ('GXSetNumTexGens', 1), ('GXSetTexCoordGen2', 0, 1, 4, 60, 0, 125), ('GXLoadTexObj', obj('luminous'), 0),
             ('GXSetNumIndStages', 0), ('GXSetNumTevStages', 1)]
    draw += tev(0, 0, 0, (ZERO, ZERO, ZERO, TEXC), (A_ZERO, A_ZERO, A_ZERO, A_TEXA))
    draw += [('GXCallDisplayList', *dl('halo'))]
    # leave GX as the menu expects: no blending, all TEV stages direct
    draw += [('GXSetBlendMode', 0, 1, 0, 0), ('GXSetAlphaUpdate', 1)] + [('GXSetTevDirect', s) for s in range(7)]
    return b, init, draw, anim_off, len(anims), dict(tex={k: v[1:4] for k, v in tex.items()}, dl_bytes={k: len(v) for k, v in dls.items()},
                                                     globe_vertices=sum(1 for _ in range(0)), coverage_box=(cx0, cy0, cw, ch))


def script(calls, addr):
    out = b''
    for name, *args in calls:
        assert len(args) <= 10, name
        out += struct.pack('>II', len(args), addr[name]) + b''.join(struct.pack('>I', a & 0xFFFFFFFF) for a in args)
    return out


def glbg(tpl_len, addr):
    b, init, draw, anim_off, nanim, info = build_asset(tpl_len, None)
    si = b.add('init', script(init, addr), 4); sd = b.add('draw', script(draw, addr), 4)
    hdr = b'GLBG0002' + struct.pack('>IIIIIII', 1, si, len(script(init, addr)), sd, len(script(draw, addr)), anim_off, nanim)
    hdr += bytes(64 - len(hdr))
    return hdr + bytes(b.body), info


def first_frame():
    return q8(L.simulate(0.0, 0.0))


def build(profile):
    p = bp.load_profile(profile)
    out = OUT_ROOT / profile; out.mkdir(parents=True, exist_ok=True)
    gx, frame_end, gxdata = gx_addresses(profile)
    report = {'profile': profile}
    original, outer, edits, BOARD_KEY = bp.themed_outer(p, report)
    channel = G.unpack(edits[bp.CHAN]); board = G.unpack(edits[BOARD_KEY])
    first = first_frame()
    PI.fromarray(first).save(out / 'first-frame.png')
    ct = G.make_tpl(G.files(channel)[bp.CK], 512, 384, 14, cmpr(first))
    full = np.concatenate([first, np.full((384, 512, 1), 255, np.uint8)], -1)
    bt = G.make_tpl(G.files(board)[bp.BK], 512, 384, 6, rgba8_tiles(full))
    assert len(bt) == 64 + 786432
    block, info = glbg(len(bt), gx)
    asset = bt + block
    assert asset[len(bt) + 36:len(bt) + 40] == bytes(4)                  # init mark slot (player writes 'INIT')
    (out / 'asset.bin').write_bytes(asset)
    heap = BOARD_HEAP                                               # identical to r3: channels keep their memory
    assert HEAP_OTHER + len(asset) + HEAP_SPARE <= heap, ('asset too large for the r3 board heap', len(asset))
    (out / 'profile.h').write_text(G.header(p, gx, frame_end, gxdata, 6, heap))
    for n in ('heap_shim.S', 'globe.ld'):
        shutil.copyfile(ROOT / 'src' / n, out / n)
    from board_transition import fix_board_transition, fix_board_pan
    ak = 'arc/anim/my_IplTop_a.brlan'; newanim = fix_board_transition(G.files(channel)[ak])
    blk, bak = 'arc/blyt/my_IplTop_c.brlyt', 'arc/anim/my_IplTop_c.brlan'
    bl, ba, _ = fix_board_pan(G.files(board)[blk], G.files(board)[bak])
    newch = G.u8_rebuild(channel, {bp.CK: ct, ak: newanim})
    newbo = G.u8_rebuild(board, {bp.BK: asset, blk: bl, bak: ba})
    other = {k: v for k, v in edits.items() if k not in (bp.CHAN, BOARD_KEY)}
    csm = G.u8_rebuild(original, {**other, bp.CHAN: newch, BOARD_KEY: newbo})
    name = f'MKWii Globe MKW Look GPU v{p["version"]}.csm'; (out / name).write_bytes(csm)
    rep = {'profile': profile, 'csm': name, 'csm_sha256': hashlib.sha256(csm).hexdigest(), 'asset_bytes': len(asset),
           'board_heap': hex(heap), 'frame_end': hex(frame_end), 'gxdata_ptr': hex(gxdata),
           'gx': {k: hex(v) for k, v in gx.items()}, 'theme_edits_applied': report['theme_edits_applied'], **info}
    (out / 'build.json').write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: rep[k] for k in ('profile', 'asset_bytes', 'board_heap', 'dl_bytes')}))


if __name__ == '__main__':
    for pid in sys.argv[1:]:
        build(pid)

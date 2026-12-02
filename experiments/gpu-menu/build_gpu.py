"""Build the experimental GPU-rendered globe for one profile (v610 first).

Outputs (experiments/gpu-menu/build/<profile>/):
  player.bin/.elf, profile.h, MKWii Globe GPU - <ver>.csm, priiloader-section.ini,
  EMULATOR-ONLY-boot.app, build.json
GX SDK addresses are mapped from the v610 reference with the same checked
matcher as the existing hooks; the frame-end hook is the single bl GXCopyDisp.
"""
import sys, json, struct, subprocess, shutil, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
E = ROOT / 'experiments'
sys.path[:0] = [str(ROOT / 'tools'), str(E / 'lookup')]
import numpy as np
import build_profile as bp
from ppcmatch import Image, find_unique, branch_target
import intmodel as I
from menu_exec import decrypt_body, reencrypt
from u8 import u8_rebuild
from converter import files, unpack
from ash import ash_compress
from texenc import make_tpl

# v610 reference GX addresses (named via Dolphin's signature DB, ambiguous ones
# resolved by SDK source order and verified by the registers they write).
GX610 = {
    'GXSetViewport': 0x815493B0, 'GXGetViewportv': 0x815493DC, 'GXSetScissor': 0x8154942C, 'GXGetScissor': 0x81549494,
    'GXSetProjection': 0x815490B4, 'GXSetProjectionv': 0x81549118, 'GXGetProjectionv': 0x81549164,
    'GXLoadPosMtxImm': 0x815491A4, 'GXSetCurrentMtx': 0x8154924C, 'GXLoadTexMtxImm': 0x8154926C,
    'GXClearVtxDesc': 0x81544D50, 'GXSetVtxDesc': 0x81544910, 'GXSetVtxAttrFmt': 0x81544D84,
    'GXSetNumChans': 0x81546E48, 'GXSetNumTexGens': 0x815453E0, 'GXSetTexCoordGen2': 0x815451B8,
    'GXSetNumIndStages': 0x8154815C, 'GXSetTevDirect': 0x8154817C, 'GXSetNumTevStages': 0x81548878,
    'GXSetTevOrder': 0x8154871C, 'GXSetTevColorIn': 0x815482B0, 'GXSetTevAlphaIn': 0x815482F0,
    'GXSetTevColorOp': 0x81548330, 'GXSetTevAlphaOp': 0x81548388, 'GXSetTevKAlphaSel': 0x81548550,
    'GXSetTevSwapMode': 0x815485A0, 'GXInitTexObj': 0x815470F4, 'GXInitTexObjLOD': 0x81547348,
    'GXLoadTexObj': 0x81547630, 'GXSetZMode': 0x81548C94, 'GXSetBlendMode': 0x81548BEC,
    'GXSetAlphaCompare': 0x81548658, 'GXSetColorUpdate': 0x81548C3C, 'GXSetAlphaUpdate': 0x81548C68,
    'GXSetCullMode': 0x81546140, 'GXCallDisplayList': 0x81548FFC, 'GXSetCopyFilter': 0x8154673C,
    'GXSetTexCopySrc': 0x81546200, 'GXSetTexCopyDst': 0x81546264, 'GXCopyTex': 0x81546A70,
    'GXPixModeSync': 0x815458F8, 'GXInvalidateTexAll': 0x81547814, 'GXCopyDisp': 0x81546934,
    'GetRenderMode': 0x81335E74,
}
FRAME_END_610 = 0x8133E4A4          # bl GXCopyDisp in the menu's frame-end routine
GENMODE, MATIDX = 596, 128           # __GXData shadow offsets (verified in GXSetCullMode/GXSetCurrentMtx)
CHANNEL_SCAN = 0x12C000              # ChannelSelect frame heap (measured in Dolphin)
GPU_BOARD_HEAP = 0x340000            # measured: 3,067,572 used at the grid -> ~340 KB spare (old build had 86 KB)
# BGM variant: RGB565 wallpaper (the menu EFB is RGBA6 with hardware dither) and a tighter board heap,
# to pay for the larger sound heap.
BGM_BOARD_HEAP = 0x2B4000            # ~2.67 MB used at the grid -> ~160 KB spare (release ran with 86 KB)
SOUND_HEAP_610 = 0x81333344          # lis r3,0x32 ; lwz r4,4(r30) ; addi r3,r3,0x5800 ; li r5,2
SOUND_HEAP_WORDS = (0x3C600032, 0x809E0004, 0x38635800, 0x38A00002)
SOUND_HEAP_STOCK = 0x325800
SOUND_HEAP_MARGIN = 0x8000
STEP = 2


def gx_addresses(profile):
    ref = Image('vwii-610-eur'); img = Image(profile)
    out = {n: find_unique(ref, a, img)[0] for n, a in GX610.items()}
    frame_end = find_unique(ref, FRAME_END_610, img)[0]
    assert branch_target(img, frame_end) == out['GXCopyDisp']
    # __GXData pointer: the lwz rX,-d(r2) at the top of GXSetCullMode, r2 from boot code.
    w = img.u32(out['GXSetCullMode']); assert w >> 26 == 32 and (w >> 16) & 31 == 2, hex(w)
    d = w & 0xFFFF; d = d - 0x10000 if d & 0x8000 else d
    r2 = sda2_base(img)
    return out, frame_end, (r2 + d) & 0xFFFFFFFF


def sda2_base(img):
    import numpy as np
    from ppcmatch import decode_address
    ws = img.words
    for i in np.nonzero(((ws >> 26) == 15) & (((ws >> 21) & 31) == 2) & (((ws >> 16) & 31) == 0))[0]:
        try:
            return decode_address(img, img.base + int(i) * 4)
        except LookupError:
            pass
    raise LookupError('r2 setup not found')


def rgba8_tiles(img3, w, h):
    out = bytearray(w * h * 4)
    for ty in range(0, h, 4):
        for tx in range(0, w, 4):
            base = ((ty // 4) * (w // 4) + tx // 4) * 64
            blk = img3[ty:ty + 4, tx:tx + 4].reshape(16, 3)
            out[base:base + 32:2] = bytes([255] * 16); out[base + 1:base + 32:2] = bytes(blk[:, 0])
            out[base + 32:base + 64:2] = bytes(blk[:, 1]); out[base + 33:base + 64:2] = bytes(blk[:, 2])
    return bytes(out)


def rgb565_tiles(map565):
    t = np.zeros(512 * 256, '>u2')
    for y in range(256):
        for x in range(512):
            t[((y >> 2) * 128 + (x >> 2)) * 16 + (y & 3) * 4 + (x & 3)] = map565[y, x]
    return t.tobytes()


def align32(b):
    return b + bytes(-len(b) % 32)


def display_lists(U16, V16, M):
    Uf = U16.astype(np.float64); Vf = V16.astype(np.float64)
    Uu = np.unwrap(Uf / 65536 * 2 * np.pi, axis=1) / (2 * np.pi) * 65536
    for y in range(I.H):
        c = np.nonzero(M[y])[0]
        if c.size:
            Uu[y, :c[0]] = Uu[y, c[0]]; Uu[y, c[-1] + 1:] = Uu[y, c[-1]]
            Vf[y, :c[0]] = Vf[y, c[0]]; Vf[y, c[-1] + 1:] = Vf[y, c[-1]]
    # Rows entirely outside the globe (above the north pole / below the south pole) copy the
    # nearest covered row, so edge triangles never interpolate across the whole map (polar specks).
    _cov = np.nonzero(M.any(1))[0]
    for _y in range(I.H):
        if not M[_y].any():
            _src = _cov[np.argmin(np.abs(_cov - _y))]
            Uu[_y] = Uu[_src]; Vf[_y] = Vf[_src]
    Uu -= np.floor(Uu.min() / 65536) * 65536          # keep s in [0, 2)
    cols, rows = I.W // STEP + 1, I.H // STEP + 1
    S = np.zeros((rows, cols), np.int32); T = np.zeros((rows, cols), np.int32)
    for j in range(rows):
        for i in range(cols):
            fx = min(max(STEP * i - 0.5, 0), I.W - 1.0); fy = min(max(STEP * j - 0.5, 0), I.H - 1.0)
            x0, y0 = int(fx), int(fy); x1, y1 = min(x0 + 1, I.W - 1), min(y0 + 1, I.H - 1); ax, ay = fx - x0, fy - y0
            bil = lambda F: (F[y0, x0] * (1 - ax) + F[y0, x1] * ax) * (1 - ay) + (F[y1, x0] * (1 - ax) + F[y1, x1] * ax) * ay
            S[j, i] = round((bil(Uu) + 64) / 65536 * 16384); T[j, i] = round((bil(Vf) + 128) / 65536 * 16384)
    assert S.min() >= -32768 and S.max() < 32768 and T.min() >= 0 and T.max() < 32768
    mesh = bytearray()
    for j in range(rows - 1):
        mesh += bytes([0x98 | 7]) + struct.pack('>H', cols * 2)
        for i in range(cols):
            for k in (0, 1):
                mesh += struct.pack('>hhhh', 144 + STEP * i, 40 + STEP * (j + k), S[j + k, i], T[j + k, i])
    bg = bytes([0x80 | 7]) + struct.pack('>H', 4) + b''.join(struct.pack('>hhhh', x, y, 0, 0) for x, y in ((0, 0), (512, 0), (512, 384), (0, 384)))
    return align32(bytes(bg)), align32(bytes(mesh)), len(bg), len(mesh)


# Earth map mipmaps (fix for single-pixel "green dot" aliasing at the rim: near the limb one
# screen pixel covers a wide strip of the planet, which a single bilinear sample cannot average).
EARTH_MIP_LEVELS = 10                 # 512x256 ... 1x1
EARTH_LOD_BIAS = -1.0                 # chosen in simulation: best PSNR, no rim specks, no over-blur


def rgb565_mip_chain(map565):
    """All mip levels, each RGB565 4x4-tiled and padded to whole tiles (GX texture layout)."""
    lvl = I.expand(map565).astype(np.float64)
    out = b''
    for L in range(EARTH_MIP_LEVELS):
        h, w = lvl.shape[:2]
        assert (w, h) == (max(1, 512 >> L), max(1, 256 >> L))
        q = np.clip(np.round(lvl), 0, 255).astype(np.int32)
        v = ((q[..., 0] >> 3) << 11) | ((q[..., 1] >> 2) << 5) | (q[..., 2] >> 3)
        th, tw = -(-h // 4), -(-w // 4)
        pad = np.zeros((th * 4, tw * 4), np.int32); pad[:h, :w] = v
        out += pad.reshape(th, 4, tw, 4).transpose(0, 2, 1, 3).reshape(-1).astype('>u2').tobytes()
        if h > 1 or w > 1:
            lvl = lvl.reshape(max(1, h // 2), h // max(1, h // 2), max(1, w // 2), w // max(1, w // 2), 3).mean((1, 3))
    assert len(out[:512 * 256 * 2]) == 512 * 256 * 2
    return out


def F(x):
    """IEEE bits of a float script argument (only words 6/7 of GXInitTexObjLOD are read as floats)."""
    bits = struct.unpack('>I', struct.pack('>f', x))[0]
    assert bits >> 28 not in (0xA, 0xB) or (bits & 0xFF) < 5, 'float word would be rejected as a bad object tag'
    return bits


def build_asset(base_cmpr, fmt=6):
    a8, b8, U16, V16, map565, M = I.load_model()
    # initial wallpaper = what the renderer draws at phase 0 (static outside the crop)
    from PIL import Image as PI
    import prototype as P
    full = np.asarray(PI.open(P.MASTER / 'frames30' / 'frame_0001.png').convert('RGB').resize((512, 384), PI.Resampling.LANCZOS)).copy()
    full[40:344, 144:368] = I.render_int(a8, b8, U16, V16, map565, 0).astype(np.uint8)
    tpl_data = rgb565_image_tiles(full) if fmt == 4 else rgba8_tiles(full, 512, 384)
    bg = base_cmpr; assert len(bg) == 98304
    earth = rgb565_mip_chain(map565)
    gain = rgba8_tiles(np.clip(a8, 0, 255).astype(np.uint8), 224, 304)
    offset = rgba8_tiles(np.clip(b8 + 128, 0, 255).astype(np.uint8), 224, 304)
    dl_bg, dl_mesh, nbg, nmesh = display_lists(U16, V16, M)
    return tpl_data, [bg, earth, gain, offset, dl_bg, dl_mesh], (len(dl_mesh), len(dl_bg))


FN = ['GXSetScissor', 'GXSetProjection', 'GXLoadPosMtxImm', 'GXSetCurrentMtx', 'GXLoadTexMtxImm', 'GXClearVtxDesc',
      'GXSetVtxDesc', 'GXSetVtxAttrFmt', 'GXSetNumChans', 'GXSetNumTexGens', 'GXSetTexCoordGen2', 'GXSetNumIndStages',
      'GXSetTevDirect', 'GXSetNumTevStages', 'GXSetTevOrder', 'GXSetTevColorIn', 'GXSetTevAlphaIn', 'GXSetTevColorOp',
      'GXSetTevAlphaOp', 'GXSetTevKAlphaSel', 'GXSetTevSwapMode', 'GXInitTexObj', 'GXInitTexObjLOD', 'GXLoadTexObj',
      'GXSetZMode', 'GXSetBlendMode', 'GXSetAlphaCompare', 'GXSetColorUpdate', 'GXSetAlphaUpdate', 'GXSetCullMode',
      'GXCallDisplayList', 'GXSetTexCopySrc', 'GXSetTexCopyDst', 'GXCopyTex', 'GXPixModeSync', 'GXInvalidateTexAll']
A = lambda off: 0xA0000000 | off            # asset-relative pointer
B = lambda k: 0xB0000000 | k                # payload object: 0 bg, 1 earth, 2 gain, 3 offset, 4 rot matrix


def script(calls):
    out = b''
    for name, *args in calls:
        out += struct.pack('>I', FN.index(name) | len(args) << 8) + b''.join(struct.pack('>I', a & 0xFFFFFFFF) for a in args)
    return out


def stage(s, coord, tmap, a, b, c, d, bias, scale, clamp):
    return [('GXSetTevDirect', s), ('GXSetTevSwapMode', s, 0, 0), ('GXSetTevOrder', s, coord, tmap, 0xFF),
            ('GXSetTevColorIn', s, a, b, c, d), ('GXSetTevColorOp', s, 0, bias, scale, clamp, 0),
            ('GXSetTevAlphaIn', s, 7, 7, 7, 6), ('GXSetTevKAlphaSel', s, 0), ('GXSetTevAlphaOp', s, 0, 0, 0, 1, 0)]


def glbg_block(tpl_len, parts, dl_sizes):
    """GLBG0001 | header(64): magic, version, init(off,size), draw(off,size) | data parts | matrices | scripts"""
    names = ['bg', 'earth', 'gain', 'offset', 'dl_bg', 'dl_mesh']
    off = tpl_len + 64; offs = {}; body = b''
    for n, part in zip(names, parts):
        assert off % 32 == 0; offs[n] = off; body += part; off += len(part)
    f = lambda m: b''.join(struct.pack('>f', v) for row in m for v in row)
    mats = {'proj': f([[2 / 512, 0, 0, -1], [0, -2 / 384, 0, 1], [0, 0, -1, -0.5], [0, 0, 0, 1]]),
            'ident': f([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]),
            'bgmtx': f([[1 / 512, 0, 0, 0], [0, 1 / 384, 0, 0], [0, 0, 1, 0]]),
            'cropmtx': f([[1 / 224, 0, 0, -144 / 224], [0, 1 / 304, 0, -40 / 304], [0, 0, 1, 0]])}
    for n, m in mats.items():
        offs[n] = off; body += m; off += len(m)
    init = script([('GXInitTexObj', B(0), A(offs['bg']), 512, 384, 14, 0, 0, 0), ('GXInitTexObjLOD', B(0), 0, 0, 0, 0, 0),
                   ('GXInitTexObj', B(1), A(offs['earth']), 512, 256, 4, 1, 0, 1),
                   ('GXInitTexObjLOD', B(1), 5, 1, 0, 0, 0, F(EARTH_MIP_LEVELS - 1), F(EARTH_LOD_BIAS)),  # LIN_MIP_LIN
                   ('GXInitTexObj', B(2), A(offs['gain']), 224, 304, 6, 0, 0, 0), ('GXInitTexObjLOD', B(2), 0, 0, 0, 0, 0),
                   ('GXInitTexObj', B(3), A(offs['offset']), 224, 304, 6, 0, 0, 0), ('GXInitTexObjLOD', B(3), 0, 0, 0, 0, 0)])
    draw = [('GXSetScissor', 0, 0, 512, 384), ('GXSetProjection', A(offs['proj']), 1),
            ('GXLoadPosMtxImm', A(offs['ident']), 27), ('GXSetCurrentMtx', 27),
            ('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 13, 1),
            ('GXSetVtxAttrFmt', 7, 9, 0, 3, 0), ('GXSetVtxAttrFmt', 7, 13, 1, 3, 14),
            ('GXSetNumChans', 0), ('GXSetNumIndStages', 0), ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0),
            ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1),
            # static background
            ('GXSetNumTexGens', 1), ('GXSetTexCoordGen2', 0, 1, 0, 51, 0, 125), ('GXLoadTexMtxImm', A(offs['bgmtx']), 51, 1),
            ('GXLoadTexObj', B(0), 3), ('GXSetNumTevStages', 1), *stage(0, 0, 3, 15, 15, 15, 8, 0, 0, 1),
            ('GXCallDisplayList', A(offs['dl_bg']), len(parts[4])),
            # globe: earth(U - phase, V) * gain * 2 + 2 * offset - 1
            ('GXSetNumTexGens', 2), ('GXSetTexCoordGen2', 0, 1, 4, 54, 0, 125), ('GXLoadTexMtxImm', B(4), 54, 1),
            ('GXSetTexCoordGen2', 1, 1, 0, 57, 0, 125), ('GXLoadTexMtxImm', A(offs['cropmtx']), 57, 1),
            ('GXLoadTexObj', B(1), 0), ('GXLoadTexObj', B(2), 1), ('GXLoadTexObj', B(3), 2), ('GXSetNumTevStages', 4),
            *stage(0, 0, 0, 15, 15, 15, 8, 0, 0, 1), *stage(1, 1, 1, 15, 0, 8, 15, 0, 1, 0),
            *stage(2, 1, 2, 15, 8, 12, 0, 2, 0, 0), *stage(3, 1, 2, 15, 8, 12, 0, 2, 0, 1),
            ('GXCallDisplayList', A(offs['dl_mesh']), len(parts[5]))]
    draw = script(draw)
    offs['init'] = off; body += init; off += len(init)
    offs['draw'] = off; body += draw; off += len(draw)
    hdr = b'GLBG0001' + struct.pack('>IIIII', 1, offs['init'], len(init), offs['draw'], len(draw))
    hdr += bytes(64 - len(hdr))
    return hdr + body


def header(p, gx, frame_end, gxdata, fmt=6, heap=GPU_BOARD_HEAP):
    h = bp.profile_header(p).replace('#define BOARD_HEAP_SIZE 0x4d0000', f'#define BOARD_HEAP_SIZE {heap:#x}')
    h += ''.join(f'#define FN_{n} {a:#x}\n' for n, a in gx.items())
    h += f'#define GXDATA_PTR {gxdata:#x}\n#define GXDATA_GENMODE {GENMODE}\n#define GXDATA_MATIDX {MATIDX}\n'
    h += f'#define CHANNEL_SCAN_BYTES {CHANNEL_SCAN:#x}\n#define BOARD_TEX_FMT {fmt}\n'
    return h


def rgb565_image_tiles(img3):
    v = ((img3[..., 0].astype(np.int32) >> 3) << 11) | ((img3[..., 1].astype(np.int32) >> 2) << 5) | (img3[..., 2].astype(np.int32) >> 3)
    t = v.reshape(96, 4, 128, 4).transpose(0, 2, 1, 3).reshape(-1)
    return t.astype('>u2').tobytes()


def sound_heap_hook(profile, growth):
    """Map the sound-heap size instruction pair and build its replacement (exact words required)."""
    ref = Image('vwii-610-eur'); img = Image(profile)
    site = find_unique(ref, SOUND_HEAP_610, img)[0]
    words = tuple(img.u32(site + 4 * i) for i in range(4))
    assert words == SOUND_HEAP_WORDS, (profile, [hex(w) for w in words])
    size = SOUND_HEAP_STOCK + ((growth + SOUND_HEAP_MARGIN + 0xFF) & ~0xFF)
    hi = (size + 0x8000) >> 16; lo = size - (hi << 16)
    patch = struct.pack('>III', 0x3C600000 | hi, SOUND_HEAP_WORDS[1], 0x38630000 | (lo & 0xFFFF))
    assert (hi << 16) + (lo - 0x10000 if lo & 0x8000 else lo) == size or (hi << 16) + lo == size
    return site, patch, size


# Fixed clock: ChannelSelect draws the clock layout three times, once at each of the
# anchors N_Clock0/1/2 (x = -640/0/+640, y = -92, inside the scrolling N_ChAll).
# Draw it once (loop count 3 -> 1) and store x = 0.0 instead of the anchor's x, keeping
# the anchor's y so the clock still follows the vertical slide into the message board.
CLOCK_LOOP_610 = 0x813AB8D4          # cmpwi r27,3  (loop over N_Clock0..2)
CLOCK_X_610 = 0x813B1628             # stfs f1,44(r3)  (pane translation x <- anchor x)
CLOCK_F0_LOAD_610 = 0x813B1624       # lfs f0,-31328(r2)  (0.0, also used for z)


def clock_hooks(profile):
    ref = Image('vwii-610-eur'); img = Image(profile)
    loop = find_unique(ref, CLOCK_LOOP_610, img)[0]
    store = find_unique(ref, CLOCK_X_610, img)[0]
    load = find_unique(ref, CLOCK_F0_LOAD_610, img)[0]
    assert img.u32(loop) == 0x2C1B0003, (profile, hex(img.u32(loop)))
    assert img.u32(store) == 0xD023002C, (profile, hex(img.u32(store)))
    lw = img.u32(load); assert lw >> 16 == 0xC002, hex(lw)                  # lfs f0,d(r2)
    d = lw & 0xFFFF; d = d - 0x10000 if d & 0x8000 else d
    const = img.u32((sda2_base(img) + d) & 0xFFFFFFFF)
    assert const == 0, (profile, 'f0 constant is not 0.0', hex(const))
    assert load + 4 == store - 4 or load < store                            # f0 loaded before the store
    return {'clock_loop': (loop, struct.pack('>I', 0x2C1B0001), 2), 'clock_x': (store, struct.pack('>I', 0xD003002C), 2)}


def build(profile, bgm=None):
    p = bp.load_profile(profile)
    fmt, heap = (4, BGM_BOARD_HEAP) if bgm else (6, GPU_BOARD_HEAP)
    out = E / 'gpu-menu' / ('build-bgm' if bgm else 'build') / profile; out.mkdir(parents=True, exist_ok=True)
    gx, frame_end, gxdata = gx_addresses(profile)
    (out / 'profile.h').write_text(header(p, gx, frame_end, gxdata, fmt, heap))
    shutil.copyfile(ROOT / 'src/player_gpu.c', out / 'player.c')
    for n in ('heap_shim.S', 'globe.ld'):
        shutil.copyfile(ROOT / 'src' / n, out / n)
    subprocess.run([bp.DKP + 'gcc', *bp.CFLAGS, '-I', str(out), '-Wl,-T,' + str(out / 'globe.ld'), '-o', str(out / 'player.elf'),
                    str(out / 'player.c'), str(out / 'heap_shim.S'), '-lgcc'], check=True)
    subprocess.run([bp.DKP + 'objcopy', '-O', 'binary', str(out / 'player.elf'), str(out / 'player.bin')], check=True)
    sym = {l.split()[2]: int(l.split()[0], 16) for l in subprocess.check_output([bp.DKP + 'nm', '-n', str(out / 'player.elf')], text=True).splitlines() if len(l.split()) == 3}
    payload = (out / 'player.bin').read_bytes(); payload += bytes(-len(payload) % 32)
    assert sym['globe_draw'] == 0x80002000 and 0x80002000 + len(payload) <= 0x80003000, ('payload', len(payload))
    # CSM
    report = {'profile': profile}
    original, outer, edits, BOARD_KEY = bp.themed_outer(p, report)
    channel = unpack(edits[bp.CHAN]); board = unpack(edits[BOARD_KEY])
    first = np.asarray(bp.Image_open(bp.MASTER, None)).copy()
    base = subprocess.check_output([str((bp.MASTER / 'cmpr_hq.exe').resolve()), '512', '384', '1'], input=first.tobytes())
    ct = make_tpl(files(channel)[bp.CK], 512, 384, 14, base)          # static CMPR; re-pointed at runtime
    tpl_data, parts, dls = build_asset(base, fmt)
    bt = make_tpl(files(board)[bp.BK], 512, 384, fmt, tpl_data)
    assert len(bt) == 64 + (393216 if fmt == 4 else 786432)
    asset = bt + glbg_block(len(bt), parts, dls)
    from board_transition import fix_board_transition, fix_board_pan
    ak = 'arc/anim/my_IplTop_a.brlan'; newanim = fix_board_transition(files(channel)[ak])
    blk, bak = 'arc/blyt/my_IplTop_c.brlyt', 'arc/anim/my_IplTop_c.brlan'
    bl, ba, _ = fix_board_pan(files(board)[blk], files(board)[bak])
    newch = u8_rebuild(channel, {bp.CK: ct, ak: newanim})
    newbo = u8_rebuild(board, {bp.BK: asset, blk: bl, bak: ba})
    other = {k: v for k, v in edits.items() if k not in (bp.CHAN, BOARD_KEY)}
    sound = {}
    if bgm:
        sys.path.insert(0, str(E / 'bgm')); import bgm as BG
        stock = outer['sound/IplSound.brsar']
        assert hashlib.sha256(stock).hexdigest() in BG.STOCK_SHA256, 'unverified sound archive for this profile'
        new_brsar, bgm_info = BG.build(stock, bgm)
        sound = {'sound/IplSound.brsar': new_brsar}
    csm = u8_rebuild(original, {**other, bp.CHAN: newch, BOARD_KEY: newbo, **sound})
    name = (f'MKWii Globe GPU BGM TEST v{p["version"]}.csm' if bgm else f'MKWii Globe GPU TEST v{p["version"]}.csm'); (out / name).write_bytes(csm)
    # Priiloader section: heap, board slot, channel slot, frame end (ordered by file position)
    buf = bp.priiloader_buffer(p)
    fo = (lambda a: a - 0x81330100 + 0x600) if p['console'] == 'vWii' else (lambda a: a - 0x8132FFE0 + 0x500)
    br = lambda s, d, link=False: 0x48000000 | ((d - s) & 0x3FFFFFC) | int(link)
    hooks = {'heap': (p['code']['heap_hook'], struct.pack('>I', br(p['code']['heap_hook'], sym['heap_shim'], True)), 4),
             'board': (p['data']['board_vtable'] + 0x44, struct.pack('>I', sym['board_draw']), 2),
             'channel': (p['data']['channel_vtable'] + 0x44, struct.pack('>I', 0x80002000), 4),
             'frame_end': (frame_end, struct.pack('>I', br(frame_end, sym['copydisp_hook'], True)), 4)}
    if bgm:
        site, sp, sound_heap = sound_heap_hook(profile, bgm_info['group_audio_growth'])
        hooks['sound_heap'] = (site, sp, 4)
        hooks.update(clock_hooks(profile))
    title = f'MKWii Globe GPU BGM v{p["version"]} TEST' if bgm else f'MKWii Globe GPU v{p["version"]} TEST'
    lines = [f'[{title}]', f'minversion={p["version"]}', f'maxversion={p["version"]}', f'amount={len(hooks) + 1}',
             'offset=0x80002000'] + ['patch=' + bp.words(payload[i:i + 1024]) for i in range(0, len(payload), 1024)]
    order = []
    for name_, (addr, patch, n) in sorted(hooks.items(), key=lambda kv: fo(kv[1][0])):
        off = fo(addr)
        while not (buf.find(bytes(buf[off:off + 4 * n])) == off and buf.find(bytes(buf[off:off + 4 * n]), off + 1) < 0):
            n += 1; assert n <= 8
        lines += ['hash=' + bp.words(bytes(buf[off:off + 4 * n])), 'patch=' + bp.words(patch)]
        order.append((name_, hex(addr)))
    ini = '\r\n'.join(lines) + '\r\n'
    assert max(map(len, lines)) < 0x2000 - 32, 'Priiloader line limit'
    (out / 'priiloader-section.ini').write_bytes(ini.encode())
    # Emulator-only harness: same writes, self-applied
    patches = {'heap': hooks['heap'][1], 'board': hooks['board'][1], 'channel': hooks['channel'][1]}
    where, writes = bp.build_harness(p, payload, patches, out)
    harness = bytearray((out / 'EMULATOR-ONLY-boot.app').read_bytes())
    if p['console'] == 'vWii':
        body = bytearray(decrypt_body(bytes(harness)))
        body[frame_end - 0x81330100:frame_end - 0x81330100 + 4] = hooks['frame_end'][1]
        harness = reencrypt(bytes(harness), bytes(body))
    else:
        harness[fo(frame_end):fo(frame_end) + 4] = hooks['frame_end'][1]
    if bgm:
        extra = [(site, sp)] + [(hooks[k][0], hooks[k][1]) for k in ('clock_loop', 'clock_x')]
        if p['console'] == 'vWii':
            body = bytearray(decrypt_body(bytes(harness)))
            for a_, w_ in extra:
                body[a_ - 0x81330100:a_ - 0x81330100 + len(w_)] = w_
            harness = bytearray(reencrypt(bytes(harness), bytes(body)))
        else:
            for a_, w_ in extra:
                harness[fo(a_):fo(a_) + len(w_)] = w_
    (out / 'EMULATOR-ONLY-boot.app').write_bytes(bytes(harness))
    rep = {'profile': profile, 'payload_bytes': len(payload), 'asset_bytes': len(asset), 'old_asset_bytes': 3726136 + 135360,
           'board_archive_bytes': len(newbo), 'channel_archive_bytes': len(newch), 'csm': name,
           'csm_sha256': hashlib.sha256(csm).hexdigest(), 'priiloader_order': order, 'frame_end': hex(frame_end),
           'gxdata_ptr': hex(gxdata), 'symbols': {k: hex(v) for k, v in sym.items() if not k.startswith('_')},
           'theme_edits_applied': report['theme_edits_applied'], 'board_tex_fmt': fmt, 'board_heap': hex(heap)}
    if bgm:
        rep.update({'bgm': bgm_info, 'sound_heap': hex(sound_heap), 'sound_heap_stock': hex(SOUND_HEAP_STOCK)})
    (out / 'build.json').write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: rep[k] for k in ('payload_bytes', 'asset_bytes', 'board_archive_bytes', 'priiloader_order', 'gxdata_ptr')}))


if __name__ == '__main__':
    args = sys.argv[1:]; bgm = None
    if '--bgm' in args:
        i = args.index('--bgm'); mp3 = Path(args[i + 1]); del args[i:i + 2]
        sys.path.insert(0, str(E / 'bgm')); import bgm as BG
        _, bgm = BG.encode(mp3, E / 'bgm' / 'work')
    for pid in args:
        build(pid, bgm)

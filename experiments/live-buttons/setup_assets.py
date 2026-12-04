"""Data blob for the Wii Settings background: static MKW galaxy (RGB565 512x384) + giant SMG Luma.

Reuses the hardware-proven Live Buttons draw path (direct POS_XY S16 Q4 + CLR0 + 3x S16 Q13 texcoords
in VAT7, CPU projection, source J3D TEV materials), only at 512x384 instead of 96x96.
Header (128 words, 'SLUM'):
  2 blob size   3,4 init script     5,6 background script    11 trig table (256 sin/cos)
  12 cx*16  13 cy*16  14 y scale*16 (28 = x scale*16)  15 W  16 H  17 bob amplitude*16  18 turn seconds  19 bob seconds
  20 init done (runtime)  21 visible this frame (runtime)  22 model table [mesh table, mesh count]
  23 render count  24 error count  25 last tick  26 phase remainder  27 bob remainder  31 restore no-op DL
"""
import sys, struct, math
from pathlib import Path
import numpy as np
from PIL import Image
R = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(R / 'experiments/mkw-globe'), str(Path(__file__).parent)]
import gstar, smgluma, look as L, powerstar
from button_assets import Data, display

W, H = 512, 384


def rgb565_tiles(rgb):
    v = np.round(rgb * np.array([31, 63, 31])).astype(np.uint16)
    px = (v[..., 0] << 11) | (v[..., 1] << 5) | v[..., 2]
    t = px.reshape(H // 4, 4, W // 4, 4).transpose(0, 2, 1, 3)
    return t.astype('>u2').tobytes()


_galaxy = {}
def galaxy():
    if 'img' not in _galaxy:
        cam = L.camera()
        _galaxy['img'] = L.sim_galaxy(L.galaxy_grid(cam), 0.0, L.textures())
    return _galaxy['img']


def first_frame_rgb565():
    """Initial render-target contents (RGB565, shown until the first live frame): the galaxy."""
    return rgb565_tiles(galaxy())


def first_frame_rgba8():
    """Initial render-target contents (shown until the first live frame): the galaxy, opaque."""
    rgb = np.round(galaxy() * 255).astype(np.uint8)
    rgba = np.concatenate([rgb, np.full((H, W, 1), 255, np.uint8)], -1)
    t = rgba.reshape(H // 4, 4, W // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4)
    ar = t[..., [3, 0]].reshape(-1, 32); gb = t[..., [1, 2]].reshape(-1, 32)
    return np.concatenate([ar, gb], 1).tobytes()


def build(gx, wii=True, luma_height=0.86, centre=(256, 196), bob=6, turn=20, bob_period=4, card_star=0.95, card_turn=4):
    data = Data(); h = [0] * 32
    h[0] = 0x534c554d; h[1] = 1
    h[11] = data.add('trig', b''.join(struct.pack('>2f', math.sin(i * 2 * math.pi / 256), math.cos(i * 2 * math.pi / 256)) for i in range(256)))
    projection = [2 / W, 0, 0, -1, 0, -2 / H, 0, 1, 0, 0, -1, -.5, 0, 0, 0, 1]
    proj = data.add('projection', struct.pack('>16f', *projection))
    ident = data.add('identity', struct.pack('>12f', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0))
    P = lambda off: 0xa0000000 | off

    def script(calls):
        raw = b''
        for name, *args in calls:
            assert name in gx and len(args) <= 8, name
            raw += struct.pack('>2I', len(args), gx[name]) + struct.pack('>' + str(len(args)) + 'I', *(x & 0xffffffff for x in args))
        return raw
    common = [('GXLoadTexMtxImm', P(ident), 60, 1), ('GXLoadPosMtxImm', P(ident), 27),
              ('GXSetScissor', 0, 0, W, H), ('GXSetProjection', P(proj), 1), ('GXSetCurrentMtx', 27),
              ('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 11, 1), ('GXSetVtxDesc', 13, 1), ('GXSetVtxDesc', 14, 1), ('GXSetVtxDesc', 15, 1),
              ('GXSetVtxAttrFmt', 7, 9, 0, 3, 4), ('GXSetVtxAttrFmt', 7, 11, 1, 5, 0),
              ('GXSetVtxAttrFmt', 7, 13, 1, 3, 13), ('GXSetVtxAttrFmt', 7, 14, 1, 3, 13), ('GXSetVtxAttrFmt', 7, 15, 1, 3, 13),
              ('GXSetNumIndStages', 0), ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0),
              ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1),
              ('GXSetNumChans', 1), ('GXSetChanCtrl', 4, 0, 0, 1, 0, 0, 2)]
    init = []
    # ---- background: one textured quad with the static galaxy ----
    # CMPR (4 bpp): the scene heap is shared with Channels / Save Data, which need the MEM2 room.
    from texenc import cmpr_encode
    g8 = np.round(galaxy() * 255).astype(np.uint8)
    bg_pixels = data.add('galaxy_cmpr', cmpr_encode(np.concatenate([g8, np.full((H, W, 1), 255, np.uint8)], -1).tobytes(), W, H))
    bg_obj = data.add('galaxy_obj', bytes(32))
    init += [('GXInitTexObj', P(bg_obj), P(bg_pixels), W, H, 14, 0, 0, 0), ('GXInitTexObjLOD', P(bg_obj), 1, 1, 0, 0, 0)]
    def vtx(x, y, u, v):
        return struct.pack('>2h4B6h', x * 16, y * 16, 255, 255, 255, 255, u, v, u, v, u, v)
    quad = bytes([0x80 | 7]) + struct.pack('>H', 4) + vtx(0, 0, 0, 0) + vtx(W, 0, 8192, 0) + vtx(W, H, 8192, 8192) + vtx(0, H, 0, 8192)
    quad = quad + bytes(-len(quad) % 32)
    quad_off = data.add('galaxy_quad', quad)
    bg = list(common) + [('GXSetNumTexGens', 1), ('GXSetTexCoordGen2', 0, 1, 4, 60, 0, 125), ('GXLoadTexObj', P(bg_obj), 0),
                         ('GXSetNumTevStages', 1), ('GXSetTevDirect', 0), ('GXSetTevSwapMode', 0, 0, 0), ('GXSetTevOrder', 0, 0, 0, 4),
                         ('GXSetTevColorIn', 0, 15, 15, 15, 8), ('GXSetTevColorOp', 0, 0, 0, 0, 1, 0),
                         ('GXSetTevKAlphaSel', 0, 0), ('GXSetTevAlphaIn', 0, 7, 7, 7, 6), ('GXSetTevAlphaOp', 0, 0, 0, 0, 1, 0),
                         ('GXCallDisplayList', P(quad_off), len(quad))]
    # ---- models: giant Luma (background) + two Power Stars (Data Management cards) ----
    def add_model(prefix, model, shapes, texture_source=None):
        m, mats, tex = model
        objs = {}
        for ti, t in enumerate(m.textures):
            src = m.textures[(texture_source or {}).get(ti, ti)]
            w, hgt, fmt = src['w'], src['h'], src['fmt']
            tw, th, block = {0: (8, 8, 32), 1: (8, 4, 32), 2: (8, 4, 32), 3: (4, 4, 32), 4: (4, 4, 32), 5: (4, 4, 32), 6: (4, 4, 64), 14: (8, 8, 32)}[fmt]
            size = ((w + tw - 1) // tw) * ((hgt + th - 1) // th) * block
            pixels = data.add(f'{prefix}_tex{ti}', m.d[src['data']:src['data'] + size])
            objs[ti] = data.add(f'{prefix}_obj{ti}', bytes(32))
            init.extend([('GXInitTexObj', P(objs[ti]), P(pixels), w, hgt, fmt, *t['wrap'], 0), ('GXInitTexObjLOD', P(objs[ti]), 1, 1, 0, 0, 0)])
        s2m = dict(gstar.j3d.hierarchy(m)); descriptors = []; tri_count = 0
        for si in shapes:
            mat = mats[s2m[si]]; draw = list(common)
            dl, ntri, _ = display(m, si, None, material=mat); tri_count += ntri
            nv = struct.unpack_from('>H', dl, 1)[0]
            records = [dl[3 + i * 20:3 + (i + 1) * 20] for i in range(nv)]
            unique = list(dict.fromkeys(records)); lookup = {r: i for i, r in enumerate(unique)}
            source = data.add(f'{prefix}_source{si}', b''.join(unique))
            indices = data.add(f'{prefix}_indices{si}', struct.pack('>' + str(nv) + 'H', *(lookup[r] for r in records)))
            sizes['unique'] = max(sizes['unique'], len(unique)); sizes['tri'] = max(sizes['tri'], nv // 3)
            dlsize = (32 + nv * 20 + 31) // 32 * 32
            output = data.add(f'{prefix}_mesh{si}', (bytes(29) + bytes([0x97]) + struct.pack('>H', nv) + bytes(nv * 20)).ljust(dlsize, b'\0'))
            centres = b''.join(struct.pack('>3f', *(sum(struct.unpack_from('>3h', records[t * 3 + k])[c] for k in range(3)) / 3 for c in range(3))) for t in range(nv // 3))
            centroid = data.add(f'{prefix}_centres{si}', centres)
            gens = mat['texgens']; modes = []; coeff = []
            draw += [('GXSetNumTexGens', len(gens))]
            for ti in range(3):
                env = ti < len(gens) and gens[ti][1] < 4
                modes.append(int(env))
                tm = mat['texmtx'][ti] if env else dict(scale=(1, 1), trans=(0, 0))
                sx, sy = tm['scale']; tx, ty = tm['trans']
                coeff += [.5 * sx, -.5 * sy, .5 + tx, .5 + ty]
                if ti < len(gens): draw += [('GXSetTexCoordGen2', ti, 1, 4 + ti, 60, 0, 125)]
            for ti, index in enumerate(mat['tex']): draw.append(('GXLoadTexObj', P(objs[index]), ti))
            for ri, col in enumerate(mat['tevcolor']):
                off = data.add(f'{prefix}_tev{si}_{ri}', struct.pack('>4h', *col)); draw.append(('GXSetTevColorS10', (1, 2, 3, 0)[ri], P(off)))
            for ri, col in enumerate(mat['kcolor']):
                off = data.add(f'{prefix}_konst{si}_{ri}', bytes(col)); draw.append(('GXSetTevKColor', ri, P(off)))
            stages = mat['stages']; draw.append(('GXSetNumTevStages', len(stages)))
            for stage, st in enumerate(stages):
                coord, texture, channel = st['order']; ci, op, bias, scale, clamp, dest = st['color']
                ai, aop, abias, ascale, aclamp, adest = st['alpha']
                draw += [('GXSetTevDirect', stage), ('GXSetTevSwapMode', stage, 0, 0), ('GXSetTevOrder', stage, coord, texture, channel),
                         ('GXSetTevKColorSel', stage, st['kcsel']), ('GXSetTevKAlphaSel', stage, st['kasel']),
                         ('GXSetTevColorIn', stage, *(gstar.j3d.CIN.index(x) for x in ci)), ('GXSetTevColorOp', stage, op, bias, scale, clamp, dest)]
                if stage == len(stages) - 1:
                    draw += [('GXSetTevAlphaIn', stage, 7, 7, 7, 6), ('GXSetTevKAlphaSel', stage, 0), ('GXSetTevAlphaOp', stage, 0, 0, 0, 1, 0)]
                else:
                    draw += [('GXSetTevAlphaIn', stage, *(gstar.j3d.AIN.index(x) for x in ai)), ('GXSetTevAlphaOp', stage, aop, abias, ascale, aclamp, adest)]
            draw.append(('GXCallDisplayList', P(output), dlsize))
            mesh_script = script(draw); mesh_off = data.add(f'{prefix}_draw_mesh{si}', mesh_script)
            pts = np.array([struct.unpack_from('>3h', r) for r in unique], float); c = (pts.min(0) + pts.max(0)) / 2
            descriptors.append([source, nv, output, dlsize, 0, *modes, indices, *coeff, len(unique), centroid, 0, mesh_off, len(mesh_script), mat['cull'], *c, 0, 0])
        all_descriptors.extend(descriptors)
        return descriptors, tri_count
    sizes = {'unique': 0, 'tri': 0}; all_descriptors = []; tables = []
    luma_desc, tri_count = add_model('luma', smgluma.load(), (0, 1))
    tables.append(luma_desc)
    star = powerstar.load(); star_tris = 0
    for name, ramp in (('green', 3), ('red', 4)):            # PowerStar.2 = green ramp, PowerStar.3 = red ramp
        d, n = add_model(name, star, powerstar.SHAPES, {5: ramp}); tables.append(d); star_tris += n
    # Wii-only Settings top menu: Data Management = blue Luma, Wii Settings = pink Luma
    # (Tico colorchange.brk frames: 0 yellow, 1 blue, 2 green, 3 red, 4 pink, 5 light pink).
    import brk, copy
    colors = brk.load((smgluma.SRC / 'colorchange.brk').read_bytes())
    # Wii-only Save Data page: Wii = green Luma, GameCube = red Luma.
    # vWii has none of these screens: leave the four Lumas out (saves ~330 KB of scene heap).
    for name, frame in ((('luma_blue', 1), ('luma_pink', 4), ('luma_green', 2), ('luma_red', 3)) if wii else ()):
        m, mats, tex = smgluma.load(); mats = copy.deepcopy(mats)
        for (mname, kind, reg), v in brk.colors_at(colors, frame).items():
            for mt in mats:
                if mt['name'] == mname and kind == 'reg': mt['tevcolor'][reg] = tuple(int(round(x)) for x in v)
        d, n = add_model(name, (m, mats, tex), (0, 1)); tables.append(d); star_tris += n
    projected = data.add('projected', bytes(sizes['unique'] * 20)); sort = data.add('sort', bytes(sizes['tri'] * 8))
    for d in all_descriptors: d[4] = sort; d[23] = projected
    offs = [data.add(f'meshes{i}', b''.join(struct.pack('>9I12f6I3f2I', *d) for d in t)) for i, t in enumerate(tables)]
    h[22] = data.add('model', struct.pack('>2I', offs[0], len(tables[0])))
    # cards: [mesh table, mesh count, cx*16, cy*16, kx*16, ky*16] in the 512x384 scratch; copied as 256x144 each
    ck = card_star * 144 / 1.72
    # 2x2 grid in the scratch EFB, rendered in passes of 4: card i at slot s = i & 3, x (s&1)*256, y (s>>1)*144
    n_cards = len(tables) - 1
    cards = b''.join(struct.pack('>6I', offs[1 + i], len(tables[1 + i]), (128 + 256 * (i & 1)) * 16, (72 + 144 * ((i & 3) >> 1)) * 16, int(round(ck * 16)), int(round(ck * 16))) for i in range(n_cards))
    h[7] = data.add('cards', cards); h[8] = n_cards; h[9] = card_turn
    h[3] = data.add('init', script(init)); h[4] = len(script(init))
    h[5] = data.add('background', script(bg)); h[6] = len(script(bg))
    # model coordinates are normalised to +-0.86 (Q14); scale so the Luma is luma_height of the image
    k = luma_height * H / 1.72
    h[12], h[13], h[14] = centre[0] * 16, centre[1] * 16, int(round(k * 16))
    h[28] = int(round(k * 16 * 0.75))       # x scale: the 512x384 image is shown at 16:9
    h[15], h[16], h[17], h[18], h[19] = W, H, bob * 16, turn, bob_period
    h[31] = data.add('restore_nops', bytes(32))
    h[2] = len(data.body)
    data.body[:128] = struct.pack('>32I', *h)
    return bytes(data.body), {'luma_triangles': tri_count, 'star_triangles': star_tris, 'bytes': len(data.body)}

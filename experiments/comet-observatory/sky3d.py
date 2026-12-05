"""Live 3D sky for the menu board: SMG2 WorldMap01Sky (World 1 map backdrop), clouds scrolling as in the game.

The menu's GX function table has no GXSetTevColor/GXSetTevKColor, so the J3D TEV constants are folded into
recoloured textures and vertex colours (exact for these three materials):
  planet   : 2*(G_vtx + lerp(K0,C0,I_cloud) - 0.5) + I_sunref*K1     (swap table GGG baked into vertex colour)
  universe : K1 + lerp(I_far, clamp(2*lerp(K0,C0,I0)), clamp(2*A_vtx*I0))
  rim      : clamp(2*(C0 - vtx + 0.5)), alpha = vtx alpha, alpha-blended
Draw order planet -> universe -> rim without z (the universe sphere is inside the planet sphere wherever they
overlap, so this matches a z-buffered render). Texture scroll (btk: u += 1 per 6000 frames) runs from the GLBG
anim table: t goes 0..3 over 1200 s, so du/dt = 4.
"""
import math, struct
from pathlib import Path
import numpy as np
import assemble as A

OBJ = Path('F:/claude/mkwii-globe/inputs/smg2-mini/DATA/files/ObjectData')
ARC = 'WorldMap01Sky'
YAW, PITCH, VFOV = 90.0, -12.0, 55.0
POS_DIV = 10.0                       # sky radius ~305000 -> s16
DU_DT = 4.0                          # 1 texture width per 100 s; anim t = 3 per 1200 s

# GX enums
CPREV, APREV, TEXC, TEXA, RASC, RASA, ONE, ZERO = 0, 1, 8, 9, 10, 11, 12, 15
CA_PREV, CA_TEXA, CA_RASA, CA_KONST, CA_ZERO = 0, 4, 5, 6, 7


def cmpr(img):
    """float RGB (h,w,3), h,w multiples of 8 -> GX CMPR bytes (simple bounding-box endpoints)."""
    h, w, _ = img.shape
    def c565(c):
        q = np.clip(np.round(c * [31, 63, 31]), 0, [31, 63, 31]).astype(int)
        return (q[0] << 11) | (q[1] << 5) | q[2]
    def dec(v): return np.array([(v >> 11) / 31, ((v >> 5) & 63) / 63, (v & 31) / 31])
    out = bytearray()
    for ty in range(0, h, 8):
        for tx in range(0, w, 8):
            for by, bx in ((0, 0), (0, 4), (4, 0), (4, 4)):
                blk = img[ty + by:ty + by + 4, tx + bx:tx + bx + 4].reshape(16, 3)
                lum = blk @ [0.3, 0.59, 0.11]
                a, b = c565(blk[lum.argmax()]), c565(blk[lum.argmin()])
                if a == b:
                    out += struct.pack('>HH', a, b) + bytes(4); continue
                if a < b: a, b = b, a
                ca, cb = dec(a), dec(b)
                pal = np.array([ca, cb, (2 * ca + cb) / 3, (ca + 2 * cb) / 3])
                idx = ((blk[:, None, :] - pal[None]) ** 2).sum(-1).argmin(1).reshape(4, 4)
                out += struct.pack('>HH', a, b) + bytes(int((r[0] << 6) | (r[1] << 4) | (r[2] << 2) | r[3]) for r in idx)
    return bytes(out)


def i8_tiles(img):
    """float (h,w) intensity -> GX I8 (8x4 tiles)."""
    h, w = img.shape
    q = np.clip(np.round(img * 255), 0, 255).astype(np.uint8)
    return q.reshape(h // 4, 4, w // 8, 8).transpose(0, 2, 1, 3).tobytes()


def srt_rows(t, tx_extra=0.0):
    """J3D texture SRT (rotation 0) as 3x3 acting on homogeneous (u, v, w)."""
    (sx, sy), (tx, ty), (cx, cy) = t['scale'], t['trans'], t['center'][:2]
    return np.array([[sx, 0, cx + tx + tx_extra - sx * cx], [0, sy, cy + ty - sy * cy], [0, 0, 1]])


def view():
    cy_, sy_ = math.cos(math.radians(YAW)), math.sin(math.radians(YAW)); cp, sp = math.cos(math.radians(PITCH)), math.sin(math.radians(PITCH))
    R = np.array([[1, 0, 0], [0, cp, sp], [0, -sp, cp]]) @ np.array([[cy_, 0, -sy_], [0, 1, 0], [sy_, 0, cy_]])
    return np.diag([1, 1, -1]) @ R                    # GX camera looks down -z


def projection():
    H = 384; fy = (H / 2) / math.tan(math.radians(VFOV) / 2); fx = fy * 0.75
    n, f = 100.0, 200000.0
    return [[2 * fx / 512, 0, 0, 0], [0, 2 * fy / H, 0, 0], [0, 0, -n / (f - n), -f * n / (f - n)], [0, 0, -1, 0]]


def prepare():
    """Everything that does not depend on blob offsets: textures, arrays, display lists, matrices."""
    A.OBJ = OBJ
    groups = {g['name'].split('/')[1]: g for g in A.model(ARC)}
    f = A.S.rarc((OBJ / (ARC + '.arc')).read_bytes())
    jm = A.j3d.J3D(next(v for k, v in f.items() if k.lower().endswith('.bdl')))
    I = {t['name']: np.asarray(A.tpldec.decode(jm.d, t['data'], t['w'], t['h'], t['fmt']).convert('L')).astype(np.float64) / 255 for t in jm.textures}
    raw = {t['name']: (jm.d, t) for t in jm.textures}
    col = lambda c: np.array(c[:3], float) / 255
    pl, un, rim = groups['PlanetMat_v']['mat'], groups['UniverseMat_v']['mat'], groups['PlanetEdgeMat_v_x']['mat']
    texs = {}
    # planet: tex0 = recoloured cloud (K0..C0), tex1 = sun reflection * K1
    Ic = I['W1SkyOrbitPlanetCloud']; K0, C0 = col(pl['kcolor'][0]), col(pl['tevcolor'][0])
    texs['p_cloud'] = (cmpr(K0 + Ic[..., None] * (C0 - K0)), 128, 128, 14)
    Is = I['W1SkyOrbitSunRef']; K1 = col(pl['kcolor'][1])
    texs['p_sun'] = (cmpr(Is[..., None] * K1), 64, 64, 14)
    # universe: tex0 colour = clamp(2*lerp(K0,C0,I0)) (CMPR) + I0 as I8 for the alpha; tex1 = far clouds I8
    I0 = I['BeyondTitleCloud']; K0u, C0u, K1u = col(un['kcolor'][0]), col(un['tevcolor'][0]), col(un['kcolor'][1])
    texs['u_col'] = (cmpr(np.clip(2 * (K0u + I0[..., None] * (C0u - K0u)), 0, 1)), 512, 256, 14)
    texs['u_a'] = (i8_tiles(I0), 512, 256, 1)
    texs['u_far'] = (i8_tiles(I['W1SkyFarCloud']), 256, 256, 1)
    # vertex data
    pos_i, clr_i, uv_i = {}, {}, {}
    def index(tab, k):
        if k not in tab: tab[k] = len(tab)
        return tab[k]
    C0r = col(rim['tevcolor'][0])
    dls = {}
    for name, key in (('PlanetMat_v', 'planet'), ('UniverseMat_v', 'universe'), ('PlanetEdgeMat_v_x', 'rim')):
        g = groups[name]; P, C = g['P'], g['C']; U = g['U'] if len(g['U']) else np.zeros((len(P), 2))
        if key == 'planet': rgb = np.repeat(C[:, 1:2], 3, 1)
        elif key == 'universe': rgb = np.tile(K1u, (len(P), 1))
        else: rgb = np.clip(2 * (C0r - C[:, :3] + 0.5), 0, 1)
        dl = bytearray([0x90 | 7]) + struct.pack('>H', len(P))
        for p, c, a, u in zip(P, rgb, C[:, 3], U):
            q = tuple(int(round(x / POS_DIV)) for x in p); assert max(map(abs, q)) < 32768
            cc = tuple(int(round(x * 255)) for x in c) + (int(round(a * 255)),)
            dl += struct.pack('>HHH', index(pos_i, q), index(clr_i, cc), index(uv_i, (float(u[0]), float(u[1]))))
        dls['sky_' + key] = bytes(dl)
    arrays = {'pos': b''.join(struct.pack('>hhh', *k) for k in pos_i), 'clr': bytes(x for k in clr_i for x in k),
              'uv': b''.join(struct.pack('>ff', *k) for k in uv_i)}
    # texture matrices: (name, base 3x4, kt 3x4); MTX2x4 ones use the first two rows
    D = np.diag([POS_DIV, POS_DIV, POS_DIV, 1.0])
    def proj_mtx(t, base_tv=None):
        E = np.array(t['effect']).reshape(4, 4)[:3] @ D
        tt = dict(t, trans=(0.0, t['trans'][1] if base_tv is None else base_tv))
        base = srt_rows(tt) @ E
        kt = np.zeros((3, 4)); kt[0] = DU_DT * E[2]          # u += du * w (projective)
        return base, kt
    def uv_mtx(t, scroll):
        tt = dict(t, trans=(0.0 if scroll else t['trans'][0], t['trans'][1]))
        S = srt_rows(tt); base = np.zeros((3, 4)); base[:2, :2] = S[:2, :2]; base[:2, 3] = S[:2, 2]
        kt = np.zeros((3, 4))
        if scroll: kt[0, 3] = DU_DT
        return base, kt
    mats = {'p0': proj_mtx(pl['texmtx'][0], 0.0), 'p1': uv_mtx(pl['texmtx'][1], False),
            'u0': uv_mtx(un['texmtx'][0], True), 'u1': proj_mtx(un['texmtx'][1], -0.9)}
    return dict(texs=texs, arrays=arrays, dls=dls, mats=mats,
                view=np.c_[view(), np.zeros(3)], proj=projection(), counts=(len(pos_i), len(clr_i), len(uv_i)))


def draw(obj, dl, arr, mtx, d, sky_view, sky_proj):
    """GX script for the sky. obj(name)/dl(name)/arr(name)/mtx(name)/d(anim name) give asset references."""
    def stage(s, coord, tmap, c, cop, a, aop):
        return [('GXSetTevOrder', s, coord, tmap, 4), ('GXSetTevSwapMode', s, 0, 0),
                ('GXSetTevColorIn', s, *c), ('GXSetTevColorOp', s, *cop),
                ('GXSetTevAlphaIn', s, *a), ('GXSetTevKAlphaSel', s, 0), ('GXSetTevAlphaOp', s, *aop), ('GXSetTevDirect', s)]
    plain = (0, 0, 0, 1, 0)
    cmds = [('GXSetScissor', 0, 0, 512, 384), ('GXSetProjection', sky_proj, 0),
            ('GXLoadPosMtxImm', sky_view, 27), ('GXSetCurrentMtx', 27),
            ('GXSetNumChans', 1), ('GXSetChanCtrl', 4, 0, 0, 1, 0, 0, 2),
            ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0), ('GXSetAlphaCompare', 7, 0, 0, 7, 0),
            ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1), ('GXSetNumIndStages', 0),
            ('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 3), ('GXSetVtxDesc', 11, 3), ('GXSetVtxDesc', 13, 3),
            ('GXSetVtxAttrFmt', 7, 9, 1, 3, 0), ('GXSetVtxAttrFmt', 7, 11, 1, 5, 0), ('GXSetVtxAttrFmt', 7, 13, 1, 4, 0),
            ('GXSetArray', 9, arr('pos'), 6), ('GXSetArray', 11, arr('clr'), 4), ('GXSetArray', 13, arr('uv'), 8),
            ('GXInvalidateVtxCache',)]
    # planet
    cmds += [('GXSetNumTexGens', 2), ('GXSetTexCoordGen2', 0, 0, 0, 30, 0, 125), ('GXSetTexCoordGen2', 1, 1, 4, 33, 0, 125),
             ('GXLoadTexMtxImm', d('p0'), 30, 0), ('GXLoadTexMtxImm', d('p1'), 33, 1),
             ('GXLoadTexObj', obj('p_cloud'), 0), ('GXLoadTexObj', obj('p_sun'), 1), ('GXSetNumTevStages', 2)]
    cmds += stage(0, 0, 0, (TEXC, ZERO, ZERO, RASC), (0, 2, 1, 1, 0), (CA_ZERO, CA_ZERO, CA_ZERO, CA_KONST), plain)
    cmds += stage(1, 1, 1, (ZERO, TEXC, ONE, CPREV), plain, (CA_ZERO, CA_ZERO, CA_ZERO, CA_KONST), plain)
    cmds += [('GXCallDisplayList', *dl('sky_planet'))]
    # universe
    cmds += [('GXSetNumTexGens', 2), ('GXSetTexCoordGen2', 0, 1, 4, 30, 0, 125), ('GXSetTexCoordGen2', 1, 0, 0, 33, 0, 125),
             ('GXLoadTexMtxImm', d('u0'), 30, 1), ('GXLoadTexMtxImm', d('u1'), 33, 0),
             ('GXLoadTexObj', obj('u_col'), 0), ('GXLoadTexObj', obj('u_a'), 1), ('GXLoadTexObj', obj('u_far'), 2),
             ('GXSetNumTevStages', 3)]
    cmds += stage(0, 0, 0, (ZERO, ZERO, ZERO, TEXC), plain, (CA_ZERO, CA_ZERO, CA_ZERO, CA_ZERO), plain)
    cmds += stage(1, 0, 1, (ZERO, ZERO, ZERO, CPREV), plain, (CA_ZERO, CA_TEXA, CA_RASA, CA_ZERO), (0, 0, 1, 1, 0))
    cmds += stage(2, 1, 2, (TEXC, CPREV, APREV, RASC), plain, (CA_ZERO, CA_ZERO, CA_ZERO, CA_KONST), plain)
    cmds += [('GXCallDisplayList', *dl('sky_universe'))]
    # horizon rim, alpha-blended, board alpha untouched
    cmds += [('GXSetNumTexGens', 0), ('GXSetNumTevStages', 1)]
    cmds += [('GXSetTevOrder', 0, 0xFF, 0xFF, 4), ('GXSetTevSwapMode', 0, 0, 0),
             ('GXSetTevColorIn', 0, ZERO, ZERO, ZERO, RASC), ('GXSetTevColorOp', 0, *plain),
             ('GXSetTevAlphaIn', 0, CA_ZERO, CA_ZERO, CA_ZERO, CA_RASA), ('GXSetTevAlphaOp', 0, *plain), ('GXSetTevDirect', 0)]
    cmds += [('GXSetBlendMode', 1, 4, 5, 0), ('GXSetAlphaUpdate', 0), ('GXCallDisplayList', *dl('sky_rim')),
             ('GXSetBlendMode', 0, 1, 0, 0), ('GXSetAlphaUpdate', 1), ('GXSetNumChans', 0)]
    return cmds

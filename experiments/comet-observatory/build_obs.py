"""TEST: MKW Look galaxy + Super Mario Galaxy Comet Observatory miniature instead of the Earth.

glbg(tpl_len, profile, extra) -> GLBG v2 block (same layout as experiments/mkw-look/build_look.py):
  pass 1  MKW galaxy (unchanged from build_look)
  pass 2  AstroDomeDemoAstroGalaxy.bdl: indexed pos/colour/uv arrays, one display list per material,
          z-buffered, colour = texture * vertex colour (shade from the normal's up component baked in,
          so it does not change as the model spins round its vertical axis).
The spin needs sin/cos, which the linear GLBG anim table cannot express, so the draw module rewrites
the position matrix every frame (obs_update in build_live.py). GLBG header +44 = matrix offset,
+48 = 'OBSV', +52 = parameter block (x0, y0, scale, zscale, sin pitch, cos pitch, x aspect).
"""
import sys, struct, os
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[2]; E = ROOT / 'experiments'
sys.path[:0] = [str(E / 'mkw-look'), str(E / 'mkw-globe'), str(E / 'mkw-globe' / 'tools')]
import build_look as BL, look as L, j3d
from j3d import CIN, AIN
from build_look import Blob, A, F, f32s, dl_pad, tev, ZERO, TEXC, APREV, CPREV, A_ZERO, A_TEXA, A_PREV, A_KONST

ARC = Path(os.environ['OBS_ARC']) if os.environ.get('OBS_ARC') else ROOT / 'inputs/smg2-mini/DATA/files/ObjectData/MiniBigGalaxy.arc'   # default: SMG2 Supermassive (world map)
RASC, KONST_A = 10, 6
# placement on the 512x384 board (shown stretched to 16:9: one board pixel is 4/3 wider than tall)
X0, Y0, SCALE, PITCH = 256.0, 200.0, 1.10, 18.0
import os
MODEL = os.environ.get('OBS_MODEL', 'mini')       # 'full' = real hub (bake.py + recolor.py + Blender decimation), 'mini' = demo miniature
BAKED = Path(os.environ.get('OBS_BAKED') or Path(__file__).parent / 'bake/observatory-30k.npz')


def yaz0(d):
    n = struct.unpack_from('>I', d, 4)[0]; out = bytearray(); p = 16
    while len(out) < n:
        code = d[p]; p += 1
        for bit in range(7, -1, -1):
            if len(out) >= n: break
            if code & (1 << bit): out.append(d[p]); p += 1
            else:
                a, b = d[p:p + 2]; p += 2; dist = ((a & 15) << 8 | b) + 1; cnt = a >> 4
                if cnt == 0: cnt = d[p] + 18; p += 1
                else: cnt += 2
                for _ in range(cnt): out.append(out[-dist])
    return bytes(out)


def rarc_file(d, suffix):
    """First file in a RARC archive whose name ends with suffix."""
    hdr = 0x20; dir_off = struct.unpack_from('>I', d, hdr + 0x0C)[0] + hdr
    nfiles = struct.unpack_from('>I', d, hdr + 0x10)[0]; file_off = struct.unpack_from('>I', d, hdr + 0x14)[0] + hdr
    str_off = struct.unpack_from('>I', d, hdr + 0x1C)[0] + hdr; data = struct.unpack_from('>I', d, 0x0C)[0] + 0x20
    for i in range(nfiles):
        e = file_off + 20 * i
        _, _, attr_name, off, size = struct.unpack_from('>HHIII', d, e)
        name = d[str_off + (attr_name & 0xFFFF):].split(b'\0')[0].decode()
        if name.lower().endswith(suffix): return d[data + off:data + off + size]
    raise KeyError(suffix)


PAGE_MODELS = ('BigGalaxy', 'IslandFleetGalaxy', 'YosshiHomeGalaxy', 'HoneyBeeVillageGalaxy', 'BigTree2Galaxy',
               'BigWaterFallGalaxy', 'GhostConveyorGalaxy', 'WhiteSnowGalaxy', 'KingOfKingsGalaxy', 'MarioOnMarioGalaxy',
               'RedBlueExGalaxy', 'MagicGalaxy', 'HomeCenterGalaxy')
RANDOM = os.environ.get('OBS_RANDOM', '1') == '1'      # 1: pool, random planet per scroll; 0: planet k on page k   # pages 1..4: Supermassive,
                                                                    # Sky Station, Yoshi Star, Honeybloom (SMG2 world map)


def model_arcs():
    if os.environ.get('OBS_MODELS'):
        names = os.environ['OBS_MODELS'].split(',')
    elif os.environ.get('OBS_ARC'):
        return [ARC]
    else:
        names = PAGE_MODELS
    return [ROOT / f'inputs/smg2-mini/DATA/files/ObjectData/Mini{n}.arc' for n in names]


def load_model(arc=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'experiments' / 'smg-wii-theme')); import extra_models as X
    e = X.unpack(Path(arc or ARC).read_bytes()); m = j3d.J3D(next(v for k, v in e.items() if k.lower().endswith('.bdl')))
    world, _ = j3d.joints(m); mats = j3d.draw_matrices(m, world); tables = j3d.shape_vertex_matrices(m)
    s2m = dict(j3d.hierarchy(m)); jmats = j3d.materials(m)
    parts = {}                                      # material index -> list of (pos, nrm, clr, uv) per corner
    for si, shape in enumerate(m.shapes):
        lst = parts.setdefault(s2m[si], [])
        for tri in shape['tris']:
            for v in tri:
                M = mats[tables[si][v['pkt']][v.get('pnmtx', 0) // 3]]
                p = (M @ np.append(m.arrays['pos'][v['pos']], 1))[:3]
                n = np.linalg.inv(M[:3, :3]).T @ m.arrays['nrm'][v['nrm']]; n = n / max(np.linalg.norm(n), 1e-9)
                lst.append((p, n, m.arrays['clr0'][v['clr0']], m.arrays['tex0'][v['tex0']]))
    return m, jmats, parts


POOL_ON = os.environ.get('OBS_POOL', '1') == '1'   # 1: planets streamed from the theme file, 3 RAM slots
POOL_START = 'TamakoroSliderGalaxy'                  # first planet on screen (Rolling Coaster, with the Star Ball)
POOL_EXCLUDE = {'VsKoopaLv3Galaxy', 'TamakoroExLv1Galaxy'}   # 505 / 406 KB: would make every slot much bigger
POOL_SLOTS = 3
POOL = None                                          # bytes appended to the csm by build_live (set by glbg)


POOL_GAMES = ('smg2-mini', 'smg1-mini')               # Super Mario Galaxy 2 and 1 world / dome map planets


def pool_arcs():
    """Pool planet .arc files, start planet first. OBS_POOL_MODELS=name,name,... restricts the pool."""
    arcs = {}
    for g in POOL_GAMES:
        for f in sorted((ROOT / 'inputs' / g / 'DATA/files/ObjectData').glob('Mini*Galaxy.arc')):
            if f.stem[4:] not in POOL_EXCLUDE: arcs.setdefault(f.stem[4:], f)
    from pool_extras import entries
    for entry in entries(ROOT):
        assert entry.name not in arcs, entry.name
        arcs[entry.name] = entry
    if os.environ.get('OBS_POOL_MODELS'):
        arcs = {n: arcs[n] for n in os.environ['OBS_POOL_MODELS'].split(',')}
    start = arcs.pop(POOL_START) if POOL_START in arcs else arcs.pop(next(iter(arcs)))
    return [start] + list(arcs.values())


def pool_names():
    return [a.stem[4:] for a in pool_arcs()]


def planet_blob(arc, addr):
    """One planet as a self-contained blob: every 0xA------- offset is relative to the blob start, so the draw
    module can load it into any RAM slot and run it with run_script(slot, ...). Texture objects are initialised by
    the script itself. Header: 'PLNT', 1, size, script off, script bytes, params off, matrix off, triangles, name[32]."""
    import hashlib
    from pool_extras import Entry
    extra = arc if isinstance(arc, Entry) else None
    arc = extra or Path(arc)
    import pool_attachments
    dependencies = (b''.join(a.archive.read_bytes() for a in extra.attachments) if extra else b'')
    key = hashlib.sha1(Path(__file__).read_bytes() + Path(pool_attachments.__file__).read_bytes() + arc.read_bytes() + dependencies + (repr(sorted(addr.items())) + repr(SCREEN_BOX) + repr(extra)).encode()).hexdigest()[:16]
    cache = Path(__file__).parent / 'cache/pool' / f'{arc.stem}-{key}.bin'
    if cache.exists():
        return cache.read_bytes()
    sys.path.insert(0, str(ROOT / 'experiments/smg-wii-theme')); import extra_models as X
    import j3danim as JA
    files = X.unpack(arc.read_bytes())
    raw = next(v for k, v in files.items() if k.lower().endswith(('.bdl', '.bmd')))
    if extra and extra.bck:
        pose = next(v for k, v in files.items() if k.lower() == extra.bck.lower())
        raw = X.posed(raw, pose)     # stable idle pose; carousel rotation provides movement
    m = j3d.J3D(raw)
    world, parent = j3d.joints(m); dms = j3d.draw_matrices(m, world); vtab = j3d.shape_vertex_matrices(m)
    s2m = dict(j3d.hierarchy(m)); jmats = j3d.materials(m)
    parts = {}; meta = {}                          # material -> corners (pos, nrm, clr, uv) / (shape, draw matrix)
    visible_shapes = None
    if extra and extra.bva:
        # These are constant BVA presets, not just animated tracks. Hungry,
        # comet and shop Lumas store alternate bodies and mouth poses together.
        visibility = next(v for k, v in files.items() if k.lower() == extra.bva.lower())
        o = 0x20
        assert visibility[o:o+4] == b'VAF1'
        count = struct.unpack_from('>H', visibility, o+12)[0]
        tracks, values = struct.unpack_from('>2I', visibility, o+16)
        assert count == len(m.shapes), (extra.name, count, len(m.shapes))
        visible_shapes = set()
        for si in range(count):
            samples, first = struct.unpack_from('>2H', visibility, o+tracks+4*si)
            if samples and visibility[o+values+first]: visible_shapes.add(si)
        assert visible_shapes, extra.name
    for si, shape in enumerate(m.shapes):
        if visible_shapes is not None and si not in visible_shapes: continue
        lst = parts.setdefault(s2m[si], []); mlst = meta.setdefault(s2m[si], [])
        for tri in shape['tris']:
            for v in tri:
                dm = vtab[si][v['pkt']][v.get('pnmtx', 0) // 3]; M = dms[dm]
                p_ = (M @ np.append(m.arrays['pos'][v['pos']], 1))[:3]
                n0 = m.arrays['nrm'][v['nrm']] if 'nrm' in m.arrays and 'nrm' in v else np.array([0.0, 1.0, 0.0])
                n = np.linalg.inv(M[:3, :3]).T @ n0; n = n / max(np.linalg.norm(n), 1e-9)
                c0 = m.arrays['clr0'][v['clr0']] if 'clr0' in m.arrays and 'clr0' in v else np.ones(4)      # no colours: white
                t0 = m.arrays['tex0'][v['tex0']] if 'tex0' in m.arrays and 'tex0' in v else np.zeros(2)
                lst.append((p_, n, c0, t0)); mlst.append((si, dm))
    pool_attachments.append(extra, m, world, jmats, parts, meta, X.unpack, j3d, JA, X.posed)
    def anim(ext):
        if extra:
            selected = extra.brk if ext == '.brk' else None
            if selected is None: return None
            return next(v for k, v in files.items() if k.lower() == selected.lower())
        return next((v for k, v in files.items() if k.lower().endswith(ext)), None)
    BCK, BTK, BRK, BVA = (anim(x) for x in ('.bck', '.btk', '.brk', '.bva'))
    BCK = JA.bck(BCK) if BCK else None; BTK = JA.btk(BTK) if BTK else None
    BRK = JA.brk(BRK) if BRK else None; BVA = JA.bva(BVA) if BVA else None
    mname = {mt['name']: i for i, mt in enumerate(jmats)}
    if extra and extra.open_eyes:
        # File-select models default to their closed-eye TEX1 image. Apply the
        # disc's steady Wait/Normal texture pattern rather than guessing an index.
        patterns = {k.lower(): v for k, v in files.items() if k.lower().endswith('.btp')}
        key = next((k for k in ('wait.btp', 'normal.btp', 'open.btp') if k in patterns), None)
        if key is None: raise ValueError(f'No open-eye texture pattern for {extra.name}')
        data = patterns[key]; o = 0x20
        assert data[o:o+4] == b'TPT1'
        count = struct.unpack_from('>H', data, o+12)[0]
        tracks, values, remap, strings = struct.unpack_from('>4I', data, o+16)
        names_ = JA.names(data, o+strings)
        for i in range(count):
            n, first, texmap = struct.unpack_from('>HHB', data, o+tracks+8*i)
            if not n: continue
            # Open starts closed, reaches fully open in the middle, then closes.
            frame = n//2 if key == 'open.btp' else 0
            texture = struct.unpack_from('>H', data, o+values+2*(first+frame))[0]
            mi = mname.get(names_[i])
            if mi is not None and texmap < len(jmats[mi]['tex']):
                assert texture < len(m.textures)
                jmats[mi]['tex'][texmap] = texture

    if extra and BRK and extra.colour_frame is not None:
        for kind, field in (('reg', 'tevcolor'), ('konst', 'kcolor')):
            for nm, cid, func in BRK[kind]:
                mi = mname.get(nm)
                if mi is None or cid >= len(jmats[mi][field]): continue
                base = jmats[mi][field][cid]; values = func(extra.colour_frame)
                jmats[mi][field][cid] = tuple(int(round(values[j])) if values[j] is not None else base[j] for j in range(4))
        BRK = None                 # a separate stable-colour entry, never a cycling Luma

    b = Blob(64); texs = {}; anims = []             # anims: (dst, src, words, samples, total, kind)
    for i, t in enumerate(m.textures):
        bpp = {0: 4, 1: 8, 2: 8, 3: 16, 4: 16, 5: 16, 6: 32, 14: 4}[t['fmt']]
        bw, bh = {4: (8, 8), 8: (8, 4), 16: (4, 4), 32: (4, 4)}[bpp]
        size = -(-t['w'] // bw) * bw * (-(-t['h'] // bh) * bh) * bpp // 8
        texs[i] = (b.add(f'tex{i}', m.d[t['data']:t['data'] + size], 32), t['w'], t['h'], t['fmt'], t['wrap'])
    allp = np.array([c[0] for lst in parts.values() for c in lst])
    centre = (allp.max(0) + allp.min(0)) / 2
    radius = np.linalg.norm(allp - centre, axis=1).max()
    far = np.abs(allp - centre).max(); pf = next(f for f in (4, 3, 2, 1, 0) if far * (1 << f) < 32000)
    alluv = np.array([c[3] for lst in parts.values() for c in lst]); uf = next(f for f in (8, 7, 6, 5, 4) if np.abs(alluv).max() * (1 << f) < 32000)
    # ---- joint animation (BCK): draw matrices that move get their own per-frame model-space delta ----
    centre_ = None
    moving = {}
    if BCK and BCK['joints'] == len(world):
        total, ts = JA.frames(BCK, 120)
        rest_inv = {i: np.linalg.inv(M) for i, M in enumerate(dms)}
        seq = []
        for f in ts:
            L_ = BCK['local'](f); W = [None] * len(L_)
            for j in range(len(L_)):
                W[j] = L_[j] if parent[j] < 0 else W[parent[j]] @ L_[j]
            seq.append(j3d.draw_matrices(m, W))
        used = {dm for ml in meta.values() for _, dm in ml}
        for dm in used:
            D = [S[dm] @ rest_inv[dm] for S in seq]
            if max(np.abs(x - np.eye(4)).max() for x in D) > 1e-4: moving[dm] = (total, D)
        # the planet used to be fitted to its rest pose only: an animation that scales or carries geometry outside it
        # (the Boo planet grows ~3x) filled the screen. Fit to the largest extent the animation reaches instead.
        far_ = 0.0
        for dm, (_, D) in moving.items():
            P = np.array([c[0] for mi, lst in parts.items() for c, (_, d_) in zip(lst, meta[mi]) if d_ == dm])
            if len(P):
                H = np.c_[P, np.ones(len(P))]
                far_ = max(far_, max(np.linalg.norm((H @ X.T)[:, :3] - centre, axis=1).max() for X in D))
        ANIM_REPORT[arc.stem] = round(far_ / radius, 2) if moving else None
        if moving and far_ > radius: radius = far_
    # ---- texture SRT animation (BTK): (material, texmtx) -> per-frame 2x4 matrix ----
    tex_anim = {}
    if BTK:
        total, ts = JA.frames(BTK, 120)
        for nm, k, cen, f in BTK['entries']:
            mi = mname.get(nm)
            if mi is None or mi not in parts or k >= len(jmats[mi]['texmtx']): continue
            tm = jmats[mi]['texmtx'][k]
            if (tm['mode'] & 0x3f) in (6, 7, 8, 9): continue          # env / projection maps stay baked
            maya = tm['mode'] & 0x80
            mats = [JA.texmtx_maya(*f(t)[:3], *f(t)[3:]) if maya else JA.texmtx_basic(*f(t), cen[0], cen[1]) for t in ts]
            tex_anim[(mi, k)] = (total, mats)
    # every texgen is evaluated here (env maps from the menu view, texture matrices, projections) and sent as its
    # own texcoord attribute, so each material can run its real J3D TEV setup with identity texgens
    import bake as BK
    K = max(len(jmats[mi]['texgens']) for mi in parts); assert K <= 8
    corners = {}
    for mi, lst in parts.items():
        mt = jmats[mi]
        P_ = np.array([c[0] for c in lst]); N_ = np.array([c[1] for c in lst]); UV = np.array([c[3] for c in lst], float)
        gens = []
        for gi, (typ, src, mtxid) in enumerate(mt['texgens']):
            if src == 4 and mtxid != 60 and (mi, (mtxid - 30) // 3) in tex_anim:
                gens.append(UV.copy())                     # animated: the texture matrix is applied by the GPU
            elif src == 1:                                   # sphere map, seen from the menu camera at rest
                ny = N_[:, 1] * np.cos(np.radians(PITCH)) - N_[:, 2] * np.sin(np.radians(PITCH))
                gens.append(np.stack([0.5 + 0.5 * N_[:, 0], 0.5 - 0.5 * ny], -1))
            else:
                gens.append(BK.texcoord(mt, gi, UV, N_, P_))
        corners[mi] = gens
    alluv = np.concatenate([g for gs in corners.values() for g in gs] or [np.zeros((1, 2))])
    uf = next((f for f in (8, 7, 6, 5, 4, 3, 2, 1, 0) if np.abs(alluv).max() * (1 << f) < 32000), 0)
    pos_i, clr_i, uv_i, nrm_i = {}, {}, {}, {}
    def index(table, key):
        if key not in table: table[key] = len(table)
        return table[key]
    # env maps (texgen from the normal) are generated by the GPU from the live rotation: those materials carry normals
    # view-dependent position texgens (env/view-projection texture matrix modes) are mapped the same way: projected
    # from a fixed game camera they flip between bright and dark as the planet turns, from the normal they stay steady
    def is_env(mt, gi):
        _, src, mtxid = mt['texgens'][gi]; k = (mtxid - 30) // 3
        if src == 1: return True
        return src == 0 and 0 <= k < len(mt['texmtx']) and (mt['texmtx'][k]['mode'] & 0x3f) in (1, 3, 5, 6, 8, 9, 10)
    envmat = {mi for mi in parts if any(is_env(jmats[mi], gi) for gi in range(len(jmats[mi]['texgens'])))}
    dls = {}; chunk_mats = {}
    for mi, lst in sorted(parts.items()):
      # whole triangles only; each corner carries a position-matrix index (GX PNMTXIDX), so a skinned triangle can
      # span several moving matrices. Chunks use at most 10 matrices (slots 0, 3, ..., 27).
      groups = {}
      for t0 in range(0, len(meta[mi]), 3):
          si = meta[mi][t0][0]
          groups.setdefault(si if (BVA and si in BVA['shapes']) else -1, []).append(t0)
      for vs, tris in sorted(groups.items()):
       chunks = [[[], []]]                                # [triangle starts, matrix keys]
       for t0 in tris:
           keys = {meta[mi][t0 + j][1] if meta[mi][t0 + j][1] in moving else -1 for j in range(3)}
           ch_ = chunks[-1]
           if len(set(ch_[1]) | keys) > 10: chunks.append([[], []]); ch_ = chunks[-1]
           ch_[0].append(t0); ch_[1] += [k for k in sorted(keys) if k not in ch_[1]]
       for ci, (tris_c, mkeys) in enumerate(chunks):
        if not tris_c: continue
        ks = [t0 + j for t0 in tris_c for j in range(3)]
        chunk_mats[(mi, vs, ci)] = mkeys
        dl = bytearray([0x90 | 7]) + struct.pack('>H', len(ks))
        mt = jmats[mi]; ch = mt['chan']
        lit = ch[0][0] == 1
        csrc_vtx = ch[0][1] == 1; asrc_vtx = (ch[1][1] == 1) if len(ch) > 1 else True
        mc = mt['matcolor'][0] if mt['matcolor'] else (255, 255, 255, 255)
        for k_ in ks:
            p_, n, c, uv = lst[k_]
            q = tuple(int(round(x * (1 << pf))) for x in (p_ - centre))
            shade = 0.78 + 0.32 * n[1] if lit else 1.0
            rgb = [x * 255 for x in c[:3]] if csrc_vtx else list(mc[:3])
            a_ = c[3] * 255 if (asrc_vtx and len(c) > 3) else mc[3]
            col = tuple(int(np.clip(round(x * shade), 0, 255)) for x in rgb) + (int(np.clip(round(a_), 0, 255)),)
            dm_ = meta[mi][k_][1]
            if moving: dl += bytes([3 * mkeys.index(dm_ if dm_ in moving else -1)])
            dl += struct.pack('>H', index(pos_i, q))
            if mi in envmat: dl += struct.pack('>H', index(nrm_i, tuple(int(np.clip(round(x * 16384), -16384, 16383)) for x in n)))
            dl += struct.pack('>H', index(clr_i, col))
            assert max(map(abs, q)) < 32768, arc
            for gi in range(len(corners[mi])):           # only the texcoords this material uses
                if is_env(mt, gi): continue                 # env map: generated from the normal
                g = np.clip(corners[mi][gi][k_], -32000 / (1 << uf), 32000 / (1 << uf))
                dl += struct.pack('>H', index(uv_i, tuple(int(round(x * (1 << uf))) for x in g)))
        dls[(mi, vs, ci)] = dl_pad(bytes(dl))
    assert max(len(pos_i), len(clr_i), len(uv_i)) < 65536
    pos = b.add('pos', b''.join(struct.pack('>hhh', *x) for x in pos_i), 32)
    clr = b.add('clr', bytes(x for c in clr_i for x in c), 32)
    uv = b.add('uv', b''.join(struct.pack('>hh', *x) for x in uv_i), 32)
    nrm = b.add('nrm', b''.join(struct.pack('>hhh', *x) for x in nrm_i) or bytes(6), 32)
    for key, x in dls.items():
        b.add(f'dl{key}', x)
    empty_dl = b.add('dl_empty', bytes(32))
    for i in texs:
        b.add(f'obj{i}', bytes(32))
    proj = b.add('proj', f32s([[2 / 512, 0, 0, -1], [0, -2 / 384, 0, 1], [0, 0, -1, -0.5], [0, 0, 0, 1]]), 4)
    mtx = b.add('mtx', f32s(np.eye(3, 4)), 32)
    sp, cp = np.sin(np.radians(PITCH)), np.cos(np.radians(PITCH))
    # screen fit: project every vertex (every animation sample too) through the menu transform (obs_write_m) at 72
    # rotation angles; a planet that would leave the screen is scaled down until it fits SCREEN_BOX
    pts = [allp - centre]
    for dm, (_, D) in moving.items():
        P = np.array([c[0] for mi, lst in parts.items() for c, (_, d_) in zip(lst, meta[mi]) if d_ == dm])
        if len(P):
            H = np.c_[P, np.ones(len(P))]
            pts += [(H @ X.T)[:, :3] - centre for X in D[::max(1, len(D) // 30)]]
    pts = np.unique(np.round(np.concatenate(pts), 3), axis=0)
    a_ = np.linspace(0, 2 * np.pi, 72, endpoint=False)[:, None]
    ux = 0.75 * (np.cos(a_) * pts[:, 0] + np.sin(a_) * pts[:, 2])            # screen offsets per unit scale
    uy = -(sp * (np.sin(a_) * pts[:, 0] - np.cos(a_) * pts[:, 2]) + cp * pts[:, 1])
    S0 = SCALE * 192 / radius; S = S0
    (x0_, y0_, x1_, y1_) = SCREEN_BOX
    if ux.max() > 0: S = min(S, (x1_ - X0) / ux.max())
    if ux.min() < 0: S = min(S, (x0_ - X0) / ux.min())
    if uy.max() > 0: S = min(S, (y1_ - Y0) / uy.max())
    if uy.min() < 0: S = min(S, (y0_ - Y0) / uy.min())
    FIT_REPORT[arc.stem] = dict(box=[round(X0 + S0 * ux.min()), round(Y0 + S0 * uy.min()), round(X0 + S0 * ux.max()),
                                           round(Y0 + S0 * uy.max())], shrink=round(S / S0, 2))
    par = b.add('par', f32s([X0, Y0, S, 0.45 / radius, sp, cp, 0.75]), 4)
    gm = {-1: mtx}
    for dm, (total, D) in moving.items():               # vertices are centred: D' = [R | R c + t - c]
        rows = []
        for x in D:
            R = x[:3, :3]; t = x[:3, 3]; rows.append(np.c_[R, R @ centre + t - centre])
        src = b.add(f'bck{dm}', f32s(np.array(rows)), 4); gm[dm] = b.add(f'gm{dm}', f32s(np.eye(3, 4)), 32)
        anims.append((gm[dm], src, 12, len(rows), total, 2))
    tm_dst = {}
    for (mi, k), (total, mats) in tex_anim.items():
        src = b.add(f'btk{mi}_{k}', f32s(np.array(mats)), 4); tm_dst[(mi, k)] = b.add(f'tm{mi}_{k}', f32s(mats[0]), 32)
        anims.append((tm_dst[(mi, k)], src, 8, len(mats), total, 1))
    col_anim = {}
    if BRK:
        total, ts = JA.frames(BRK, 240)
        for kind, fmt_ in (('reg', '>4h'), ('konst', '>4B')):
            for nm, cid, f in BRK[kind]:
                mi = mname.get(nm); lst_ = jmats[mi]['tevcolor' if kind == 'reg' else 'kcolor'] if mi is not None else []
                if mi not in parts or cid >= len(lst_): continue
                base_ = list(lst_[cid]); seq_ = b''
                for t in ts:
                    v = f(t); c_ = [int(round(v[i])) if v[i] is not None else base_[i] for i in range(4)]
                    seq_ += struct.pack(fmt_, *(np.clip(c_, -1024, 1023) if kind == 'reg' else np.clip(c_, 0, 255)))
                src = b.add(f'brk{kind}{mi}_{cid}', seq_, 4); dst = b.add(f'col{kind}{mi}_{cid}', seq_[:len(seq_) // len(ts)], 4)
                col_anim[(kind, mi, cid)] = dst
                anims.append((dst, src, (8 if kind == 'reg' else 4) // 4, len(ts), total, 0))
    md = []; env_dst = {}
    for i, (off, w, h, fmt, (ws, wt)) in texs.items():
        md += [('GXInitTexObj', A(b.offs[f'obj{i}']), A(off), w, h, fmt, ws, wt, 0), ('GXInitTexObjLOD', A(b.offs[f'obj{i}']), 1, 1, 0, 0, 0)]
    md += [('GXSetNumIndStages', 0), ('GXSetProjection', A(proj), 1), ('GXSetScissor', 0, 0, 512, 384),
           ('GXSetColorUpdate', 1)]
    md += [('GXSetVtxAttrFmt', 7, 9, 1, 3, pf), ('GXSetVtxAttrFmt', 7, 11, 1, 5, 0)]
    md += [('GXSetVtxAttrFmt', 7, 13 + gi, 1, 3, uf) for gi in range(K)]
    md += [('GXSetVtxAttrFmt', 7, 10, 0, 3, 14), ('GXSetArray', 10, A(nrm), 6)]
    md += [('GXSetArray', 9, A(pos), 6), ('GXSetArray', 11, A(clr), 4)] + [('GXSetArray', 13 + gi, A(uv), 4) for gi in range(K)]
    md += [('GXInvalidateVtxCache',), ('GXLoadPosMtxImm', A(mtx), 27), ('GXSetCurrentMtx', 27),
           ('GXSetNumChans', 1), ('GXSetChanCtrl', 4, 0, 0, 1, 0, 0, 2)]
    # opaque materials first, then the blended ones (J3D draws translucent shapes last too)
    order = sorted(parts, key=lambda mi: (jmats[mi]['blend'][0] != 0, mi))
    reg = {}
    for mi in order:
        mt = jmats[mi]; nst = len(mt['stages']); ng = len(mt['texgens'])
        md += [('GXClearVtxDesc',)] + ([('GXSetVtxDesc', 0, 1)] if moving else []) + [('GXSetVtxDesc', 9, 3)]
        md += ([('GXSetVtxDesc', 10, 3)] if mi in envmat else []) + [('GXSetVtxDesc', 11, 3)] + [('GXSetVtxDesc', 13 + j, 3) for j in range(sum(not is_env(mt, gi) for gi in range(ng)))]
        gens_ = []; slot_ = 0                         # non-env texgens read TEX0, TEX1, ... in order (no gaps:
        for gi, (typ, src_, mtxid) in enumerate(mt['texgens']):   # the XF texcoord count must match the vertex)
            k = (mtxid - 30) // 3
            if is_env(mt, gi):                              # env map: 2x4 from the live view rotation (obs.c kind 3)
                sS, sT = mt['texmtx'][k]['scale'] if 0 <= k < len(mt['texmtx']) else (1.0, 1.0)
                key = ('env', round(sS, 4), round(sT, 4))
                if key not in env_dst:
                    env_dst[key] = b.add(f'env{len(env_dst)}', bytes(32), 32)
                    anims.append((env_dst[key], b.add(f'envs{len(env_dst)}', f32s([sS, sT]), 4), 8, 2, 1, 3))
                md.append(('GXLoadTexMtxImm', A(env_dst[key]), 30 + 3 * gi, 1)); gens_.append((30 + 3 * gi, 1))
            elif src_ == 4 and mtxid != 60 and (mi, k) in tm_dst:
                md.append(('GXLoadTexMtxImm', A(tm_dst[(mi, k)]), 30 + 3 * gi, 1)); gens_.append((30 + 3 * gi, 4 + slot_)); slot_ += 1
            else: gens_.append((60, 4 + slot_)); slot_ += 1
        md += [('GXSetNumTexGens', ng)] + [('GXSetTexCoordGen2', gi, 1, gens_[gi][1], gens_[gi][0], 0, 125) for gi in range(ng)]
        for ti, t_index in enumerate(mt['tex']):
            md.append(('GXLoadTexObj', A(b.offs[f'obj{t_index}']), ti))
        for ri, col in enumerate(mt['tevcolor'][:4]):
            key = ('c', tuple(col))
            if key not in reg: reg[key] = b.add(f'c{len(reg)}', struct.pack('>4h', *col), 4)
            md.append(('GXSetTevColorS10', (1, 2, 3, 0)[ri], A(col_anim.get(('reg', mi, ri), reg[key]))))
        for ri, col in enumerate(mt['kcolor'][:4]):
            key = ('k', tuple(col))
            if key not in reg: reg[key] = b.add(f'k{len(reg)}', bytes(col), 4)
            md.append(('GXSetTevKColor', ri, A(col_anim.get(('konst', mi, ri), reg[key]))))
        md.append(('GXSetNumTevStages', nst))
        for si, st in enumerate(mt['stages']):
            (cin, *cop), (ain, *aop) = st['color'], st['alpha']
            md += [('GXSetTevOrder', si, *st['order']), ('GXSetTevSwapMode', si, 0, 0), ('GXSetTevDirect', si),
                   ('GXSetTevKColorSel', si, st['kcsel']), ('GXSetTevKAlphaSel', si, st['kasel']),
                   ('GXSetTevColorIn', si, *[CIN.index(x) for x in cin]), ('GXSetTevColorOp', si, *cop),
                   ('GXSetTevAlphaIn', si, *[AIN.index(x) for x in ain]), ('GXSetTevAlphaOp', si, *aop)]
        bl = mt['blend']
        md += [('GXSetAlphaCompare', *mt['alphacomp']), ('GXSetBlendMode', *bl), ('GXSetAlphaUpdate', 0 if bl[0] else 1),
               ('GXSetZMode', *mt['zmode']), ('GXSetCullMode', mt['cull'])]
        for key in sorted(k for k in dls if k[0] == mi):
            md += [('GXLoadPosMtxImm', A(gm[g]), 3 * slot) for slot, g in enumerate(chunk_mats[key])] if moving else []
            md += [('GXCallDisplayList', A(b.offs[f'dl{key}']), len(dls[key]))]
    md += [('GXSetZMode', 0, 7, 0), ('GXSetNumChans', 0), ('GXSetBlendMode', 0, 1, 0, 0), ('GXSetAlphaUpdate', 1),
           ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetNumTevStages', 1), ('GXSetNumTexGens', 1),
           ('GXSetTexCoordGen2', 0, 1, 4, 60, 0, 125)]
    md += [('GXSetTevDirect', s_) for s_ in range(16)] + [('GXSetTevSwapMode', s_, 0, 0) for s_ in range(16)]
    sc = BL.script(md, addr)
    vis = []
    if BVA:
        total, ts = JA.frames(BVA, 240)
        for key in dls:
            if key[1] < 0: continue
            call = struct.pack('>II', A(b.offs[f'dl{key}']), len(dls[key])); at = sc.find(call)
            assert at > 0 and sc.find(call, at + 1) < 0
            seq_ = b''.join(call if BVA['shapes'][key[1]](t) else struct.pack('>II', A(empty_dl), 32) for t in ts)
            vis.append((at, b.add(f'bva{key}', seq_, 4), len(ts), total))
    so = b.add('script', sc, 32)
    for at, src, n_, total in vis:
        anims.append((so + at, src, 2, n_, total, 0))
    at_ = b.add('anims', b''.join(struct.pack('>8I', *a_, 0, 0) for a_ in anims) or bytes(4), 4)
    b.body += bytes(-(64 + len(b.body)) % 32)
    size = 64 + len(b.body)
    name = arc.stem[4:].encode()[:23]
    hdr = struct.pack('>4s9I', b'PLNT', 1, size, so, len(sc), par, mtx, sum(len(l) for l in parts.values()) // 3,
                      at_, len(anims)) + name.ljust(24, b'\0')
    out = hdr + bytes(b.body); assert len(out) == size and size % 32 == 0
    cache.parent.mkdir(parents=True, exist_ok=True); cache.write_bytes(out)
    return out


FIT_REPORT = {}    # planet -> screen box at the old scale (x0, y0, x1, y1 of 512x384) and the shrink applied
SCREEN_BOX = tuple(float(v) for v in os.environ.get('OBS_SCREEN_BOX', '16,12,496,372').split(','))   # where a planet may be drawn (512x384 menu space; narrower with channels beside it)
ANIM_REPORT = {}   # planet -> animated extent / rest radius (None: no joint animation)


def build_pool(addr):
    """Pool file appended to the csm at POOL_BASE (a fixed, 64 KB aligned offset after the U8 archive): the planet
    blobs back to back. The board asset holds each planet's (offset in the pool, size), so the draw module reads with
    absolute seeks only, through the menu's own ES functions, like the menu and the music reader do."""
    arcs = pool_arcs(); names = [a.stem[4:] for a in arcs]
    blobs = [planet_blob(a, addr) for a in arcs]
    for k_, v_ in sorted(FIT_REPORT.items(), key=lambda x: x[1]['shrink']):
        if v_['shrink'] < 1: print('off screen:', k_, v_, flush=True)
    print('animated extent / rest radius:', {k: v for k, v in sorted(ANIM_REPORT.items(), key=lambda x: -(x[1] or 0)) if v}, flush=True)
    offs = [int(o) for o in np.cumsum([0] + [len(x) for x in blobs[:-1]])]
    assert all(len(x) % 32 == 0 for x in blobs)
    return names, blobs, offs, b''.join(blobs)


POOL_ALIGN = 0x10000
POOL_CHUNK = int(os.environ.get('OBS_CHUNK', str(16 * 1024)), 0)      # bytes read per frame (multiple of 32)
POOL_BASE = 0                                                          # set by glbg from the cache, checked by build_live


def pool_base_file(profile): return Path(__file__).parent / 'cache' / f'pool-base-{profile}.txt'


def glbg(tpl_len, profile, extra):
    addr, _, _ = BL.gx_addresses(profile); addr = {**addr, **{k: extra[k] for k in ('GXSetArray', 'GXSetChanCtrl', 'GXInvalidateVtxCache', 'GXSetTevColorS10', 'GXSetTevKColor', 'GXSetTevKColorSel')}}
    cam = L.camera(); GG = L.galaxy_grid(cam)
    b = Blob(tpl_len + 64); tex = {}
    T = L.textures()
    live = MODEL != 'full' and SKY == 'live'
    sky = live or (SKY if MODEL != 'full' and SKY and Path(SKY).exists() else None)
    if live:                                                     # SMG2 World 1 sky, drawn in 3D (sky3d.py)
        import sky3d; S3 = sky3d.prepare()
        for n, (data, w, h, fmt) in S3['texs'].items():
            tex[n] = (b.add(n, data, 32), w, h, fmt, (1, 1), 1)
        for n, data in S3['arrays'].items():
            b.add('skyarr_' + n, data, 32)
    elif sky:                                                    # static backdrop (render_sky.py), RGB565 512x384
        tex['sky'] = (b.add('sky', rgb565_tiles(np.load(sky)), 32), 512, 384, 4, (0, 0), 1)
    # ---- galaxy textures (as build_look) ----
    for n in (() if sky else ('galaxy3_2s', 'galaxy3_3s', 'kumot')):
        raw, w, h = BL.tex0_raw(L.HERE / f'x-earth/galaxy.d/Textures(NW4R)/{n}')
        tex[n] = (b.add(n, raw), w, h, 1, (1, 1), 1)
    if not sky:
        glow = np.concatenate([BL.q8(T['glow']), np.full(T['glow'].shape[:2] + (1,), 255, np.uint8)], -1)
        tex['glow'] = (b.add('glow', BL.rgba8_tiles(glow)), 16, 32, 6, (0, 0), 1)
    for n in (() if sky else ('c0', 'c1')):
        px = np.broadcast_to(np.concatenate([BL.q8(T[n]), [255]]).astype(np.uint8), (4, 4, 4))
        tex[n] = (b.add(n, BL.rgba8_tiles(np.array(px))), 4, 4, 6, (0, 0), 1)
    # ---- observatory model ----
    if MODEL == 'full':
        return glbg_full(b, tex, addr, GG)
    dls = {}; models = []
    for k, arc in enumerate(() if POOL_ON else model_arcs()):
        m, jmats, parts = load_model(arc)
        P = f'm{k}_'
        for i, t in enumerate(m.textures):                     # level 0 only
            bpp = {0: 4, 1: 8, 2: 8, 3: 16, 4: 16, 5: 16, 6: 32, 14: 4}[t['fmt']]
            bw, bh = {4: (8, 8), 8: (8, 4), 16: (4, 4), 32: (4, 4)}[bpp]          # tile size
            size = -(-t['w'] // bw) * bw * (-(-t['h'] // bh) * bh) * bpp // 8
            tex[f'{P}obs{i}'] = (b.add(f'{P}obs{i}', m.d[t['data']:t['data'] + size], 32), t['w'], t['h'], t['fmt'], t['wrap'], 1)
        allp = np.array([c[0] for lst in parts.values() for c in lst])
        centre = (allp.max(0) + allp.min(0)) / 2
        radius = np.linalg.norm(allp - centre, axis=1).max()
        far = np.abs(allp - centre).max(); pf = next(f for f in (4, 3, 2, 1, 0) if far * (1 << f) < 32000)
        alluv = np.array([c[3] for lst in parts.values() for c in lst]); uf = next(f for f in (8, 7, 6, 5, 4) if np.abs(alluv).max() * (1 << f) < 32000)
        pos_i, clr_i, uv_i = {}, {}, {}
        def index(table, key):
            if key not in table: table[key] = len(table)
            return table[key]
        for mi, lst in sorted(parts.items()):
            dl = bytearray([0x90 | 7]) + struct.pack('>H', len(lst))
            mt = jmats[mi]; env = mt['texgens'][0][1] == 1             # texgen from the normal: reflection map
            unlit = (mt['chan'][0] or (1,))[0] == 0
            for p, n, c, uv in lst:
                q = tuple(int(round(x * (1 << pf))) for x in (p - centre))
                shade = 1.0 if unlit else 0.78 + 0.32 * n[1]
                if env:                                                # sphere map, seen from the menu camera at rest
                    ny = n[1] * np.cos(np.radians(PITCH)) - n[2] * np.sin(np.radians(PITCH))
                    uv = (0.5 + 0.5 * n[0], 0.5 - 0.5 * ny)
                col = tuple(int(np.clip(round(x * 255 * shade), 0, 255)) for x in c[:3]) + (255,)
                t_ = tuple(int(round(x * (1 << uf))) for x in uv)
                assert max(map(abs, q)) < 32768 and max(map(abs, t_)) < 32768, arc
                dl += struct.pack('>HHH', index(pos_i, q), index(clr_i, col), index(uv_i, t_))
            dls[f'{P}obs{mi}'] = dl_pad(bytes(dl))
        assert max(len(pos_i), len(clr_i), len(uv_i)) < 65536
        models.append(dict(arc=Path(arc).stem, jmats=jmats, parts=sorted(parts), radius=radius, P=P, pf=pf, uf=uf,
                           pos=b.add(P + 'pos', b''.join(struct.pack('>hhh', *x) for x in pos_i), 32),
                           clr=b.add(P + 'clr', bytes(x for c in clr_i for x in c), 32),
                           uv=b.add(P + 'uv', b''.join(struct.pack('>hh', *x) for x in uv_i), 32),
                           triangles=sum(len(l) for l in parts.values()) // 3))
    # ---- texture objects ----
    init = []
    for n, (off, w, h, fmt, (ws, wt), lvls) in tex.items():
        o = b.add('obj_' + n, bytes(32))
        init.append(('GXInitTexObj', A(o), A(off), w, h, fmt, ws, wt, 0))
        init.append(('GXInitTexObjLOD', A(o), 1, 1, 0, 0, 0))
    obj = lambda n: A(b.offs['obj_' + n])
    # ---- matrices ----
    mt = {'proj': [[2 / 512, 0, 0, -1], [0, -2 / 384, 0, 1], [0, 0, -1, -0.5], [0, 0, 0, 1]],
          'ident': [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]],
          'ind_galaxy': [[0.783203125, 0, 0], [0, 0.783203125, 0]]}
    if live:
        mt['skyview'] = S3['view']; mt['skyproj'] = S3['proj']
    for n, mm in mt.items():
        b.add('m_' + n, f32s(mm), 4)
    mtx = lambda n: A(b.offs['m_' + n])
    obs_mtx = b.add('obs_mtx', f32s(np.eye(3, 4)), 32)
    sp, cp = np.sin(np.radians(PITCH)), np.cos(np.radians(PITCH))
    for mo in models:
        mo['par'] = b.add(mo['P'] + 'par', f32s([X0, Y0, SCALE * 192 / mo['radius'], 0.45 / mo['radius'], sp, cp, 0.75]), 4)
    obs_par = models[0]['par'] if models else b.add('par_dummy', f32s([X0, Y0, 1, 1, 0, 1, 0.75]), 4)
    anims = []
    for k in (() if sky else range(6)):
        g0 = L.galaxy_layer_mtx(k, 0.0); g1 = L.galaxy_layer_mtx(k, 1.0)
        anims.append((f'gal{k}', g0, np.zeros((3, 4)), g1 - g0))
    if live:
        for n, (base, kt) in S3['mats'].items():
            anims.append(('sky_' + n, base, np.zeros((3, 4)), kt))
    for n, base, p_, t_ in anims:
        b.add('d_' + n, f32s(base), 32)
    table = b''.join(struct.pack('>I', b.offs['d_' + n]) + f32s(base) + f32s(p_) + f32s(t_) for n, base, p_, t_ in anims)
    anim_off = b.add('anim', table or bytes(4), 4)
    d = lambda n: A(b.offs['d_' + n])
    if live:
        dls.update({k: dl_pad(v) for k, v in S3['dls'].items()})
    elif sky:                                                      # one full-board quad: pos XY f32, uv f32
        q = [(0, 0, 0, 0), (512, 0, 1, 0), (512, 384, 1, 1), (0, 384, 0, 1)]
        dls['sky'] = dl_pad(bytes([0x80 | 7]) + struct.pack('>H', 4) + b''.join(struct.pack('>4f', *v) for v in q))
    else:
        dls['galaxy'] = dl_pad(BL.strips_galaxy(GG))
    for n, x in dls.items():
        b.add('dl_' + n, x)
    dl = lambda n: (A(b.offs['dl_' + n]), len(dls[n]))
    if live:
        draw = sky3d.draw(obj, dl, lambda n: A(b.offs['skyarr_' + n]), mtx, lambda n: d('sky_' + n), mtx('skyview'), mtx('skyproj'))
        draw += [('GXSetProjection', mtx('proj'), 1)]
    elif sky:
        draw = [('GXSetScissor', 0, 0, 512, 384), ('GXSetProjection', mtx('proj'), 1),
                ('GXLoadPosMtxImm', mtx('ident'), 27), ('GXSetCurrentMtx', 27),
                ('GXSetNumChans', 0), ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0),
                ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1),
                ('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 13, 1),
                ('GXSetVtxAttrFmt', 7, 9, 0, 4, 0), ('GXSetVtxAttrFmt', 7, 13, 1, 4, 0),
                ('GXSetNumTexGens', 1), ('GXSetTexCoordGen2', 0, 1, 4, 60, 0, 125), ('GXLoadTexObj', obj('sky'), 0),
                ('GXSetNumIndStages', 0), ('GXSetNumTevStages', 1)]
        draw += tev(0, 0, 0, (ZERO, ZERO, ZERO, TEXC), (A_ZERO, A_ZERO, A_ZERO, A_KONST))
        draw += [('GXCallDisplayList', *dl('sky'))]
    # ---- draw script: pass 1 galaxy (identical to build_look) ----
    else:
      draw = [('GXSetScissor', 0, 0, 512, 384), ('GXSetProjection', mtx('proj'), 1),
            ('GXLoadPosMtxImm', mtx('ident'), 27), ('GXSetCurrentMtx', 27),
            ('GXSetNumChans', 0), ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0),
            ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1)]
      draw += [('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 13, 1),
               ('GXSetVtxAttrFmt', 7, 9, 0, 3, 4), ('GXSetVtxAttrFmt', 7, 13, 1, 3, 13), ('GXSetNumTexGens', 7)]
      for k in range(6):
          draw += [('GXSetTexCoordGen2', k, 1, 4, 42 + 3 * k, 0, 125), ('GXLoadTexMtxImm', d(f'gal{k}'), 42 + 3 * k, 1)]
      draw += [('GXSetTexCoordGen2', 6, 1, 4, 60, 0, 125)]
      for n, mp in (('galaxy3_2s', 0), ('galaxy3_3s', 1), ('kumot', 2), ('glow', 3), ('c0', 4), ('c1', 5)):
          draw.append(('GXLoadTexObj', obj(n), mp))
      draw += [('GXSetNumIndStages', 1), ('GXSetIndTexOrder', 0, 5, 2), ('GXSetIndTexCoordScale', 0, 0, 0),
               ('GXSetIndTexMtx', 1, mtx('ind_galaxy'), 0xFFFFFFFD), ('GXSetNumTevStages', 7)]
      draw += tev(0, 2, 2, (ZERO, ZERO, ZERO, ZERO), (A_KONST, A_ZERO, A_TEXA, A_ZERO))
      draw += tev(1, 3, 2, (ZERO, ZERO, ZERO, ZERO), (A_ZERO, A_TEXA, A_PREV, A_ZERO), ind=1)
      draw += tev(2, 6, 4, (TEXC, ZERO, APREV, ZERO), (A_ZERO, A_ZERO, A_ZERO, A_PREV))
      draw += tev(3, 6, 5, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))
      draw += tev(4, 0, 0, (ZERO, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_TEXA))
      draw += tev(5, 1, 1, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))
      draw += tev(6, 4, 3, (TEXC, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_KONST), ind=1)
      draw += [('GXCallDisplayList', *dl('galaxy'))]
    draw += [('GXSetNumIndStages', 0)] + [('GXSetTevDirect', s) for s in range(7)]
    # ---- pass 2: one script per page model (run by obs_models in the draw module) ----
    global POOL
    if POOL_ON:          # +56 = (slots, slot bytes, slot offsets..., start planet, pool count), +60 = 'POOL'
        global POOL_BASE
        names, blobs, offs, POOL = build_pool(addr)
        bf = pool_base_file(profile); POOL_BASE = int(bf.read_text(), 0) if bf.exists() else 0x1000000
        slot = max(len(x) for x in blobs)
        so_ = [b.add(f'slot{i}', blobs[0].ljust(slot, b'\0') if i == 0 else bytes(slot), 32) for i in range(POOL_SLOTS)]
        stream = os.environ.get('OBS_STREAM', '1') == '1'   # 0: hardware isolation test, never calls IOS
        # table: slots, slot bytes, slot offsets, start planet, count (0 = no streaming), pool base in the theme file,
        # bytes per frame, then (offset in the pool, size) per planet
        assert POOL_CHUNK % 32 == 0 and POOL_BASE % 32 == 0
        table = (struct.pack('>II', POOL_SLOTS, slot) + b''.join(struct.pack('>I', o) for o in so_) +
                 struct.pack('>IIII', 0, len(blobs) if stream else 0, POOL_BASE, POOL_CHUNK) +
                 b''.join(struct.pack('>II', o, len(x)) for o, x in zip(offs, blobs)))
        models_info = dict(pool=len(blobs), pool_bytes=len(POOL), slot_bytes=slot,
                           biggest=names[max(range(len(blobs)), key=lambda i: len(blobs[i]))])
    else:
        table = struct.pack('>I', len(models) | (0x80000000 if RANDOM else 0)); models_info = None
    for mo in models:
        P, jmats = mo['P'], mo['jmats']
        md = [('GXSetNumIndStages', 0), ('GXSetProjection', mtx('proj'), 1), ('GXSetScissor', 0, 0, 512, 384),
              ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1), ('GXSetBlendMode', 0, 1, 0, 0),
              ('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 3), ('GXSetVtxDesc', 11, 3), ('GXSetVtxDesc', 13, 3),
              ('GXSetVtxAttrFmt', 7, 9, 1, 3, mo['pf']), ('GXSetVtxAttrFmt', 7, 11, 1, 5, 0), ('GXSetVtxAttrFmt', 7, 13, 1, 3, mo['uf']),
              ('GXSetArray', 9, A(mo['pos']), 6), ('GXSetArray', 11, A(mo['clr']), 4), ('GXSetArray', 13, A(mo['uv']), 4),
              ('GXInvalidateVtxCache',),
              ('GXLoadPosMtxImm', A(obs_mtx), 27), ('GXSetCurrentMtx', 27),
              ('GXSetNumChans', 1), ('GXSetChanCtrl', 4, 0, 0, 1, 0, 0, 2),
              ('GXSetNumTexGens', 1), ('GXSetTexCoordGen2', 0, 1, 4, 60, 0, 125),
              ('GXSetNumTevStages', 1),
              ('GXSetTevOrder', 0, 0, 0, 4), ('GXSetTevSwapMode', 0, 0, 0),
              ('GXSetTevColorIn', 0, ZERO, TEXC, RASC, ZERO), ('GXSetTevColorOp', 0, 0, 0, 0, 1, 0),
              ('GXSetTevAlphaIn', 0, A_ZERO, A_ZERO, A_ZERO, KONST_A), ('GXSetTevKAlphaSel', 0, 0),
              ('GXSetTevAlphaOp', 0, 0, 0, 0, 1, 0), ('GXSetTevDirect', 0),
              ('GXSetZMode', 1, 3, 1), ('GXSetCullMode', 0)]
        for mi in mo['parts']:
            tex_index = jmats[mi]['tex'][0]
            env = jmats[mi]['texgens'][0][1] == 1                      # shiny: ras * (1 + reflection)
            md += [('GXSetTevColorIn', 0, ZERO, TEXC, RASC, RASC if env else ZERO),
                   ('GXLoadTexObj', obj(f'{P}obs{tex_index}'), 0), ('GXCallDisplayList', *dl(f'{P}obs{mi}'))]
        md += [('GXSetZMode', 0, 7, 0), ('GXSetNumChans', 0), ('GXSetBlendMode', 0, 1, 0, 0), ('GXSetAlphaUpdate', 1)]
        md += [('GXSetTevDirect', s) for s in range(7)]
        sc = BL.script(md, addr); so = b.add(P + 'script', sc, 4)
        table += struct.pack('>III', so, len(sc), mo['par'])
    page_tab = b.add('pages', table, 4)
    si = b.add('init', BL.script(init, addr), 4); sd = b.add('draw', BL.script(draw, addr), 4)
    hdr = b'GLBG0002' + struct.pack('>IIIIIII', 1, si, len(BL.script(init, addr)), sd, len(BL.script(draw, addr)), anim_off, len(anims))
    hdr += bytes(4)                                  # +36 INIT mark
    hdr += bytes(4)                                  # +40 draw module offset (build_live)
    hdr += struct.pack('>I4sI', obs_mtx, b'OBSV', obs_par)
    hdr += struct.pack('>I4s', page_tab, b'POOL' if POOL_ON else b'PAGE')    # +56 model table, +60 'PAGE' / 'POOL'
    assert len(hdr) == 64
    info = dict(models=models_info or [(mo['arc'], mo['triangles']) for mo in models],
                dl_bytes=sum(len(v) for v in dls.values()), block_bytes=64 + len(b.body))
    return hdr + bytes(b.body), info


def full_arrays():
    """bake/observatory-30k.npz -> centred s16 positions, RGB565 colours (shade baked from smooth normals), triangles."""
    d = np.load(BAKED); V = d['V'].astype(np.float64); F_ = d['F'].astype(np.int64); C = d['C'].astype(np.float64)
    fn = np.cross(V[F_[:, 1]] - V[F_[:, 0]], V[F_[:, 2]] - V[F_[:, 0]])          # area-weighted
    vn = np.zeros_like(V)
    for j in range(3): np.add.at(vn, F_[:, j], fn)
    vn /= np.linalg.norm(vn, axis=1, keepdims=True) + 1e-12
    centre = (V.max(0) + V.min(0)) / 2; radius = np.linalg.norm(V - centre, axis=1).max()
    shade = 0.74 + 0.30 * vn[:, 1]                                               # light from above, spin-invariant
    rgb = np.clip(C * shade[F_][..., None], 0, 1)
    r5 = np.round(rgb[..., 0] * 31).astype(int); g6 = np.round(rgb[..., 1] * 63).astype(int); b5 = np.round(rgb[..., 2] * 31).astype(int)
    c565 = (r5 << 11) | (g6 << 5) | b5                                             # (n,3)
    pos = np.round(V - centre).astype(int); assert np.abs(pos).max() < 32768
    cols, cidx = np.unique(c565.ravel(), return_inverse=True)
    return pos, cols, F_, cidx.reshape(-1, 3), centre, radius


def glbg_full(b, tex, addr, GG):
    pos, cols, F_, CI, centre, radius = full_arrays()
    pos_arr = b.add('pos', pos.astype('>i2').tobytes(), 32)
    clr_arr = b.add('clr', cols.astype('>u2').tobytes(), 32)
    dls = {}
    CH = 21000                                                                   # triangles per draw (vertex count is u16)
    for k in range(0, len(F_), CH):
        f = F_[k:k + CH]; c = CI[k:k + CH]
        body = np.stack([f, c], -1).astype('>u2').reshape(-1).tobytes()        # per corner: pos idx, colour idx
        dls[f'obs{k // CH}'] = dl_pad(bytes([0x90 | 7]) + struct.pack('>H', 3 * len(f)) + body)
    init = []
    for n, (off, w, h, fmt, (ws, wt), lvls) in tex.items():
        o = b.add('obj_' + n, bytes(32))
        init.append(('GXInitTexObj', A(o), A(off), w, h, fmt, ws, wt, 0))
        init.append(('GXInitTexObjLOD', A(o), 1, 1, 0, 0, 0))
    obj = lambda n: A(b.offs['obj_' + n])
    mt = {'proj': [[2 / 512, 0, 0, -1], [0, -2 / 384, 0, 1], [0, 0, -1, -0.5], [0, 0, 0, 1]],
          'ident': [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]],
          'ind_galaxy': [[0.783203125, 0, 0], [0, 0.783203125, 0]]}
    for n, mm in mt.items():
        b.add('m_' + n, f32s(mm), 4)
    mtx = lambda n: A(b.offs['m_' + n])
    obs_mtx = b.add('obs_mtx', f32s(np.eye(3, 4)), 32)
    sp, cp = np.sin(np.radians(PITCH)), np.cos(np.radians(PITCH))
    obs_par = b.add('obs_par', f32s([X0, Y0, SCALE * 192 / radius, 0.45 / radius, sp, cp, 0.75]), 4)
    anims = []
    for k in range(6):
        g0 = L.galaxy_layer_mtx(k, 0.0); g1 = L.galaxy_layer_mtx(k, 1.0)
        anims.append((f'gal{k}', g0, np.zeros((3, 4)), g1 - g0))
    for n, base, p_, t_ in anims:
        b.add('d_' + n, f32s(base), 4)
    table = b''.join(struct.pack('>I', b.offs['d_' + n]) + f32s(base) + f32s(p_) + f32s(t_) for n, base, p_, t_ in anims)
    anim_off = b.add('anim', table, 4)
    d = lambda n: A(b.offs['d_' + n])
    dls['galaxy'] = dl_pad(BL.strips_galaxy(GG))
    for n, x in dls.items():
        b.add('dl_' + n, x)
    dl = lambda n: (A(b.offs['dl_' + n]), len(dls[n]))
    draw = [('GXSetScissor', 0, 0, 512, 384), ('GXSetProjection', mtx('proj'), 1),
            ('GXLoadPosMtxImm', mtx('ident'), 27), ('GXSetCurrentMtx', 27),
            ('GXSetNumChans', 0), ('GXSetZMode', 0, 7, 0), ('GXSetBlendMode', 0, 1, 0, 0),
            ('GXSetAlphaCompare', 7, 0, 0, 7, 0), ('GXSetCullMode', 0), ('GXSetColorUpdate', 1), ('GXSetAlphaUpdate', 1)]
    draw += [('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 1), ('GXSetVtxDesc', 13, 1),
             ('GXSetVtxAttrFmt', 7, 9, 0, 3, 4), ('GXSetVtxAttrFmt', 7, 13, 1, 3, 13), ('GXSetNumTexGens', 7)]
    for k in range(6):
        draw += [('GXSetTexCoordGen2', k, 1, 4, 42 + 3 * k, 0, 125), ('GXLoadTexMtxImm', d(f'gal{k}'), 42 + 3 * k, 1)]
    draw += [('GXSetTexCoordGen2', 6, 1, 4, 60, 0, 125)]
    for n, mp in (('galaxy3_2s', 0), ('galaxy3_3s', 1), ('kumot', 2), ('glow', 3), ('c0', 4), ('c1', 5)):
        draw.append(('GXLoadTexObj', obj(n), mp))
    draw += [('GXSetNumIndStages', 1), ('GXSetIndTexOrder', 0, 5, 2), ('GXSetIndTexCoordScale', 0, 0, 0),
             ('GXSetIndTexMtx', 1, mtx('ind_galaxy'), 0xFFFFFFFD), ('GXSetNumTevStages', 7)]
    draw += tev(0, 2, 2, (ZERO, ZERO, ZERO, ZERO), (A_KONST, A_ZERO, A_TEXA, A_ZERO))
    draw += tev(1, 3, 2, (ZERO, ZERO, ZERO, ZERO), (A_ZERO, A_TEXA, A_PREV, A_ZERO), ind=1)
    draw += tev(2, 6, 4, (TEXC, ZERO, APREV, ZERO), (A_ZERO, A_ZERO, A_ZERO, A_PREV))
    draw += tev(3, 6, 5, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))
    draw += tev(4, 0, 0, (ZERO, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_TEXA))
    draw += tev(5, 1, 1, (ZERO, TEXC, APREV, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_PREV))
    draw += tev(6, 4, 3, (TEXC, ZERO, ZERO, CPREV), (A_ZERO, A_ZERO, A_ZERO, A_KONST), ind=1)
    draw += [('GXCallDisplayList', *dl('galaxy'))]
    # ---- pass 2: observatory, vertex colours only (RGB565, indexed) ----
    draw += [('GXSetNumIndStages', 0)] + [('GXSetTevDirect', s) for s in range(7)]
    draw += [('GXClearVtxDesc',), ('GXSetVtxDesc', 9, 3), ('GXSetVtxDesc', 11, 3),
             ('GXSetVtxAttrFmt', 7, 9, 1, 3, 0), ('GXSetVtxAttrFmt', 7, 11, 0, 0, 0),
             ('GXSetArray', 9, A(pos_arr), 6), ('GXSetArray', 11, A(clr_arr), 2),
             ('GXInvalidateVtxCache',),
             ('GXLoadPosMtxImm', A(obs_mtx), 27), ('GXSetCurrentMtx', 27),
             ('GXSetNumChans', 1), ('GXSetChanCtrl', 4, 0, 0, 1, 0, 0, 2),
             ('GXSetNumTexGens', 0), ('GXSetNumTevStages', 1),
             ('GXSetTevOrder', 0, 0xFF, 0xFF, 4), ('GXSetTevSwapMode', 0, 0, 0),
             ('GXSetTevColorIn', 0, ZERO, ZERO, ZERO, RASC), ('GXSetTevColorOp', 0, 0, 0, 0, 1, 0),
             ('GXSetTevAlphaIn', 0, A_ZERO, A_ZERO, A_ZERO, KONST_A), ('GXSetTevKAlphaSel', 0, 0),
             ('GXSetTevAlphaOp', 0, 0, 0, 0, 1, 0),
             ('GXSetZMode', 1, 3, 1), ('GXSetCullMode', 0)]
    for n in sorted(k for k in dls if k.startswith('obs')):
        draw += [('GXCallDisplayList', *dl(n))]
    draw += [('GXSetZMode', 0, 7, 0), ('GXSetNumChans', 0)]
    draw += [('GXSetBlendMode', 0, 1, 0, 0), ('GXSetAlphaUpdate', 1)] + [('GXSetTevDirect', s) for s in range(7)]
    si = b.add('init', BL.script(init, addr), 4); sd = b.add('draw', BL.script(draw, addr), 4)
    hdr = b'GLBG0002' + struct.pack('>IIIIIII', 1, si, len(BL.script(init, addr)), sd, len(BL.script(draw, addr)), anim_off, len(anims))
    hdr += bytes(8) + struct.pack('>I4sI', obs_mtx, b'OBSV', obs_par)
    hdr += bytes(64 - len(hdr))
    info = dict(model='full', triangles=len(F_), positions=len(pos), colours=len(cols),
                dl_bytes={k: len(v) for k, v in dls.items()}, block_bytes=64 + len(b.body))
    return hdr + bytes(b.body), info


if __name__ == '__main__':
    import json
    ex = {k: int(v, 16) for k, v in json.loads((Path(__file__).resolve().parents[2] / 'experiments' / 'smg-wii-theme' / 'maps' / 'vwii-610-eur.json').read_text()).items() if isinstance(v, str)}
    blk, info = glbg(64 + 786432, 'vwii-610-eur', ex)
    print(info)


SKY = os.environ.get('OBS_SKY', 'live')   # 'live' = SMG2 World 1 sky in 3D, path to .npy = static picture, '' = MKW galaxy


def rgb565_tiles(img):
    """float RGB (384,512,3) -> GX RGB565 4x4 tiles, ordered dither."""
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 - 0.5
    h, w, _ = img.shape; th = np.tile(bayer, (h // 4, w // 4))[..., None]
    x = np.clip(img, 0, 1); lv = np.array([31, 63, 31])
    q = np.clip(np.floor(x * lv + 0.5 + th * 0.999), 0, lv).astype(np.uint16)
    v = (q[..., 0] << 11) | (q[..., 1] << 5) | q[..., 2]
    return v.reshape(h // 4, 4, w // 4, 4).transpose(0, 2, 1, 3).astype('>u2').tobytes()


def first_frame(fmt):
    """Board TPL pixels shown before the first live frame: preview/first-frame.npy (sim_sky3d.py at t=0 +
    preview_mini2.py at the start angle; regenerate both when the sky, model or placement change). None = keep."""
    # first-frame.npy has Supermassive in it; for any other start planet show the sky alone until the first live frame
    f = Path(__file__).parent / ('preview/first-frame.npy' if POOL_START == 'BigGalaxy' or not POOL_ON else 'preview/sky3d-t0.npy')
    if MODEL == 'full' or SKY != 'live' or not f.exists(): return None
    img = np.clip(np.load(f), 0, 1)
    if fmt == 4: return rgb565_tiles(img)
    rgba = np.concatenate([np.round(img * 255).astype(np.uint8), np.full(img.shape[:2] + (1,), 255, np.uint8)], -1)
    return BL.rgba8_tiles(rgba)

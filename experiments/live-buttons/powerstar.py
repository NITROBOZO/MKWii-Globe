"""Super Mario Galaxy Power Star (ObjectData/PowerStar.arc -> powerstar.bdl).

Shapes (powerstar.bva frame 0 = a normal, uncollected star): 0 body (FooMat), 1 Eye, 2 Eye(2).
Shapes 3 (Empty shell) and 4 (Eye(3)) belong to the 'already collected' look and are skipped.
FooMat samples a 16x16 colour ramp in texture slot 5; powerstar.btp selects the colour:
PowerStar.0 gold, .1 blue, .2 green, .3 red (model textures 1..4).
"""
import sys
from pathlib import Path
import numpy as np
R = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(R / 'experiments/mkw-globe/tools'))
import j3d

SRC = R / 'inputs/smg-disc/powerstar.d/powerstar.bdl'
SHAPES = (0, 1, 2)


def load():
    m = j3d.J3D(SRC.read_bytes())
    world, _ = j3d.joints(m); matrices = j3d.draw_matrices(m, world); tables = j3d.shape_vertex_matrices(m)
    P = []; N = []
    for si, shape in enumerate(m.shapes):
        shape['tris'] = [[dict(v) for v in tri] for tri in shape['tris']]
        for tri in shape['tris']:
            for v in tri:
                matrix = matrices[tables[si][v['pkt']][v.get('pnmtx', 0) // 3]]
                position = matrix @ np.append(m.arrays['pos'][v['pos']], 1)
                normal = np.linalg.inv(matrix[:3, :3]).T @ m.arrays['nrm'][v['nrm']]
                v['pos'] = v['nrm'] = len(P); P.append(position[:3]); N.append(normal / max(np.linalg.norm(normal), 1e-12))
    m.arrays['pos'] = np.asarray(P); m.arrays['nrm'] = np.asarray(N)
    return m, j3d.materials(m), {}


def render(model, ramp_texture, yaw=0.0, size=160, ss=3):
    """Offline approximation of the in-game shading (for static images, e.g. regular-Wii cards):
    FooMat = colour ramp sampled by the view-space normal + specular highlight; eyes dark."""
    sys.path.insert(0, str(R / 'experiments/mkw-globe'))
    import gstar, tpldec
    from luma import sample
    m, mats, _ = model
    t = m.textures[ramp_texture]
    ramp = np.asarray(tpldec.decode(m.d, t['data'], t['w'], t['h'], t['fmt']).convert('RGB'), float) / 255
    h = m.textures[0]
    hl = np.asarray(tpldec.decode(m.d, h['data'], h['w'], h['h'], h['fmt']).convert('L'), float)[..., None] / 255
    tex = {'ramp': ramp, 'hl': hl}

    def env(n, tm):
        sx, sy = tm['scale']; tx, ty = tm['trans']
        return 0.5 + 0.5 * sx * n[:, 0] + tx, 0.5 - 0.5 * sy * n[:, 1] + ty

    def shade(mat, _unused, n, tex):
        tm = mat['texmtx']
        if mat['name'] == 'FooMat':
            u, v = env(n, tm[0]); c = sample(tex['ramp'], u, v, False)
            u, v = env(n, tm[1]); return c + sample(tex['hl'], u, v, False)
        u, v = env(n, tm[0]); return 0.06 + 0.6 * sample(tex['hl'], u, v, False) * np.ones((1, 3))

    old = gstar.shade; gstar.shade = shade
    try:
        return gstar.render((m, mats, tex), yaw, 0, size=size, ss=ss, shapes=SHAPES)
    finally:
        gstar.shade = old

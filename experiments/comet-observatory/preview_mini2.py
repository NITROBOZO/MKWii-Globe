"""Menu-frame preview of a J3D miniature (textured). usage: preview_mini2.py arc out.png scale:pitch:y0 ..."""
import sys, os, math, numpy as np
from pathlib import Path
from PIL import Image
import build_obs as O, assemble as A
O.ARC = Path(sys.argv[1]); m, jm, parts = O.load_model()
tex = [np.asarray(A.tpldec.decode(m.d, t['data'], t['w'], t['h'], t['fmt']).convert('RGBA')).astype(np.float32) / 255 for t in m.textures]
P = np.array([c[0] for l in parts.values() for c in l]); centre = (P.max(0) + P.min(0)) / 2; radius = np.linalg.norm(P - centre, axis=1).max()
print('extent', P.min(0).round(0), P.max(0).round(0), 'radius', round(radius))
tiles = []
for spec in sys.argv[3:]:
    sc, pitch, y0 = map(float, spec.split(':'))
    S = sc * 192 / radius; sp, cp = math.sin(math.radians(pitch)), math.cos(math.radians(pitch)); a_ = float(os.environ.get('PREV_ANG', 0.35)); s_, c_ = math.sin(a_), math.cos(a_)
    W, H = 512, 384; img = np.load(os.environ['PREV_BG']) if os.environ.get('PREV_BG') else np.zeros((H, W, 3)) + [0.03, 0.04, 0.12]; zb = np.full((H, W), -1e18)
    for mi, lst in parts.items():
        T = tex[jm[mi]['tex'][0]]; env = jm[mi]['texgens'][0][1] == 1; unlit = (jm[mi]['chan'][0] or (1,))[0] == 0
        for t in range(0, len(lst), 3):
            cs = lst[t:t + 3]; p = np.array([c[0] for c in cs]) - centre; x, y, z = p.T
            xs = S * 0.75 * (c_ * x + s_ * z) + 256; ys = -S * sp * s_ * x - S * cp * y + S * sp * c_ * z + y0; zs = -cp * s_ * x + sp * y + cp * c_ * z
            cl = np.array([c[2] for c in cs])[:, :3] * np.array([1.0 if unlit else 0.78 + 0.32 * c[1][1] for c in cs])[:, None]; uv = np.array([c[3] for c in cs])
            if env: uv = np.array([(0.5 + 0.5 * c[1][0], 0.5 - 0.5 * (c[1][1] * cp - c[1][2] * sp)) for c in cs])
            x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, W - 1); y0_, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, H - 1)
            if x1 < x0 or y1 < y0_: continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-9: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0_, y1 + 1) + .5)
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den; w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            Wt = np.stack([w0, w1, 1 - w0 - w1], -1); ins = (Wt >= -1e-6).all(-1)
            zz = Wt @ zs; sub = zb[y0_:y1 + 1, x0:x1 + 1]; hit = ins & (zz > sub)
            if not hit.any(): continue
            u = Wt[hit] @ uv; tx = A.sample(T, u[:, 0], u[:, 1])[:, :3]
            rc = Wt[hit] @ cl; sub[hit] = zz[hit]; img[y0_:y1 + 1, x0:x1 + 1][hit] = np.clip(tx * rc + (rc if env else 0), 0, 1)
    if os.environ.get('PREV_NPY'): np.save(os.environ['PREV_NPY'], img)
    tiles.append(np.asarray(Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).resize((683, 384))))
Image.fromarray(np.concatenate([np.concatenate(tiles[i:i + 2], 1) for i in range(0, len(tiles), 2)], 0)).save(sys.argv[2]); print('ok')

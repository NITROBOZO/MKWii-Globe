"""Preview the full observatory as the menu draws it (obs.c matrix, 512x384, x aspect 0.75). usage: preview_menu.py out.png scale:pitch:y0 ..."""
import sys, math, numpy as np
from PIL import Image
import build_obs as O
pos, cols, F, CI, centre, radius = O.full_arrays()
c = np.stack([(cols >> 11) / 31, ((cols >> 5) & 63) / 63, (cols & 31) / 31], -1)
tiles = []
for spec in sys.argv[2:]:
    sc, pitch, y0 = map(float, spec.split(':'))
    S = sc * 192 / radius; sp, cp = math.sin(math.radians(pitch)), math.cos(math.radians(pitch)); a = 0.35
    s_, c_ = math.sin(a), math.cos(a)
    x, y, z = pos.T.astype(float)
    X = S * 0.75 * (c_ * x + s_ * z) + 256
    Y = -S * sp * s_ * x - S * cp * y + S * sp * c_ * z + y0
    Z = -cp * s_ * x + sp * y + cp * c_ * z
    W, H = 512, 384; img = np.zeros((H, W, 3)) + [0.03, 0.04, 0.12]; zb = np.full((H, W), -1e18)
    for t in range(len(F)):
        f = F[t]; xs, ys, zs = X[f], Y[f], Z[f]
        x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, W - 1); y0_, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, H - 1)
        if x1 < x0 or y1 < y0_: continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-9: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0_, y1 + 1) + .5)
        w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den; w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        Wt = np.stack([w0, w1, 1 - w0 - w1], -1); ins = (Wt >= -1e-6).all(-1)
        zz = Wt @ zs; sub = zb[y0_:y1 + 1, x0:x1 + 1]; hit = ins & (zz > sub)
        if hit.any(): sub[hit] = zz[hit]; img[y0_:y1 + 1, x0:x1 + 1][hit] = Wt[hit] @ c[CI[t]]
    im = Image.fromarray((img * 255).astype(np.uint8)).resize((683, 384))   # 16:9 as shown on TV
    tiles.append(np.asarray(im))
Image.fromarray(np.concatenate([np.concatenate(tiles[i:i + 2], 1) for i in range(0, len(tiles), 2)], 0)).save(sys.argv[1]); print('ok')

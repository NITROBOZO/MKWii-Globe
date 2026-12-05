"""Render a baked npz (P (n,3,3), C (n,3,3)) with Gouraud colours and a menu-like light. usage: render_baked.py in.npz out.png [yaw...]"""
import sys, math
import numpy as np
from PIL import Image
d = np.load(sys.argv[1]); P = d['P'].astype(np.float64); C = d['C'].astype(np.float64)
yaws = [float(x) for x in sys.argv[3:]] or [30, 210]
c = (P.reshape(-1, 3).max(0) + P.reshape(-1, 3).min(0)) / 2; r = np.linalg.norm(P.reshape(-1, 3) - c, axis=1).max()
S = 600; tiles = []
for yaw in yaws:
    cy, sy, cp, sp = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), math.cos(math.radians(22)), math.sin(math.radians(22))
    R = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    V = (P - c) @ R.T
    fn = np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0]); fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-12
    # light fixed to the model (top), as on the console
    up = np.array([0, 1, 0]) @ R.T
    shade = 0.78 + 0.32 * np.abs(fn @ up)
    X = S / 2 + V[..., 0] * S * 0.48 / r; Y = S / 2 - V[..., 1] * S * 0.48 / r; Z = V[..., 2]
    img = np.zeros((S, S, 3)) + [0.03, 0.04, 0.12]; zb = np.full((S, S), -np.inf)
    for t in range(len(P)):
        xs, ys = X[t], Y[t]
        x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, S - 1); y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, S - 1)
        if x1 < x0 or y1 < y0: continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-9: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
        w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den; w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        W = np.stack([w0, w1, 1 - w0 - w1], -1); ins = (W >= -1e-6).all(-1)
        zz = W @ Z[t]; sub = zb[y0:y1 + 1, x0:x1 + 1]; hit = ins & (zz > sub)
        if not hit.any(): continue
        sub[hit] = zz[hit]; img[y0:y1 + 1, x0:x1 + 1][hit] = np.clip((W[hit] @ C[t]) * shade[t], 0, 1)
    tiles.append(img)
Image.fromarray((np.concatenate(tiles, 1) * 255).astype(np.uint8)).save(sys.argv[2]); print('saved', sys.argv[2], len(P))

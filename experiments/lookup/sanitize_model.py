"""Robust refit of degenerate texels (fix for green/cyan specks at the poles and rim).

The per-texel, per-channel least-squares gain is unstable where a channel barely varies
over the rotation (ice, partly covered rim/pole pixels): one channel's gain becomes
arbitrary (e.g. gain R 0, G 2, B 0 -> pure green output). For texels whose channel gains
disagree by more than SPREAD, refit with one shared gain and per-channel offsets:
    y_c = A * s_c + B_c   (A = sum_c cov(s_c, y_c) / sum_c var(s_c))
Writes model-wii.npz (old one kept as model-wii.before-sanitize.npz).
"""
import sys, json, shutil, numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import prototype as P

SPREAD = 0.3
AMAX = 2.0
D = P.D
src = np.load(D / 'model-srgb.npz')
A0, B0, U, V, M, tex = src['A'], src['B'], src['U'], src['V'], src['M'], src['tex']
frames = np.stack([P.blender_frame(k)[P.CROP] for k in range(240)]).astype(np.float32) / 255
# Fit against what the GPU actually samples: mesh-interpolated UV + trilinear mipmaps (mipsim, the
# GX simulation validated against Dolphin at 41 dB), not exact per-texel lookups.
import mipsim as GS
_lod = GS.lod_map(-1.0)
S = np.stack([GS.sample(k * 65536 // 240, _lod) / 255 for k in range(240)]).astype(np.float32)
train = slice(0, 240, 2); test = slice(1, 240, 2)
x, y = S[train], frames[train]
mx, my = x.mean(0), y.mean(0)
cov = ((x - mx) * (y - my)).mean(0); var = ((x - mx) ** 2).mean(0)

# per-channel fit (as before), clamped, offset refit
Ac = np.clip(np.where(var > 1e-6, cov / np.maximum(var, 1e-6), 0) * M[..., None], 0, AMAX)
# shared-gain fit
As = np.clip(cov.sum(-1) / np.maximum(var.sum(-1), 1e-6), 0, AMAX)[..., None] * M[..., None]
spread = Ac.max(-1) - Ac.min(-1)
bad = (spread > SPREAD) & M
A = np.where(bad[..., None], np.repeat(As, 3, -1), Ac)
B = np.clip(my - A * mx, -1, 1)
# Range guard: the model may not leave the range Blender produces at that texel over the whole
# rotation (+ MARGIN); otherwise shrink the gain and re-centre the offset (caps specks of any colour).
MARGIN = 16 / 255; TRIGGER = 40 / 255
rmin, rmax = frames.min(0), frames.max(0)
guarded = np.zeros(M.shape, bool)
for _ in range(6):                                   # shrink only where a visible speck would remain
    pred = A * S + B
    excess = np.maximum(pred.max(0) - rmax, rmin - pred.min(0)).max(-1)        # worst channel
    over = (excess > TRIGGER) & M
    if not over.any():
        break
    span_p = (pred.max(0) - pred.min(0)).max(-1); span_r = (rmax - rmin).max(-1)
    f = np.clip((span_r + 2 * MARGIN) / np.maximum(span_p, 1e-6), 0, 0.9)        # same factor for R, G, B
    A = np.where(over[..., None], A * f[..., None], A)
    B = np.clip(my - A * mx, -1, 1)
    guarded |= over
pred = A * S + B
report_guard = {'range_guarded_texels': int(guarded.sum()),
                'max_excess_after': round(float(np.maximum(pred.max(0) - rmax, rmin - pred.min(0))[M].max() * 255), 1)}

def score(A, B):
    Aq = np.round(A / AMAX * 255) * AMAX / 255; Bq = np.round(B * 127) / 127
    pred = np.round(np.clip(Aq * S[test] + Bq, 0, 1) * 255); ref = frames[test] * 255
    ps = 10 * np.log10(255 ** 2 / ((pred - ref) ** 2).mean((1, 2, 3)))
    worst = float(np.abs(pred - ref)[:, M].max())
    return round(float(ps.mean()), 2), round(float(ps.min()), 2), worst

old = np.load(D / 'model-wii.before-sanitize.npz')
Aold = old['Aq'].astype(np.float64) * float(old['amax']) / 255; Bold = old['Bq'].astype(np.float64) / 127
report = {'refit_texels': int(bad.sum()), 'spread_threshold': SPREAD,
          'before_heldout_psnr_mean_min_worst': score(Aold, Bold), 'after_heldout_psnr_mean_min_worst': score(A, B),
          'max_gain_spread_after': round(float((A.max(-1) - A.min(-1))[M].max()), 3), **report_guard}
if not (D / 'model-wii.before-sanitize.npz').exists():
    shutil.copyfile(D / 'model-wii.npz', D / 'model-wii.before-sanitize.npz')
np.savez_compressed(D / 'model-wii.npz', Aq=np.round(A / AMAX * 255).astype(np.uint8), Bq=np.round(B * 127).astype(np.int8),
                    U=U, V=V, M=M, tex=tex, amax=AMAX)
(D / 'sanitize.json').write_text(json.dumps(report, indent=1))
print(json.dumps(report, indent=1))

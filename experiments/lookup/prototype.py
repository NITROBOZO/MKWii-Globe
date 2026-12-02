"""Lookup-renderer prototype: rebuild the 240 Blender frames from static passes.

frame_k(px) = sRGB( clip( K(px) + (W(px) - K(px)) * albedo_lin(u(px) + s*k/240, v(px)) ) )

Stage 1 (reference): 1024x576, 16 UV subsamples per pixel -> tests the model itself.
Stage 2 (Wii-like) : per 512x384 texel, one lookup into an RGB565 Earth map of a given
                     size (nearest or bilinear), lighting maps quantised to 8 bits.
Both are compared with the real Blender frames (same Lanczos downscale) in the
224x304 animated crop at (144,40).
"""
import os
import sys, json, time
import numpy as np
from pathlib import Path
from PIL import Image

D = Path(__file__).resolve().parent
MASTER = Path(os.environ.get('MKWII_HELPERS', str(Path(__file__).resolve().parents[2] / 'private-inputs/helpers'))) / 'tests/clean-globe/blender-source/master'
CROP = (slice(40, 344), slice(144, 368))


def srgb_to_lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def to512(rgb_float_1024):
    im = Image.fromarray((np.clip(rgb_float_1024, 0, 1) * 255 + .5).astype(np.uint8))
    return np.asarray(im.resize((512, 384), Image.Resampling.LANCZOS)).astype(np.float32)


def blender_frame(k):
    im = Image.open(MASTER / 'frames30' / f'frame_{k + 1:04d}.png').convert('RGB')
    return np.asarray(im.resize((512, 384), Image.Resampling.LANCZOS)).astype(np.float32)


def psnr(a, b):
    mse = np.mean((a[CROP] - b[CROP]) ** 2)
    return 10 * np.log10(255 ** 2 / mse)


def load():
    W = np.load(D / 'passes/white.npy')[..., :3]
    K = np.load(D / 'passes/black.npy')[..., :3]
    uv = np.load(D / 'passes/uv.npy')
    alb = np.asarray(Image.open(MASTER / 'earth_albedo.png').convert('RGB'), np.float32) / 255
    return W, K, uv, srgb_to_lin(alb)


def sample(tex, u, v, bilinear):
    h, w = tex.shape[:2]
    x = (u % 1.0) * w - 0.5; y = (1 - v) * h - 0.5   # Blender UV: v up
    if not bilinear:
        return tex[np.clip(np.round(y).astype(int), 0, h - 1), np.round(x).astype(int) % w]
    x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int); fx = (x - x0)[..., None]; fy = (y - y0)[..., None]
    g = lambda yy, xx: tex[np.clip(yy, 0, h - 1), xx % w]
    return (g(y0, x0) * (1 - fx) + g(y0, x0 + 1) * fx) * (1 - fy) + (g(y0 + 1, x0) * (1 - fx) + g(y0 + 1, x0 + 1) * fx) * fy


def stage1(W, K, uv, alb, frames, sign):
    """Reference: average albedo over covered 4x4 subsamples per 1024x576 pixel."""
    u = uv[..., 0].reshape(576, 4, 1024, 4); v = uv[..., 1].reshape(576, 4, 1024, 4)
    cov = uv[..., 3].reshape(576, 4, 1024, 4) > 0.5
    out = []
    for k in frames:
        a = sample(alb, u + sign * k / 240, v, True)              # (576,4,1024,4,3)
        n = cov.sum((1, 3))[..., None]
        mean = np.where(n > 0, (a * cov[..., None]).sum((1, 3)) / np.maximum(n, 1), 0)
        out.append(to512(lin_to_srgb(K + (W - K) * mean)))
    return out


def texel_params(W, K, uv):
    """Per 512x384 texel: lighting maps (downscaled like the frames) and centre UV."""
    def down(x):
        return np.stack([np.asarray(Image.fromarray(x[..., c].astype(np.float32)).resize((512, 384), Image.Resampling.BOX))
                         for c in range(x.shape[-1])], -1)
    A = down(W - K); B = down(K)
    # texel centre in the 4096x2304 UV render: x = (i+.5)*8, y = (j+.5)*6
    ys = ((np.arange(384) + .5) * 6).astype(int); xs = ((np.arange(512) + .5) * 8).astype(int)
    c = uv[ys][:, xs]
    # coverage: fraction of covered subsamples in the texel footprint
    cov = uv[..., 3].reshape(384, 6, 512, 8).mean((1, 3))
    # where the centre misses the sphere but the texel is partly covered, take the nearest covered sample
    blk = uv.reshape(384, 6, 512, 8, 4)
    has = blk[..., 3] > .5
    any_ = has.any((1, 3))
    miss = (c[..., 3] <= .5) & any_
    for j, i in zip(*np.nonzero(miss)):
        b = blk[j, :, i]; m = has[j, :, i]; c[j, i] = b[m][0]
    return A, B, c[..., 0], c[..., 1], any_


def stage2(A, B, U, V, covered, alb, frames, sign, size, bilinear, quant=True):
    tex = np.asarray(Image.fromarray((lin_to_srgb(alb) * 255 + .5).astype(np.uint8)).resize(size, Image.Resampling.LANCZOS), np.float32) / 255
    if quant:   # RGB565
        tex = np.stack([np.round(tex[..., 0] * 31) / 31, np.round(tex[..., 1] * 63) / 63, np.round(tex[..., 2] * 31) / 31], -1)
    tex = srgb_to_lin(tex)
    out = []
    for k in frames:
        a = sample(tex, U + sign * k / 240, V, bilinear) * covered[..., None]
        rgb = lin_to_srgb(B + A * a) * 255
        if quant:
            rgb = np.stack([np.round(rgb[..., 0] / 255 * 31) / 31 * 255, np.round(rgb[..., 1] / 255 * 63) / 63 * 255,
                            np.round(rgb[..., 2] / 255 * 31) / 31 * 255], -1)
        out.append(rgb.astype(np.float32))
    return out


def main():
    W, K, uv, alb = load()
    test = [0, 37, 60, 121, 199]
    refs = {k: blender_frame(k) for k in test}
    res = {}
    # rotation direction from one frame
    s1 = {s: psnr(stage1(W, K, uv, alb, [60], s)[0], refs[60]) for s in (+1, -1)}
    sign = max(s1, key=s1.get); res['rotation_sign'] = sign; res['sign_psnr'] = s1
    t = time.time(); rec = stage1(W, K, uv, alb, test, sign)
    res['stage1_reference_psnr'] = {k: round(psnr(r, refs[k]), 2) for k, r in zip(test, rec)}
    A, B, U, V, cov = texel_params(W, K, uv)
    for size in ((1024, 512), (2048, 1024), (512, 256)):
        for bil in (False, True):
            out = stage2(A, B, U, V, cov, alb, test, sign, size, bil)
            res[f'stage2_{size[0]}x{size[1]}_{"bilinear" if bil else "nearest"}_rgb565'] = {k: round(psnr(o, refs[k]), 2) for k, o in zip(test, out)}
    # Baseline: what the Wii shows today (CMPR-encoded crop of the same frames).
    raw = (MASTER / 'frames30.cmpr').read_bytes()
    res['note'] = 'PSNR in dB vs Blender frame (512x384 Lanczos), animated crop; higher is better'
    res = json.loads(json.dumps(res, default=float))
    print(json.dumps(res, indent=1))
    (D / 'prototype-results.json').write_text(json.dumps(res, indent=1))
    # Side-by-side image for frame 60: Blender | reference model | 1024x512 bilinear 565
    out = stage2(A, B, U, V, cov, alb, [60], sign, (1024, 512), True)[0]
    tiles = [refs[60][CROP], rec[test.index(60)][CROP], out[CROP]]
    Image.fromarray(np.concatenate(tiles, 1).clip(0, 255).astype(np.uint8)).resize((224 * 3 * 2, 304 * 2), Image.Resampling.NEAREST).save(D / 'compare-frame60.png')


if __name__ == '__main__':
    main()

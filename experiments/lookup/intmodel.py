"""Exact integer reference for the Wii renderers + asset writer.

CPU renderer, per animated texel (crop 224x304 at 144,40 of the 512x384 texture):
  u16 U  : longitude in 1/65536 turns   -> map x = U >> 7 (512 px), fx = U & 127
  u16 V  : latitude  in 1/256 map rows  -> map y = V >> 8 (256 px), fy = V & 255
  m      : bilinear RGB565 map sample, expanded to 0..255
  out_c  = clamp((a_c * m_c >> 7) + 2 * b_c, 0, 255)      a_c: u8 (gain*128), b_c: s8
Rotation: U' = (U - phase) & 0xFFFF, phase = frame * 65536 / 240 (or any 16-bit angle).

GPU renderer: same map and lighting, but U/V come from a grid mesh (interpolated).
"""
import sys, json, struct, numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent)); import prototype as P

H, W = 304, 224


def load_model():
    m = np.load(P.D / 'model-wii.npz')
    A = m['Aq'].astype(np.float64) * float(m['amax']) / 255
    B = m['Bq'].astype(np.float64) / 127
    a8 = np.clip(np.round(A * 128), 0, 255).astype(np.int32)
    b8 = np.clip(np.round(B * 255 / 2), -128, 127).astype(np.int32)
    U16 = (np.round(m['U'] * 65536 - 64).astype(np.int64) & 0xFFFF).astype(np.int32)   # texel-centre aligned (half of 128)
    V16 = np.clip(np.round((1 - m['V']) * 256 * 256 - 128), 0, 255 * 256).astype(np.int32)   # map row space, centre-aligned
    tex = m['tex']
    r5 = np.round(tex[..., 0] * 31).astype(np.int32); g6 = np.round(tex[..., 1] * 63).astype(np.int32); b5 = np.round(tex[..., 2] * 31).astype(np.int32)
    map565 = (r5 << 11) | (g6 << 5) | b5
    return a8, b8, U16, V16, map565, m['M']


def expand(p):
    r = (p >> 11) & 31; g = (p >> 5) & 63; b = p & 31
    return np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], -1)


def render_int(a8, b8, U16, V16, map565, phase):
    u = (U16 - phase) & 0xFFFF
    x0 = u >> 7; fx = (u & 127)[..., None]; x1 = (x0 + 1) & 511
    y0 = V16 >> 8; fy = (V16 & 255)[..., None]; y1 = np.minimum(y0 + 1, 255)
    p = lambda y, x: expand(map565[y, x])
    top = p(y0, x0) * (128 - fx) + p(y0, x1) * fx
    bot = p(y1, x0) * (128 - fx) + p(y1, x1) * fx
    m = (top * (256 - fy) + bot * fy) >> 15
    return np.clip(((a8 * m) >> 7) + 2 * b8, 0, 255)


def grid_uv(U16, V16, M, step):
    """GPU path: U/V known only at grid vertices, bilinearly interpolated (unwrapped U)."""
    Uf = U16.astype(np.float64); Vf = V16.astype(np.float64)
    # unwrap U horizontally so interpolation across the 0/1 seam is continuous
    Uu = np.unwrap(Uf / 65536 * 2 * np.pi, axis=1) / (2 * np.pi) * 65536
    # outside the globe (M False) extrapolate from nearest covered texel in the row
    for y in range(H):
        cols = np.nonzero(M[y])[0]
        if cols.size:
            Uu[y, :cols[0]] = Uu[y, cols[0]]; Uu[y, cols[-1] + 1:] = Uu[y, cols[-1]]
            Vf[y, :cols[0]] = Vf[y, cols[0]]; Vf[y, cols[-1] + 1:] = Vf[y, cols[-1]]
    # Rows entirely outside the globe (above the north pole / below the south pole) copy the
    # nearest covered row, so edge triangles never interpolate across the whole map (polar specks).
    _cov = np.nonzero(M.any(1))[0]
    for _y in range(H):
        if not M[_y].any():
            _src = _cov[np.argmin(np.abs(_cov - _y))]
            Uu[_y] = Uu[_src]; Vf[_y] = Vf[_src]
    gy = np.arange(0, H + 1, step).clip(max=H - 1); gx = np.arange(0, W + 1, step).clip(max=W - 1)
    GU, GV = Uu[np.ix_(gy, gx)], Vf[np.ix_(gy, gx)]
    yy, xx = np.mgrid[:H, :W]
    iy = np.minimum(yy // step, len(gy) - 2); ix = np.minimum(xx // step, len(gx) - 2)
    ty = (yy - gy[iy]) / np.maximum(gy[iy + 1] - gy[iy], 1); tx = (xx - gx[ix]) / np.maximum(gx[ix + 1] - gx[ix], 1)
    lerp = lambda G: (G[iy, ix] * (1 - tx) + G[iy, ix + 1] * tx) * (1 - ty) + (G[iy + 1, ix] * (1 - tx) + G[iy + 1, ix + 1] * tx) * ty
    return (np.round(lerp(GU)).astype(np.int64) & 0xFFFF).astype(np.int32), np.round(lerp(GV)).astype(np.int32)


def score(render):
    frames = [P.blender_frame(k)[P.CROP] for k in range(1, 240, 8)]
    ps = []
    for k, ref in zip(range(1, 240, 8), frames):
        out = render(k * 65536 // 240).astype(np.float64)
        ps.append(10 * np.log10(255 ** 2 / ((out - ref) ** 2).mean()))
    return round(float(np.mean(ps)), 2), round(float(np.min(ps)), 2)


def write_asset(a8, b8, U16, V16, map565, path):
    """GLBL0001: header(64) | map 512x256 RGB565 row-major | 68096 x {u16 U, u16 V, u8 a[3], s8 b[3]}"""
    texels = np.zeros((H, W), dtype=[('U', '>u2'), ('V', '>u2'), ('a', 'u1', 3), ('b', 'i1', 3)])
    texels['U'] = U16; texels['V'] = V16; texels['a'] = a8; texels['b'] = b8
    body_map = map565.astype('>u2').tobytes(); body_tex = texels.tobytes()
    hdr = b'GLBL0001' + struct.pack('>8I', 1, 512, 256, W, H, 64, 64 + len(body_map), len(body_tex)) + bytes(24)
    blob = hdr + body_map + body_tex
    Path(path).write_bytes(blob)
    return len(blob)


if __name__ == '__main__':
    a8, b8, U16, V16, map565, M = load_model()
    res = {'cpu_integer': score(lambda ph: render_int(a8, b8, U16, V16, map565, ph))}
    for step in (4, 8, 16):
        gu, gv = grid_uv(U16, V16, M, step)
        res[f'gpu_grid_{step}'] = score(lambda ph: render_int(a8, b8, gu, gv, map565, ph))
    n = write_asset(a8, b8, U16, V16, map565, P.D / 'globe_model.bin')
    res['asset_bytes'] = n
    print(json.dumps(res, indent=1)); (P.D / 'intmodel.json').write_text(json.dumps(res, indent=1))
    # Golden outputs for verifying the C renderer: phases 0 and 12345.
    for ph in (0, 12345):
        np.save(P.D / f'golden_{ph}.npy', render_int(a8, b8, U16, V16, map565, ph).astype(np.uint8))

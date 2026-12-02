"""Set up / launch / check the GPU experiment in Dolphin (read-only checks).

  python gpu_check.py setup <profile>            -> isolated user folder <profile>-gpu, launches Dolphin
  python gpu_check.py check <profile> <pid> [label]
"""
import sys, json, time, struct, shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'experiments/lookup')]
import numpy as np
import dolphin_setup as DS
from menu_exec import title_files
from runtime_check import Mem

FIELDS = ['magic', 'calls', 'renders', 'asset', 'phase', 'tick', 'remainder', 'errors', 'mode', 'channel', 'heap',
          'scene', 'patched', 'channel_objs', 'render_ticks']


def setup(profile):
    suffix = sys.argv[3] if len(sys.argv) > 3 else '-gpu'
    user, state = DS.setup(profile, 'original', 'original', suffix=suffix)
    import configparser
    g = user / 'Config/GFX.ini'; c = configparser.RawConfigParser(); c.optionxform = str
    if g.exists(): c.read(g)
    if not c.has_section('Hacks'): c.add_section('Hacks')
    c.set('Hacks', 'EFBToTextureEnable', 'False')      # GPU copies reach emulated RAM, as on hardware
    with g.open('w') as f: c.write(f)
    b = ROOT / 'experiments/gpu-menu/build' / profile
    boot, csm, info = title_files(profile)
    content = user / 'Wii/title/00000001/00000002/content'
    (content / boot.name).write_bytes((b / 'EMULATOR-ONLY-boot.app').read_bytes())
    (content / csm.name).write_bytes(next(b.glob('MKWii Globe GPU TEST v*.csm')).read_bytes())
    pid = DS.launch(user)
    print(json.dumps({'user': str(user), 'pid': pid}))


def gstats(m):
    p = m.m.find(b'GLOG', 0x2000, 0x3000)
    if p < 0:
        return None
    return dict(zip(FIELDS, struct.unpack_from('>15I', m.m, p)))


def decode_rgba8(raw, w, h):
    """RGBA8 tiled texture -> (h, w, 3) uint8, vectorised."""
    t = np.frombuffer(raw, np.uint8).reshape(h // 4, w // 4, 2, 16, 2)       # tile rows, tile cols, AR/GB, px, pair
    ar, gb = t[:, :, 0], t[:, :, 1]
    rgb = np.stack([ar[..., 1], gb[..., 0], gb[..., 1]], -1).reshape(h // 4, w // 4, 4, 4, 3)
    return rgb.transpose(0, 2, 1, 3, 4).reshape(h, w, 3)


def check(profile, pid, label):
    import intmodel as I
    m = Mem(pid)
    t0 = time.perf_counter()
    while True:
        s = gstats(m)
        if s and s['renders'] > 60:
            break
        if time.perf_counter() - t0 > 180:
            raise SystemExit(f'no GPU renders after 180 s: {s}')
        time.sleep(0.5)
    a8, b8, U16, V16, map565, M = I.load_model()
    s0 = gstats(m); t = time.perf_counter(); time.sleep(5); s1 = gstats(m); el = time.perf_counter() - t
    bus = m.u32(0x800000F8)
    # Compare the live wallpaper with the integer model at a phase read just before and after.
    best, tries, samples = 0, 0, 0
    while tries < 400 and samples < 8:
        tries += 1
        a = gstats(m); raw = bytes(m.read(a['asset'] + 64, 512 * 384 * 4)); b = gstats(m)
        if a['renders'] != b['renders']:
            continue
        img = decode_rgba8(raw, 512, 384)[40:344, 144:368].astype(float)
        ref = I.render_int(a8, b8, U16, V16, map565, a['phase']).astype(float)
        best = max(best, float(10 * np.log10(255 ** 2 / max(((img - ref) ** 2).mean(), 1e-9)))); samples += 1
    r = {'profile': profile, 'label': label, 'renders_per_second': round((s1['renders'] - s0['renders']) / el, 2),
         'board_draws_per_second': round((s1['calls'] - s0['calls']) / el, 2),
         'render_cpu_us': round(s1['render_ticks'] / (bus / 4) * 1e6, 1), 'errors': s1['errors'],
         'channel_objects_patched': s1['channel_objs'], 'patch_events': s1['patched'],
         'wallpaper_vs_model_psnr': round(best, 2), 'stats': {k: hex(v) if k in ('asset', 'heap', 'scene', 'channel') else v for k, v in s1.items()}}
    r['pass'] = r['renders_per_second'] > 25 and r['errors'] == 0 and best > 30
    out = ROOT / 'logs/runtime' / f'gpu-{profile}-{label}.json'
    out.write_text(json.dumps(r, indent=1)); print(json.dumps(r, indent=1))


if __name__ == '__main__':
    if sys.argv[1] == 'setup':
        setup(sys.argv[2])
    else:
        check(sys.argv[2], int(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else 'grid')

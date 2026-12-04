'''Read-only: save every live button image (96x96 RGBA8) from a running Dolphin to <build>/live-<name>.png.
usage: python grab_buttons.py <pid> <build dir>'''
import sys, struct
from pathlib import Path
import numpy as np
from PIL import Image
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'tools')]
from runtime_check import Mem, stats
HERE = Path(__file__).parent
pid, build = int(sys.argv[1]), HERE / sys.argv[2]
m = Mem(pid); st = stats(m)
assert st, 'globe stats not found'
asset = st[0][3]
module = asset + m.u32(asset + 786496 + 40)
buttons = asset + m.u32(module + 36)
bh = struct.unpack('>32I', m.read(buttons, 128))
n = bh[29]; extra = buttons + bh[28]
images = [bh[9], bh[10]] + [m.u32(extra + i * 12) for i in range(n - 2)]
names = ('grand-star', 'galaxy-luma', 'cyan-luma', 'comet-medal', 'blue-chip', 'orange-chip', 'spring-mushroom')[:n]
for off, name in zip(images, names):
    raw = m.read(buttons + off, 96 * 96 * 4)
    t = np.frombuffer(raw, np.uint8).reshape(24, 24, 2, 16, 2)
    ar, gb = t[:, :, 0], t[:, :, 1]
    rgba = np.stack([ar[..., 1], gb[..., 0], gb[..., 1], ar[..., 0]], -1).reshape(24, 24, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(96, 96, 4)
    Image.fromarray(rgba).save(build / f'live-{name}.png')
    print(name, 'opaque pixels', int((rgba[..., 3] > 128).sum()))
print('models', n, 'renders', bh[13], 'script errors', bh[21])

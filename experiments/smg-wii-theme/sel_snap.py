'''Read-only: dump the Settings selector scene object (SEL_VTABLE) to sel-<label>.bin.
usage: python sel_snap.py <pid> <label>        python sel_snap.py diff <label> <label> ...'''
import sys, struct, re
from pathlib import Path
HERE = Path(__file__).parent
if sys.argv[1] == 'diff':
    snaps = [(l, (HERE / f'sel-{l}.bin').read_bytes()) for l in sys.argv[2:]]
    n = min(len(d) for _, d in snaps)
    for o in range(0, n, 4):
        vals = [struct.unpack_from('>I', d, o)[0] for _, d in snaps]
        if len(set(vals)) > 1:
            print(f'+{o:#05x}', '  '.join(f'{l}={v:#010x}' for (l, _), v in zip(snaps, vals)))
    sys.exit()
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'tools')]
from runtime_check import Mem
m = Mem(int(sys.argv[1]))
sel = int(re.search(r'#define SEL_VTABLE (0x[0-9a-f]+)', (HERE / 'r4-v514/profile.h').read_text())[1], 16)
pat = struct.pack('>I', sel); o = m.m.find(pat); hits = []
while o >= 0:
    if o % 4 == 0 and (o < 0x1800000 or 0x2040000 <= o < 0x6040000): hits.append(o)
    o = m.m.find(pat, o + 4)
assert len(hits) == 1, [hex(h) for h in hits]
(HERE / f'sel-{sys.argv[2]}.bin').write_bytes(m.m[hits[0]:hits[0] + 0x800])
print('saved', sys.argv[2], hex(hits[0] + (0x80000000 if hits[0] < 0x1800000 else 0x90000000 - 0x2040000)))

'''Read-only: poll the selector scene object (SEL_VTABLE from <build>/profile.h) every ~5 ms and
log every changed word in its first 0x100 bytes, plus when it appears/disappears.
usage: python sel_watch.py <pid> <build dir> <seconds> > log'''
import sys, struct, re, time, json
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'tools')]
from runtime_check import Mem
HERE = Path(__file__).parent
pid, build, seconds = int(sys.argv[1]), sys.argv[2], float(sys.argv[3])
sel = int(re.search(r'#define SEL_VTABLE (0x[0-9a-f]+)', (HERE / build / 'profile.h').read_text())[1], 16)
m = Mem(pid); pat = struct.pack('>I', sel)


def find():
    o = m.m.find(pat)
    while o >= 0:
        if o % 4 == 0 and (o < 0x1800000 or 0x2040000 <= o < 0x6040000): return o
        o = m.m.find(pat, o + 4)
    return None


t0 = time.monotonic(); obj = None; last = None; misses = 0
while time.monotonic() - t0 < seconds:
    t = round(time.monotonic() - t0, 3)
    if obj is None or m.m[obj:obj + 4] != pat:
        obj = find()
        if obj is None:
            if last is not None: print(json.dumps({'t': t, 'event': 'gone'}), flush=True); last = None
            time.sleep(0.05); continue
        a = obj + (0x80000000 if obj < 0x1800000 else 0x90000000 - 0x2040000)
        print(json.dumps({'t': t, 'event': 'found', 'addr': hex(a)}), flush=True); last = None
    words = struct.unpack_from('>64I', m.m, obj)
    if last is None:
        print(json.dumps({'t': t, 'event': 'snapshot', 'words': {f'{i*4:#04x}': f'{w:#x}' for i, w in enumerate(words)}}), flush=True)
    else:
        ch = {f'{i*4:#04x}': [f'{a:#x}', f'{b:#x}'] for i, (a, b) in enumerate(zip(last, words)) if a != b}
        if ch: print(json.dumps({'t': t, 'changes': ch}), flush=True)
    last = words; time.sleep(0.005)

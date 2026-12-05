"""Read-only: record which fields of the message board scene (and its child scenes) change over time, to find the
calendar day / day-scroll state. Snapshots every 0.1 s; logs every changed u32 with a timestamp.
usage: python -B board_watch.py <dolphin pid> [seconds]"""
import sys, struct, time, json
sys.path[:0] = [str(Path(__file__).resolve().parents[3] / 'tools')]
from runtime_check import Mem

pid = int(sys.argv[1]); secs = float(sys.argv[2]) if len(sys.argv) > 2 else 240
BOARD_VTABLE = 0x8164e184; SPAN = 0x600
m = Mem(pid).m
off = lambda a: a - 0x80000000 if a < 0x90000000 else a - 0x90000000 + 0x2040000
u32 = lambda a: struct.unpack_from('>I', m, off(a))[0]
ok = lambda a: 0x80000000 <= a < 0x81800000 or 0x90000000 <= a < 0x94000000


def board():
    pat = struct.pack('>I', BOARD_VTABLE); o = m.find(pat)
    while o >= 0:
        if o % 4 == 0 and (o < 0x1800000 or 0x2040000 <= o < 0x6040000):
            return o + 0x80000000 if o < 0x1800000 else o - 0x2040000 + 0x90000000
        o = m.find(pat, o + 4)


def objects(b):
    out = {'board': b}; c = u32(b + 8)
    for i in range(16):
        if not ok(c): break
        out['child%d_%08x' % (i, u32(c))] = c; c = u32(c + 0xC)
    return out


log = open(sys.argv[3] if len(sys.argv) > 3 else 'board-watch.jsonl', 'w', buffering=1); t0 = time.time(); prev = {}   # line-buffered: safe to stop
while time.time() - t0 < secs:
    b = board()
    if b:
        for name, a in objects(b).items():
            w = struct.unpack_from('>%dI' % (SPAN // 4), m, off(a))
            p = prev.get((name, a))
            if p:
                ch = {hex(4 * i): [p[i], w[i]] for i in range(len(w)) if w[i] != p[i]}
                if ch: log.write(json.dumps(dict(t=round(time.time() - t0, 2), obj=name, addr=hex(a), ch=ch)) + '\n')
            prev[(name, a)] = w
    time.sleep(0.1)
print('done')

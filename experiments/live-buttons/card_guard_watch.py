'''Read-only: log selector state (+0x60) changes and whether the Settings module's card-render
counter (h[30]) advances in each state. Cards must only advance in idle states 2 / 5 / 8.
usage: python card_guard_watch.py <pid> <build dir> <seconds>'''
import sys, struct, re, time, json
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'tools')]
from runtime_check import Mem
HERE = Path(__file__).parent
pid, build, seconds = int(sys.argv[1]), sys.argv[2], float(sys.argv[3])
sel_vt = struct.pack('>I', int(re.search(r'#define SEL_VTABLE (0x[0-9a-f]+)', (HERE / build / 'profile.h').read_text())[1], 16))
m = Mem(pid); MEM2 = 0x2040000


def find(pat, check=None):
    o = m.m.find(pat)
    while o >= 0:
        if o % 4 == 0 and (o < 0x1800000 or MEM2 <= o < MEM2 + 0x4000000) and (check is None or check(o)): return o
        o = m.m.find(pat, o + 4)
    return None


def setup_counter():
    o = find(struct.pack('>II', 0x534c554d, 1), lambda o: struct.unpack_from('>32I', m.m, o)[15:17] == (512, 384))
    return None if o is None else struct.unpack_from('>I', m.m, o + 30 * 4)[0]


t0 = time.monotonic(); state = None; cards = setup_counter(); bad = 0; per = {}
while time.monotonic() - t0 < seconds:
    o = find(sel_vt); s = struct.unpack_from('>I', m.m, o + 0x60)[0] if o is not None else None
    c = setup_counter()
    if c is not None and cards is not None and c > cards:
        per[s] = per.get(s, 0) + c - cards
        if s not in (2, 5, 8):
            bad += c - cards; print(json.dumps({'t': round(time.monotonic() - t0, 2), 'BAD_card_write_in_state': s}), flush=True)
    cards = c
    if s != state:
        print(json.dumps({'t': round(time.monotonic() - t0, 2), 'state': s, 'card_renders_by_state': {str(k): v for k, v in per.items()}}), flush=True); state = s
    time.sleep(0.01)
print(json.dumps({'done': True, 'bad': bad, 'card_renders_by_state': {str(k): v for k, v in per.items()}}), flush=True)

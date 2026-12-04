'''Read-only: log the menu's MEM2 app heap (free total / largest free block) and the selector state.
usage: python heap_watch.py <pid> <build dir> <seconds>'''
import sys, struct, re, time, json
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'tools')]
from runtime_check import Mem, exp_heap
HERE = Path(__file__).parent
pid, build, seconds = int(sys.argv[1]), sys.argv[2], float(sys.argv[3])
prof = (HERE / build / 'profile.h').read_text()
ptr = int(re.search(r'#define MEM2APP_HEAP_PTR (0x[0-9a-f]+)', prof)[1], 16)
sel_vt = struct.pack('>I', int(re.search(r'#define SEL_VTABLE (0x[0-9a-f]+)', prof)[1], 16))
m = Mem(pid); t0 = time.monotonic(); low = None; last = None
while time.monotonic() - t0 < seconds:
    try:
        h = exp_heap(m, m.u32(ptr))
        o = m.m.find(sel_vt); s = struct.unpack_from('>I', m.m, o + 0x60)[0] if o >= 0 and o % 4 == 0 else None
        row = {'t': round(time.monotonic() - t0, 1), 'state': s, 'free': h.get('free_bytes'), 'largest': h.get('largest_free'), 'size': h.get('size')}
        if h.get('largest_free') is not None and (low is None or h['largest_free'] < low['largest']): low = row
        key = (s, (h.get('free_bytes') or 0) >> 16)
        if key != last: print(json.dumps(row), flush=True); last = key
    except Exception as e:
        print(json.dumps({'error': str(e)}), flush=True)
    time.sleep(0.5)
print(json.dumps({'lowest_largest_free': low}), flush=True)

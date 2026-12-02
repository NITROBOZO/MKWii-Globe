"""Read-only runtime validation of a running Dolphin instance (no input sent).

Checks: player stats and decoder errors, exact texture contents of the
channel and board layers against the encoded frames, update rate, heap layout
and free space. Never writes emulated memory.

usage: python -I runtime_check.py <profile> <pid> [--board] [--seconds N] [--label name]
"""
import sys, ctypes, mmap, struct, time, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import build_profile as bp

k = ctypes.WinDLL('kernel32')
k.OpenFileMappingW.restype = ctypes.c_void_p
k.OpenFileMappingW.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_wchar_p]
k.CloseHandle.argtypes = [ctypes.c_void_p]


class Mem:
    def __init__(self, pid):
        t = time.perf_counter()
        while not (h := k.OpenFileMappingW(4, False, f'dolphin-emu.{pid}')):
            if time.perf_counter() - t > 180:
                raise SystemExit(f'Dolphin {pid} memory not available')
            time.sleep(0.5)
        k.CloseHandle(h)
        self.m = mmap.mmap(-1, 96 << 20, tagname=f'dolphin-emu.{pid}', access=mmap.ACCESS_READ)

    @staticmethod
    def off(a):
        if 0x80000000 <= a < 0x81800000:
            return a - 0x80000000
        if 0x90000000 <= a < 0x94000000:
            return a - 0x90000000 + 0x2040000
        raise ValueError(f'unmapped {a:#x}')

    def u32(self, a):
        return struct.unpack_from('>I', self.m, self.off(a))[0]

    def read(self, a, n):
        o = self.off(a)
        return self.m[o:o + n]


def stats(mem):
    p = mem.m.find(b'GLOB', 0x2000, 0x3000)
    if p < 0:
        return None
    s = struct.unpack_from('>12I', mem.m, p)
    b = mem.m.find(b'BORD', 0x2000, 0x3000)
    bs = struct.unpack_from('>7I', mem.m, b) if b >= 0 else None
    return s, bs


def exp_heap(mem, handle):
    """Walk an RVL MEM expanded heap ('EXPH'); returns free/used totals and children.

    MEMiHeapHead: +0 'EXPH', +0x0C child list (head, tail, count, link offset),
    +0x18 start, +0x1C end; expanded heap free list head at +0x3C, used at +0x44.
    Every block: u16 magic 'FR'/'UD', u16 attr, u32 size, prev, next.
    """
    head = None
    # EGG::Heap wrapper: +0x10 points at the embedded MEM heap head.
    for cand in (handle, mem.u32(handle + 0x10)):
        try:
            if cand and mem.read(cand, 4) == b'EXPH':
                head = cand; break
        except ValueError:
            pass
    if head is None:
        return {'error': f'no EXPH near {handle:#x}'}
    start, end = mem.u32(head + 0x18), mem.u32(head + 0x1C)

    def walk(first, magic):
        total, largest, n, a = 0, 0, 0, first
        while a and n < 100000:
            if mem.read(a, 2) != magic:
                return None
            size = mem.u32(a + 4); total += size; largest = max(largest, size); n += 1
            a = mem.u32(a + 0xC)
        return total, largest, n
    free = walk(mem.u32(head + 0x3C), b'FR')
    used = walk(mem.u32(head + 0x44), b'UD')
    children, c = [], mem.u32(head + 0x0C)
    link = struct.unpack_from('>H', mem.read(head + 0x16, 2))[0]
    for _ in range(512):
        if not c:
            break
        tag = mem.read(c, 4)
        children.append((c, tag.decode('latin-1')))
        c = mem.u32(c + link + 4)
    return {'head': f'{head:#x}', 'start': f'{start:#x}', 'end': f'{end:#x}', 'size': end - start,
            'free_bytes': free[0] if free else None, 'largest_free': free[1] if free else None,
            'free_blocks': free[2] if free else None, 'used_bytes': used[0] if used else None,
            'used_blocks': used[2] if used else None, 'child_heaps': len(children),
            'child_kinds': {t: sum(1 for _, x in children if x == t) for t in {x for _, x in children}}}


def main():
    profile, pid = sys.argv[1], int(sys.argv[2])
    board_only = '--board' in sys.argv
    seconds = float(sys.argv[sys.argv.index('--seconds') + 1]) if '--seconds' in sys.argv else 4
    label = sys.argv[sys.argv.index('--label') + 1] if '--label' in sys.argv else ('board' if board_only else 'grid')
    p = bp.load_profile(profile)
    mem = Mem(pid)
    t0 = time.perf_counter()
    while True:          # wait for the player to come alive (menu boot)
        st = stats(mem)
        if st and st[0][2] > 30 and (board_only or st[0][9]):
            break
        if time.perf_counter() - t0 > 180:
            raise SystemExit(f'player not active after 180 s: {st}')
        time.sleep(0.25)
    raw = (bp.MASTER / 'frames30.cmpr').read_bytes()
    verified, start, t = [], stats(mem)[0], time.perf_counter()
    while time.perf_counter() - t < seconds:
        a = stats(mem)[0]
        if not a[3] or (not board_only and not a[9]):
            continue
        crops = []
        for tex in ((a[3],) if board_only else (a[3], a[9])):
            base = tex + 64
            crops.append(b''.join(mem.read(base + ((r + 5) * 64 + 18) * 32, 896) for r in range(38)))
        b = stats(mem)[0]
        if a[2:5] != b[2:5] or a[2] in verified:
            continue
        if crops == [raw[a[4] * 34048:(a[4] + 1) * 34048]] * len(crops):
            verified.append(a[2])
        time.sleep(0.005)
    (end, board_stats), elapsed = stats(mem), time.perf_counter() - t
    bus = mem.u32(0x800000F8); ticks = (end[5] - start[5]) & 0xFFFFFFFF
    emulated = ticks / (bus / 4) if bus else 0
    heap_handle = mem.u32(p['data']['mem2app_heap_ptr'])
    r = {'profile': profile, 'pid': pid, 'label': label, 'screen': 'message board' if board_only else 'channel grid',
         'verified_distinct_frames': len(verified), 'layers_verified': 1 if board_only else 2,
         'calls_per_second': round((end[1] - start[1]) / elapsed, 2),
         'texture_updates_per_second': round((end[2] - start[2]) / elapsed, 2),
         'emulated_seconds': round(emulated, 3), 'emulation_speed': round(emulated / elapsed, 3),
         'updates_per_emulated_second': round((end[2] - start[2]) / emulated, 2) if emulated else None,
         'decoder_errors': end[7], 'frame': end[4], 'board_heap': f'{end[10]:#x}',
         'board_stats': dict(zip(['magic', 'calls', 'background_only', 'full', 'child', 'layer', 'syncs'], board_stats or [])),
         'mem2app_heap_ptr_value': f'{heap_handle:#x}', 'mem2app': exp_heap(mem, heap_handle)}
    r['pass'] = len(verified) > 40 and end[7] == 0 and end[10] != 0
    out = bp.ROOT / 'logs' / 'runtime' / f'{profile}-{label}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, indent=1))
    print(json.dumps(r, indent=1))


if __name__ == '__main__':
    main()

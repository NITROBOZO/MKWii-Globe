"""Relocation-aware code matching between System Menu builds.

An instruction window from the reference image is compared with every aligned
window of the target image. Only relocatable fields are ignored:
  * targets of relative branches I-form (b/bl) and B-form (bc) leaving the window,
  * the immediate of `lis rX,hi` and the low-half immediates of instructions
    that consume a register most recently set by such a lis in the window,
  * SDA-relative immediates (base r2 / r13).
All other bits, including structure offsets, must match exactly.
"""
import struct
import numpy as np
from pathlib import Path
from menu_exec import PROFILES, title_files, decrypt_body

DEC = Path(__file__).resolve().parents[1] / 'inputs/decrypted'
D_FORM = set(range(32, 56)) | {14, 24, 25, 26, 27, 28, 29}  # loads/stores, addi, ori, oris, xori, andi.


class Image:
    """Executable memory image as the CPU sees it once the menu body is loaded."""

    def __init__(self, profile):
        self.profile = profile
        console = PROFILES[profile][3]
        boot_path, _, _ = title_files(profile)
        boot = boot_path.read_bytes()
        if console == 'vWii':
            self.base = 0x81330100
            self.data = decrypt_body(boot)
        else:
            off, = struct.unpack_from('>I', boot, 0x1C)       # DOL data0 file offset
            addr, = struct.unpack_from('>I', boot, 0x64)      # data0 address
            size, = struct.unpack_from('>I', boot, 0xAC)
            assert (off, addr) == (0x500, 0x8132FFE0), (hex(off), hex(addr))
            self.base = addr
            self.data = boot[off:off + size]
        self.end = self.base + len(self.data)
        self.words = np.frombuffer(self.data[:len(self.data) // 4 * 4], dtype='>u4').astype(np.uint32)
        self.boot = boot
        self.console = console

    def u32(self, addr):
        return struct.unpack_from('>I', self.data, addr - self.base)[0]

    def contains(self, addr):
        return self.base <= addr < self.end


def src(w):
    """Base/source register of a D-form instruction (rS for logical immediates)."""
    op = w >> 26
    return (w >> 21) & 31 if 24 <= op <= 29 else (w >> 16) & 31


def masks(words):
    """Per-instruction AND-masks for a window (see module docstring)."""
    out = []
    lis_regs = set()
    for i, w in enumerate(words):
        op = w >> 26
        m = 0xFFFFFFFF
        rd, ra = (w >> 21) & 31, (w >> 16) & 31
        if op == 18:                       # b/bl/ba/bla
            m = 0xFC000003
        elif op == 16:                     # bc: keep if target stays inside window
            disp = w & 0xFFFC
            disp = disp - 0x10000 if disp & 0x8000 else disp
            if not (0 <= i + disp // 4 < len(words)):
                m = 0xFFFF0003
        elif op == 15 and ra == 0:         # lis
            m = 0xFFFF0000
            lis_regs.add(rd)
            out.append(m)
            continue
        elif op in D_FORM and (src(w) in lis_regs or src(w) in (2, 13)):
            m = 0xFFFF0000
        # A plain write to rd (other than via addi/ori from a lis reg) ends tracking.
        if op == 14 and ra in lis_regs:
            lis_regs.add(rd)   # lis+addi pair produces a full address in rd
        elif op == 24 and rd in lis_regs:
            lis_regs.add(ra)   # lis+ori: ori rA,rS,imm writes rA
            out.append(m)
            continue
        elif op not in (36, 37, 38, 39, 44, 45, 52, 53, 54, 55) and rd in lis_regs and op != 15:
            lis_regs.discard(rd)
        out.append(m)
    return np.array(out, dtype=np.uint32)


def find(ref, addr, target, before=12, after=20, free_imm=False):
    """All target addresses matching the masked window around ref addr.

    free_imm also ignores the 16-bit immediate of the instruction at addr, so a
    changed structure displacement there can be read back from the target.
    """
    i = (addr - ref.base) // 4
    lo, hi = max(0, i - before), min(len(ref.words), i + max(after, 1))
    win = ref.words[lo:hi]
    m = masks([int(x) for x in win])
    if free_imm:
        m[i - lo] &= 0xFFFF0000
    pattern = win & m
    tw = target.words
    n = len(tw) - len(win) + 1
    cand = np.nonzero((tw[:n] & m[0]) == pattern[0])[0]
    for k in range(1, len(win)):
        if cand.size == 0:
            break
        cand = cand[(tw[cand + k] & m[k]) == pattern[k]]
    return [target.base + int(c + (i - lo)) * 4 for c in cand]


def find_unique(ref, addr, target, windows=((12, 20), (24, 40), (6, 10), (48, 64), (4, 6), (0, 16), (16, 0)), free_imm=False):
    for before, after in windows:
        hits = find(ref, addr, target, before, after, free_imm)
        if len(hits) == 1:
            return hits[0], (before, after)
    raise LookupError(f'{target.profile}: no unique match for {addr:#x} (last hits {len(hits)})')


def branch_target(img, addr):
    w = img.u32(addr)
    assert w >> 26 == 18, hex(w)
    d = w & 0x3FFFFFC
    if d & 0x2000000:
        d -= 0x4000000
    return addr + d


def decode_address(img, addr, reg=None, lookahead=8):
    """Absolute address built by `lis rX,hi` at addr and its next low-half consumer."""
    w = img.u32(addr)
    assert w >> 26 == 15 and (w >> 16) & 31 == 0, f'not lis at {addr:#x}'
    r, hi = (w >> 21) & 31, w & 0xFFFF
    for k in range(1, lookahead):
        x = img.u32(addr + 4 * k)
        op = x >> 26
        if op in D_FORM and src(x) == r:
            lo = x & 0xFFFF
            if op in (24,):                    # ori: unsigned
                return (hi << 16) | lo
            return ((hi << 16) + (lo - 0x10000 if lo & 0x8000 else lo)) & 0xFFFFFFFF
    raise LookupError(f'no consumer for lis at {addr:#x}')


def refs_to(img, value):
    """Code sites (lis addresses) that construct `value`."""
    hi_s = ((value + 0x8000) >> 16) & 0xFFFF
    hi_u = value >> 16
    out = []
    for hi in {hi_s, hi_u}:
        idx = np.nonzero(((img.words >> 26) == 15) & (((img.words >> 16) & 31) == 0) & ((img.words & 0xFFFF) == hi))[0]
        for i in idx:
            a = img.base + int(i) * 4
            try:
                if decode_address(img, a) == value:
                    out.append(a)
            except (LookupError, struct.error):
                pass
    return sorted(out)


def effective_addresses(img, start, stop):
    """Map instruction address -> absolute address it builds or accesses.

    Tracks registers set by lis / lis+addi / lis+ori inside [start, stop).
    """
    regs, out = {}, {}
    for a in range(start, stop, 4):
        w = img.u32(a)
        op, rd, ra, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xFFFF
        simm = imm - 0x10000 if imm & 0x8000 else imm
        if op == 15 and ra == 0:
            regs[rd] = (imm << 16) & 0xFFFFFFFF
            continue
        if op == 14 and ra in regs:
            regs[rd] = (regs[ra] + simm) & 0xFFFFFFFF
            out[a] = regs[rd]
            continue
        if op == 24 and rd in regs:
            regs[ra] = regs[rd] | imm
            out[a] = regs[ra]
            continue
        if 32 <= op <= 55 and ra in regs:
            out[a] = (regs[ra] + simm) & 0xFFFFFFFF
            if op in (32, 33, 34, 35, 40, 41, 42, 43, 48, 49, 50, 51) and rd in regs:
                del regs[rd]          # load overwrote the tracked register
            continue
        if op not in (36, 37, 38, 39, 44, 45, 52, 53, 54, 55) and rd in regs:
            del regs[rd]
        if op in (18,) and w & 1:      # calls clobber volatile registers
            for r in [r for r in regs if r <= 12]:
                del regs[r]
    return out


def accesses(img, value, window=8):
    """Instruction addresses whose effective address equals value."""
    hi = {((value + 0x8000) >> 16) & 0xFFFF, value >> 16}
    w = img.words
    idx = np.nonzero(((w >> 26) == 15) & (((w >> 16) & 31) == 0) & np.isin(w & 0xFFFF, list(hi)))[0]
    hits = set()
    for i in idx:
        a = img.base + int(i) * 4
        for site, ea in effective_addresses(img, a, min(img.end, a + 4 * window)).items():
            if ea == value:
                hits.add(site)
    return sorted(hits)


def resolve_global(ref, value, target, max_sites=6):
    """Resolve a reference-image absolute address in target via matched access sites.

    Every matched site must agree; returns (address, evidence list).
    """
    sites = accesses(ref, value)
    if not sites:
        raise LookupError(f'no access to {value:#x} in reference')
    results, evidence = set(), []
    for s in sites[:max_sites * 3]:
        try:
            t, _ = find_unique(ref, s, target)
        except LookupError:
            continue
        found = None
        for back in range(1, 12):
            eas = effective_addresses(target, t - 4 * back, t + 4)
            if t in eas:
                found = eas[t]
                break
        if found is None:
            continue
        results.add(found)
        evidence.append((s, t, found))
        if len(evidence) >= max_sites:
            break
    if len(results) != 1:
        raise LookupError(f'{target.profile}: {value:#x} resolved inconsistently {sorted(map(hex, results))}')
    return results.pop(), evidence


def resolve_vtable(ref, ref_vtable, slot, target, mapped_slot_function, entries=24):
    """Locate a vtable in target by its draw slot, then verify every entry.

    Each reference entry that points into code must map (find_unique) to the
    target's entry at the same index; null/data entries must match exactly.
    Returns (address, per-entry evidence).
    """
    candidates = [target.base + int(i) * 4 - slot
                  for i in np.nonzero(target.words == mapped_slot_function)[0]]
    results = []
    for cand in candidates:
        ok, evidence = True, []
        for k in range(entries):
            r = ref.u32(ref_vtable + 4 * k)
            t = target.u32(cand + 4 * k)
            if ref.contains(r) and r % 4 == 0 and ref.u32(r) != 0:
                try:
                    m, _ = find_unique(ref, r, target)
                except LookupError:
                    m = None
                if m is None:
                    evidence.append((k, hex(r), hex(t), 'unmapped'))
                    continue
                if m != t:
                    ok = False
                    break
                evidence.append((k, hex(r), hex(t), 'mapped'))
            else:
                if r != t:
                    ok = False
                    break
                evidence.append((k, hex(r), hex(t), 'equal'))
        mapped = sum(1 for e in evidence if e[3] == 'mapped')
        if ok and mapped >= entries // 2:
            results.append((cand, evidence))
    if len(results) != 1:
        raise LookupError(f'{target.profile}: vtable {ref_vtable:#x} candidates {[hex(c) for c, _ in results]}')
    return results[0]


def scene_ids(img, factory, vtables, scan=48):
    """scene id -> vtable name, from the scene factory's jump table.

    factory begins: ... cmplwi r3,N ; ... lis/addi table ; lwzx ; mtctr ; bctr.
    Each case allocates the object and calls its constructor; the constructor
    (or the case body itself) builds the vtable address.
    """
    count = table = None
    for a in range(factory, factory + 0x60, 4):
        w = img.u32(a)
        if w >> 26 == 10 and count is None:          # cmplwi
            count = (w & 0xFFFF) + 1
        if w == 0x4E800420:                          # bctr
            eas = effective_addresses(img, factory, a)
            table = max(v for v in eas.values() if v >= img.base)
            break
    assert count and table, 'factory shape not recognised'
    found = {}
    for sid in range(count):
        case = img.u32(table + 4 * sid)
        seen = set()
        # The vtable may be built in the case body or in a constructor it calls.
        regions = [case]
        for a in range(case, case + 4 * scan, 4):
            w = img.u32(a)
            if w >> 26 == 18 and w & 1:
                regions.append(branch_target(img, a))
            if w >> 26 == 18 and not w & 1:
                break
        for r in regions:
            for v in effective_addresses(img, r, r + 4 * scan).values():
                for name, vt in vtables.items():
                    if v == vt:
                        seen.add(name)
        for name in seen:
            found.setdefault(name, []).append(sid)
    return found

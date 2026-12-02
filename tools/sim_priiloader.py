"""Simulate Priiloader loading hacks_hash.ini and patching each original menu.

Ported from research-priiloader (commit 45eaa45):
  hacks.cpp  GetLine/_processLine/_addOrRejectHack/LoadSystemHacks
  SystemMenu.cpp  BootMainSysMenu hash loop (retained forward cursor per hack),
                  DecryptvWiiSysMenu, PatchvWiiSysMenu (runs AFTER hacks)

usage: python -I sim_priiloader.py <combined hacks ini> [profile ...]
"""
import sys, json, struct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from menu_exec import PROFILES
import build_profile as bp

MAX_LINE = 0x2000


def get_lines(data):
    """GetLine (hacks.cpp): cut at the first LF, else at CR; advance len+1;
    strip one trailing and one leading CR; an empty result ends parsing."""
    pos, out = 0, []
    while pos < len(data):
        rest = data[pos:]
        i = rest.find(b'\n')
        cut = rest[:i] if i >= 0 else rest
        if len(cut) == 0:
            j = rest.find(b'\r')
            cut = rest[:j] if j >= 0 else rest
        if len(cut) >= MAX_LINE:
            raise ValueError('line to long')
        pos += len(cut) + 1
        line = cut[:-1] if cut.endswith(b'\r') else cut
        line = line[1:] if line.startswith(b'\r') else line
        if not line:
            break
        out.append(line.decode('latin-1'))
    return out


class Hack:
    def __init__(self):
        self.desc = ''; self.min = 0; self.max = 0; self.patches = []; self.master = ''; self.require = ''


def process_line(h, line):
    if '#' in line:
        line = line[:line.index('#')]
    line = line.strip()
    if not line:
        return
    if line[0] == '[' and line[-1] == ']':
        h.desc = line[1:-1]; return
    if '=' not in line:
        raise ValueError('Invalid line')
    typ, value = line.split('=', 1)
    if not h.patches:
        h.patches.append({'hash': b'', 'patch': b'', 'offset': 0})
    cur = h.patches[-1]
    if not typ or not value:
        raise ValueError('failed to split line')
    if typ == 'amount':
        return
    if typ == 'master':
        h.master = value; return
    if typ == 'require':
        h.require = value; return
    if typ in ('maxversion', 'minversion'):
        n = int(''.join(c for c in value if c.isdigit()) or 0)   # strtoul(...,10)
        setattr(h, typ[:3], n); return
    if typ in ('patch', 'hash'):
        if typ == 'hash' and cur['patch'] and (cur['hash'] or cur['offset']):
            h.patches.append({'hash': b'', 'patch': b'', 'offset': 0}); cur = h.patches[-1]
        for seg in value.split(','):
            seg = seg.replace(' ', '')
            if len(seg) < 4 or len(seg) > 10 or not seg.startswith('0x'):
                raise ValueError(f'Invalid {typ} : {seg}')
            seg = seg[2:]
            bs = bytes(int(seg[i:i + 2], 16) for i in range(0, len(seg), 2))
            cur[typ] += bs
        return
    if typ == 'offset':
        if len(value) != 10:
            raise ValueError('Invalid offset')
        if cur['patch'] and (cur['hash'] or cur['offset']):
            h.patches.append({'hash': b'', 'patch': b'', 'offset': 0}); cur = h.patches[-1]
        cur['offset'] = int(value, 16); return
    raise ValueError('unknown type : ' + typ)


def load_hacks(data):
    hacks, h = [], Hack()

    def add(h):
        last = h.patches[-1] if h.patches else None
        if h.min > 0 and h.max > 0 and h.desc and last and (last['hash'] or last['offset']) and last['patch']:
            hacks.append(h)
    for line in get_lines(data):
        if line[0] == '[' and line[-1] == ']':
            add(h); h = Hack()
        try:
            process_line(h, line)
        except ValueError:
            pass   # Priiloader logs and continues
    add(h)
    return hacks


def apply(hacks, buf, version, enabled):
    """BootMainSysMenu patch loop for enabled hacks matching the version."""
    hits, offsets = [], []
    for h in hacks:
        if h.desc not in enabled or not (h.min <= version <= h.max):
            continue
        add = 0
        for patch in h.patches:
            if not patch['patch']:
                continue
            if patch['offset'] > 0:
                offsets.append((patch['offset'], patch['patch'])); continue
            if patch['hash']:
                while add < len(buf):
                    if buf[add:add + len(patch['hash'])] == patch['hash']:
                        buf[add:add + len(patch['patch'])] = patch['patch']
                        hits.append((h.desc, add, patch['hash'].hex()))
                        break
                    add += 1
                else:
                    hits.append((h.desc, None, patch['hash'].hex()))
    return hits, offsets


def vwii_builtin(buf, version):
    """PatchvWiiSysMenu: each search must still succeed after our hacks."""
    region = version & 0xF
    sigs = {'ipc_wait': struct.pack('>2I', 0x546007BD, 0x4182FFF4),
            'active_content': struct.pack('>2I', 0x38600001, {0: 0x482AD159, 1: 0x482836F9, 2: 0x48283785}[region]),
            'vi_init': struct.pack('>3I', 0x9421FFE0, 0x7C0802A6, 0x3C80816B if region == 0 else 0x3C808168)}
    return {k: buf.find(v) for k, v in sigs.items()}


def check(ini, profile):
    p = bp.load_profile(profile)
    hacks = load_hacks(ini)
    ours = [h for h in hacks if h.min <= p['version'] <= h.max and h.desc.startswith('MKWii Globe')]
    assert len(ours) == 1, f'{profile}: expected exactly one matching MKWii Globe hack, got {[h.desc for h in ours]}'
    buf = bp.priiloader_buffer(p)
    before = bytes(buf)
    builtin_before = vwii_builtin(bytearray(before), p['version']) if p['console'] == 'vWii' else {}
    hits, offsets = apply(hacks, buf, p['version'], {ours[0].desc})
    build = json.loads((bp.ROOT / 'build' / profile / 'build.json').read_text())
    payload = (bp.ROOT / 'build' / profile / 'player.bin').read_bytes()
    payload += bytes(-len(payload) % 32)
    expected = {int(a, 16): bytes.fromhex(w) for a, w in build['harness_writes'].items()}
    fo = (lambda a: a - 0x81330100 + 0x600) if p['console'] == 'vWii' else (lambda a: a - 0x8132FFE0 + 0x500)
    hook_addrs = sorted(a for a in expected if a != p['code']['boot_hook'])
    result = {'profile': profile, 'hack': ours[0].desc,
              'hash_hits': [(hex(o) if o is not None else None) for _, o, _ in hits],
              'all_hooks_found': all(o is not None for _, o, _ in hits) and len(hits) == 3,
              'hooks_at_expected_addresses': sorted(o for _, o, _ in hits if o is not None) == sorted(fo(a) for a in hook_addrs),
              'hook_words_match_harness': all(bytes(buf[fo(a):fo(a) + 4]) == expected[a] for a in hook_addrs),
              'payload_offset_patch_matches_build': offsets == [(p['payload']['address'], payload)],
              'only_hook_words_changed': sum(1 for i in range(len(buf)) if buf[i] != before[i]) <= 12}
    if p['console'] == 'vWii':
        after = vwii_builtin(buf, p['version'])
        result['vwii_builtin_patches_still_found'] = after == builtin_before and all(v >= 0 for v in after.values())
        result['vwii_builtin_no_overlap'] = all(not (fo(a) - 12 < v < fo(a) + 4) for v in after.values() for a in hook_addrs)
    ok = all(v for k, v in result.items() if isinstance(v, bool))
    result['pass'] = ok
    return result


def negative_controls(profile):
    """Reproduce the original bug and version gating against this profile."""
    p = bp.load_profile(profile)
    text = (bp.ROOT / 'build' / profile / 'priiloader-section.ini').read_bytes().decode()
    lines = text.split('\r\n')
    hdr, pairs = lines[:6], [lines[i:i + 2] for i in range(6, 12, 2)]
    wrong = '\r\n'.join(hdr + pairs[0] + pairs[2] + pairs[1]) + '\r\n'    # heap, channel, board
    hacks = load_hacks(wrong.encode())
    buf = bp.priiloader_buffer(p)
    hits, _ = apply(hacks, buf, p['version'], {hacks[0].desc})
    missed_with_wrong_order = sum(1 for _, o, _ in hits if o is None)
    blank = text.replace('\r\noffset=', '\r\n\r\noffset=')
    gated = load_hacks(blank.encode())
    return {'wrong_order_misses': missed_with_wrong_order,
            'empty_line_truncates_hack': not gated or not gated[0].patches or not any(x['patch'] for x in gated[0].patches)}


if __name__ == '__main__':
    ini = Path(sys.argv[1]).read_bytes()
    ids = sys.argv[2:] or list(PROFILES)
    results = {}
    for pid in ids:
        r = check(ini, pid); r['negative_controls'] = negative_controls(pid)
        results[pid] = r
        print(pid, 'PASS' if r['pass'] else 'FAIL', r['hash_hits'], r['negative_controls'], flush=True)
    out = bp.ROOT / 'logs' / 'priiloader-simulation.json'
    out.write_text(json.dumps(results, indent=1))
    assert all(r['pass'] for r in results.values())

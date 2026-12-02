"""Derive and verify a player profile for every retail System Menu build.

Reference: European vWii v610, whose addresses were proven in Dolphin.
Each target address is found by relocation-aware matching (ppcmatch) and must
pass independent cross-checks before the profile is written. Any failure
aborts that profile rather than guessing.

usage: python -I discover.py            -> profiles/*.json + logs/discovery.json
"""
import sys, json, hashlib, struct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from ppcmatch import Image, find_unique, resolve_global, resolve_vtable, branch_target, effective_addresses, scene_ids
from menu_exec import PROFILES, title_files

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD_ADDRESS = 0x80002000
PAYLOAD_LIMIT = 0x80003000

# Reference (v610) facts. Code sites are mapped; data are resolved via accesses.
REF_CODE = {
    'channel_draw': 0x813AB73C,    # original ChannelSelect draw (vtable +0x44)
    'board_draw': 0x8138FA04,      # original message-board draw (vtable +0x44)
    'heap_create': 0x815FA9E4,     # (size, parent, flags) -> heap
    'tex_invalidate': 0x81547814,  # GX texture cache invalidation used after updates
    'gx_setup': 0x81363494,        # called with 0 before layout draw in board_draw
    'layout_draw': 0x8136B1E4,     # draws a layout object
    'heap_hook': 0x8140B778,       # bl heap_create inside scene creation (r28 = scene id)
    'scene_heap_size': 0x8140A8BC, # scene id -> heap size table function
    'scene_factory': 0x8140A900,   # scene id -> constructor (jump table)
    'boot_hook': 0x81330400,       # emulator harness only
    'boot_init': 0x813304A8,       # emulator harness only
}
REF_DATA = {
    'board_vtable': 0x8164E184,
    'channel_vtable': 0x816511F8,
    'mem2app_heap_ptr': 0x81089030,
    'scene_manager_ptr': 0x8108906C,
}
# v610 instructions whose (unmasked) displacements prove the player's struct offsets.
FIELD_EVIDENCE = {
    'board.resource+0xD20': [0x8138F554, 0x8138F590],
    'board.layout+0xD24': [0x8138F570, 0x8138FA7C],
    'board.active+0x60': [0x8138FA18],
    'manager.layer+0x100': [0x8138FA34],
    'channel.resource+0x64': [0x813AB024, 0x813AB768],
    'resource.size+0xA4': [0x8133510C],
    'resource.archive+0xAC': [0x813351DC],
    'scene.flags+0x2C': [0x8140B51C],
    'scene.id+0x30': [0x8140B52C, 0x8140B794],
}
VTABLE_DRAW_SLOT = 0x44
VTABLE_ENTRIES = 21  # v610: both vtables end at index 20


def _finds(data, needle):
    i = data.find(needle)
    while i >= 0:
        yield i
        i = data.find(needle, i + 1)


def sha1(b):
    return hashlib.sha1(b).hexdigest()


def priiloader_buffer(img):
    """The exact buffer Priiloader scans: whole boot file, vWii body decrypted in place."""
    if img.console == 'vWii':
        return bytearray(img.boot[:0x600]) + bytearray(img.data) + bytearray(img.boot[0x600 + len(img.data):])
    return bytearray(img.boot)


def file_offset(img, addr):
    return (addr - 0x81330100 + 0x600) if img.console == 'vWii' else (addr - 0x8132FFE0 + 0x500)


def unique_signature(buf, offset, min_words=2, max_words=8):
    """Shortest word sequence starting at offset whose only byte-granular hit is offset."""
    for n in range(min_words, max_words + 1):
        sig = bytes(buf[offset:offset + 4 * n])
        first = buf.find(sig)
        if first == offset and buf.find(sig, offset + 1) < 0:
            return sig
    raise LookupError(f'no unique signature at file offset {offset:#x}')


def structural_twin(ref, site, img, anchors):
    """Fallback: same position inside an already-mapped function.

    Valid only if every instruction from the function start up to the site has
    identical opcode and register fields (immediates and branch targets free),
    i.e. the two builds differ there only in constants.
    """
    for ref_addr, tgt_addr in sorted(anchors.items(), key=lambda kv: site - kv[0] if kv[0] <= site else 1 << 40):
        if not (ref_addr <= site < ref_addr + 0x800):
            continue
        t = tgt_addr + (site - ref_addr)
        same = True
        for k in range(0, site - ref_addr + 4, 4):
            a, b = ref.u32(ref_addr + k), img.u32(tgt_addr + k)
            op = a >> 26
            mask = 0xFC000000 if op in (16, 18) else 0xFFFF0000 if op in range(7, 64) and op not in (19, 31) else 0xFFFFFFFF
            if (a ^ b) & mask:
                same = False
                break
        if same:
            return t
    raise LookupError(f'{img.profile}: no structural twin for {site:#x}')


def discover(profile, ref):
    img = Image(profile)
    boot_path, csm_path, info = title_files(profile)
    p = {'profile': profile, 'console': img.console, 'region': PROFILES[profile][2],
         'version': PROFILES[profile][1], 'nus_title': PROFILES[profile][0],
         'boot_content': boot_path.name, 'boot_sha1': sha1(img.boot),
         'csm_content': csm_path.name, 'csm_sha1': sha1(csm_path.read_bytes()),
         'image_base': img.base, 'image_end': img.end, 'image_sha1': sha1(img.data)}
    code, windows = {}, {}
    for name, addr in REF_CODE.items():
        code[name], windows[name] = find_unique(ref, addr, img)
    data, evidence = {}, {}
    for name, addr in REF_DATA.items():
        if name.endswith('_vtable'):
            draw = code['board_draw' if name.startswith('board') else 'channel_draw']
            data[name], ev = resolve_vtable(ref, addr, VTABLE_DRAW_SLOT, img, draw, VTABLE_ENTRIES)
            evidence[name] = [list(map(str, e)) for e in ev]
        else:
            data[name], ev = resolve_global(ref, addr, img)
            evidence[name] = [[hex(a) for a in e] for e in ev]
    checks = {}
    # 1. heap hook calls heap_create, r28/r5 setup identical (window match), scene id stored at +0x30.
    checks['heap_hook_calls_heap_create'] = branch_target(img, code['heap_hook']) == code['heap_create']
    checks['heap_hook_original_word'] = f"{img.u32(code['heap_hook']):#010x}"
    # 2. vtable draw slots hold the mapped draw routines.
    checks['board_slot_is_board_draw'] = img.u32(data['board_vtable'] + VTABLE_DRAW_SLOT) == code['board_draw']
    checks['channel_slot_is_channel_draw'] = img.u32(data['channel_vtable'] + VTABLE_DRAW_SLOT) == code['channel_draw']
    # 3. board_draw calls gx_setup and layout_draw at the same relative positions as v610.
    for callee, rel in (('gx_setup', 0x74), ('layout_draw', 0x7C)):
        checks[f'board_draw_calls_{callee}'] = branch_target(img, code['board_draw'] + rel) == code[callee]
    # 4. board_draw loads the scene manager pointer exactly as the player does.
    eas = effective_addresses(img, code['board_draw'] + 0x24, code['board_draw'] + 0x30)
    checks['board_draw_reads_scene_manager'] = eas.get(code['board_draw'] + 0x2C) == data['scene_manager_ptr']
    # 5. both globals live in the same block at the same distance as in v610.
    checks['globals_block_consistent'] = data['scene_manager_ptr'] - data['mem2app_heap_ptr'] == 0x3C
    anchors = {REF_CODE[n]: code[n] for n in REF_CODE}
    for name in ('board_vtable', 'channel_vtable'):
        for k, r, t, how in evidence[name]:
            if how == 'mapped':
                anchors[int(r, 16)] = int(t, 16)
    # 6. struct offsets: match each evidence site with only its displacement free,
    #    read the target displacement; all sites of a field must agree.
    fields = {}
    for field, sites in FIELD_EVIDENCE.items():
        values = set()
        for site in sites:
            try:
                t, _ = find_unique(ref, site, img, free_imm=True)
            except LookupError:
                t = structural_twin(ref, site, img, anchors)
            assert (img.u32(t) ^ ref.u32(site)) & 0xFFFF0000 == 0, (field, hex(site))
            values.add(img.u32(t) & 0xFFFF)
        if len(values) != 1:
            raise AssertionError(f'{profile}: field {field} inconsistent {values}')
        fields[field] = values.pop()
    checks['struct_offsets_consistent'] = True
    # 6b. scene ids from the factory, unique per class.
    ids = scene_ids(img, code['scene_factory'], {'board': data['board_vtable'], 'channel': data['channel_vtable']})
    if sorted(ids) != ['board', 'channel'] or any(len(v) != 1 for v in ids.values()):
        raise AssertionError(f'{profile}: scene ids ambiguous {ids}')
    scene = {k: v[0] for k, v in ids.items()}
    # 7. emulator harness hook is a bl to boot_init (same as v610).
    checks['boot_hook_calls_init'] = branch_target(img, code['boot_hook']) == code['boot_init']
    flat_ok = all(v for k, v in checks.items() if isinstance(v, bool))
    if not flat_ok:
        raise AssertionError(f'{profile}: cross-checks failed {checks}')

    # Archive names the executable actually loads (Korea uses board2/font_kr).
    archives = {}
    for role, names in (('board', [b'board2.ash', b'board.ash']), ('channel', [b'chanSel.ash']),
                        ('font', [b'font_kr.ash', b'font.ash'])):
        # Candidates are not substrings of each other; require exactly one, NUL-terminated.
        exact = [n for n in names if img.data.find(n + bytes(1)) >= 0]
        if len(exact) != 1:
            raise AssertionError(f'{profile}: ambiguous {role} archive {exact}')
        archives[role] = exact[0].decode()
    p['archives'] = archives
    # Priiloader signatures, measured in the exact scan buffer.
    buf = priiloader_buffer(img)
    hooks = {
        'heap': (code['heap_hook'], None),
        'board': (data['board_vtable'] + VTABLE_DRAW_SLOT, None),
        'channel': (data['channel_vtable'] + VTABLE_DRAW_SLOT, None),
    }
    sigs = []
    for name, (addr, _) in hooks.items():
        off = file_offset(img, addr)
        assert buf[off:off + 4] == struct.pack('>I', img.u32(addr))
        sig = unique_signature(buf, off)
        sigs.append({'hook': name, 'address': addr, 'file_offset': off, 'hash': sig.hex()})
    sigs.sort(key=lambda s: s['file_offset'])
    p.update({'code': code, 'data': data, 'fields': {k: f'{v:#x}' for k, v in fields.items()}, 'scene_ids': scene, 'match_windows': windows, 'global_evidence': evidence,
              'checks': checks, 'priiloader_hooks': sigs,
              'payload': {'address': PAYLOAD_ADDRESS, 'limit': PAYLOAD_LIMIT},
              'harness_payload_address': img.end})
    return p


def main():
    ref = Image('vwii-610-eur')
    out = ROOT / 'profiles'; out.mkdir(exist_ok=True)
    summary = {}
    for profile in PROFILES:
        p = discover(profile, ref)
        hexed = json.loads(json.dumps(p, default=str))
        for section in ('code', 'data'):
            hexed[section] = {k: f'{v:#010x}' for k, v in p[section].items()}
        for k in ('image_base', 'image_end', 'harness_payload_address'):
            hexed[k] = f'{p[k]:#010x}'
        for s in hexed['priiloader_hooks']:
            s['address'] = f"{s['address']:#010x}"; s['file_offset'] = f"{s['file_offset']:#x}"
        (out / f'{profile}.json').write_text(json.dumps(hexed, indent=1))
        summary[profile] = {'archives': p['archives'], 'fields': hexed['fields'], 'scene_ids': p['scene_ids'], 'order': [s['hook'] for s in p['priiloader_hooks']],
                            'hooks': {s['hook']: f"{s['address']:#x}" for s in p['priiloader_hooks']}}
        print(profile, 'OK', summary[profile], flush=True)
    # v610 must reproduce the proven, hardware-relevant values exactly.
    v610 = json.loads((out / 'vwii-610-eur.json').read_text())
    assert [(h['hook'], h['address']) for h in v610['priiloader_hooks']] == [
        ('heap', '0x8140b778'), ('board', '0x8164e1c8'), ('channel', '0x8165123c')], v610['priiloader_hooks']
    (ROOT / 'logs' / 'discovery.json').write_text(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()

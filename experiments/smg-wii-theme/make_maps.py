'''Per-release address maps for SETUP LUMA, matched from the hardware-validated vWii 610 EUR image.

For each profile: the Settings background scene vtable + draw slot, the Data Management selector
vtable + draw slot, their scene ids (from the scene factory), and the GX functions the setup module
calls that are not in the base profile.h. Every vtable is verified entry by entry (ppcmatch), and
the matching ignores only relocatable fields, so structure offsets (e.g. selector state +0x60) are
the same wherever a match is found.
usage: python -B make_maps.py [profile ...]       -> maps/<profile>.json
'''
import sys, json
from pathlib import Path
R = Path(__file__).resolve().parents[2]; HERE = Path(__file__).parent
sys.path[:0] = [str(R / 'tools'), str(Path(__file__).resolve().parents[2] / 'helpers')]
import ppcmatch as PM

REF = 'vwii-610-eur'
REF_ADDR = {'SETUP_VTABLE': 0x8165b0e0, 'SETUP_DRAW': 0x814077e0, 'SEL_VTABLE': 0x8165b914, 'SEL_DRAW': 0x81409808}
SLOT = 0x44
sdk = json.loads((R / 'logs/sdk-vwii-610-eur.json').read_text())
GX = {n: int(next(v['address'] for k, v in sdk.items() if k.split()[0] == n), 16)
      for n in ('GXSetChanCtrl', 'GXSetTevColorS10', 'GXSetTevKColor', 'GXLoadNrmMtxImm', 'GXSetArray', 'GXInvalidateVtxCache', 'GXDrawDone',
                'IOS_Open', 'IOS_Close', 'IOS_Ioctlv', 'IOS_IoctlvAsync', 'DCInvalidateRange',
                'OSInitMutex', 'OSLockMutex', 'OSUnlockMutex')}
GX['GXSetTevKColorSel'] = 0x81548500
ALL = ['vwii-608-jpn', 'vwii-609-usa', 'vwii-610-eur', 'wii-512-jpn', 'wii-513-usa', 'wii-514-eur', 'wii-518-kor']

ref = PM.Image(REF)
ES_REF = PM.Image('wii-514-eur')
ES = {'ES_Open': 0x815be248, 'ES_Read': 0x815be34c, 'ES_Seek': 0x815be3ec, 'ES_Close': 0x815be478}
assert ref.u32(REF_ADDR['SETUP_VTABLE'] + SLOT) == REF_ADDR['SETUP_DRAW'] and ref.u32(REF_ADDR['SEL_VTABLE'] + SLOT) == REF_ADDR['SEL_DRAW']
ref_prof = json.loads((R / f'profiles/{REF}.json').read_text())
ref_ids = PM.scene_ids(ref, int(ref_prof['code']['scene_factory'], 16), {'setup': REF_ADDR['SETUP_VTABLE'], 'sel': REF_ADDR['SEL_VTABLE']})
assert ref_ids == {'setup': [21], 'sel': [19]}, ref_ids

(HERE / 'maps').mkdir(exist_ok=True)
for name in sys.argv[1:] or ALL:
    tgt = PM.Image(name); out = {}
    for k, a in GX.items():
        out[k] = hex(PM.find_unique(ref, a, tgt)[0])
    for k, a in ES.items():               # the menu's ES content wrappers (one /dev/es handle), as the music reader uses
        out[k] = hex(PM.find_unique(ES_REF, a, tgt)[0])
    for vt, fn in (('SETUP_VTABLE', 'SETUP_DRAW'), ('SEL_VTABLE', 'SEL_DRAW')):
        draw = PM.find_unique(ref, REF_ADDR[fn], tgt)[0]
        addr, ev = PM.resolve_vtable(ref, REF_ADDR[vt], SLOT, tgt, draw)
        assert tgt.u32(addr + SLOT) == draw
        out[vt], out[fn] = hex(addr), hex(draw)
        out[vt + '_entries'] = {s: sum(1 for e in ev if e[3] == s) for s in ('mapped', 'equal', 'unmapped')}
    prof = json.loads((R / f'profiles/{name}.json').read_text())
    ids = PM.scene_ids(tgt, int(prof['code']['scene_factory'], 16), {'setup': int(out['SETUP_VTABLE'], 16), 'sel': int(out['SEL_VTABLE'], 16)})
    assert ids == {'setup': [21], 'sel': [19]}, (name, ids)
    out['scene_ids'] = ids
    (HERE / 'maps' / f'{name}.json').write_text(json.dumps(out, indent=1))
    print(name, {k: v for k, v in out.items() if k in ('SETUP_VTABLE', 'SETUP_DRAW', 'SEL_VTABLE', 'SEL_DRAW')}, out['SETUP_VTABLE_entries'], out['SEL_VTABLE_entries'], flush=True)

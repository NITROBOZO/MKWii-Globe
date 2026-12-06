'''SMG Wii Theme version 1: one validated ZIP per console/region/version -> <root>/dist.

Built with `OBS_LAYOUT=editor build_live.py r4 --profile <p> --observatory` (outputs r4-vNNN/, CSM
"... OBSERVATORY TEST.csm"). Each ZIP: themes/SMG Wii Theme v1 vNNN.csm, themes/<STATIC recovery CSM>, the Priiloader
section (same patch as MKWii Globe Live Buttons r5.x, renamed), README.txt, SHA256SUMS.txt. Every build must match its
build.json hash and have passed check_loader.py.
usage: python -B package_smg1.py'''
import hashlib, json, os, sys, zipfile
from pathlib import Path

sys.dont_write_bytecode = True
R = Path(__file__).resolve().parents[2]; D = Path(__file__).resolve().parent
sys.path[:0] = [str(R / 'tools')]
from sim_priiloader import apply, load_hacks

PROFILES = {  # profile: (version, region, console, menu)
    'vwii-608-jpn': (608, 'JPN', 'vWii', '4.3J'), 'vwii-609-usa': (609, 'USA', 'vWii', '4.3U'),
    'vwii-610-eur': (610, 'EUR', 'vWii', '4.3E'), 'wii-512-jpn': (512, 'JPN', 'Wii', '4.3J'),
    'wii-513-usa': (513, 'USA', 'Wii', '4.3U'), 'wii-514-eur': (514, 'EUR', 'Wii', '4.3E'),
    'wii-518-kor': (518, 'KOR', 'Wii', '4.3K')}
OUT = Path(os.environ.get('SMG_DIST', R / 'dist'))
OUT.mkdir(parents=True, exist_ok=True)
NL = '\r\n'
NAME = 'SMG Wii Theme v1'

GUIDE = '''SMG Wii Theme - version 1
{console} {menu} v{version} | 16:9

A Super Mario Galaxy theme for the Wii Menu:
- the Comet Observatory sky, with a live 3D Super Mario Galaxy planet on every channel page
  ({pool_count} models from Super Mario Galaxy 1 and 2, a different one slides in on each page change)
- the same planets on the message board: each day you scroll to brings a new planet
- the 12 channels arranged in a ring around the planet, with the original rounded frames
- menu music: the Super Mario Galaxy Title Theme (looping)
- live 3D Super Mario Galaxy models on the menu buttons, Wii Settings and Data Management{wii_block}
- restyled menu text{font}

This theme uses the same Priiloader patch as MKWii Globe Live Buttons r5.x, under its own name.
Enable only ONE MKWii Globe / SMG Wii Theme entry in Priiloader.

Before installing
Copy both CSMs from themes/ to SD:/themes/. Back up SD:/apps/priiloader/hacks_hash.ini,
then append the section in "SMG Wii Theme - ADD TO hacks_hash.ini.txt" at the END of the file
(keep every other entry). If you already have this exact section, replace that section only.

Install
1. Open the Homebrew Channel and launch CSM Installer.
2. Install "{csm}". Decline the optional 43DB patch.
3. Go straight to Priiloader before booting the System Menu. Open System Menu Hacks,
   disable any MKWii Globe entry, enable "{hack}", and save.
   Then launch the System Menu.

Coming from MKWii Globe Live Buttons r5.x
Install the new CSM, then in Priiloader disable the MKWii Globe entry, enable "{hack}" and save.

Removing the theme
Install "{static}" while the hack is still enabled. Then open Priiloader, disable the hack, and save.

Older menus and 4:3 are outside this release's support scope.
SHA256 of the theme: {sha}
'''

summary = []
for profile, (version, region, console, menu) in PROFILES.items():
    build_dir = D / f'r4-v{version}'
    report = json.loads((build_dir / 'build.json').read_text())
    csm = (build_dir / report['csm']).read_bytes()
    sha = hashlib.sha256(csm).hexdigest()
    assert sha == report['csm_sha256'] and report['csm'].endswith('OBSERVATORY TEST.csm'), (profile, report['csm'])
    check = json.loads((build_dir / 'dolphin-mmu.json').read_text())
    assert check['pass'] and check['tested_csm_sha256'] == sha, (profile, 'Dolphin check missing or stale')
    pool_check = build_dir / 'pool-contents.json'
    pool_count = 74
    if pool_check.is_file():
        pool = json.loads(pool_check.read_text())
        assert pool['csm_sha256'] == sha and pool['extra_blobs_match'], (profile, 'Pool audit is stale')
        pool_count = pool['count']
    ini = (build_dir / 'MKWii Globe - ADD TO hacks_hash.ini.txt').read_bytes()
    old = f'MKWii Globe Live Buttons r5 v{version}'.encode(); new = f'{NAME} v{version}'.encode()
    assert ini.count(old) == 1, profile
    ini = ini.replace(old, new)
    hack, = load_hacks(ini)
    assert hack.min == hack.max == version and hack.desc == new.decode(), hack.desc
    rel = (D / f'r4-v{version}.r52-release' / 'MKWii Globe - ADD TO hacks_hash.ini.txt').read_bytes().replace(old, new)
    assert ini == rel, (profile, 'Priiloader patch differs from r5.2')
    static = R / 'build' / profile / f'MKWii Globe - STATIC v{version}.csm'
    wii = console == 'Wii'
    csm_name = f'{NAME} v{version}.csm'
    guide = GUIDE.format(console=console, menu=menu, version=version, csm=csm_name, hack=hack.desc, pool_count=pool_count,
                         static=static.name, sha=sha,
                         wii_block='\n  (message board: a live ? Block on the Create Message button)' if wii else '',
                         font=' with the MARIO font' if region in ('EUR', 'USA') else ' (system font kept for Japanese/Korean)')
    files = {f'themes/{csm_name}': csm, f'themes/{static.name}': static.read_bytes(),
             'SMG Wii Theme - ADD TO hacks_hash.ini.txt': ini, 'README.txt': guide.replace('\n', NL).encode()}
    files['SHA256SUMS.txt'] = ''.join(hashlib.sha256(v).hexdigest() + '  ' + k + NL for k, v in sorted(files.items())).encode()
    dest = OUT / f'{NAME} - {console} {region} v{version}.zip'
    tmp = dest.with_suffix('.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for k, v in sorted(files.items()):
            z.writestr(k, v)
    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None and all(z.read(k) == v for k, v in files.items())
    tmp.replace(dest)
    summary.append((profile, dest.name, dest.stat().st_size, check['board_heap']['free_bytes']))

for row in summary:
    print(*row)

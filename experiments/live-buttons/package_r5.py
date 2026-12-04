'''Live Buttons r5.2: one validated ZIP per console/region/version -> <root>/dist.

Each ZIP: themes/<r5 CSM>, themes/<STATIC recovery CSM>, the Priiloader section, README.txt,
SHA256SUMS.txt. Every build must match its build.json hash and have passed check_loader.py.
usage: python -B package_r5.py'''
import hashlib, json, sys, zipfile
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
OUT = R / 'dist'
NL = '\r\n'

GUIDE = '''MKWii Globe - Live Buttons r5.2
{console} {menu} v{version} | 16:9

r5.1 fixes the crash when scrolling in the full-screen channel view onto channels with a large
banner (for example Retro Rewind or the Super Mii Channel) and makes dialog, memo and keyboard
text readable again. r5.2 also restores the text of the HOME Menu dialogs.

MKW Look r4 (Mario Kart Wii's globe scene, stereo menu music) plus:
- live 3D Super Mario Galaxy models on the menu buttons (Grand Star, Lumas, comet medal,
  Star Chips){wii_block}
- Wii Settings: a giant spinning Luma as the background
- Data Management: live Luma / Power Star cards{wii_save}
- restyled menu text{font}

r5 does not replace r4 or r3.1: the hacks can all stay in hacks_hash.ini, but enable only ONE.

Before installing
Copy both CSMs from themes/ to SD:/themes/. Back up SD:/apps/priiloader/hacks_hash.ini,
then append the section in "MKWii Globe - ADD TO hacks_hash.ini.txt" at the END of the file
(keep every other entry). If you already have this exact section, replace that section only.

Install
1. Open the Homebrew Channel and launch CSM Installer.
2. Install "{csm}". Decline the optional 43DB patch.
3. Go straight to Priiloader before booting the System Menu. Open System Menu Hacks,
   disable any other MKWii Globe entry (for example r4), enable
   "{hack}", and save. Then launch the System Menu.

Upgrading from r5.1
The Priiloader section is unchanged: just install the new CSM.

Upgrading from r5
Replace the existing "{hack}" section in hacks_hash.ini with the new one (same
name and position, so Priiloader keeps it enabled), then install the new CSM.

Switching between r4 and r5
Install the other version's CSM, then in Priiloader disable the old entry, enable the new one
and save.

Removing the theme
Install "{static}" while the r5 hack is still enabled. Then open Priiloader, disable the r5
hack, and save.

Older menus and 4:3 are outside this release's support scope.
SHA256 of the theme: {sha}
'''

summary = []
for profile, (version, region, console, menu) in PROFILES.items():
    build_dir = D / f'r4-v{version}'
    report = json.loads((build_dir / 'build.json').read_text())
    csm = (build_dir / report['csm']).read_bytes()
    sha = hashlib.sha256(csm).hexdigest()
    assert sha == report['csm_sha256'] and report['csm'] == f'MKWii Globe - Live Buttons r5 v{version}.csm', profile
    check = json.loads((build_dir / 'dolphin-mmu.json').read_text())
    assert check['pass'] and check['tested_csm_sha256'] == sha, (profile, 'Dolphin check missing or stale')
    ini = (build_dir / 'MKWii Globe - ADD TO hacks_hash.ini.txt').read_bytes()
    hack, = load_hacks(ini)
    assert hack.min == hack.max == version and hack.desc == f'MKWii Globe Live Buttons r5 v{version}', hack.desc
    static = R / 'build' / profile / f'MKWii Globe - STATIC v{version}.csm'
    wii = console == 'Wii'
    guide = GUIDE.format(console=console, menu=menu, version=version, csm=report['csm'], hack=hack.desc,
                         static=static.name, sha=sha,
                         wii_block='\n- message board: a live ? Block on the Create Message button' if wii else '',
                         wii_save=' (also on the Save Data page)' if wii else '',
                         font=' with the MARIO font' if region in ('EUR', 'USA') else ' (system font kept for Japanese/Korean)')
    files = {f'themes/{report["csm"]}': csm, f'themes/{static.name}': static.read_bytes(),
             'MKWii Globe - ADD TO hacks_hash.ini.txt': ini, 'README.txt': guide.replace('\n', NL).encode()}
    files['SHA256SUMS.txt'] = ''.join(hashlib.sha256(v).hexdigest() + '  ' + k + NL for k, v in sorted(files.items())).encode()
    dest = OUT / f'MKWii Globe - Live Buttons r5.2 - {console} {region} v{version}.zip'
    tmp = dest.with_suffix('.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for k, v in sorted(files.items()):
            z.writestr(k, v)
    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None and all(z.read(k) == v for k, v in files.items())
    tmp.replace(dest)
    summary.append((profile, dest.name, dest.stat().st_size, check['board_heap']['free_bytes']))

# All seven sections together: each one only patches its own menu version.
hacks = load_hacks(b''.join((D / f'r4-v{v}' / 'MKWii Globe - ADD TO hacks_hash.ini.txt').read_bytes() for v, *_ in PROFILES.values()))
assert len(hacks) == len(PROFILES)
for version, *_ in PROFILES.values():
    assert apply(hacks, bytearray(), version, {h.desc for h in hacks if h.min != version}) == ([], [])
for row in summary:
    print(*row)

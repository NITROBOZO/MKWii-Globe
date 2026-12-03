'''MKW look r4: package installable themes, matching Priiloader sections and test evidence (separate from r3).'''
import hashlib
import json
from pathlib import Path
import sys
import zipfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from menu_exec import PROFILES
from sim_priiloader import apply, load_hacks
import build_profile as B
from menu_exec import title_files
from brfnt import Font

NAME = 'MKWii Globe - MKW Look r4 - Wii and vWii 4.3'
OUT = ROOT/'dist'
GUIDE = """MKWii Globe - MKW Look r4
Wii and vWii 4.3 | 16:9

A separate version of MKWii Globe that recreates Mario Kart Wii's own globe scene
live on the GPU, using the game's assets and materials: the animated galaxy dome
(scrolling nebula, stars, cyan glow), the Earth with relief lighting, rim shading and
ocean shine, and the blue atmosphere halo. Same Wi-Fi menu music stream as r3.
It does not replace r3: both can stay in hacks_hash.ini, but only ONE may be enabled.

Use the files for your exact console, region, and System Menu version.
See COMPATIBILITY.md for the test results.

Before installing
Copy the matching CSMs to SD:/themes/. Back up SD:/apps/priiloader/hacks_hash.ini,
then append the supplied hack section for your version. Preserve unrelated entries
and keep the patch lines intact. If you already have this exact section, replace
that section only.

Install
1. Open the Homebrew Channel and launch CSM Installer.
2. Install the matching MKW Look r4 CSM. Decline the optional 43DB patch.
3. Go straight to Priiloader before booting the System Menu. Open System Menu
   Hacks, disable any other MKWii Globe entry (for example r3), enable the matching
   MKWii Globe MKW Look r4 TEST entry, and save the settings.
   Then launch the System Menu from Priiloader.

Switching between r3 and r4
Install the other version's CSM, then in Priiloader disable the old entry, enable
the new one and save. A mismatched pair is harmless (the board shows a still image).

Removing the theme
Install the matching STATIC CSM while the r4 hack is still enabled. Then open
Priiloader, disable the r4 hack, and save settings.

Older menus and 4:3 are outside this release's support scope.
"""
DISPLAY = {'JPN':'4.3J','USA':'4.3U','EUR':'4.3E','KOR':'4.3K'}
files = {'README.txt':GUIDE.encode()}
compat = ['| Console | Region | Menu | Internal version | Priiloader | Dolphin | Real hardware |',
          '|---|---|---|---:|---|---|---|']
validation = {}
sections = []
stream = (ROOT/'experiments/streaming/wifi-full-no-fade-loop.brstm').read_bytes()
stream_report = json.loads((ROOT/'experiments/streaming/no-fade-loop-validation.json').read_text())
assert stream_report['all_blocks_decode_exact']
assert stream_report['stream_sha256']==hashlib.sha256(stream).hexdigest()

def font_audit(profile, csm):
    original = B.files(title_files(profile)[1].read_bytes())
    changed = B.files(csm)
    localized = [name for name in original if name.startswith(('message/','html/','FINAL/'))
                 or (name.startswith('layout/') and not name.startswith('layout/common/'))]
    for name in localized:
        assert original[name]==changed[name],name
    font_name = B.FONT_KR if B.FONT_KR in original else B.FONT
    stock = B.files(B.unpack(original[font_name]))
    themed = B.files(B.unpack(changed[font_name]))
    assert stock.keys()==themed.keys()
    supported = Font(stock[B.DB48])
    result = Font(themed[B.DB48])
    assert supported.cmap==result.cmap
    for name in stock.keys()-{B.DB48}:
        assert stock[name]==themed[name],name
    preserved = 0
    styled_latin = []
    for code,glyph in supported.cmap.items():
        if code>=0x300:
            assert supported.glyph_bitmap(glyph)==result.glyph_bitmap(glyph),hex(code)
            assert supported.widths[glyph]==result.widths[glyph],hex(code)
            preserved+=1
        elif code>=128 and (supported.widths[glyph]!=result.widths[glyph] or
                            supported.glyph_bitmap(glyph)!=result.glyph_bitmap(glyph)):
            styled_latin.append(f'U+{code:04X}')
    return {'archive':font_name,'mapping_entries':len(result.cmap),
            'unchanged_localized_members':len(localized),'preserved_non_latin_glyphs':preserved,'restyled_extended_latin':styled_latin}

for profile, (_,version,region,console) in PROFILES.items():
    path = HERE/'build'/profile
    report = json.loads((path/'build.json').read_text())
    assert report['profile']==profile and report['version']==version and report['priiloader_simulation']
    csm = (path/report['csm']).read_bytes()
    assert hashlib.sha256(csm).hexdigest()==report['csm_sha256']
    assert B.files(csm)['mkwii_globe.brstm']==stream
    report['font_audit'] = font_audit(profile,csm)
    ini = (path/'MKWii Globe - ADD TO hacks_hash.ini.txt').read_bytes()
    sections.append(ini)
    hack, = load_hacks(ini)
    assert hack.min==hack.max==version and len(hack.patches)==12
    static = ROOT/'build'/profile/f'MKWii Globe - STATIC v{version}.csm'
    files[f'{profile}/themes/{report["csm"]}'] = csm
    files[f'{profile}/themes/{static.name}'] = static.read_bytes()
    files[f'{profile}/MKWii Globe - ADD TO hacks_hash.ini.txt'] = ini
    smoke_path = path/'dolphin-smoke.json'
    smoke = json.loads(smoke_path.read_text()) if smoke_path.exists() else {}
    assert smoke.get('pass'), f'Missing successful current startup check for {profile}'
    dolphin = 'Startup, playback and heap check passed' if smoke.get('pass') else 'Runtime confirmation pending'
    loop_path = path/'dolphin-loop.json'
    loop = json.loads(loop_path.read_text()) if loop_path.exists() else {}
    if loop.get('pass'):
        dolphin = f'Startup, {loop["loops"]} music loops and heap check passed'
    elif loop:
        dolphin += '. Extended loop check did not pass'
    hardware = 'Pending'
    assert smoke.get('reload', {}).get('reinit') and smoke['wallpaper_after_reload']['best_psnr'] > 28
    dolphin += f'; GPU scene matches the model ({smoke["wallpaper"]["best_psnr"]} dB), also after a simulated board reload'
    if profile=='vwii-610-eur':
        hardware = 'Confirmed by the owner (globe, music, return from Wii Settings, Retro Rewind)'
    report['hardware_status'] = hardware
    validation[profile] = {'build':report,'dolphin_smoke':smoke,'dolphin_loop':loop}
    compat.append(f'| {console} | {region} | {DISPLAY[region]} | {version} | 11 hooks and payload passed | {dolphin} | {hardware} |')

hacks = load_hacks(b''.join(sections))
assert len(hacks)==len(PROFILES)
for profile, (_,version,_,_) in PROFILES.items():
    foreign = {hack.desc for hack in hacks if hack.min!=version}
    assert apply(hacks,bytearray(),version,foreign)==([],[])
nl=chr(10)
files['COMPATIBILITY.md'] = (nl.join(compat)+nl*2+
    'Regional Dolphin checks cover the channel grid, active GPU rendering, stereo NAND reads and APP heap totals. '
    'Localized date display, page and board transitions, banner previews, channel launch and return, and the Wii button still need per-profile interactive testing. '
    'r4 renders the Mario Kart Wii scene on the GPU (galaxy, earth, halo); board memory is identical to r3. Real hardware: confirmed on vWii Europe v610; the other menus are tested in Dolphin only.'+nl*2+
    'Earlier revisions, including Wii System Menu 4.2 and older and vWii revisions below the three listed version numbers, have no r4 build here. '
    'Korean 4.3K is an original Wii profile. Wii mini, modified menus and 4:3 are outside the scope of this release.'+nl).encode()
files['VALIDATION.json'] = json.dumps({'profiles':validation,'audio_validation':{key:stream_report[key] for key in ('stream_sha256','all_blocks_decode_exact','fresh_seek_checks','lead_in_trim_samples','lead_in_trim_seconds','loop_start_sample','loop_end_sample')}},indent=2).encode()
files['SHA256SUMS.txt'] = ''.join(hashlib.sha256(data).hexdigest()+'  '+name+nl for name,data in sorted(files.items())).encode()
zip_path = OUT/(NAME+'.zip')
temp = zip_path.with_suffix('.tmp')
with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
    for name,data in sorted(files.items()):
        assert Path(name).suffix in {'.csm','.txt','.md','.json'}
        z.writestr(name,data)
with zipfile.ZipFile(temp) as z:
    assert z.testzip() is None
    for name,data in files.items():
        assert hashlib.sha256(z.read(name)).digest()==hashlib.sha256(data).digest()
temp.replace(zip_path)
print(zip_path)
print(len(files),'validated entries,',zip_path.stat().st_size,'bytes')


# Emit the same validated contents as one standalone ZIP per regional profile.
for profile, (_, version, region, console) in PROFILES.items():
    prefix = profile + '/'
    regional = {name[len(prefix):]: data for name, data in files.items() if name.startswith(prefix)}
    guide = GUIDE.replace('Wii and vWii 4.3 | 16:9', f'{console} {region} v{version} | 16:9')
    guide = guide.replace('Install the matching MKW Look r4 CSM.', f'Install MKWii Globe - MKW Look r4 v{version} TEST.csm.')
    guide = guide.replace('the matching MKWii Globe MKW Look r4 TEST entry', f'MKWii Globe MKW Look r4 v{version} TEST')
    regional['README.txt'] = guide.encode()
    regional['COMPATIBILITY.md'] = (nl.join(compat[:2] + [row for row in compat[2:] if f'| {version} |' in row]) + nl + nl + files['COMPATIBILITY.md'].decode().split(nl+nl, 1)[1]).encode()
    regional['VALIDATION.json'] = json.dumps({'profiles': {profile: validation[profile]}, 'audio_validation': json.loads(files['VALIDATION.json'])['audio_validation']}, indent=2).encode()
    regional['SHA256SUMS.txt'] = ''.join(hashlib.sha256(data).hexdigest()+'  '+name+nl for name,data in sorted(regional.items())).encode()
    destination = OUT / f'MKWii Globe - MKW Look r4 - {console} {region} v{version}.zip'
    temp = destination.with_suffix('.tmp')
    with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
        for name, data in sorted(regional.items()):
            archive.writestr(name, data)
    with zipfile.ZipFile(temp) as archive:
        assert archive.testzip() is None
        for name, data in regional.items():
            assert archive.read(name) == data
    temp.replace(destination)
    print(destination)

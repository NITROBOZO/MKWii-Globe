"""Prepare an isolated Dolphin user folder for one profile and launch the menu.

Everything is written under F:\\claude\\mkwii-globe\\dolphin\\<profile>. The base
NAND is a copy of the earlier v610 Dolphin test profile (the user's channels).
The System Menu title is replaced with the profile's NUS original, then:
  boot : 'harness' (EMULATOR-ONLY boot.app with self-applied hooks) or 'original'
  csm  : 'animated' | 'static' | 'original'

usage: python -I dolphin_setup.py <profile> <boot> <csm> [--launch]
"""
import os
import sys, json, shutil, hashlib, subprocess, struct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from menu_exec import PROFILES, title_files

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(os.environ.get('MKWII_DOLPHIN_SEED', str(ROOT/'private-inputs/dolphin')))
DOLPHIN = Path(os.environ.get('MKWII_DOLPHIN_EXE', 'Dolphin.exe'))
REGION = {'JPN': ('JPN', 'NTSC', 'JP'), 'USA': ('USA', 'NTSC', 'US'), 'EUR': ('EUR', 'PAL', 'EU'), 'KOR': ('KOR', 'NTSC', 'KR')}


def crypt_setting(data):
    k = 0x73B5DBFA; out = bytearray()
    for b in data:
        out.append(b ^ (k & 0xFF)); k = ((k << 1) | (k >> 31)) & 0xFFFFFFFF
    return bytes(out)


def setting_txt(old, region):
    text = crypt_setting(old).split(b'\0')[0].decode('latin-1')
    fields = dict(l.split('=', 1) for l in text.strip().split('\n') if '=' in l)
    area, video, game = REGION[region]
    fields.update({'AREA': area, 'MODEL': f'RVL-001({area})', 'VIDEO': video, 'GAME': game})
    order = ['AREA', 'MODEL', 'DVD', 'MPCH', 'CODE', 'SERNO', 'VIDEO', 'GAME']
    body = ''.join(f'{k}={fields[k]}\n' for k in order if k in fields).encode()
    return crypt_setting(body.ljust(256, b'\0'))


def setup(profile, boot_kind, csm_kind, suffix=''):
    user = ROOT / 'dolphin' / (profile + suffix)
    if not (user / 'Wii').exists():
        user.mkdir(parents=True, exist_ok=True)
        shutil.copytree(BASE / 'Config', user / 'Config')
        shutil.copytree(BASE / 'Wii', user / 'Wii')
    wii = user / 'Wii'
    boot_path, csm_path, info = title_files(profile)
    d = boot_path.parent
    tmd = (d / 'tmd.bin').read_bytes()
    count = struct.unpack_from('>H', tmd, 0x1DE)[0]
    content = wii / 'title/00000001/00000002/content'
    for f in content.glob('*.app'):
        f.unlink()
    (content / 'title.tmd').write_bytes(tmd[:0x1E4 + 36 * count])
    (wii / 'ticket/00000001/00000002.tik').write_bytes((d / 'cetk.bin').read_bytes()[:676])
    cmap_path = wii / 'shared1/content.map'
    cmap = bytearray(cmap_path.read_bytes())
    known = {bytes(cmap[i + 8:i + 28]) for i in range(0, len(cmap), 28)}
    build = ROOT / 'build' / profile
    choice = {}
    for c in info['contents']:
        data = (d / f"{c['id']:08x}.app").read_bytes()
        if c['type'] & 0x8000:
            h = hashlib.sha1(data).digest()
            if h not in known:
                name = f'{len(cmap) // 28:08x}'
                (wii / 'shared1' / f'{name}.app').write_bytes(data)
                cmap += name.encode() + h; known.add(h)
            continue
        if c['index'] == info['boot_index'] and boot_kind == 'harness':
            data = (build / 'EMULATOR-ONLY-boot.app').read_bytes(); choice['boot'] = 'harness'
        elif c['index'] == info['boot_index']:
            choice['boot'] = 'original'
        elif c['id'] == int(csm_path.stem, 16) and csm_kind != 'original':
            name = f'MKWii Globe - 512x384 30fps v{info["version"]}.csm' if csm_kind == 'animated' else f'MKWii Globe - STATIC v{info["version"]}.csm'
            data = (build / name).read_bytes(); choice['csm'] = name
        (content / f"{c['id']:08x}.app").write_bytes(data)
    cmap_path.write_bytes(bytes(cmap))
    setting = wii / 'title/00000001/00000002/data/setting.txt'
    setting.write_bytes(setting_txt(setting.read_bytes(), PROFILES[profile][2]))
    # 16:9 baseline: keep the copied SYSCONF; disable analytics prompts.
    state = {'profile': profile, 'boot': boot_kind, 'csm': csm_kind, 'installed': choice, 'user': str(user)}
    (user / 'session.json').write_text(json.dumps(state, indent=1))
    return user, state


def launch(user):
    flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen([str(DOLPHIN), '-u', str(user), '-n', '0000000100000002'],
                         creationflags=flags, close_fds=True)
    return p.pid


if __name__ == '__main__':
    profile, boot_kind, csm_kind = sys.argv[1:4]
    suffix = sys.argv[sys.argv.index('--suffix') + 1] if '--suffix' in sys.argv else ''
    user, state = setup(profile, boot_kind, csm_kind, suffix)
    if '--launch' in sys.argv:
        state['pid'] = launch(user)
        (user / 'session.json').write_text(json.dumps(state, indent=1))
    print(json.dumps(state))

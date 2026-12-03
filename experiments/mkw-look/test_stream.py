'''Automated Dolphin boot and stream smoke test using only isolated profiles.'''
import configparser
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'experiments/gpu-menu')]
import build_profile as B
import dolphin_setup as DS
import sim_priiloader as S
from gpu_check import gstats
from menu_exec import PROFILES, title_files, decrypt_body, reencrypt
from ppcmatch import Image, resolve_global
from runtime_check import Mem, exp_heap


def prepare(profile, report, loop):
    user, _ = DS.setup(profile, 'original', 'original', suffix='-mkwlook-r4-loop' if loop else '-mkwlook-r4-smoke')
    boot, resource, _ = title_files(profile)
    content = user/'Wii/title/00000001/00000002/content'
    build = HERE/'build'/profile
    csm = (build/report['csm']).read_bytes()
    assert hashlib.sha256(csm).hexdigest() == report['csm_sha256']
    harness = (build/'EMULATOR-ONLY-boot.app').read_bytes()
    vwii = report['console'] == 'vWii'
    file_base = 0x600 if vwii else 0
    body = bytearray(decrypt_body(harness) if vwii else harness)
    # This stock Priiloader option advances the health screen in batch tests.
    health = bytes.fromhex('41810010881d007d')
    at = body.find(health)
    if at >= 0 and body.find(health, at+1) < 0:
        body[at:at+4] = bytes.fromhex('48000034')
    if vwii:
        at = S.vwii_builtin(B.priiloader_buffer(B.load_profile(profile)), report['version'])['active_content']-file_base
        assert body[at:at+4] == bytes.fromhex('38600001')
        body[at:at+4] = bytes.fromhex('38600009')
        tmd_file = content/'title.tmd'
        tmd = bytearray(tmd_file.read_bytes())
        count, = struct.unpack_from('>H',tmd,0x1de)
        assert all(struct.unpack_from('>H',tmd,0x1e8+36*i)[0] != 9 for i in range(count))
        struct.pack_into('>H',tmd,0x1de,count+1)
        tmd += struct.pack('>IHHQ20s',0x01000022,9,1,len(csm),hashlib.sha1(csm).digest())
        tmd_file.write_bytes(tmd)
        (content/'01000022.app').write_bytes(csm)
    else:
        (content/resource.name).write_bytes(csm)
    (content/boot.name).write_bytes(reencrypt(harness,bytes(body)) if vwii else body)
    for filename,section,key,value in [('Dolphin.ini','DSP','DumpAudio','False'),('GFX.ini','Hacks','EFBToTextureEnable','False'),('Dolphin.ini','Core','EmulationSpeed','3.0' if loop else '1.0')]:
        path = user/'Config'/filename
        config = configparser.RawConfigParser()
        config.optionxform = str
        config.read(path)
        if not config.has_section(section):
            config.add_section(section)
        config.set(section,key,value)
        with path.open('w') as stream:
            config.write(stream)
    return user


def simulate_reload(memory, pid, build, report):
    """Same-address reload (as after Wii Settings): put the archive's pristine asset bytes back."""
    import mmap
    gpu = json.loads((ROOT/'experiments/mkw-look/gpu'/report['profile']/'build.json').read_text())
    asset = (ROOT/'experiments/mkw-look/gpu'/report['profile']/'asset.bin').read_bytes()
    s0 = gstats(memory); base = s0['asset']
    w = mmap.mmap(-1, len(memory.m), tagname=f'dolphin-emu.{pid}')
    o = memory.off(base)
    assert bytes(memory.read(base + 786496, 8)) == asset[786496:786504]
    # body first, header (with the init mark) last: a real reload is complete before the next board draw
    w[o + 786496 + 64:o + len(asset)] = asset[786496 + 64:]
    w[o + 786496:o + 786496 + 64] = asset[786496:786496 + 64]
    w.close()
    time.sleep(2)
    mark = bytes(memory.read(base + 786496 + 36, 4))
    s1 = gstats(memory)
    return {'asset': hex(base), 'reinit': mark == b'INIT' and s1['errors'] == 0, 'renders_after': s1['renders'] - s0['renders']}


def capture(memory, build, samples=3, prefix=''):
    """Read the live wallpaper from emulated RAM and compare it with the numpy model at the same time."""
    sys.path.insert(0, str(ROOT/'experiments/mkw-globe'))
    import numpy as np
    from PIL import Image as PI
    import look as L
    from gpu_check import decode_rgba8
    out = []
    for k in range(40):
        a = gstats(memory); turns_at = memory.m.find(b'GLOG', 0x2000, 0x3000) + 60
        raw = bytes(memory.read(a['asset'] + 64, 512 * 384 * 4)); b = gstats(memory)
        if a['renders'] != b['renders']:
            continue
        turns = struct.unpack_from('>I', memory.m, turns_at)[0]
        img = decode_rgba8(raw, 512, 384).astype(np.float64) / 255
        p = a['phase'] / 65536; ref = L.simulate(p, (turns + p) / 50)
        psnr = float(10 * np.log10(1 / max(((img - ref) ** 2).mean(), 1e-12)))
        out.append({'phase': a['phase'], 'turns': turns, 'psnr': round(psnr, 2)})
        PI.fromarray((img * 255).round().astype(np.uint8)).save(build / f'{prefix}wallpaper-{len(out)}.png')
        PI.fromarray((np.clip(ref, 0, 1) * 255).round().astype(np.uint8)).save(build / f'model-{len(out)}.png')
        if len(out) >= samples:
            break
        time.sleep(1.3)
    return {'samples': out, 'best_psnr': max([o['psnr'] for o in out] or [0])}


def run(profile, loop):
    build = HERE/'build'/profile
    report = json.loads((build/'build.json').read_text())
    reference = Image('vwii-610-eur')
    target = Image(profile)
    player_list, _ = resolve_global(reference,0x8110854c,target)
    user = prepare(profile,report,loop)
    proc = subprocess.Popen([str(DS.DOLPHIN),'-b','-u',str(user),'-n','0000000100000002'],
                            creationflags=subprocess.CREATE_NO_WINDOW)
    result = {'profile':profile,'pid':proc.pid,'pass':False}
    try:
        memory = Mem(proc.pid)
        cfg_address = None
        deadline = time.monotonic()+(240 if loop else 65)
        while time.monotonic() < deadline:
            stats = gstats(memory)
            if stats and stats['asset'] and cfg_address is None:
                marker = struct.pack('>IIII',0x474c4253,3,report['module_bytes'],128+report['module_symbols']['stream_open'])
                offset = memory.m.find(marker,0x2040000)
                if offset >= 0:
                    cfg_address = 0x90000000+offset-0x2040000
            if cfg_address and memory.u32(player_list)==1:
                cfg = struct.unpack('>32I',memory.read(cfg_address,128))
                player = memory.u32(player_list+4)-8
                loops = memory.u32(player+0x54)
                if cfg[21]>=20 and memory.u32(player+0x80)>=12 and (not loop or loops>=2):
                    fields = exp_heap(memory,memory.u32(0x81089030))
                    result.update(loops=loops,reads=cfg[21],read_errors=cfg[22],content_index=cfg[24],
                                  failed_opens=cfg[25],descriptor_opens=cfg[27],seeks=cfg[30],
                                  disk_error=memory.read(player+0x4c,1)[0],channels=memory.u32(player+0x4a0),
                                  render_count=stats['renders'],gpu_errors=stats['errors'],
                                  free_app_bytes=fields['free_bytes'],child_heaps=fields['child_heaps'])
                    result['pass'] = (cfg[22]==cfg[25]==result['disk_error']==stats['errors']==0 and
                                      cfg[24]==(9 if report['console']=='vWii' else 1) and cfg[27]==1 and
                                      result['channels']==2 and fields['child_heaps']>=61 and fields['free_bytes']>0)
                    break
            if proc.poll() is not None:
                result['error']=f'Dolphin exited with code {proc.returncode}'
                break
            time.sleep(.5)
        if result['pass']:
            result['wallpaper'] = capture(memory, build)
            result['reload'] = simulate_reload(memory, proc.pid, build, report)
            result['wallpaper_after_reload'] = capture(memory, build, prefix='reload-')
            result['pass'] = (result['wallpaper']['best_psnr'] > 28 and result['reload']['reinit'] and
                              result['wallpaper_after_reload']['best_psnr'] > 28)
        if not result['pass'] and 'reads' not in result:
            result.update(gpu=gstats(memory),found_module=bool(cfg_address),player_count=memory.u32(player_list))
    finally:
        # This process is an automated batch boot created by this command.
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        (build/('dolphin-loop.json' if loop else 'dolphin-smoke.json')).write_text(json.dumps(result,indent=2))
        print(json.dumps(result),flush=True)
    return result['pass']


if __name__ == '__main__':
    from concurrent.futures import ThreadPoolExecutor
    loop = '--loop' in sys.argv
    profiles = [argument for argument in sys.argv[1:] if argument != '--loop']
    passed = True
    with ThreadPoolExecutor(max_workers=2 if loop else 1) as pool:
        futures = {pool.submit(run,profile,loop):profile for profile in profiles or PROFILES}
        for future,profile in futures.items():
            try:
                passed = future.result() and passed
            except Exception as exc:
                passed = False
                print(f'{profile}: {type(exc).__name__}: {exc}',flush=True)
    raise SystemExit(0 if passed else 1)

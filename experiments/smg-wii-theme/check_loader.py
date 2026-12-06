'''Automated Dolphin boot and stream smoke test using only isolated profiles.'''
import configparser
import os
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'experiments/gpu-menu')]
import build_profile as B
import dolphin_setup as DS
DS.ROOT = Path(tempfile.gettempdir()) / 'mkwii-globe-dynamicxy-validation'
if os.environ.get('MKWII_DOLPHIN_BASE'):
    DS.BASE=Path(os.environ['MKWII_DOLPHIN_BASE'])
import sim_priiloader as S
from gpu_check import gstats
from menu_exec import PROFILES, title_files, decrypt_body, reencrypt
from ppcmatch import Image, resolve_global
from runtime_check import Mem, exp_heap
PROFILE = sys.argv[sys.argv.index('--profile') + 1] if '--profile' in sys.argv else ('wii-514-eur' if '--wii' in sys.argv else 'vwii-610-eur')
TAG = '-v' + PROFILE.split('-')[1]


def prepare(profile, report, loop):
    # Each run copies a ~345 MB Dolphin profile into Temp: drop this project's earlier ones first
    # (one still open in Dolphin is locked by Windows and simply stays).
    import shutil
    # Never delete the folder of a Dolphin that is still running: only some of its files are locked, so a partial
    # delete leaves that instance with missing NAND files ("system files are corrupted").
    try:
        busy=subprocess.run(['powershell','-NoProfile','-Command',"Get-CimInstance Win32_Process -Filter \"Name='Dolphin.exe'\" | ForEach-Object CommandLine"],capture_output=True,text=True,timeout=60).stdout.lower()
    except Exception:
        busy=None
    for old in (DS.ROOT/'dolphin').glob('*-buttons-loader-'+HERE.name+'-*'):
        if busy is None or old.name.lower() in busy: continue
        shutil.rmtree(old, ignore_errors=True)
    user, _ = DS.setup(profile, 'original', 'original', suffix='-buttons-loader-'+HERE.name+'-'+sys.argv[1]+'-'+str(time.time_ns()))
    boot, resource, _ = title_files(profile)
    content = user/'Wii/title/00000001/00000002/content'
    build = HERE/(sys.argv[1]+TAG)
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


def run(profile, loop):
    build = HERE/(sys.argv[1]+TAG)
    report = json.loads((build/'build.json').read_text())
    reference = Image('vwii-610-eur')
    target = Image(profile)
    player_list, _ = resolve_global(reference,0x8110854c,target)
    user = prepare(profile,report,loop)
    # Batch-only input isolation. Interactive launch.py keeps the normal controls.
    input_path=user/'Config/WiimoteNew.ini'
    config=configparser.RawConfigParser();config.optionxform=str;config.read(input_path)
    for section in config.sections():
        for key in list(config[section]):
            if key.startswith(('Buttons/','D-Pad/','Shake/','IR/')):
                config.set(section,key,'')
    with input_path.open('w') as stream:config.write(stream)
    # A user playing another app can press Escape while a batch boot briefly
    # gains focus. Isolate emulator hotkeys as well as emulated Wii controls.
    hotkeys=user/'Config/Hotkeys.ini'
    config=configparser.RawConfigParser();config.optionxform=str;config.read(hotkeys)
    if not config.has_section('Hotkeys'):config.add_section('Hotkeys')
    for key in list(config['Hotkeys']):
        if '/' in key:config.set('Hotkeys',key,'')
    for key in ('General/Stop','General/Exit','General/Toggle Pause'):
        config.set('Hotkeys',key,'')
    with hotkeys.open('w') as stream:config.write(stream)
    if '--strict-gx' in sys.argv:
        gfx=user/'Config/GFX.ini'
        config=configparser.RawConfigParser();config.optionxform=str;config.read(gfx)
        if not config.has_section('Hacks'):config.add_section('Hacks')
        config.set('Hacks','EFBEmulateFormatChanges','True')
        with gfx.open('w') as stream:config.write(stream)
    if '--mmu' in sys.argv:
        core=user/'Config/Dolphin.ini'
        config=configparser.RawConfigParser();config.optionxform=str;config.read(core)
        if not config.has_section('Core'):config.add_section('Core')
        config.set('Core','MMU','True')
        with core.open('w') as stream:config.write(stream)
        verify=configparser.RawConfigParser();verify.read(core)
        assert verify.getboolean('Core','MMU')
    core=user/'Config/Dolphin.ini'
    config=configparser.RawConfigParser();config.optionxform=str;config.read(core)
    if os.environ.get('MKWII_DOLPHIN_CPU_CORE'):
        if not config.has_section('Core'):config.add_section('Core')
        config.set('Core','CPUCore',os.environ['MKWII_DOLPHIN_CPU_CORE'])
        with core.open('w') as stream:config.write(stream)
    if os.environ.get('MKWII_DOLPHIN_AUDIO_BACKEND'):
        if not config.has_section('DSP'):config.add_section('DSP')
        config.set('DSP','Backend',os.environ['MKWII_DOLPHIN_AUDIO_BACKEND'])
        with core.open('w') as stream:config.write(stream)
    cpu_core=config.getint('Core','CPUCore',fallback=1)
    proc = subprocess.Popen([str(DS.DOLPHIN),'-b','-u',str(user),'-n','0000000100000002'],
                            creationflags=subprocess.CREATE_NO_WINDOW)
    result = {'profile':profile,'pid':proc.pid,'pass':False,'mmu':('--mmu' in sys.argv),'cpu_core':cpu_core,'audio_backend_requested':config.get('DSP','Backend',fallback='default'),'strict_gx':('--strict-gx' in sys.argv),'user':str(user),'tested_csm_sha256':report['csm_sha256']}
    try:
        memory = Mem(proc.pid)
        cfg_address = None
        deadline = time.monotonic()+float(os.environ.get('MKWII_TEST_TIMEOUT',240 if loop else 65))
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
                    import numpy as np
                    from PIL import Image as Picture
                    asset=stats['asset']
                    module=asset+memory.u32(asset+786496+40)
                    buttons=asset+memory.u32(module+36)
                    bh=struct.unpack('>32I',memory.read(buttons,128))
                    result['buttons']={'address':hex(buttons),'patches':bh[12],'renders':bh[13],'scene':hex(bh[14]),'objects':bh[15],'heap_start':hex(bh[17]),'heap_end':hex(bh[18]),'script_errors':bh[21],'state_restore_errors':bh[19]}
                    frame_head=memory.u32(stats['heap']+0x10)
                    assert memory.read(frame_head,4)==b'FRMH'
                    result['board_heap']={'free_bytes':memory.u32(frame_head+0x40)-memory.u32(frame_head+0x3c)}
                    result['pass']=result['pass'] and result['board_heap']['free_bytes']>0
                    # The resource heap is created 0x200000 smaller and the scene pools hold 2+2+6 units (resource_heap patch) so the app heap can hold
                    # the theme and still fit big channel banners (Retro Rewind's 2.19 MB sound, held twice).
                    rh=exp_heap(memory,memory.u32(0x81089014))
                    result['resource_heap']={'size':rh['size'],'free_bytes':rh['free_bytes'],'largest_free':rh['largest_free']}
                    ah=exp_heap(memory,memory.u32(0x81089030))
                    result['app_heap']={k:ah[k] for k in ('size','free_bytes','largest_free')}
                    nb=exp_heap(memory,memory.u32(0x81089020))
                    result['nand_banner_heap']={'size':nb['size'],'free_bytes':nb['free_bytes']}
                    result['pass']=result['pass'] and rh['free_bytes']>=0x40000 and nb['free_bytes']>=0x30000
                    extra=buttons+bh[28]
                    images=[bh[9],bh[10]]+[memory.u32(extra+i*12) for i in range(4)]
                    names=('grand-star','galaxy-luma','cyan-luma','comet-medal','blue-chip','orange-chip')
                    first=[]
                    for index,(offset,name) in enumerate(zip(images,names)):
                        raw=memory.read(buttons+offset,96*96*4);first.append(hashlib.sha256(raw).hexdigest())
                        tiled=np.frombuffer(raw,np.uint8).reshape(24,24,2,16,2)
                        ar,gb=tiled[:,:,0],tiled[:,:,1]
                        rgba=np.stack([ar[...,1],gb[...,0],gb[...,1],ar[...,0]],-1).reshape(24,24,4,4,4).transpose(0,2,1,3,4).reshape(96,96,4)
                        Picture.fromarray(rgba).save(build/(name+'-live.png'))
                        pixels=int(np.sum(rgba[...,3]>128))
                        result['buttons'][name+'_opaque_pixels']=pixels
                        if bh[30]&(1<<index):result['pass']=result['pass'] and 50<pixels<8000
                    time.sleep(.8)
                    changed=[first[i]!=hashlib.sha256(memory.read(buttons+off,96*96*4)).hexdigest() for i,off in enumerate(images)]
                    later=struct.unpack('>32I',memory.read(buttons,128))
                    result['buttons']['animated_images']=changed
                    result['buttons']['render_delta_800ms']=later[13]-bh[13]
                    result['pass']=result['pass'] and all(changed[i] for i in range(6) if bh[30]&(1<<i))
                    result['pass']=result['pass'] and later[13]>bh[13] and bh[13]>0 and bh[15]>0 and later[21]==0 and later[19]==0

                    if '--poses' in sys.argv:
                        # Write only the RAM-only debug controls in our own batch Dolphin.
                        import mmap
                        writer=mmap.mmap(-1,96<<20,tagname=f'dolphin-emu.{proc.pid}',access=mmap.ACCESS_WRITE)
                        pose_frames=[]
                        writer[memory.off(buttons+98*4):memory.off(buttons+98*4)+4]=struct.pack('>I',63)
                        for phase in range(0,65536,8192):
                            writer[memory.off(buttons+96*4):memory.off(buttons+96*4)+4]=struct.pack('>I',0x80000000|phase)
                            deadline_pose=time.monotonic()+3
                            while memory.u32(buttons+25*4)!=phase and time.monotonic()<deadline_pose:time.sleep(.02)
                            time.sleep(.1)
                            assert memory.u32(buttons+25*4)==phase,'Pose override not reached'
                            canvas=Picture.new('RGBA',(96*6,96),(20,56,80,255))
                            for i,(off,name) in enumerate(zip(images,names)):
                                raw=memory.read(buttons+off,96*96*4)
                                tiled=np.frombuffer(raw,np.uint8).reshape(24,24,2,16,2)
                                ar,gb=tiled[:,:,0],tiled[:,:,1]
                                rgba=np.stack([ar[...,1],gb[...,0],gb[...,1],ar[...,0]],-1).reshape(24,24,4,4,4).transpose(0,2,1,3,4).reshape(96,96,4)
                                frame=Picture.fromarray(rgba)
                                frame.save(build/(name+f'-phase-{phase:05}.png'))
                                canvas.alpha_composite(frame,(i*96,0))
                            canvas.convert('RGB').save(build/f'pose-{phase:05}.png')
                            pose_frames.append(canvas.convert('RGB'))
                        writer[memory.off(buttons+96*4):memory.off(buttons+96*4)+4]=bytes(4)
                        writer[memory.off(buttons+98*4):memory.off(buttons+98*4)+4]=bytes(4)
                        writer.close()
                        pose_frames[0].save(build/'rotation-poses.gif',save_all=True,append_images=pose_frames[1:],duration=250,loop=0)
                        result['pose_phases']=list(range(0,65536,8192))
                        result['pass']=result['pass'] and memory.u32(buttons+21*4)==0 and memory.u32(buttons+19*4)==0



                    if report.get('date_outline'):
                        live=gstats(memory);asset=live['asset']
                        tpl_bytes=64+(393216 if memory.u32(asset+24)==4 else 786432)
                        module=asset+memory.u32(asset+tpl_bytes+40)
                        code=module+memory.u32(module+8)
                        symbols={}
                        for line in subprocess.check_output([B.DKP+'nm','-n',str(build/'draw.elf')],text=True).splitlines():
                            fields=line.split()
                            if len(fields)==3:symbols[fields[2]]=int(fields[0],16)
                        if report.get('random_boot_model'):
                            boot=struct.unpack('>4I',memory.read(code+symbols['pl_boot_diag'],16))
                            table=asset+memory.u32(asset+tpl_bytes+56)
                            slot=asset+memory.u32(table+8+4*boot[2])
                            name=memory.read(slot+40,24).split(b'\0')[0].decode('ascii')
                            result['random_boot_model']=dict(index=boot[0],ready=boot[1],slot=boot[2],name=name,ready_frame=boot[3])
                            result['pass']=result['pass'] and boot[1]==1 and boot[0]<99 and boot[3]==1 and memory.u32(slot)==0x504c4e54
                        values=struct.unpack('>4I',memory.read(code+symbols['date_outline_stats'],16))
                        result['date_outline']=dict(scopes=values[0],panes=values[1],draws=values[2],restore_errors=values[3])
                        result['pass']=result['pass'] and values[1]>0 and values[2]>0 and values[3]==0
                        if report.get('menu_title_outline'):
                            title=struct.unpack('>2I',memory.read(code+symbols['menu_title_outline_stats'],8))
                            result['menu_title_outline']=dict(panes=title[0],draws=title[1])
                            result['pass']=result['pass'] and title[0]>0 and title[1]>0

                    if '#define OBS_HIDE_EMPTY_FRAMES 1' in (build/'draw_module.c').read_text():
                        sys.path.insert(0,str(ROOT/'experiments/comet-observatory'))
                        from audit_frame_uv import audit
                        result['channel_frame_uv']=audit(memory,gstats(memory)['scene'])
                        result['pass']=result['pass'] and result['channel_frame_uv']['pass_']
                    break
            if proc.poll() is not None:
                result['error']=f'Dolphin exited with code {proc.returncode}'
                break
            time.sleep(.5)
        if not result['pass'] and 'reads' not in result:
            result.update(gpu=gstats(memory),found_module=bool(cfg_address),player_count=memory.u32(player_list))
    finally:
        # This process is an automated batch boot created by this command.
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        (build/('dolphin-mmu.json' if '--mmu' in sys.argv else ('dolphin-loop.json' if loop else 'dolphin-smoke.json'))).write_text(json.dumps(result,indent=2))
        print(json.dumps(result),flush=True)
    return result['pass']


if __name__ == '__main__':
    raise SystemExit(0 if run(PROFILE,False) else 1)

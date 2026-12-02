"""Local, bounded video-to-CSM pipeline. No NAND or network operations."""
from pathlib import Path
from dataclasses import dataclass
import hashlib, json, math, os, shutil, struct, subprocess, sys, tempfile, time
from u8 import u8_list, u8_rebuild
from ash import ash_decompress, ash_compress
from lytedit import Layout
from texenc import make_tpl

ROOT=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))
ASSETS=ROOT/'assets'
BANK_LIMIT=3456000
RESOLUTIONS={'Compact · 128 × 96':(128,96),'Medium · 192 × 144':(192,144),
             'Balanced · 256 × 192':(256,192),'High · 320 × 240':(320,240),
             'Original · 352 × 264':(352,264)}
TEMPLATE_HASH='00da79a63754dbcd2ff6e14aff2dd21f5b1c22d04adec468eb3a4c92ba8b8320'
HACK_NAME='Wii Menu Video Studio v610 v1'
CREATE_NO_WINDOW=0x08000000 if os.name=='nt' else 0
class ConversionError(Exception):pass
class Cancelled(ConversionError):pass
def require(condition,message):
    if not condition:raise ConversionError(message)
def sha(b):return hashlib.sha256(b).hexdigest()
def files(b):
    require(len(b)>=32 and b[:4]==b'\x55\xaa8-', 'Invalid U8 archive.')
    entries=u8_list(b)
    require(all(o is None or (0<=o<=len(b) and 0<=s<=len(b)-o) for _,o,s,_ in entries),'Truncated archive.')
    return {p:b[o:o+s] for p,o,s,_ in entries if o is not None}
def unpack(b):return ash_decompress(b) if b[:4]==b'ASH0' else b
def tool(name):
    p=ASSETS/(name+'.exe')
    found=str(p) if p.is_file() else shutil.which(name)
    require(found is not None,f'{name} was not found. Use the complete app package or add it to PATH.')
    return found
def checked(args):
    r=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=CREATE_NO_WINDOW)
    require(r.returncode==0,r.stderr.decode('utf-8','replace')[-2500:] or 'External tool failed.')
    return r.stdout
def probe(path):
    require(Path(path).is_file(),'Select an existing video file.')
    info=json.loads(checked([tool('ffprobe'),'-v','error','-select_streams','v:0','-show_entries','stream=width,height,duration,sample_aspect_ratio:format=duration','-of','json',str(path)]))
    require(bool(info.get('streams')),'This file has no video track.')
    s=info['streams'][0];duration=float(s.get('duration') or info.get('format',{}).get('duration') or 0)
    require(duration>0 and math.isfinite(duration),'Video duration is unavailable.')
    return {'width':int(s['width']),'height':int(s['height']),'duration':duration}
def max_frames(w,h):return min(1000,BANK_LIMIT//(w*h//2))

@dataclass
class Options:
    video: str
    output: str
    start: float=0
    duration: float=8
    fps: int=15
    width: int=256
    height: int=192
    fit: str='crop'
    aspect: str='16:9'
    volume: int=100
    sequence: str=''
    template: str=''

def settings(o):
    require((o.width,o.height) in RESOLUTIONS.values(),'Unsupported resolution.')
    require(o.fps in (10,15,20,24,30,60),'Unsupported frame rate.')
    require(o.fit in ('crop','fit') and o.aspect in ('16:9','4:3'),'Invalid fitting mode.')
    require(math.isfinite(o.start) and o.start>=0 and math.isfinite(o.duration) and o.duration>0,'Start time and duration must be valid positive values.')
    require(isinstance(o.volume,int) and 0<=o.volume<=100,'Volume must be between 0 and 100.')
    count=int(math.floor(o.duration*o.fps+1e-7))
    require(count>=1,'The selection must contain at least one frame.')
    require(count<=max_frames(o.width,o.height),f'Memory limit exceeded: maximum {max_frames(o.width,o.height)/o.fps:.2f} seconds with these settings.')
    return count

def video_filter(o):
    # Render in display coordinates before packing into a 4:3 texture. The menu
    # stretches that texture according to the console's selected aspect ratio.
    display_w=round(o.height*(16/9 if o.aspect=='16:9' else 4/3))
    mode='increase' if o.fit=='crop' else 'decrease'
    frame=f'crop={display_w}:{o.height}' if o.fit=='crop' else f'pad={display_w}:{o.height}:(ow-iw)/2:(oh-ih)/2:black'
    return f'fps={o.fps},scale=iw*sar:ih,setsar=1,scale={display_w}:{o.height}:force_original_aspect_ratio={mode},{frame},scale={o.width}:{o.height}:flags=lanczos,setsar=1'

def encode(o,count,folder,progress,cancel):
    bank=folder/'frames.cmpr'
    log_path=folder/'encoder.log'
    processes=[]
    try:
        with log_path.open('wb') as log, bank.open('wb') as dest:
            decoder=subprocess.Popen([tool('ffmpeg'),'-v','error','-nostdin','-ss',str(o.start),'-i',str(o.video),'-map','0:v:0','-an','-sn','-dn','-vf',video_filter(o),'-frames:v',str(count),'-pix_fmt','rgba','-f','rawvideo','pipe:1'],stdout=subprocess.PIPE,stderr=log,creationflags=CREATE_NO_WINDOW)
            processes.append(decoder)
            encoder=subprocess.Popen([tool('cmpr'),str(o.width),str(o.height),str(count)],stdin=decoder.stdout,stdout=dest,stderr=log,creationflags=CREATE_NO_WINDOW)
            processes.append(encoder);decoder.stdout.close()
            while encoder.poll() is None:
                if cancel.is_set():raise Cancelled('Conversion cancelled.')
                progress(5+60*min(1,bank.stat().st_size/(count*o.width*o.height/2)),'Encoding video frames…')
                time.sleep(.1)
            dr=decoder.wait()
            require(encoder.returncode==0 and dr==0,log_path.read_text(errors='replace')[-2000:] or 'The video is too short, or decoding failed.')
        frames=bank.read_bytes()
        require(len(frames)==count*o.width*o.height//2,'Incomplete frame count.')
        checked([tool('ffmpeg'),'-v','error','-nostdin','-ss',str(o.start),'-i',str(o.video),'-an','-vf',video_filter(o),'-frames:v','1','-y',str(folder/'preview.png')])
        return frames
    finally:
        for p in reversed(processes):
            if p.poll() is None:p.terminate()
        for p in processes:
            try:p.wait(timeout=5)
            except subprocess.TimeoutExpired:p.kill();p.wait()

def bgm(archive,volume,sequence):
    meta=json.loads((ASSETS/'bgm-v610.json').read_text())
    require(sha(archive)==meta['archive_sha256'],'The sound archive does not match the supported v610 template.')
    result=bytearray(archive)
    result[meta['volume_offset']]=round(archive[meta['volume_offset']]*volume/100)
    if sequence:
        seq=Path(sequence).read_bytes()
        require(len(seq)>=32 and seq[:8]==b'RSEQ\xfe\xff\x01\x00','Select a big-endian BRSEQ v1 sequence compatible with the menu instrument bank.')
        require(struct.unpack_from('>I',seq,8)[0]==len(seq),'Invalid BRSEQ file size.')
        offset,length=meta['slots'][0]
        require(len(seq)<=length,f'Sequence too large: maximum {length} bytes.')
        data_off,data_size=struct.unpack_from('>II',seq,16)
        require(data_off>=32 and data_size>=12 and data_off+data_size<=len(seq) and seq[data_off:data_off+4]==b'DATA','Invalid BRSEQ DATA section.')
        start=struct.unpack_from('>I',seq,data_off+8)[0]
        require(12<=start<data_size,'Invalid sequence entry point.')
        # A standalone sequence starts at offset zero within its DATA stream.
        for offset,length in meta['slots']:result[offset:offset+length]=seq.ljust(length,b'\0')
        struct.pack_into('>I',result,meta['sequence_info_offset'],0)
    require(len(result)==len(archive),'Audio replacement changed the archive size.')
    return bytes(result)

def make_hack():
    meta=json.loads((ASSETS/'player-v610.json').read_text());payload=(ASSETS/'player-v610.bin').read_bytes()
    payload=payload.ljust(meta['end']-meta['entry'],b'\0')
    require(len(payload)<=4096 and len(payload)%4==0,'Invalid player payload.')
    words=lambda b:','.join('0x'+b[i:i+4].hex().upper() for i in range(0,len(b),4))
    delta=meta['heap_shim']-0x8140b778
    branch=0x48000001|(delta&0x03fffffc)
    lines=[f'[{HACK_NAME}]','minversion=610','maxversion=610','amount=3','offset=0x80002000','patch='+words(payload),
           'hash=0x481EF26D,0x7C7F1B78,0x4BF28B81,0x7F83E378','patch='+words(struct.pack('>I',branch)),
           'hash=0x813AB73C,0x813AB9A8,0x8138F270,0x813AB638','patch=0x80002000']
    require(max(map(len,lines))<8192,'INI line exceeds the Priiloader limit.')
    return '\n'.join(lines)+'\n'

def convert(o,progress,cancel):
    if cancel.is_set():raise Cancelled('Conversion cancelled.')
    count=settings(o);info=probe(o.video)
    require(o.start+count/o.fps<=info['duration']+.02,'The selected segment extends beyond the end of the video.')
    template=Path(o.template) if o.template else ASSETS/'template-v610.csm'
    original=template.read_bytes()
    require(sha(original)==TEMPLATE_HASH,'This version only accepts the included Mario White v610 template. Other menus require a dedicated profile.')
    dest=Path(o.output).resolve()
    require(not dest.exists(),'Choose a new output folder. Existing folders are never overwritten.')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.wii-video-',dir=dest.parent) as tmp:
        stage=Path(tmp);frames=encode(o,count,stage,progress,cancel)
        if cancel.is_set():raise Cancelled('Conversion cancelled.')
        progress(68,'Building the theme and static restore…')
        outer=files(original);channel=unpack(outer['layout/common/chanSel.ash']);board=unpack(outer['layout/common/board.ash'])
        cf=files(channel);bf=files(board);frame_bytes=o.width*o.height//2
        ck='arc/timg/my_TV_c_p3.tpl';bk='arc/timg/my_BackPic_a.tpl'
        channel_tpl=make_tpl(cf[ck],o.width,o.height,14,frames[:frame_bytes])
        board_tpl=make_tpl(bf[bk],o.width,o.height,14,frames[:frame_bytes])
        # Keep both sampler axes clamped for non-power-of-two video textures.
        for t in (channel_tpl,board_tpl):require(len(t)==64+frame_bytes,'Invalid TPL texture.')
        header=b'WVBG0001'+struct.pack('>6I',1,count,o.fps,frame_bytes,len(frames),0)
        animated_channel=u8_rebuild(channel,{ck:channel_tpl+header+frames})
        require(len(animated_channel)<=len(channel),'The theme exceeds the validated memory budget.')
        static_channel=u8_rebuild(channel,{ck:channel_tpl})
        new_board=u8_rebuild(board,{bk:board_tpl})
        board_ash=ash_compress(new_board);require(ash_decompress(board_ash)==new_board,'Compression verification failed.')
        sound=bgm(outer['sound/IplSound.brsar'],o.volume,o.sequence)
        animated=u8_rebuild(original,{'layout/common/chanSel.ash':animated_channel,'layout/common/board.ash':board_ash,'sound/IplSound.brsar':sound})
        static=u8_rebuild(original,{'layout/common/chanSel.ash':ash_compress(static_channel),'layout/common/board.ash':board_ash})
        progress(88,'Verifying the package…')
        require(files(files(animated)['layout/common/chanSel.ash'])[ck]==channel_tpl+header+frames,'Frame verification failed.')
        require(files(unpack(files(static)['layout/common/chanSel.ash']))[ck]==channel_tpl,'Restore verification failed.')
        require(files(unpack(files(animated)['layout/common/board.ash']))[bk]==board_tpl,'Background verification failed.')
        (stage/'themes').mkdir()
        (stage/'themes/Video Background v610.csm').write_bytes(animated)
        (stage/'themes/Static Restore v610.csm').write_bytes(static)
        (stage/'VideoStudio-v610.hacks.ini').write_text(make_hack(),encoding='ascii')
        (stage/'README.txt').write_text(INSTRUCTIONS,encoding='utf-8')
        report={'profile':'vWii Europe 4.3E v610 ONLY','video':str(Path(o.video).resolve()),'start':o.start,'duration':count/o.fps,'fps':o.fps,'resolution':[o.width,o.height],'display_aspect':o.aspect,'fit':o.fit,'frames':count,'frame_bytes':frame_bytes,'frame_bank_bytes':len(frames),'frame_bank_limit':BANK_LIMIT,'decompressed_channel_bytes':len(animated_channel),'heap_bytes':0x4ac000,'bgm_volume_percent':o.volume,'bgm_sequence':o.sequence or None,'validation':'Generic full-frame player verified in Dolphin. Hardware confirmation pending.','files':{}}
        for p in [stage/'themes/Video Background v610.csm',stage/'themes/Static Restore v610.csm',stage/'VideoStudio-v610.hacks.ini']:
            report['files'][p.relative_to(stage).as_posix()]=sha(p.read_bytes())
        (stage/'manifest.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        (stage/'SHA256SUMS.txt').write_text(''.join(f'{h}  {p}\n' for p,h in report['files'].items()))
        for p in (stage/'frames.cmpr',stage/'encoder.log'):p.unlink(missing_ok=True)
        if cancel.is_set():raise Cancelled('Conversion cancelled.')
        # Commit only the finished package, on the same filesystem.
        stage.rename(dest)
    progress(100,'Package ready.');return report

INSTRUCTIONS="""Wii Menu Video Studio — European vWii 4.3E v610

This package contains an animated theme and its Priiloader player.
It does not support an original Wii, other regions, or other menu versions.
Video loops silently. Match the selected aspect ratio to your console setting.

SWITCHING FROM THE PREVIOUS GLOBE THEME
1. Copy both CSM files from the themes folder to SD:/themes/.
2. Install Static Restore v610.csm with csm-installer while the current hack is still enabled.
3. Back up SD:/apps/priiloader/hacks_hash.ini, then append the section from
   VideoStudio-v610.hacks.ini. Keep other hacks and do not duplicate this section.
4. In Priiloader, disable Deep Space Globe 30fps v610 TEST and any other background
   player using the same addresses. Enable Wii Menu Video Studio v610 v1 and save.
5. Install Video Background v610.csm. Decline the optional 43DB patch.
6. Leave the new hack enabled. Check animation, page turns, and channels on the console.

CHANGING VIDEOS LATER
With Wii Menu Video Studio v610 v1 already enabled, install the new animated CSM.
The patch stays the same across videos, resolutions, and frame rates.

RESTORE
Install Static Restore v610.csm FIRST, then disable the video hack.
The restore uses the first video frame and the template's original menu music.

BACKGROUND MUSIC
Volume affects only WIPL_BGM_MENU; button sound effects are unchanged.
BRSEQ import is advanced: use a v1 sequence built for the original menu instrument
bank, starting at the beginning of its DATA stream, no larger than 11,744 bytes.
A BRSEQ from another game may require instruments that are not available.
This version does not convert MP3/WAV or the video's audio into menu music.

The template and original globe player were tested on the owner's console.
The generic full-frame player was verified in Dolphin; real-console confirmation is pending.
This app creates files on your PC. It does not install anything to NAND.
"""

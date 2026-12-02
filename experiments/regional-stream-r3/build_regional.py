"""Build a regional CSM and Priiloader pair from verified 4.3 inputs."""
import os
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import struct,json,subprocess,hashlib,shutil,io
D=Path(__file__).resolve().parent; R=D.parents[1]; WS=Path(os.environ.get('MKWII_HELPERS', str(Path(__file__).resolve().parents[2] / 'private-inputs/helpers')))
sys.path[:0]=[str(R/'tools'),str(R/'helpers'),str(R/'experiments/gpu-menu'),str(WS),str(WS/'audio_vendor'),str(WS/'research-pysar')]
import build_profile as B,build_gpu as G,sim_priiloader as S
from ppcmatch import Image,find_unique,branch_target,decode_address
from menu_exec import PROFILES,title_files,decrypt_body,reencrypt
from u8 import u8_rebuild,u8_list
from converter import files
from pysar.core.format.rsar.reader import BrsarReader
profile=sys.argv[1]
_,version,region,console=PROFILES[profile]
p=B.load_profile(profile)
INPUT_ROOT=Path(os.environ.get('MKWII_BUILD_INPUTS', str(R)))
OUT=D/'build'/profile;OUT.mkdir(parents=True,exist_ok=True)
ref=Image('wii-514-eur');im=Image(profile);eur=Image('vwii-610-eur')
boot,resource,title_info=title_files(profile)
assert title_info['version']==version
assert next(c['index'] for c in title_info['contents'] if int(resource.stem,16)==c['id'])==1
def stock_record(path):
 return next(c for c in title_info['contents'] if c['id']==int(path.stem,16))
for original in (boot,resource):
 rec=stock_record(original)
 assert len(original.read_bytes())==rec['size']
 assert hashlib.sha1(original.read_bytes()).hexdigest()==rec['sha1']
def map_eur(address):
 return find_unique(eur,address,im)[0]
file_base=0x600 if console=='vWii' else 0x500
def file_offset(address):
 return address-im.base+file_base

native={}
for n,a in {'ES_Open':0x815be248,'ES_Read':0x815be34c,'ES_Seek':0x815be3ec,'ES_Close':0x815be478,
 'DCFlush':0x8152da30,'ICInvalidate':0x8152dae8,'MemoryOpen':0x81501aa8,'OSInitMutex':0x81531ccc,'OSLockMutex':0x81531d04,'OSUnlockMutex':0x81531de0}.items():
 native[n]=find_unique(ref,a,im)[0]
stock_sound=files(resource.read_bytes())['sound/IplSound.brsar']
assert hashlib.sha256(stock_sound).hexdigest()=='78c62ce1df5198bd4bb87284c6a8943ff5bb6fca7de7805080271d534d52bd78'
brsar=bytearray((INPUT_ROOT/'experiments/streaming/IplSound-external-PROTOTYPE.brsar').read_bytes())
u=lambda o:struct.unpack_from('>I',brsar,o)[0]
info=u(24);P=BrsarReader()._read_info_block(io.BytesIO(brsar),info,{})
g=P[4][1];entry=g.group_table[9];slot=g.group_file_offset+entry.file_data_offset
assert entry.file_data_size==11744 and brsar[slot:slot+4]==b'RSEQ' and slot%32==0
pause_on=find_unique(ref,0x8136be34,im)[0]
load=im.u32(pause_on+0x14);assert load>>16==0x808d
sdabase=decode_address(im,map_eur(0x8133052c));disp=load&0xffff;disp=disp-65536 if disp&0x8000 else disp
bgm_handle=(sdabase+disp)&0xffffffff
preview_stop=map_eur(0x813ae378);preview_return=map_eur(0x813acff8)
assert branch_target(im,preview_stop)==find_unique(ref,0x8136badc,im)[0]
assert branch_target(im,preview_return)==find_unique(ref,0x8136b464,im)[0]
assert im.u32(preview_stop-4)==0x38800005
header='\n'.join(f'#define FN_{n} {a:#x}' for n,a in native.items())+f'\n#define MODULE_SLOT {slot}\n'
header+=f'#define BGM_HANDLE_GLOBAL {bgm_handle:#x}\n'
header+=f'#define RELOCATED_CONTENT {int(console=="vWii")}\n'
assert im.u32(native['MemoryOpen']+0x00)==0x80030108

(OUT/'stream_native.h').write_text(header)
(OUT/'module.ld').write_text('SECTIONS { . = 0; .text : { *(.text.entry) *(.text*) } .rodata : { *(.rodata*) *(.sdata2*) } .data : { *(.data*) *(.sdata*) } .bss : { *(.bss*) *(COMMON) } /DISCARD/ : { *(.comment) *(.eh_frame*) } }')
cc=B.DKP+'gcc';flags=['-Os','-mcpu=750','-meabi','-mhard-float','-ffreestanding','-fno-builtin','-fno-stack-protector','-fno-jump-tables','-msdata=none','-nostdlib','-nostartfiles']
subprocess.run([cc,*flags,'-I',str(OUT),'-Wl,-T,'+str(OUT/'module.ld'),'-o',str(OUT/'module.elf'),str(D/'content_stream.c'),'-lgcc'],check=True)
subprocess.run([B.DKP+'objcopy','-O','binary',str(OUT/'module.elf'),str(OUT/'module.bin')],check=True)
section=subprocess.check_output([B.DKP+'size','-A',str(OUT/'module.elf')],text=True)
for row in section.splitlines():
 if row.split() and row.split()[0] in ('.rodata','.data','.bss','.sdata','.sdata2'):assert int(row.split()[1])==0,row
nm=lambda f:{l.split()[2]:int(l.split()[0],16) for l in subprocess.check_output([B.DKP+'nm','-n',str(f)],text=True).splitlines() if len(l.split())==3}
ms=nm(OUT/'module.elf');module=(OUT/'module.bin').read_bytes();assert ((len(module)+159)&~31)+64<=entry.file_data_size
# Replace only the obsolete sequence slot and its now-external path string.
base=info+8;ft=base+u(base+24+4);fileentry=base+u(ft+4+2*8+4)
path_at=base+u(fileentry+16);newpath=b'/MKWiiGlobe.brstm\0';oldpath=bytes(brsar[path_at:]).split(b'\0')[0]
brsar[path_at:path_at+len(oldpath)+1]=newpath+bytes(len(oldpath)+1-len(newpath))
stream=(INPUT_ROOT/'experiments/streaming/wifi-full-no-fade-loop.brstm').read_bytes()
assert stream[:4]==b'RSTM' and len(stream)%32==0
plain=INPUT_ROOT/'experiments/gpu-menu/build'/profile
gpu=json.loads((plain/'build.json').read_text());stock_csm=(plain/gpu['csm']).read_bytes()
assert hashlib.sha256(stock_csm).hexdigest()==gpu['csm_sha256']
assert files(stock_csm)['sound/IplSound.brsar']==stock_sound
frame_end=int(gpu['frame_end'],16)
assert frame_end==map_eur(0x8133e4a4)
reader=map_eur(0x8150247c);object_size=map_eur(0x81502484)
assert reader==native['MemoryOpen']+0x60 and object_size==reader+8
assert tuple(im.u32(reader+i) for i in (0,4,8,12))==(0x38600000,0x4e800020,0x38600020,0x4e800020)
# Append a root U8 member. Existing directory boundaries stay unchanged; root gains one entry.
def append_member(csm,name,data):
 root,hsize,old_data=struct.unpack_from('>III',csm,4);total=struct.unpack_from('>I',csm,root+8)[0]
 entries=u8_list(csm);strings=bytearray();nodes=[]
 for i in range(total):
  typ,off,size=struct.unpack_from('>III',csm,root+12*i);noff=typ&0xffffff;t=typ>>24
  st=root+total*12+noff;n=csm[st:csm.index(b'\0',st)]
  nodes.append([t<<24|len(strings),off,size]);strings+=n+b'\0'
 nodes[0][2]+=1;nodes.append([len(strings),0,len(data)]);strings+=name.encode()+b'\0'
 table_size=len(nodes)*12+len(strings);dataoff=(root+table_size+31)&~31
 out=bytearray(csm[:root]);struct.pack_into('>II',out,8,table_size,dataoff)
 out+=bytes(len(nodes)*12)+strings;out+=bytes(dataoff-len(out))
 for path,off,size,i in sorted([e for e in entries if e[1] is not None],key=lambda e:e[1]):
  out+=bytes(-len(out)%32);nodes[i][1]=len(out);out+=csm[off:off+size]
 out+=bytes(-len(out)%32);nodes[-1][1]=len(out);out+=data
 for i,node in enumerate(nodes):struct.pack_into('>III',out,root+12*i,*node)
 return bytes(out)
def sound_blob(stream_offset):
 b=bytearray(brsar);h=[0]*32
 h[:9]=[0x474c4253,3,len(module),128+ms['stream_open'],stream_offset,len(stream),128+ms['stream_read'],128+ms['stream_seek'],128+ms['stream_close']]
 h[9]=(128+len(module)+31)&~31;h[10:18]=struct.unpack('>8I',stream[:32]);h[26]=128+ms['stream_preview']
 blob=struct.pack('>32I',*h)+module
 b[slot:slot+entry.file_data_size]=blob+bytes(entry.file_data_size-len(blob))
 return bytes(b)
csm=append_member(u8_rebuild(stock_csm,{'sound/IplSound.brsar':sound_blob(0)}),'mkwii_globe.brstm',stream)
stream_offset=next(off for name,off,size,i in u8_list(csm) if name=='mkwii_globe.brstm')
csm=append_member(u8_rebuild(stock_csm,{'sound/IplSound.brsar':sound_blob(stream_offset)}),'mkwii_globe.brstm',stream)
assert next(off for name,off,size,i in u8_list(csm) if name=='mkwii_globe.brstm')==stream_offset
assert files(csm)['mkwii_globe.brstm']==stream
for name,data in files(stock_csm).items():
 if name!='sound/IplSound.brsar':assert files(csm)[name]==data,name
csmpath=OUT/f'MKWii Globe - Stereo Stream r3 v{version} TEST.csm';csmpath.write_bytes(csm)
# Preserve original GPU code and clock fix; add only a small module dispatcher.
source=(R/'src/player_gpu.c').read_text()+'\n'+(D/'content_dispatch.c').read_text()
(OUT/'player.c').write_text(source);(OUT/'profile.h').write_text((plain/'profile.h').read_text()+'\n'+header)
for name in ['globe.ld','heap_shim.S']:shutil.copyfile(plain/name,OUT/name)
subprocess.run([cc,*B.CFLAGS,'-I',str(OUT),'-Wl,-T,'+str(OUT/'globe.ld'),'-o',str(OUT/'player.elf'),str(OUT/'player.c'),str(OUT/'heap_shim.S'),'-lgcc'],check=True)
subprocess.run([B.DKP+'objcopy','-O','binary',str(OUT/'player.elf'),str(OUT/'player.bin')],check=True)
sym=nm(OUT/'player.elf');payload=(OUT/'player.bin').read_bytes();payload+=bytes(-len(payload)%32);assert len(payload)<=4096
branch=lambda a,b,lk=False:struct.pack('>I',0x48000000|((b-a)&0x3fffffc)|int(lk))
hooks={'heap':(p['code']['heap_hook'],branch(p['code']['heap_hook'],sym['heap_shim'],True)),
 'board':(p['data']['board_vtable']+0x44,struct.pack('>I',sym['board_draw'])),
 'channel':(p['data']['channel_vtable']+0x44,struct.pack('>I',0x80002000)),
 'frame_end':(frame_end,branch(frame_end,sym['copydisp_hook'],True)),
 'external_reader':(reader,branch(reader,sym['globe_open_external'])),
 'stream_object_size':(object_size,struct.pack('>I',0x386000a0))}
hooks['preview_pause']=(preview_stop,branch(preview_stop,sym['globe_preview'],True))
hooks['preview_resume']=(preview_return,branch(preview_return,sym['globe_preview'],True))
site,words,soundheap=G.sound_heap_hook(profile,0x18000);hooks['sound_heap']=(site,words)
for name,(a,w,n) in G.clock_hooks(profile).items():hooks[name]=(a,w)
B.build_harness(p,payload,{n:hooks[n][1] for n in ('heap','board','channel')},OUT)
harness=(OUT/'EMULATOR-ONLY-boot.app').read_bytes()
body=bytearray(decrypt_body(harness) if console=='vWii' else harness)
for a,w in hooks.values():
 at=a-im.base if console=='vWii' else file_offset(a)
 body[at:at+len(w)]=w
harness=reencrypt(harness,bytes(body)) if console=='vWii' else bytes(body)
(OUT/'EMULATOR-ONLY-boot.app').write_bytes(harness)
buf=B.priiloader_buffer(p);name=f'MKWii Globe Stereo Stream r3 v{version} TEST'
lines=[f'[{name}]',f'minversion={version}',f'maxversion={version}',f'amount={len(hooks)+1}','offset=0x80002000']
lines+=['patch='+B.words(payload[i:i+1024]) for i in range(0,len(payload),1024)]
for hn,(a,w) in sorted(hooks.items(),key=lambda x:x[1][0]):
 off=file_offset(a);n=max(len(w),8)
 while buf.find(bytes(buf[off:off+n]))!=off or buf.find(bytes(buf[off:off+n]),off+1)>=0:n+=4;assert n<=64
 lines+=['hash='+B.words(bytes(buf[off:off+n])),'patch='+B.words(w)]
assert max(map(len,lines))<8192-32
ini=('\r\n'.join(lines)+'\r\n').encode();(OUT/'MKWii Globe - ADD TO hacks_hash.ini.txt').write_bytes(ini)
hacks=S.load_hacks(ini);h,ofs=S.apply(hacks,buf,version,{name})
assert len(h)==len(hooks) and all(o is not None for _,o,_ in h) and ofs==[(0x80002000,payload)]
expected=[file_offset(a) for a,w in sorted(hooks.values())]
assert [o for _,o,_ in h]==expected
for a,w in hooks.values():assert bytes(buf[file_offset(a):file_offset(a)+len(w)])==w
if console=='vWii':
 before=S.vwii_builtin(B.priiloader_buffer(p),version)
 assert all(at>=0 for at in before.values()) and S.vwii_builtin(buf,version)==before
r={'profile':profile,'version':version,'region':region,'console':console,
 'stock_executable_sha1':stock_record(boot)['sha1'],'stock_resource_sha1':stock_record(resource)['sha1'],
 'csm':csmpath.name,'csm_sha256':hashlib.sha256(csm).hexdigest(),'csm_bytes':len(csm),
 'stream_member':'mkwii_globe.brstm','stream_offset':stream_offset,'stream_bytes':len(stream),'module_slot':slot,'module_bytes':len(module),
 'payload_bytes':len(payload),'native_functions':{n:hex(a) for n,a in native.items()},'module_symbols':ms,
 'priiloader_simulation':True,'vWii_builtin_patches_preserved':True if console=='vWii' else None,'sound_heap':soundheap,'hardware_status':'Awaiting hardware test','reader_strategy':'Persistent dedicated ES descriptor, serialized access, sequential reads avoid redundant seeks','preview_behavior':'Pause/resume existing BGM handle; no restart','bgm_handle_global':hex(bgm_handle),
 'hooks':{n:hex(a) for n,(a,w) in hooks.items()},'stream_header':list(struct.unpack('>8I',stream[:32]))}
(OUT/'build.json').write_text(json.dumps(r,indent=2));print(json.dumps(r,indent=2))

import sys,os,struct,json,subprocess,re,shutil,hashlib
from pathlib import Path
sys.dont_write_bytecode=True
R=Path(__file__).resolve().parents[2]; D=Path(__file__).parent
sys.path[:0]=[str(R/'tools'),str(Path(__file__).resolve().parents[2] / 'helpers')]
import build_profile as B,sim_priiloader as S
import button_assets,setup_assets,datamgmt_assets,mariofont,textstyle,clock_outline
from u8 import u8_rebuild,u8_list
from converter import files,unpack
from ash import ash_compress
from menu_exec import decrypt_body,reencrypt
cc=B.DKP
# Release: --profile <name> (all 7), or the old shortcuts --wii (wii-514-eur) / default (vwii-610-eur).
profile=sys.argv[sys.argv.index('--profile')+1] if '--profile' in sys.argv else ('wii-514-eur' if '--wii' in sys.argv else 'vwii-610-eur')
p=B.load_profile(profile);VER=p['version'];TAG=f'v{VER}'
WII=p['console']=='Wii'
BGM=os.environ.get('OBS_BGM',str(Path(__file__).resolve().parents[2] / 'experiments' / 'streaming' / r'title-theme-loop.brstm') if '--observatory' in sys.argv else '')   # TEST: SMG Title Theme, loop only (make_bgm.py)
LAYOUT=os.environ.get('OBS_LAYOUT','')   # TEST: channel slot layout (channel_layout.py), only with --observatory
import channel_layout
_ED=channel_layout.editor(LAYOUT)
if _ED:channel_layout.THUMB=_ED[1]   # Slot Editor layout (planets keep their size: owner)
if LAYOUT=='sides':os.environ.setdefault('OBS_SCREEN_BOX','%g,12,%g,372'%(256-512/608*(178-128*channel_layout.THUMB/2-10),256+512/608*(178-128*channel_layout.THUMB/2-10)))   # planet between the channel columns
OBS='--observatory' in sys.argv   # TEST: SMG Comet Observatory instead of the Earth (experiments/comet-observatory)
LATIN=p['region'] in ('EUR','USA')       # MARIO font has Latin glyphs only: JPN/KOR keep the system fonts
# Settings bg scene (21) heap: stock 0xDC00. It stays allocated under Channels / Save Data. Archive + 0x40000.
SETUP_HEAP=0x150000 if WII else 0x100000
FBASE=0x500 if WII else 0x600            # file offset of the menu image in the boot content
# Addresses matched from the hardware-validated vWii 610 image (make_maps.py; vtables verified entry by entry).
_m={k:int(v,16) for k,v in json.loads((D/'maps'/(profile+'.json')).read_text()).items() if isinstance(v,str)}
SETUP_VT,SETUP_FN,SEL_VT,SEL_FN=_m['SETUP_VTABLE'],_m['SETUP_DRAW'],_m['SEL_VTABLE'],_m['SEL_DRAW']
def read_boot_body(boot):return bytearray(boot[FBASE:]) if WII else bytearray(decrypt_body(boot))
def write_boot_body(boot,body):return boot[:FBASE]+bytes(body) if WII else reencrypt(boot,bytes(body))
flags=['-Os','-mcpu=750','-meabi','-mhard-float','-ffreestanding','-fno-builtin','-fno-stack-protector','-fno-jump-tables','-msdata=none','-nostdlib','-nostartfiles']
def call(args):subprocess.run(args,check=True)
def symbols(path):
    return {line.split()[2]:int(line.split()[0],16) for line in subprocess.check_output([cc+'nm','-n',str(path)],text=True).splitlines() if len(line.split())==3}
def branch(a,b,link=False):
    return struct.pack('>I',0x48000000|((b-a)&0x3fffffc)|int(link))
def make_module(out,src,stem,entries):
    flags_pic=[*flags,'-fPIC','-fvisibility=hidden','-I',str(out),'-Wl,--emit-relocs,-T,'+str(out/'module.ld')]
    call([cc+'gcc',*flags_pic,'-o',str(out/(stem+'.elf')),str(src),'-lgcc'])
    call([cc+'objcopy','-O','binary',str(out/(stem+'.elf')),str(out/(stem+'.bin'))])
    sym=symbols(out/(stem+'.elf'));raw=(out/(stem+'.bin')).read_bytes().ljust(sym['module_end'],b'\0')
    sections={}
    for line in subprocess.check_output([cc+'objdump','-h',str(out/(stem+'.elf'))],text=True).splitlines():
        v=line.split()
        if len(v)>5 and v[0].isdigit():sections[v[1]]=(int(v[3],16),int(v[2],16))
    rel=[];section=None
    for line in subprocess.check_output([cc+'objdump','-r',str(out/(stem+'.elf'))],text=True).splitlines():
        m=re.match(r'RELOCATION RECORDS FOR \[(.+)\]:',line)
        if m:section=m[1]
        elif 'R_PPC_' in line and section in ('.text','.rodata','.data'):
            off,typ,*target=line.split()
            assert typ in ('R_PPC_ADDR32','R_PPC_REL24','R_PPC_REL32','R_PPC_PLTREL24','R_PPC_LOCAL24PC'),(typ,section)
            if typ=='R_PPC_ADDR32':rel.append(sections[section][0]+int(off,16))
    codeoff=(64+len(rel)*4+31)&~31
    header=[0]*16
    header[:7]=[0x42544d44,codeoff+len(raw),codeoff,64,len(rel),sym[entries[0]],sym[entries[1]]]
    module=struct.pack('>16I',*header)+struct.pack('>'+str(len(rel))+'I',*rel)
    return bytearray(module.ljust(codeoff,b'\0')+raw),len(rel)
def build(variant):
    original=R/('experiments/regional-stream-r3/build/vwii-610-eur' if variant=='r3' else 'experiments/mkw-look/build/'+profile)
    out=D/(variant+'-'+TAG);out.mkdir(exist_ok=True)
    old=json.loads((original/'build.json').read_text())
    for name in ('profile.h','heap_shim.S'):shutil.copy2(original/name,out/name)
    profile_header=out/'profile.h'
    profile_header.write_text(profile_header.read_text().replace('#define BOARD_HEAP_SIZE 0x340000','#define BOARD_HEAP_SIZE 0x3c0000'))
    gx={}
    for line in (out/'profile.h').read_text().splitlines():
        if line.startswith('#define FN_GX'):
            _,name,value=line.split()
            gx[name[3:]]=int(value,16)
    EXTRA=('GXSetChanCtrl','GXSetTevColorS10','GXSetTevKColor','GXLoadNrmMtxImm','GXSetArray','GXInvalidateVtxCache','GXDrawDone','GXSetTevKColorSel','IOS_Open','IOS_Close','IOS_Ioctlv','IOS_IoctlvAsync','DCInvalidateRange','ES_Open','ES_Read','ES_Seek','ES_Close','OSInitMutex','OSLockMutex','OSUnlockMutex')
    for name in EXTRA:gx[name]=_m[name]                # from maps/<profile>.json
    with (out/'profile.h').open('a') as f:
        for name,value in gx.items():
            if '#define FN_'+name+' ' not in (original/'profile.h').read_text():f.write(f'\n#define FN_{name} {value:#x}\n')
    with (out/'profile.h').open('a') as f:
        f.write(f'\n#define SETUP_VTABLE {SETUP_VT:#x}\n#define FN_SETUP_DRAW {SETUP_FN:#x}\n#define SCENE_SETUP_BG 21\n#define SETUP_HEAP_SIZE {SETUP_HEAP:#x}\n#define SEL_VTABLE {SEL_VT:#x}\n#define FN_SEL_DRAW {SEL_FN:#x}\n')
    # selector state field (same offset on Wii 4.3E and vWii 5.2.0E): idle = 2 / 5 / 8, see setup.c
    with (out/'profile.h').open('a') as f:f.write('\n#define SEL_STATE 0x60\n')
    if '--no-save-cards' in sys.argv:
        with (out/'profile.h').open('a') as f:f.write('\n#define NO_SAVE_CARDS 1\n')   # A/B test only
    setup_data,setup_info=setup_assets.build(gx,wii=WII)
    button_data,triangle_counts=button_assets.build(gx,wii=WII)
    (out/'button-data.bin').write_bytes(button_data)

    source=(R/('src/player_gpu.c' if variant=='r3' else 'src/player_look.c')).read_text()
    a=source.index('__attribute__((section(".data"))) volatile struct Stats')
    b=source.index(';',a)+1
    source=source[:a]+'#define stats (*(volatile struct Stats *)0x80002f00u)'+source[b:]
    source=source.replace('static void render_globe(void)', 'static void buttons_bind(void*,u8*);\nstatic void buttons_render(u8*,u32);\nstatic void render_globe(void)')
    if OBS:
        # the loader's pointer to the music module (GLBS), whose ES descriptor the planet reader shares
        PREVIEW_PTR=symbols(out/'player.elf')['preview_module'] if (out/'player.elf').exists() else 0x80002978
        source=source.replace('static void render_globe(void)','#define PREVIEW_MODULE_PTR %#x\n'%PREVIEW_PTR+'static void render_globe(void)',1)
        source=source.replace('static void render_globe(void)','#define BOARD_DAYS_VTABLE %#xu   /* calendar arrows scene (first board child), read in Dolphin per profile */\n'%{'vwii-610-eur':0x8164f248,'vwii-609-usa':0x8164ef48,'vwii-608-jpn':0x8167f868,'wii-514-eur':0x8164c4f0,'wii-513-usa':0x8164c230,'wii-512-jpn':0x8167cb10,'wii-518-kor':0x816210f8}[profile]+'static void render_globe(void)',1)
        source=source.replace('u32 board = (u32)scene; ++board_stats.calls;','u32 board = (u32)scene; obs_board = board; ++board_stats.calls;',1);assert 'obs_board = board;' in source   # calendar planets (obs.c)
        # regular Wii 4.3 ChannelSelect layout (obs.c: page +0xC8, thumb half-size +0xD0, scroll states 1 lower; measured v514)
        if WII:source=source.replace('static void render_globe(void)','#define OFF_CHANNEL_PAGE 0xC8\n#define OFF_CHANNEL_THUMB 0xD0\n#define CHANNEL_STATE_BIAS 1\n#define OFF_SCENE_DISK_EXTRA {0x84, 0x9C}\n#define BOARD_DAYS_NEXT 0xFC\n#define BOARD_DAYS_PREV 0x100\nstatic void render_globe(void)',1)
        # Thumbnails / slot frames are set in board_draw on Wii and vWii (draw phase, after the menu's calc of that frame) instead of
        # after the frame copy, which was one frame early for everything the menu moves or creates (owner reports, v514)
        if LAYOUT=='sides' or _ED:
            source=source.replace('static void render_globe(void)', '#define OBS_THUMB_PREDICT 1\n#define OBS_HIDE_EMPTY_FRAMES 1\n#define OBS_THUMBS_IN_DRAW 1\nstatic void render_globe(void)',1)
            source=source.replace('stats.scene = channel; board_stats.child = channel;','stats.scene = channel; board_stats.child = channel; if (channel) obs_thumbs(channel);',1);assert 'if (channel) obs_thumbs(channel);' in source
        if LAYOUT=='sides' or _ED:source=source.replace('static void render_globe(void)','#define OBS_THUMB_SCALE %gf\n'%channel_layout.THUMB+'static void render_globe(void)',1)
        from ppcmatch import Image as _ClockImage
        instruction=_ClockImage(profile).u32(int(old['hooks']['clock_loop'],16)-16)
        assert instruction & 0xFFFF0000 == 0x387F0000, 'clock object instruction differs'
        clock_layout_offset=(instruction & 0xFFFF)+0x2C
        text_outline='#define OFF_MENU_TITLE_LAYOUT %du\n'%clock_layout_offset+(R/'experiments/comet-observatory/date_outline.c').read_text()
        source=source.replace('static void render_globe(void)',text_outline+(R/'experiments/comet-observatory/obs.c').read_text()+'static void render_globe(void)',1)
        start=source.index('void board_draw(void *scene) {')
        board_source=source[start:]
        board_source=board_source.replace('u32 board = (u32)scene;', 'u32 board = (u32)scene; struct date_outline_scope date_scope; date_scope.n=0; if (readable(board,OFF_BOARD_LAYOUT+4)) date_outline_begin(*(u32 *)(board+OFF_BOARD_LAYOUT),&date_scope);',1)
        board_source=board_source.replace('                return;', '                date_outline_end(&date_scope); return;')
        board_source=board_source.replace('((void (*)(void *))FN_BOARD_DRAW)(scene);','((void (*)(void *))FN_BOARD_DRAW)(scene); date_outline_end(&date_scope);')
        source=source[:start]+board_source
        source=source.replace('stats.scene = channel; board_stats.child = channel;', 'stats.scene = channel; board_stats.child = channel; if (channel) menu_title_outline_begin(channel);',1)
        source=source.replace('void copydisp_hook(void *xfb, u32 clear) {','void copydisp_hook(void *xfb, u32 clear) { menu_title_outline_end();',1)
        anchor='    if (!run_script((u8 *)cur_asset, SCRIPT((u8 *)cur_asset, 1)))'
        assert source.count(anchor)==1
        source=source.replace(anchor,'    obs_update((u8 *)cur_asset, ((f32)(stats.turns & 1u) + p) * 0.5f);   /* 30 s per turn */\n'+anchor)
        _line=anchor+' { ++stats.errors; }\n'
        assert source.count(_line)==1
        source=source.replace(_line,_line+'    obs_models((u8 *)cur_asset, ((f32)(stats.turns & 1u) + p) * 0.5f);   /* one model per channel page */\n')
    source=source.replace('    /* restore */','    buttons_render((u8*)cur_asset,stats.phase);\n    /* restore */')
    source=source.replace('stats.asset = (u32)asset; frame_seen = 1;', 'stats.asset = (u32)asset; frame_seen = 1; buttons_bind(scene,asset);')
    buttons=(D/'buttons.c').read_text()
    existing=set(re.findall(r'GXF\((\w+),',source))
    buttons='\n'.join(line for line in buttons.splitlines() if not (line.startswith('GXF(') and line.split('(')[1].split(',')[0] in existing))
    (out/'draw_module.c').write_text(source+'\n'+buttons)

    (out/'module.ld').write_text('SECTIONS { . = 0; .text : { *(.text*) } .rodata : { *(.rodata*) *(.sdata2*) } .data : { *(.got2) *(.data*) *(.sdata*) } .bss : { *(.bss*) *(COMMON) } module_end = .; /DISCARD/ : { *(.comment) *(.eh_frame*) *(.fixup) } }')
    call([cc+'gcc',*flags,'-fPIC','-fvisibility=hidden','-I',str(out),'-Wl,--emit-relocs,-T,'+str(out/'module.ld'),'-o',str(out/'draw.elf'),str(out/'draw_module.c'),'-lgcc'])
    call([cc+'objcopy','-O','binary',str(out/'draw.elf'),str(out/'draw.bin')])
    sym=symbols(out/'draw.elf');raw=(out/'draw.bin').read_bytes().ljust(sym['module_end'],b'\0')
    sections={}
    for line in subprocess.check_output([cc+'objdump','-h',str(out/'draw.elf')],text=True).splitlines():
        v=line.split()
        if len(v)>5 and v[0].isdigit():sections[v[1]]=(int(v[3],16),int(v[2],16))
    rel=[];section=None
    for line in subprocess.check_output([cc+'objdump','-r',str(out/'draw.elf')],text=True).splitlines():
        m=re.match(r'RELOCATION RECORDS FOR \[(.+)\]:',line)
        if m:section=m[1]
        elif 'R_PPC_' in line and section in ('.text','.rodata','.data'):
            off,typ,*target=line.split()
            assert typ in ('R_PPC_ADDR32','R_PPC_REL24','R_PPC_REL32','R_PPC_PLTREL24','R_PPC_LOCAL24PC'),(typ,section)
            if typ=='R_PPC_ADDR32':rel.append(sections[section][0]+int(off,16))
    codeoff=(64+len(rel)*4+31)&~31
    size=codeoff+len(raw)
    header=[0]*16
    header[:7]=[0x42544d44,size,codeoff,64,len(rel),sym['board_draw'],sym['copydisp_hook']]
    module=struct.pack('>16I',*header)+struct.pack('>'+str(len(rel))+'I',*rel)
    module=module.ljust(codeoff,b'\0')+raw
    call([cc+'gcc',*flags,'-I',str(out),'-Wl,-T,'+str(D/'loader.ld'),'-o',str(out/'player.elf'),str(D/'loader.c'),str(out/'heap_shim.S'),'-lgcc'])
    call([cc+'objcopy','-O','binary',str(out/'player.elf'),str(out/'player.bin')])
    ns=symbols(out/'player.elf');assert not OBS or ns['preview_module']==PREVIEW_PTR,'loader moved: build again';payload=(out/'player.bin').read_bytes();payload+=bytes(-len(payload)%32);assert len(payload)<=4096
    csm=(original/old['csm']).read_bytes()
    top=files(csm)
    # the globe board archive: board.ash, or board2.ash on KOR (the one holding the big my_BackPic_a.tpl)
    boardkey=max((k for k in top if re.search(r'/board2?\.ash$',k)),key=lambda k:max(len(v) for x,v in files(unpack(top[k])).items() if x.endswith('/my_BackPic_a.tpl')))
    board=files(unpack(top[boardkey]));key=next(k for k in board if k.endswith('/my_BackPic_a.tpl'))
    asset=bytearray(board[key]);moduleoff=(len(asset)+31)&~31
    if OBS:
        _tf=struct.unpack_from('>I',asset,24)[0];_tb=64+(393216 if _tf==4 else 786432)
        sys.path.insert(0,str(R/'experiments/comet-observatory'));import build_obs
        _blk,_oi=build_obs.glbg(_tb,profile,_m);asset=asset[:_tb]+bytearray(_blk);moduleoff=(len(asset)+31)&~31
        _ff=build_obs.first_frame(_tf)
        if _ff is not None: assert len(_ff)==_tb-64; asset[64:_tb]=_ff
        print('observatory',json.dumps(_oi))
    texfmt=struct.unpack_from('>I',asset,24)[0];tplbytes=64+(393216 if texfmt==4 else 786432)
    struct.pack_into('>I',asset,tplbytes+40,moduleoff)
    buttonoff=(moduleoff+len(module)+31)&~31
    module=bytearray(module)
    struct.pack_into('>I',module,36,buttonoff)
    asset+=bytes(moduleoff-len(asset))+module
    asset+=bytes(buttonoff-len(asset))+button_data
    newboard=u8_rebuild(unpack(top[boardkey]),{key:bytes(asset)})
    top[boardkey]=ash_compress(newboard)
    # Hide the original ball graphics and both parts of their surrounding bars.
    commonkey=next(k for k in top if k.endswith('/cmnBtn.ash'))
    common=unpack(top[commonkey]);entries=files(common);replacements={}
    for path,tpl in entries.items():
        if path.rsplit('/',1)[-1] in {'my_TopBtn_a.tpl','my_TopBtn_c.tpl','my_TopBtn_a0.tpl','my_TopBtn_base_a.tpl','my_TopBtn_base_b.tpl','my_TopBtn_h.tpl','my_TopBtn_b.tpl','my_TopBtn_d.tpl','my_arw_a.tpl','my_arw_b.tpl'}|({'my_TopBtn_e.tpl'} if WII else set()):
            pixels=struct.unpack_from('>I',tpl,28)[0];fmt=struct.unpack_from('>I',tpl,24)[0]
            empty=bytearray(tpl)
            if fmt==14:
                for offset in range(pixels,len(empty)-7,8):empty[offset:offset+8]=bytes.fromhex('00000000ffffffff')
            else:empty[pixels:]=bytes(len(empty)-pixels)
            replacements[path]=bytes(empty)
    # The native hover duplicate has a different rotation from the main Wii pane.
    # Match the complete picture orientation so the cyan silhouette follows the model.
    layout_key=next(k for k in entries if k.endswith('/my_IplTop_e.brlyt'))
    layout=bytearray(entries[layout_key])
    offset=struct.unpack_from('>H',layout,12)[0];panes={}
    for _ in range(struct.unpack_from('>H',layout,14)[0]):
        tag,size=struct.unpack_from('>4sI',layout,offset)
        if tag==b'pic1':
            pane_name=bytes(layout[offset+12:offset+28]).split(b'\0')[0].decode()
            panes[pane_name]=offset
        offset+=size
    for base,shadow in (('BtnL_a0_Set','BtnL_a1_Set'),('BtnR_a0_Bbs','BtnR_a1_Bbs'),('BtnL_a0_Cal','BtnL_a1_Cal'),('BtnR_a0_Ch','BtnR_a1_Ch'))+((('BtnL_a0_Add','BtnL_a1_Add'),) if WII else ()):
        main=panes[base]
        # a1 is the persistent drop shadow; _00 is hover, _Ac is pressed.
        # All three sample the same live image as the main picture.
        for duplicate in (base+'_00',base+'_Ac',shadow):
            target=panes[duplicate]
            layout[target+0x30:target+0x3c]=layout[main+0x30:main+0x3c]
    # The return button's main pane sits inside the extra 180-degree Ch parent.
    # Its a1 drop shadow is outside that parent, so compensate separately.
    shadow=panes['BtnR_a1_Ch']
    rotation=struct.unpack_from('>f',layout,shadow+0x38)[0]
    struct.pack_into('>f',layout,shadow+0x38,rotation+180.0)
    # Suppress only the native +/- arrow hover pictures. Their animations can
    # restore pane visibility/alpha, so give these materials an already blank texture.
    from lytedit import Layout
    edited=Layout(bytes(layout))
    blank_texture=edited.textures().index('my_TopBtn_base_a.tpl')
    materials=edited.materials()
    # Also drop the light-blue hover copies (_00, tint 52,190,237) of the live button icons (user: no blue glow).
    glowless=tuple(b+'_00' for b,_ in (('BtnL_a0_Set',0),('BtnR_a0_Bbs',0),('BtnL_a0_Cal',0),('BtnR_a0_Ch',0))+((('BtnL_a0_Add',0),) if WII else ()))
    for name in ('ArwBtnL','ArwBtnL_Ac','ArwBtnR','ArwBtnR_Ac')+glowless:
        pane=edited.pane(name)
        index=struct.unpack_from('>H',pane,0x5c)[0]
        material_name,blob=materials[index]
        blob=bytearray(blob)
        struct.pack_into('>H',blob,0x40,blank_texture)
        materials[index]=(material_name,bytes(blob))
    edited._write_materials(materials)
    replacements[layout_key]=edited.build()
    top[commonkey]=ash_compress(u8_rebuild(common,replacements))
    # Restore the base theme's standard 4x3 channel layout and native borders.
    # No channel-layout or mask resources are edited.
    layout_spec={'mode':'stock-4x3'}
    # Wii Settings background: RGBA8 512x384 render target + GLBG + setup module + SLUM data.
    setup_module,setup_rel=make_module(out,D/'setup.c','setup',('setup_scene','setup_frame'))
    setupkey=next(k for k in top if k.endswith('/setupBg.ash'))
    setup_arc=unpack(top[setupkey]);tplkey=next(k for k in files(setup_arc) if k.endswith('/it_BgSetUp_a.tpl'))
    sasset=bytearray(asset[:64])                       # board TPL header (1 image 512x384 at +64), switched to RGB565
    _th=struct.unpack_from('>I',sasset,struct.unpack_from('>I',sasset,8)[0])[0]
    assert struct.unpack_from('>HH',sasset,_th)==(384,512) and struct.unpack_from('>I',sasset,_th+8)[0]==64,'board TPL header'
    struct.pack_into('>I',sasset,_th+4,4)
    sasset+=setup_assets.first_frame_rgb565()
    glbg=bytearray(64);glbg[0:12]=b'GLBG0002'+struct.pack('>I',1)
    smoduleoff=(len(sasset)+64+31)&~31
    struct.pack_into('>I',glbg,40,smoduleoff);sasset+=glbg
    sdataoff=(smoduleoff+len(setup_module)+31)&~31
    struct.pack_into('>I',setup_module,36,sdataoff)
    sasset+=bytes(smoduleoff-len(sasset))+setup_module
    sasset+=bytes(sdataoff-len(sasset))+setup_data
    sasset+=bytes(-len(sasset)%32)
    # The stock pane tiles its 8x8 scanline texture 57x vertically (UV 0..57) with wrapT=repeat.
    # Show the live 512x384 image once: UV 0..1 and clamp on both axes.
    lytkey=next(k for k in files(setup_arc) if k.endswith('/it_BgSetUp_a.brlyt'))
    lyt=bytearray(files(setup_arc)[lytkey]);o=struct.unpack_from('>H',lyt,12)[0];edits=0
    for _ in range(struct.unpack_from('>H',lyt,14)[0]):
        tag,size=struct.unpack_from('>4sI',lyt,o)
        if tag==b'pic1' and bytes(lyt[o+12:o+28]).split(b'\0')[0]==b'Bg_00':
            assert struct.unpack_from('>8f',lyt,o+0x60)==(0,0,1,0,0,57,1,57)
            struct.pack_into('>8f',lyt,o+0x60,0,0,1,0,0,1,1,1);edits+=1
        if tag==b'mat1':
            mo=o+struct.unpack_from('>I',lyt,o+12)[0]
            assert bytes(lyt[mo:mo+5])==b'Bg_00' and bytes(lyt[mo+0x40:mo+0x44])==bytes.fromhex('00000001')
            lyt[mo+0x40:mo+0x44]=bytes.fromhex('00000000');edits+=1
        o+=size
    assert edits==2
    submenu_keys=[]
    # Data Management sub-screens (Save Data / Channels / GameCube) draw their own scanline
    # Bg_a/b/c_00 panes over everything; make them fully transparent (vertex alpha 0, which
    # their animations do not touch) so the live Settings background shows through.
    for arcname,lytname in (('memory','it_ObjDataEdit_a.brlyt'),('wiiMem','it_ObjCubeEdit_a.brlyt'),('gcMem','it_ObjCubeEdit_a.brlyt'),('chanEdit','it_ObjChannelEdit_a.brlyt')):
        akey=next(k for k in top if k.endswith('/'+arcname+'.ash'))
        arc=unpack(top[akey]);lkey=next(k for k in files(arc) if k.endswith('/'+lytname))
        sub=bytearray(files(arc)[lkey]);o=struct.unpack_from('>H',sub,12)[0];hidden=0
        for _ in range(struct.unpack_from('>H',sub,14)[0]):
            tag,size=struct.unpack_from('>4sI',sub,o)
            if tag==b'pic1' and bytes(sub[o+12:o+28]).split(b'\0')[0] in (b'Bg_a_00',b'Bg_b_00',b'Bg_c_00'):
                for v in range(4):sub[o+0x4c+4*v+3]=0
                hidden+=1
            o+=size
        assert hidden==3,(arcname,hidden)
        changes={lkey:bytes(sub)}
        for k,d in files(arc).items():                 # Channels list: semi-transparent channel frames
            if k.split('/')[-1] in datamgmt_assets.FADED:changes[k]=datamgmt_assets.fade_ia8(d)
        if arcname=='chanEdit':assert len(changes)==1+len(datamgmt_assets.FADED),sorted(changes)
        top[akey]=ash_compress(u8_rebuild(arc,changes))
        submenu_keys.append(akey)
    # Data Management selector: Save Data -> green Grand Star, Channels -> red Grand Star.
    cards=0
    for arcname in ('setupSel','setupSel2'):
        akey=next((k for k in top if k.endswith('/'+arcname+'.ash')),None)
        if akey is None:continue                      # setupSel2 exists only on vWii
        arc=unpack(top[akey]);changes={}
        for k,d in files(arc).items():
            if k.split('/')[-1] in datamgmt_assets.CARDS:changes[k]=datamgmt_assets.replace_card(d,datamgmt_assets.CARDS[k.split('/')[-1]])
        if changes:
            cards+=len(changes)
            top[akey]=ash_compress(u8_rebuild(arc,changes));submenu_keys.append(akey)
    assert cards>=2,cards
    # Settings screens: remove the black top/bottom bars (BarUp_00/BarDown_00 both use
    # it_BarDown_a.tpl, RGBA8). Zero its alpha; the Wii logo and Back button are separate panes.
    akey=next(k for k in top if k.endswith('/setupBtn.ash'))
    arc=unpack(top[akey]);bkey=next(k for k in files(arc) if k.endswith('/it_BarDown_a.tpl'))
    bar=bytearray(files(arc)[bkey]);bw,bh,bfmt,boff=datamgmt_assets.tpl_image(bar)
    assert bfmt==6,bfmt
    for tile in range(boff,boff+bw*bh*4,64):
        for i in range(16):bar[tile+2*i]=0
    top[akey]=ash_compress(u8_rebuild(arc,{bkey:bytes(bar)}));submenu_keys.append(akey)
    if WII and '--html-bg' in sys.argv:   # scrapped (user): HTML settings pages keep the stock background
        # Wii Settings HTML pages: static galaxy + Luma (htmlbg.py). Page strips (4:3 centre) and
        # html/BG_16x9.tpl (16:9 sides) show the same picture.
        import htmlbg
        sys.path.insert(0,str(R/'experiments/mkw-globe'));import smgluma
        from texenc import cmpr_encode
        from PIL import Image as _I
        import numpy as _np
        _gal=(setup_assets.galaxy()*255).round().astype(_np.uint8)
        _lum=_I.fromarray((_np.clip(smgluma.render(smgluma.load(),20,0,size=420,ss=2),0,1)*255).round().astype(_np.uint8),'RGBA')
        pic=htmlbg.picture(_gal,_lum);pic.save(out/'html-bg.png')
        top['html/BG_16x9.tpl']=htmlbg.tpl_bg(top['html/BG_16x9.tpl'],pic,cmpr_encode);submenu_keys.append('html/BG_16x9.tpl')
        hkey='html/EU2/iplsetting.ash';gif=htmlbg.lz77_compress(htmlbg.clear_gif() if '--html-clear' in sys.argv else htmlbg.page_gif(pic))
        top[hkey]=u8_rebuild(top[hkey],{k:gif for k in htmlbg.PAGE_STRIPS});submenu_keys.append(hkey)
    setup_files={tplkey:bytes(sasset),lytkey:bytes(lyt)}
    top[setupkey]=ash_compress(u8_rebuild(setup_arc,setup_files))
    setup_heap=SETUP_HEAP
    print('setup archive',hex(len(u8_rebuild(setup_arc,setup_files))),'heap',hex(setup_heap))
    assert len(u8_rebuild(setup_arc,setup_files))+0x40000<=setup_heap
    # Menu-wide: MARIO Font v3 for every text (stored as the theme's DB_48 font), white text,
    # and the top-left title tabs without their white background.
    fontkey=None;mario_cps=[]
    if LATIN:                                            # JPN/KOR: system fonts kept (no kana/kanji/hangul in MARIO font)
        fontkey=next(k for k in top if k.endswith('font/font.ash'))
        farc=unpack(top[fontkey]);fkey=next(k for k in files(farc) if k.endswith('RevoIpl_RodinNTLGPro_DB_48_IA4.brfnt'))
        mario,mario_cps=mariofont.build()
        top[fontkey]=ash_compress(u8_rebuild(farc,{fkey:mario}));submenu_keys.append(fontkey)
    # Titles of the removed top-left tabs: the stacked (breadcrumb) titles overlap once the tabs are gone.
    TITLE_TEXTS=frozenset((b'T_DataManage_01',b'T_SaveData_01',b'T_Channel_01',b'T_Wii_01',b'T_Cube_01'))
    text_stats={'fonts':0,'texts':0,'materials':0,'dark':0,'hidden':0,'banners':0,'archives':0}
    for akey in list(top):
        if not akey.endswith('.ash') or akey==fontkey or akey.startswith('html/') or '/html/' in akey:continue
        raw=top[akey]
        try:arc=unpack(raw);entries=files(arc)
        except Exception:continue
        changes={}
        for k,d in entries.items():
            outlined=clock_outline.apply(k,d)
            if outlined!=d:changes[k]=outlined
        for k,d in entries.items():
            if k.split('/')[-1] in datamgmt_assets.BANNERS and ('setupSel' in akey):
                changes[k]=datamgmt_assets.banner_clear(d);text_stats['banners']+=1
        bright=textstyle.PILL_TEXTURES
        for k,d in entries.items():
            name=k.split('/')[-1]
            if k.endswith('.brlyt'):
                new,st=textstyle.restyle(changes.get(k,d),bright,TITLE_TEXTS if 'setupSel' in akey else frozenset(),fonts=LATIN and not name.startswith('th_HomeBtn_'),paper=name.startswith(textstyle.PAPER_LAYOUTS) or 'sofkeybd' in akey)   # keyboard: white keys
                if LAYOUT and akey.endswith('/chanSel.ash') and name=='my_IplTop_a.brlyt':new=channel_layout.apply(new,LAYOUT)   # TEST: slot layout
                if new!=d:changes[k]=new
                for x in ('fonts','texts','materials','dark','hidden'):text_stats[x]+=st.get(x,0)
        if changes:
            rebuilt=u8_rebuild(arc,changes)
            top[akey]=ash_compress(rebuilt) if raw[:4]==b'ASH0' else rebuilt;text_stats['archives']+=1
            if akey not in submenu_keys:submenu_keys.append(akey)
    assert text_stats['banners']==5*sum(1 for k in top if re.search(r'/setupSel2?[.]ash$',k)) and (text_stats['fonts']>20)==LATIN,text_stats
    print('text restyle',text_stats,'font glyphs',len(mario_cps))
    (out/'setup-asset.bin').write_bytes(bytes(sasset))
    result=u8_rebuild(csm,{boardkey:top[boardkey],commonkey:top[commonkey],setupkey:top[setupkey],**{k:top[k] for k in submenu_keys}})
    # Stock channel layout: chanSel may only differ by the text restyle (font/colour), never geometry.
    _new=files(unpack(next(v for k,v in files(result).items() if k.endswith('/chanSel.ash'))))
    _old=files(unpack(next(v for k,v in files(csm).items() if k.endswith('/chanSel.ash'))))
    assert _new.keys()==_old.keys() and all(LAYOUT and k.endswith('my_IplTop_a.brlyt') or _new[k]==clock_outline.apply(k,textstyle.restyle(v,textstyle.PILL_TEXTURES,fonts=LATIN)[0] if k.endswith('.brlyt') else v) for k,v in _old.items())
    if BGM:   # menu music: replace the stream file; the music module finds it by offset, length and first 32 bytes
        _bgm=Path(BGM).read_bytes();assert _bgm[:4]==b'RSTM' and len(_bgm)%32==0
        _key=next(k for k in files(result) if k.split('/')[-1]=='mkwii_globe.brstm')
        result=u8_rebuild(result,{_key:_bgm});assert files(result)[_key]==_bgm
    sound=bytearray(files(result)['sound/IplSound.brsar'])
    streamoff=next(off for name,off,size,i in u8_list(result) if name=='mkwii_globe.brstm')
    slot=old['module_slot'];assert sound[slot:slot+4]==b'GLBS'
    struct.pack_into('>I',sound,slot+16,streamoff)
    if BGM:
        struct.pack_into('>I',sound,slot+20,len(_bgm));struct.pack_into('>8I',sound,slot+40,*struct.unpack('>8I',_bgm[:32]))
    result=u8_rebuild(result,{'sound/IplSound.brsar':bytes(sound)})
    assert streamoff==next(off for name,off,size,i in u8_list(result) if name=='mkwii_globe.brstm')
    if OBS and build_obs.POOL:   # planet pool after the U8 archive (the menu never reads past it; obs.c streams it)
        base=(len(result)+build_obs.POOL_ALIGN-1)&~(build_obs.POOL_ALIGN-1)
        if base!=build_obs.POOL_BASE:   # the board asset holds the pool offset: store the real one and build again
            bf=build_obs.pool_base_file(profile);bf.parent.mkdir(exist_ok=True);bf.write_text(hex(base))
            assert int(os.environ.get('OBS_REBUILD','0'))<3,'pool base does not settle'
            print('pool base',hex(build_obs.POOL_BASE),'->',hex(base),'- rebuilding',flush=True)
            os.environ['OBS_REBUILD']=str(int(os.environ.get('OBS_REBUILD','0'))+1)
            sys.exit(subprocess.run([sys.executable,'-B',*sys.argv]).returncode)
        result=result+bytes(base-len(result))+build_obs.POOL
        print('pool at',hex(base),'bytes',len(build_obs.POOL),flush=True)
    name=f'MKWii Globe - Live Buttons r5 {TAG}'+(' OBSERVATORY TEST' if OBS else '')+'.csm'   # public release r5 (code variant stays r4)
    (out/name).write_bytes(result)
    hooks={k:int(a,16) for k,a in old['hooks'].items()}
    buf=B.priiloader_buffer(p)
    oldhack=S.load_hacks((original/'MKWii Globe - ADD TO hacks_hash.ini.txt').read_bytes())
    hits,_=S.apply(oldhack,buf,VER,{oldhack[0].desc})
    patches={k:bytes(buf[a-p['image_base']+FBASE:a-p['image_base']+FBASE+(12 if k=='sound_heap' else 4)]) for k,a in hooks.items()}
    for k,target in [('heap','heap_shim'),('frame_end','copydisp_hook'),('external_reader','globe_open_external'),('preview_pause','globe_preview'),('preview_resume','globe_preview')]:
        patches[k]=branch(hooks[k],ns[target],k!='external_reader')
    patches['board']=struct.pack('>I',ns['board_draw'])
    patches['channel']=struct.pack('>I',ns['globe_draw'])
    # Wii Settings background scene (id 21): draw-method slot of vtable 0x8165b0e0.
    hooks['setup']=SETUP_VT+0x44
    assert bytes(buf[hooks['setup']-p['image_base']+FBASE:][:4])==struct.pack('>I',SETUP_FN)
    patches['setup']=struct.pack('>I',ns['setup_draw'])
    hooks['sel']=SEL_VT+0x44
    assert bytes(buf[hooks['sel']-p['image_base']+FBASE:][:4])==struct.pack('>I',SEL_FN)
    patches['sel']=struct.pack('>I',ns['sel_draw'])
    # Boot heaps: the 18 MB resource heap (boot archives: HOME menu, fonts, error screen) keeps 2.4 MB free on
    # every screen. Create it 0x1C0000 smaller: the app heap (created last, 'the rest') grows by the same amount,
    # so the theme's board heap no longer starves big channel banners (Retro Rewind / Super Mii crash).
    hooks['resource_heap']=hooks['sound_heap']-0x40
    _rw=bytes(buf[hooks['resource_heap']-p['image_base']+FBASE:][:12])
    assert _rw==struct.pack('>3I',0x3C600120,0x38A00006,0x90010014),(TAG,_rw.hex())   # lis r3,0x120; li r5,6; stw r0,20(r1)
    patches['resource_heap']=struct.pack('>I',0x3C600100)                               # lis r3,0x100 (18 MB -> 16 MB)
    # Scene-heap pools (unit heaps; menu ids -> 0x12C000/0xAF000/0xDC00 units). The board scene, the only user of a
    # third big unit, gets its own heap from the app heap (create_scene_heap), so at most 2 big and 1 medium unit are
    # ever in use on vWii (measured on every screen). Wii Settings uses 2 medium units at once: keep 3 there.
    # Keep 2 big + 2/3 medium and shrink their parent (0x696000 -> 0x40C000 vWii / 0x4BB000 Wii).
    from ppcmatch import Image as _Img, find_unique as _find
    _pool=_find(_Img('vwii-610-eur'),0x8140AEA4,_Img(profile))[0]
    assert bytes(buf[_pool-p['image_base']+FBASE:][:12])==struct.pack('>3I',0x3FE00013,0x9BDC0124,0x38800003),(TAG,'big pool')
    assert bytes(buf[_pool+0x3c-p['image_base']+FBASE:][:4])==struct.pack('>I',0x38800004),(TAG,'medium pool')
    hooks['pool_big']=_pool+8;patches['pool_big']=struct.pack('>I',0x38800002)        # li r4,2 (was 3 units)
    hooks['pool_medium']=_pool+0x3c;patches['pool_medium']=struct.pack('>I',0x38800003 if WII else 0x38800002) # li r4,3/2 (was 4)
    hooks['pool_parent']=hooks['sound_heap']-0x18
    _pw=bytes(buf[hooks['pool_parent']-p['image_base']+FBASE:][:12])
    assert _pw==struct.pack('>3I',0x3C600069,0x809E0004,0x38636000),(TAG,_pw.hex())    # lis r3,0x69; lwz r4,4(r30); addi r3,r3,0x6000
    patches['pool_parent']=struct.pack('>3I',0x3C60004C,0x809E0004,0x3863B000) if WII else struct.pack('>3I',0x3C600041,0x809E0004,0x3863C000)  # 0x4BB000 / 0x40C000
    B.build_harness(p,payload,{k:patches[k] for k in ('heap','board','channel')},out)
    boot=(out/'EMULATOR-ONLY-boot.app').read_bytes();body=read_boot_body(boot)
    for k,a in hooks.items():body[a-p['image_base']:a-p['image_base']+len(patches[k])]=patches[k]
    (out/'EMULATOR-ONLY-boot.app').write_bytes(write_boot_body(boot,body))
    buf=B.priiloader_buffer(p);namehack=f'MKWii Globe Live Buttons r5 {TAG}'
    lines=[f'[{namehack}]',f'minversion={VER}',f'maxversion={VER}',f'amount={len(hooks)+1}','offset=0x80002000']
    lines+=['patch='+B.words(payload[i:i+1024]) for i in range(0,len(payload),1024)]
    for k,a in sorted(hooks.items(),key=lambda x:x[1]):
        off=a-p['image_base']+FBASE;n=max(len(patches[k]),8)
        while buf.find(bytes(buf[off:off+n]))!=off or buf.find(bytes(buf[off:off+n]),off+1)>=0:n+=4;assert n<=64
        lines+=['hash='+B.words(bytes(buf[off:off+n])),'patch='+B.words(patches[k])]
    ini=('\r\n'.join(lines)+'\r\n').encode();(out/'MKWii Globe - ADD TO hacks_hash.ini.txt').write_bytes(ini)
    applied,offsets=S.apply(S.load_hacks(ini),buf,VER,{namehack})
    assert len(applied)==len(hooks) and all(o is not None for _,o,_ in applied)
    report=dict(old,csm=name,csm_bytes=len(result),stream_offset=streamoff,csm_sha256=hashlib.sha256(result).hexdigest(),payload_bytes=len(payload),drawing_module_bytes=len(module),drawing_module_offset=moduleoff,board_asset_bytes=len(asset),relocations=len(rel),prototype='setup-luma-background-unverified-hardware',setup_asset_bytes=len(sasset),setup_heap=hex(setup_heap),setup_module_bytes=len(setup_module),setup_relocations=setup_rel,setup_data=setup_info,channel_layout=layout_spec,clock_outline=dict(radius_texels=clock_outline.RADIUS,texture_format='IA4'),date_outline=(dict(radius_menu_units=1.5,black_passes=8) if OBS else None),menu_title_outline=OBS,random_boot_model=OBS,button_triangles=triangle_counts,button_data_bytes=len(button_data))
    (out/'build.json').write_text(json.dumps(report,indent=2))
    print(variant,'payload',len(payload),'module',len(module),'relocations',len(rel),'asset',len(asset),flush=True)
_args=[a for i,a in enumerate(sys.argv[1:],1) if not a.startswith('--') and sys.argv[i-1]!='--profile']
for variant in _args or (('r3','r4') if profile=='vwii-610-eur' else ('r4',)):build(variant)

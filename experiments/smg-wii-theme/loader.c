/* MKWii Globe GPU player (experimental).
 * The globe is rendered by the GPU once per frame, right after the menu's own
 * display copy: static background + globe mesh (lookup model in TEV) into the
 * EFB, then one texture copy (with clear) into the board's RGBA8 wallpaper.
 * ChannelSelect's wallpaper texture objects are re-pointed at the same image.
 * All System Menu addresses and offsets come from profile.h. */
#include "profile.h"
typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8; typedef float f32;

struct Stats {u32 magic,calls,renders,asset,phase,tick,remainder,errors,mode,channel,heap,scene,patched,channel_objs,render_ticks;};
__attribute__((section(".stats"))) volatile struct Stats stats={.magic=0x474c4f47,.mode=20};
struct BoardStats {u32 magic,calls,background,full,child,layer,syncs;};
__attribute__((section(".data"))) volatile struct BoardStats board_stats={.magic=0x424f5244};

#ifndef BOARD_TEX_FMT
#define BOARD_TEX_FMT 6               /* GX_TF_RGBA8 */
#endif
#define TPL_BYTES (64u + (BOARD_TEX_FMT == 4 ? 393216u : 786432u))
#define GLBG_HEADER 64u
#define MAX_ASSET 0x400000u

typedef struct { u32 w[8]; } TexObj;
__attribute__((section(".data"))) static TexObj tex_bg = {{1}}, tex_earth = {{1}}, tex_gain = {{1}}, tex_offset = {{1}};
__attribute__((section(".data"))) static u32 cur_asset = 0, frame_seen = 0, last_channel = 0;
__attribute__((section(".data"))) static u8 *board_image = 0;
__attribute__((section(".data"))) static u32 patched[8] = {1}, patched_n = 0, patched_key = 0;

/* SDK entry points (profile) */
#define GXF(name, ret, args) static ret (*const name) args = (ret (*) args)(FN_##name)
GXF(GXSetViewport, void, (f32, f32, f32, f32, f32, f32));
GXF(GXGetViewportv, void, (f32 *));
GXF(GXSetScissor, void, (u32, u32, u32, u32));
GXF(GXGetScissor, void, (u32 *, u32 *, u32 *, u32 *));
GXF(GXSetProjectionv, void, (const f32 *));
GXF(GXGetProjectionv, void, (f32 *));
GXF(GXSetCurrentMtx, void, (u32));
GXF(GXInitTexObj, void, (TexObj *, void *, u32, u32, u32, u32, u32, u32));
GXF(GXSetZMode, void, (u32, u32, u32));
GXF(GXSetColorUpdate, void, (u32));
GXF(GXSetAlphaUpdate, void, (u32));
GXF(GXSetCullMode, void, (u32));
GXF(GXSetCopyFilter, void, (u32, const u8 *, u32, const u8 *));
GXF(GXSetTexCopySrc, void, (u32, u32, u32, u32));
GXF(GXSetTexCopyDst, void, (u32, u32, u32, u32));
GXF(GXCopyTex, void, (void *, u32));
GXF(GXPixModeSync, void, (void));
GXF(GXInvalidateTexAll, void, (void));
GXF(GXCopyDisp, void, (void *, u32));
GXF(GetRenderMode, u8 *, (void));

static int readable(u32 a, u32 n) {
    if (a >= 0x80000000 && a < 0x81800000) return n <= 0x81800000 - a;
    if (a >= 0x90000000 && a < 0x93400000) return n <= 0x93400000 - a;
    return 0;
}
static u32 word(const u8 *p) { return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3]; }

static u8 *find_texture(u32 resource, const char *name, u32 name_size, u32 *out_size) {
    if (!readable(resource, OFF_RESOURCE_ARCHIVE + 4)) return 0;
    u32 size = *(u32 *)(resource + OFF_RESOURCE_SIZE); u8 *archive = *(u8 **)(resource + OFF_RESOURCE_ARCHIVE);
    if (size < 32 || size > 0x1000000 || !readable((u32)archive, size) || word(archive) != 0x55aa382d) return 0;
    u32 nodes = word(archive + 4); if (nodes > size - 12) return 0;
    u32 count = word(archive + nodes + 8); if (!count || count > 1024 || count > (size - nodes) / 12) return 0;
    u32 strings = nodes + count * 12;
    for (u32 i = 1; i < count; ++i) {
        u8 *node = archive + nodes + i * 12; u32 type = word(node); if (type >> 24) continue;
        u32 no = type & 0xffffff; if (no > size - strings || name_size > size - strings - no) continue;
        u32 j = 0; while (j < name_size && archive[strings + no + j] == (u8)name[j]) ++j; if (j != name_size) continue;
        u32 offset = word(node + 4), length = word(node + 8);
        if (offset > size || length > size - offset) return 0;
        if (word(archive + offset) != 0x0020af30) return 0;
        if (out_size) *out_size = length; return archive + offset;
    }
    return 0;
}

/* Board/settings asset: RGBA8 512x384 TPL followed by the GLBG block. */
static u8 *find_asset(u32 resource, const char *name) {
    u32 length = 0; u8 *a = find_texture(resource, name, 16, &length);
    if (!a || length > MAX_ASSET || word(a + 20) != 0x01800200) return 0;
    u32 fmt = word(a + 24), tpl = 64u + (fmt == 4 ? 393216u : 786432u);   /* RGB565 (Settings) or RGBA8 */
    if ((fmt != 4 && fmt != 6) || length < tpl + GLBG_HEADER) return 0;
    u32 image = word(a + 28); if (image != 64 && image != (u32)(a + 64)) return 0;
    u8 *h = a + tpl;
    if (word(h) != 0x474c4247 || (word(h + 4) != 0x30303031 && word(h + 4) != 0x30303032) || word(h + 8) != 1) return 0;
    for (u32 i = 0; i < 2; ++i) {
        u32 off = word(h + 12 + 8 * i), n = word(h + 16 + 8 * i);
        if (off & 3 || n & 3 || off >= length || n > length - off) return 0;
    }
    return a;
}

/* The retained board asset owns the module and its relocation state.
   Reloaded assets carry an unrelocated header even when allocated at the same address. */
__attribute__((section(".data"))) static u32 *drawing_module=(void*)0;
__attribute__((section(".data"))) static u32 drawing_ready=0;
__attribute__((section(".data"))) static u32 drawing_priority=0;
__attribute__((section(".data"))) static void *sel_scene=0;
static void *module_entry(u32 *module,u32 offset) {
    return (u8*)module + module[2] + offset;
}
__attribute__((section(".text.entry")))
void globe_draw(void *scene) { ((void(*)(void*))FN_CHANNEL_DRAW)(scene); }

void *create_scene_heap(u32 size,void *parent,u32 flags,u32 scene_id) {
    if(scene_id==SCENE_BOARD) { parent=*(void**)MEM2APP_HEAP_PTR;size=BOARD_HEAP_SIZE; }
    else if(scene_id==SCENE_SETUP_BG) { parent=*(void**)MEM2APP_HEAP_PTR;size=SETUP_HEAP_SIZE; }
    void *heap=((void*(*)(u32,void*,u32))FN_HEAP_CREATE)(size,parent,flags);
    if(scene_id==SCENE_BOARD)stats.heap=(u32)heap;
    return heap;
}
void copydisp_hook(void *xfb,u32 clear) {
    if(drawing_module && drawing_ready) ((void(*)(void*,u32,void*))module_entry(drawing_module,drawing_module[6]))(xfb,clear,sel_scene);
    else GXCopyDisp(xfb,clear);
    drawing_ready=0;drawing_priority=0;sel_scene=0;
}
/* Settings (priority 1) keeps the frame end even if the board also draws that frame. */
static void asset_draw(void *scene,u8 *asset,u32 original,u32 priority) {
    if(asset) {
        /* 512x384 image at +64: RGB565 (fmt 4, Settings) or RGBA8 (board); GLBG header follows it. */
        u32 tpl=64u+(word(asset+24)==4?393216u:786432u);
        u32 offset=word(asset+tpl+40);
        u32 *h=(u32*)(asset+offset);
        if(offset>tpl && readable((u32)h,64) && h[0]==0x42544d44
           && h[1]>=64 && h[1]<0x20000 && readable((u32)h,h[1])
           && h[2]<h[1] && h[3]<h[1] && h[4]<512
           && h[3]+h[4]*4<=h[1] && h[2]+h[5]<h[1] && h[2]+h[6]<h[1]) {
            if(h[8]!=0x52454c4f) {
                u32 *rel=(u32*)((u8*)h+h[3]);
                for(u32 i=0;i<h[4];++i) {
                    if(rel[i]+h[2]+4>h[1])return;
                    *(u32*)((u8*)h+h[2]+rel[i])+=(u32)h+h[2];
                }
                ((void(*)(void*,u32))FN_DCFlush)(h,h[1]);
                ((void(*)(void*,u32))FN_ICInvalidate)(h,h[1]);
                h[8]=0x52454c4f;
            }
            if(!drawing_ready || priority>=drawing_priority) { drawing_module=h;drawing_priority=priority; }
            drawing_ready=1;
            ((void(*)(void*))module_entry(h,h[5]))(scene);
            return;
        }
    }
    ((void(*)(void*))original)(scene);
}
void board_draw(void *scene) {
    u8 *asset=0;
    if(readable((u32)scene,OFF_BOARD_RESOURCE+4) && *(u32*)scene==BOARD_VTABLE)
        asset=find_asset(*(u32*)((u8*)scene+OFF_BOARD_RESOURCE),"my_BackPic_a.tpl");
    asset_draw(scene,asset,FN_BOARD_DRAW,0);
}
/* Wii Settings background scene (id 21): same asset/module contract, own TPL. */
void setup_draw(void *scene) {
    u8 *asset=0;
    if(readable((u32)scene,0x60) && *(u32*)scene==SETUP_VTABLE)
        asset=find_asset(*(u32*)((u8*)scene+0x5c),"it_BgSetUp_a.tpl");
    asset_draw(scene,asset,FN_SETUP_DRAW,1);
}

/* Data Management selector (scene 19, archive setupSel2 at +0x70): draw as usual, and hand the scene to the frame-end
   module so the Settings module can render its Power Star cards. */
void sel_draw(void *scene) {
    if(readable((u32)scene,0x74) && *(u32*)scene==SEL_VTABLE) sel_scene=scene;
    ((void(*)(void*))FN_SEL_DRAW)(scene);
}

__attribute__((section(".data"))) static u32 *preview_module=0;
/* Low-memory entry: verify the persistent sound-archive module, synchronise its
   code cache once, then dispatch. The compiler shares readable() with GPU code. */
void *globe_open_external(const void*arc,void*buffer,int size,const char*path,u32 off,u32 len){
 u8 *data=*(u8**)((u8*)arc+0x108);u32*h=(u32*)(data+MODULE_SLOT);
 if(!readable((u32)h,128)||h[0]!=0x474c4253||h[1]!=3||h[2]>10000||h[3]<128||h[3]>=128+h[2])return 0;
 preview_module=h;
 if(h[19]!=0x43414348){
  ((void(*)(void*,u32))FN_DCFlush)(h,128+h[2]);
  ((void(*)(void*,u32))FN_ICInvalidate)(h,128+h[2]);h[19]=0x43414348;
 }
 return ((void*(*)(const void*,void*,int,const char*,u32,u32))((u8*)h+h[3]))(arc,buffer,size,path,off,len);
}

/* Only two verified ChannelSelect preview call sites dispatch here.
   The original stop call passes r4=5; the return call passes a name pointer. */
void globe_preview(void *system,u32 arg){
 u32*h=preview_module;
 if(h)((void(*)(void*,u32))((u8*)h+h[26]))(system,arg);
}


/* MKWii Globe GPU player, "MKW look" variant.
 * The scene is rendered by the GPU once per frame, right after the menu's own
 * display copy: Mario Kart Wii's galaxy, earth and halo materials rebuilt as GX
 * scripts in the asset, then one texture copy (with clear) into the board's
 * RGBA8 wallpaper.
 * ChannelSelect's wallpaper texture objects are re-pointed at the same image.
 * All System Menu addresses and offsets come from profile.h. */
#include "profile.h"
typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8; typedef float f32;

struct Stats {u32 magic,calls,renders,asset,phase,tick,remainder,errors,mode,channel,heap,scene,patched,channel_objs,render_ticks,turns;};
__attribute__((section(".data"))) volatile struct Stats stats={.magic=0x474c4f47,.mode=20};
struct BoardStats {u32 magic,calls,background,full,child,layer,syncs;};
__attribute__((section(".data"))) volatile struct BoardStats board_stats={.magic=0x424f5244};

#ifndef BOARD_TEX_FMT
#define BOARD_TEX_FMT 6               /* GX_TF_RGBA8 */
#endif
#define TPL_BYTES (64u + (BOARD_TEX_FMT == 4 ? 393216u : 786432u))
#define GLBG_HEADER 64u
#define MAX_ASSET 0x600000u
#define GALAXY_TURNS 80u                   /* 80 turns of 15 s = 1200 s = 3 galaxy loops (24000 frames @60) */
#define FN_LO 0x81300000u
#define FN_HI 0x81700000u

typedef struct { u32 w[8]; } TexObj;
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

/* Animated texture matrix: dst = base + phase * kp + galaxy_time * kt (3x4, asset-relative dst). */
struct Anim { u32 dst; f32 base[12], kp[12], kt[12]; };

/* Board asset: RGBA8 512x384 TPL followed by the GLBG block
 * (header: magic, version, init script, draw script, anim table {off, count}). */
static u8 *find_asset(void *scene) {
    if (!readable((u32)scene, OFF_BOARD_RESOURCE + 4) || *(u32 *)scene != BOARD_VTABLE) return 0;
    u32 length = 0; u8 *a = find_texture(*(u32 *)((u8 *)scene + OFF_BOARD_RESOURCE), "my_BackPic_a.tpl", 16, &length);
    if (!a || length < TPL_BYTES + GLBG_HEADER || length > MAX_ASSET) return 0;
    if (word(a + 20) != 0x01800200 || word(a + 24) != BOARD_TEX_FMT) return 0;
    u32 image = word(a + 28); if (image != 64 && image != (u32)(a + 64)) return 0;
    u8 *h = a + TPL_BYTES;
    if (word(h) != 0x474c4247 || word(h + 4) != 0x30303032 || word(h + 8) != 1) return 0;
    for (u32 i = 0; i < 3; ++i) {
        u32 off = word(h + 12 + 8 * i), n = word(h + 16 + 8 * i);
        if (i == 2) n *= sizeof(struct Anim);
        if (off & 3 || n & 3 || off >= length || n > length - off) return 0;
    }
    const struct Anim *an = (const struct Anim *)(a + word(h + 28));
    for (u32 k = 0; k < word(h + 32); ++k) if (an[k].dst & 3 || an[k].dst > length - 48) return 0;
    return a;
}

/* GX call script (generated by the build per profile, stored in the asset):
 *   word argc (<= 10), word SDK function address (checked against the menu's code range),
 *   then argc words. Args tagged 0xA------- are asset offsets, otherwise immediate.
 *   Floats: f1 = 0.0, f2/f3 = raw script words 6/7 (only GXInitTexObjLOD reads them). */
typedef void (*GXAny)(u32, u32, u32, u32, u32, u32, u32, u32, u32, u32, f32, f32, f32);

static int run_script(u8 *asset, const u32 *op, const u32 *end) {
    while (op < end) {
        if (op + 2 > end) return 0;
        u32 argc = op[0], fn = op[1]; op += 2;
        if (argc > 10 || op + argc > end || (fn & 3) || fn < FN_LO || fn >= FN_HI) return 0;
        u32 v[10];
        for (u32 i = 0; i < 10; ++i) {
            u32 x = i < argc ? op[i] : 0;
            if ((x >> 28) == 0xA) x = (u32)asset + (x & 0x0fffffff);
            v[i] = x;
        }
        union { u32 u; f32 f; } f2 = {argc > 6 ? op[6] : 0}, f3 = {argc > 7 ? op[7] : 0};
        ((GXAny)fn)(v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9], 0.0f, f2.f, f3.f);
        op += argc;
    }
    return 1;
}

static void animate(u8 *a, f32 p, f32 t) {
    u8 *h = a + TPL_BYTES; const struct Anim *an = (const struct Anim *)(a + word(h + 28));
    for (u32 k = word(h + 32); k--; ++an) {
        f32 *d = (f32 *)(a + an->dst);
        for (u32 i = 0; i < 12; ++i) d[i] = an->base[i] + p * an->kp[i] + t * an->kt[i];
    }
}
#define SCRIPT(a, i) (const u32 *)((a) + word((a) + TPL_BYTES + 12 + 8 * (i))), (const u32 *)((a) + word((a) + TPL_BYTES + 12 + 8 * (i)) + word((a) + TPL_BYTES + 16 + 8 * (i)))

/* Re-point ChannelSelect's wallpaper texture objects (built from its static
 * CMPR TPL) at the board's live RGBA8 image. */
static u8 *find_channel_tpl(u32 scene) {
    if (!readable(scene, OFF_CHANNEL_RESOURCE + 4) || *(u32 *)scene != CHANNEL_VTABLE) return 0;
    return find_texture(*(u32 *)(scene + OFF_CHANNEL_RESOURCE), "my_TV_c_p3.tpl", 14, 0);
}
static void patch_channel(u32 scene, u8 *tpl) {
    u32 image = word(tpl + 28); if (image == 64) image = (u32)(tpl + 64);
    u32 key = (image & 0x3fffffff) >> 5, found = 0;
    if (!readable(scene, CHANNEL_SCAN_BYTES)) return;
    TexObj fresh; GXInitTexObj(&fresh, board_image, 512, 384, BOARD_TEX_FMT, 0, 0, 0);
    for (u32 p = scene; p + 32 <= scene + CHANNEL_SCAN_BYTES; p += 4) {
        u32 *o = (u32 *)p;
        if ((o[3] & 0xffffff) != key || o[2] != 0x00e5fdff || o[5] != 14) continue;
        o[2] = fresh.w[2]; o[3] = fresh.w[3]; o[5] = fresh.w[5]; o[7] = fresh.w[7];
        if (found < 8) patched[found] = p;
        ++found;
    }
    patched_n = found < 8 ? found : 8; patched_key = fresh.w[3];
    stats.channel_objs = found; ++stats.patched;
}
/* True while every texture object we patched still points at the board image. */
static int channel_patch_intact(void) {
    if (!patched_n) return 0;
    for (u32 i = 0; i < patched_n; ++i) if (((u32 *)patched[i])[3] != patched_key) return 0;
    return 1;
}

static u32 rotation_phase(void) {
    u32 now; __asm__ volatile("mftb %0" : "=r"(now));
    u32 elapsed = now - stats.tick; stats.tick = now;
    u32 period = (*(volatile u32 *)0x800000f8) / 4 * 15;          /* 15 s per turn, as in Mario Kart Wii */
    if (elapsed > period) elapsed = 0;                              /* first call / long pause */
    u32 r = stats.remainder + elapsed;                              /* < 2 * period */
    if (r >= period) { r -= period; if (++stats.turns >= GALAXY_TURNS) stats.turns = 0; }
    stats.remainder = r;
    return stats.remainder / (period >> 16);
}

static void render_globe(void) {
    u32 t0; __asm__ volatile("mftb %0" : "=r"(t0));
    f32 vp[6], pj[7]; u32 sx, sy, sw, sh;
    u8 *gx = *(u8 **)GXDATA_PTR;
    u32 gen_mode = *(u32 *)(gx + GXDATA_GENMODE), mat_idx = *(u32 *)(gx + GXDATA_MATIDX);
    GXGetViewportv(vp); GXGetScissor(&sx, &sy, &sw, &sh); GXGetProjectionv(pj);

    GXSetViewport(0, 0, 512, 384, 0, 1);
    f32 p = (f32)stats.phase * (1.0f / 65536);
    animate((u8 *)cur_asset, p, ((f32)stats.turns + p) * (3.0f / GALAXY_TURNS));
    if (!run_script((u8 *)cur_asset, SCRIPT((u8 *)cur_asset, 1))) { ++stats.errors; }

    /* copy to the wallpaper, restoring the cleared EFB the menu expects */
    u8 *rm = GetRenderMode();
    GXSetCopyFilter(0, rm + 26, 0, rm + 50);
    GXSetTexCopySrc(0, 0, 512, 384);
    GXSetTexCopyDst(512, 384, BOARD_TEX_FMT, 0);
    GXCopyTex(board_image, 1);
    GXPixModeSync();
    GXSetCopyFilter(rm[25], rm + 26, 1, rm + 50);
    GXInvalidateTexAll();

    /* restore */
    GXSetViewport(vp[0], vp[1], vp[2], vp[3], vp[4], vp[5]); GXSetScissor(sx, sy, sw, sh);
    GXSetProjectionv(pj);
    GXSetCurrentMtx(mat_idx & 63);
    { u32 f = (gen_mode >> 14) & 3; GXSetCullMode(((f & 1) << 1) | (f >> 1)); }
    GXSetZMode(1, 7, 1); GXSetAlphaUpdate(1); GXSetColorUpdate(1);
    u32 t1; __asm__ volatile("mftb %0" : "=r"(t1)); stats.render_ticks = t1 - t0;
    ++stats.renders;
}

__attribute__((section(".text.entry")))
void globe_draw(void *scene) { ((void (*)(void *))FN_CHANNEL_DRAW)(scene); }

void *create_scene_heap(u32 size, void *parent, u32 flags, u32 scene_id) {
    if (scene_id == SCENE_BOARD) { parent = *(void **)MEM2APP_HEAP_PTR; size = BOARD_HEAP_SIZE; }
    void *heap = ((void *(*)(u32, void *, u32))FN_HEAP_CREATE)(size, parent, flags);
    if (scene_id == SCENE_BOARD) stats.heap = (u32)heap;
    return heap;
}

/* Frame end: replaces the menu's single GXCopyDisp call. */
void copydisp_hook(void *xfb, u32 clear) {
    GXCopyDisp(xfb, clear);
    if (frame_seen && cur_asset) { stats.phase = rotation_phase(); render_globe(); }
    frame_seen = 0;
}

void board_draw(void *scene) {
    u32 board = (u32)scene; ++board_stats.calls; ++stats.calls;
    u8 *asset = find_asset(scene);
    if (asset) {
        /* Texture objects live in the asset: a reload at the same address (e.g. back from
         * Wii Settings) brings back zeroed objects, so init re-runs whenever the mark is gone. */
        u32 *mark = (u32 *)(asset + TPL_BYTES + 36);
        if ((u32)asset != cur_asset || *mark != 0x494e4954) {
            cur_asset = 0; board_image = asset + 64;
            if (run_script(asset, SCRIPT(asset, 0))) { cur_asset = (u32)asset; *mark = 0x494e4954; } else ++stats.errors;
            last_channel = 0; patched_n = 0;
        }
        stats.asset = (u32)asset; frame_seen = 1;
    } else { cur_asset = 0; stats.asset = 0; ++stats.errors; }
    u32 channel = 0;
    if (readable(board, OFF_BOARD_LAYOUT + 4) && *(u32 *)board == BOARD_VTABLE) {
        u32 child = *(u32 *)(board + OFF_SCENE_CHILD);
        for (u32 i = 0; i < 16 && readable(child, OFF_SCENE_ID + 4); ++i) {
            if (*(u32 *)(child + OFF_SCENE_ID) == SCENE_CHANNEL && *(u32 *)child == CHANNEL_VTABLE && !(*(u32 *)(child + OFF_SCENE_FLAGS) & 2)) { channel = child; break; }
            child = *(u32 *)(child + OFF_SCENE_SIBLING);
        }
        stats.scene = channel; board_stats.child = channel;
        if (channel && asset && (channel != last_channel || !channel_patch_intact())) {
            u8 *tpl = find_channel_tpl(channel);
            if (tpl) { patch_channel(channel, tpl); stats.channel = (u32)tpl; last_channel = channel; ++board_stats.syncs; }
        }
        if (channel) {
            u32 manager = *(u32 *)SCENE_MANAGER_PTR;
            if (readable(manager, OFF_MANAGER_LAYER + 4)) {
                u32 layer = *(u32 *)(manager + OFF_MANAGER_LAYER); board_stats.layer = layer;
                if (layer == 1 && *(u32 *)(board + OFF_BOARD_ACTIVE)) {
                    void *layout = *(void **)(board + OFF_BOARD_LAYOUT);
                    if (readable((u32)layout, 0x18)) {
                        ((void (*)(u32))FN_GX_SETUP)(0); ((void (*)(void *))FN_LAYOUT_DRAW)(layout); ++board_stats.background;
                    }
                }
                return;
            }
        }
    }
    board_stats.child = 0; ++board_stats.full;
    ((void (*)(void *))FN_BOARD_DRAW)(scene);
}

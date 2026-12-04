/* Wii Settings background module: static galaxy + giant rotating Luma.
 * Lives inside the replaced it_BgSetUp_a.tpl (RGBA8 512x384 render target + GLBG + this module
 * + 'SLUM' data). The low loader relocates it and calls:
 *   h[5] setup_scene(scene)    instead of the scene's draw method (vtable slot 0x8165b124)
 *   h[6] setup_frame(xfb,clr)  instead of the frame-end GXCopyDisp, in frames where setup_scene ran
 * Draw path identical to the hardware-proven Live Buttons renderer (POS_XY S16 Q4, VAT7). */
#include "profile.h"
typedef unsigned int u32; typedef int s32; typedef unsigned short u16; typedef unsigned char u8; typedef float f32;
typedef struct { u32 w[8]; } TexObj;
#define GXF(name, ret, args) static ret (*const name) args = (ret (*) args)(FN_##name)
GXF(GXSetViewport, void, (f32, f32, f32, f32, f32, f32));
GXF(GXGetViewportv, void, (f32 *));
GXF(GXSetScissor, void, (u32, u32, u32, u32));
GXF(GXGetScissor, void, (u32 *, u32 *, u32 *, u32 *));
GXF(GXSetProjectionv, void, (const f32 *));
GXF(GXGetProjectionv, void, (f32 *));
GXF(GXSetCurrentMtx, void, (u32));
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
GXF(GXInvalidateVtxCache, void, (void));
GXF(GXCallDisplayList, void, (const void *, u32));
GXF(GXCopyDisp, void, (void *, u32));
GXF(GetRenderMode, u8 *, (void));
#define FN_SETUP_ORIGINAL_DRAW FN_SETUP_DRAW
#define MANAGER_GLOBAL 0x81089008u
#define TPL_BYTES (64u + 393216u)      /* RGB565 512x384 render target */

static int readable(u32 a, u32 n) {
    if (a >= 0x80000000 && a < 0x81800000) return n <= 0x81800000 - a;
    if (a >= 0x90000000 && a < 0x93400000) return n <= 0x93400000 - a;
    return 0;
}
static u32 word(const u8 *p) { return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3]; }

/* Same lookup the loader used: the scene's archive resource -> our TPL. */
static u8 *find_texture(u32 resource, const char *name, u32 name_size) {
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
        return archive + offset;
    }
    return 0;
}

__attribute__((section(".data"))) static u8 *cur_asset = 0;
__attribute__((section(".data"))) static u32 *cur_data = 0;
__attribute__((section(".data"))) static u32 visible = 0;

static u32 *setup_data(u8 *asset) {
    u32 *module = (u32 *)(asset + word(asset + TPL_BYTES + 40));
    u32 off = module[9];
    if (!off || off > 0x400000) return 0;
    u32 *h = (u32 *)(asset + off);
    return h[0] == 0x534c554d && h[1] == 1 && h[2] < 0x200000 ? h : 0;
}

static int run_script(u32 *h, u32 offset, u32 bytes) {
    if (offset > h[2] || bytes > h[2] - offset) return 0;
    const u32 *p = (const u32 *)((u8 *)h + offset), *end = (const u32 *)((u8 *)p + bytes);
    typedef void (*Call)(u32, u32, u32, u32, u32, u32, u32, u32, f32, f32, f32);
    while (p < end) {
        if (end - p < 2) return 0;
        u32 count = *p++, fn = *p++, v[8];
        if (count > 8 || end - p < count || fn < 0x81300000 || fn >= 0x81700000 || (fn & 3)) return 0;
        for (u32 i = 0; i < 8; i++) {
            u32 value = i < count ? p[i] : 0;
            if ((value >> 28) == 0xa) { value &= 0x0fffffff; if (value >= h[2]) return 0; value += (u32)h; }
            v[i] = value;
        }
        ((Call)fn)(v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], 0, 0, 0);
        p += count;
    }
    return 1;
}

typedef struct { f32 depth; u32 triangle; } Sort;
static void sort_tris(Sort *v, int lo, int hi) {
    int i = lo, j = hi; f32 pivot = v[(lo + hi) / 2].depth;
    while (i <= j) {
        while (v[i].depth < pivot) i++;
        while (v[j].depth > pivot) j--;
        if (i <= j) { Sort t = v[i]; v[i++] = v[j]; v[j--] = t; }
    }
    if (lo < j) sort_tris(v, lo, j);
    if (i < hi) sort_tris(v, i, hi);
}
static short clamp16(int value) { return value > 32767 ? 32767 : value < -32768 ? -32768 : (short)value; }

/* Integer (Q14) spin about the model's Y axis, projected into the 512x384 target. */
static void project(u32 *h, u32 *model, f32 sine, f32 cosine, int s14, int c14, int cx, int cy, int kx, int ky) {
    u8 *base = (u8 *)h;
    for (u32 m = 0; m < model[1]; m++) {
        u32 *desc = (u32 *)(base + model[0]) + m * 32;
        u8 *source = base + desc[0], *output = base + desc[2];
        u32 nt = desc[1] / 3; u16 *indices = (u16 *)(base + desc[8]);
        Sort *sort = (Sort *)(base + desc[4]); f32 *centres = (f32 *)(base + desc[22]);
        for (u32 t = 0; t < nt; t++) {
            sort[t].depth = -sine * centres[t * 3] + cosine * centres[t * 3 + 2];
            sort[t].triangle = t;
        }
        if (nt > 1) sort_tris(sort, 0, (int)nt - 1);
        u8 *cache = base + desc[23]; f32 *coeff = (f32 *)(desc + 9);
        int k[12]; u32 env = 0;
        for (u32 t = 0; t < 3; t++) if (desc[5 + t]) {
            env |= 1u << t;
            for (u32 j = 0; j < 4; j++) k[t * 4 + j] = (int)(coeff[t * 4 + j] * 8192.0f);
        }
        for (u32 v = 0; v < desc[21]; v++) {
            short *p = (short *)(source + v * 20), *q = (short *)(cache + v * 20);
            int x = p[0], y = p[1], z = p[2], nx = p[3], ny = p[4], nz = p[5];
            x = (c14 * x + s14 * z) >> 14; nx = (c14 * nx + s14 * nz) >> 14;
            q[0] = clamp16(cx + ((kx * x) >> 14));
            q[1] = clamp16(cy - ((ky * y) >> 14));
            ((u32 *)q)[1] = ((u32 *)p)[3];
            int u0 = clamp16(p[8] * 2), w0 = clamp16(p[9] * 2);
            for (u32 t = 0; t < 3; t++) {
                if (env & (1u << t)) {
                    q[4 + t * 2] = clamp16(((nx * k[t * 4]) >> 14) + k[t * 4 + 2]);
                    q[5 + t * 2] = clamp16(((ny * k[t * 4 + 1]) >> 14) + k[t * 4 + 3]);
                } else { q[4 + t * 2] = (short)u0; q[5 + t * 2] = (short)w0; }
            }
        }
        for (u32 t = 0; t < nt; t++) {
            u16 *tri = indices + sort[t].triangle * 3;
            short *a = (short *)(cache + tri[0] * 20), *b = (short *)(cache + tri[1] * 20), *c = (short *)(cache + tri[2] * 20);
            int area = ((int)b[0] - a[0]) * ((int)c[1] - a[1]) - ((int)c[0] - a[0]) * ((int)b[1] - a[1]);
            if ((desc[26] == 2 && area < 0) || (desc[26] == 1 && area > 0) || desc[26] == 3) {
                u32 *dst = (u32 *)(output + 32 + t * 60);
                for (u32 j = 0; j < 15; j++) dst[j] = 0;
                continue;
            }
            for (u32 j = 0; j < 3; j++) {
                u32 *src = (u32 *)(cache + tri[j] * 20), *dst = (u32 *)(output + 32 + (t * 3 + j) * 20);
                dst[0] = src[0]; dst[1] = src[1]; dst[2] = src[2]; dst[3] = src[3]; dst[4] = src[4];
            }
        }
        ((void (*)(void *, u32))FN_DCFlush)(output, desc[3]);
    }
}

static int draw_model(u32 *h, u32 *model, f32 sine, f32 cosine) {
    u8 *base = (u8 *)h;
    if (model[1] > 8) return 0;
    Sort parts[8];
    for (u32 m = 0; m < model[1]; m++) {
        u32 *desc = (u32 *)(base + model[0]) + m * 32; f32 *c = (f32 *)(desc + 27);
        parts[m].depth = -sine * c[0] + cosine * c[2]; parts[m].triangle = m;
    }
    for (u32 m = 1; m < model[1]; m++) {
        Sort item = parts[m]; int j = (int)m - 1;
        while (j >= 0 && parts[j].depth > item.depth) { parts[j + 1] = parts[j]; j--; }
        parts[j + 1] = item;
    }
    for (u32 m = 0; m < model[1]; m++) {
        u32 *desc = (u32 *)(base + model[0]) + parts[m].triangle * 32;
        if (!run_script(h, desc[24], desc[25])) return 0;
    }
    return 1;
}

/* Advances a 16-bit phase over `seconds`, from the time base (bus clock / 4). */
static u32 advance(u32 *remainder, u32 elapsed, u32 seconds) {
    u32 period = (*(volatile u32 *)0x800000f8) / 4 * seconds;
    u32 r = *remainder + elapsed;
    while (r >= period) r -= period;
    *remainder = r;
    return r / (period >> 16);
}
static void trig(u32 *h, u32 index, f32 *s, f32 *c) {
    f32 *t = (f32 *)((u8 *)h + h[11]); u32 i = index >> 8, n = (i + 1) & 255; f32 f = (index & 255) / 256.0f;
    *s = t[i * 2] + f * (t[n * 2] - t[i * 2]); *c = t[i * 2 + 1] + f * (t[n * 2 + 1] - t[i * 2 + 1]);
}

#define NCARDS 6
static void render(u32 *h, u8 *target, u8 **cards) {
    u32 now; __asm__ volatile("mftb %0" : "=r"(now));
    u32 elapsed = now - h[25]; h[25] = now;
    if (elapsed > (*(volatile u32 *)0x800000f8) / 4) elapsed = 0;      /* first frame / long pause */
    f32 sine, cosine, bs, bc;
    trig(h, advance(&h[26], elapsed, h[18]), &sine, &cosine);
    trig(h, advance(&h[27], elapsed, h[19]), &bs, &bc);
    int s14 = (int)(sine * 16384.0f), c14 = (int)(cosine * 16384.0f);
    int cy = (int)h[13] + (int)(bs * (f32)(int)h[17]);

    f32 vp[6], pj[7]; u32 sx, sy, sw, sh;
    u8 *gx = *(u8 **)GXDATA_PTR;
    u32 gen_mode = *(u32 *)(gx + GXDATA_GENMODE), mat_idx = *(u32 *)(gx + GXDATA_MATIDX);
    u32 old_vcd_lo = *(u32 *)(gx + 0x14), old_vcd_hi = *(u32 *)(gx + 0x18), old_normal = *(u32 *)(gx + 0x524);
    u32 old_vat7[3] = {*(u32 *)(gx + 0x38), *(u32 *)(gx + 0x58), *(u32 *)(gx + 0x78)};
    GXGetViewportv(vp); GXGetScissor(&sx, &sy, &sw, &sh); GXGetProjectionv(pj);

    GXSetViewport(0, 0, (f32)h[15], (f32)h[16], 0, 1);
    GXInvalidateVtxCache();
    if (!run_script(h, h[5], h[6])) h[24]++;
    u32 *luma = (u32 *)((u8 *)h + h[22]);
    project(h, luma, sine, cosine, s14, c14, (int)h[12], cy, (int)h[28], (int)h[14]);
    if (!draw_model(h, luma, sine, cosine)) h[24]++;

    u8 *rm = GetRenderMode();
    GXSetCopyFilter(0, rm + 26, 0, rm + 50);
    GXSetTexCopySrc(0, 0, h[15], h[16]);
    GXSetTexCopyDst(h[15], h[16], 4, 0);     /* RGB565: opaque background, half the memory */
    GXCopyTex(target, 1);
    GXPixModeSync();
    /* Data Management cards: both Power Stars side by side in the freshly cleared EFB
     * (copy clear colour has alpha 0, as for the Live Buttons), each copied as the top
     * 256x144 of its RGB5A3 256x200 card; the static label plate below stays untouched. */
    /* Up to NCARDS cards, in passes of 4 through the 2x2 scratch grid: each copy clears its slot,
     * so the next pass starts from a clean EFB. */
    u32 any = 0;
    for (u32 i = 0; i < NCARDS; i++) any |= (u32)cards[i];
    if (any) {
        trig(h, advance(&h[10], elapsed, h[9]), &sine, &cosine);
        s14 = (int)(sine * 16384.0f); c14 = (int)(cosine * 16384.0f);
        for (u32 pass = 0; pass < NCARDS; pass += 4) {
            u32 drawn = 0;
            for (u32 i = pass; i < pass + 4 && i < h[8] && i < NCARDS; i++) {
                u32 *card = (u32 *)((u8 *)h + h[7]) + i * 6;
                u32 model[2] = {card[0], card[1]};
                if (!cards[i]) continue;
                project(h, model, sine, cosine, s14, c14, (int)card[2], (int)card[3], (int)card[4], (int)card[5]);
                if (!draw_model(h, model, sine, cosine)) h[24]++;
                drawn = 1;
            }
            if (!drawn) continue;
            for (u32 i = pass; i < pass + 4 && i < NCARDS; i++) if (cards[i]) {
                u32 s = i & 3;
                GXSetTexCopySrc((s & 1) * 256, (s >> 1) * 144, 256, 144);
                GXSetTexCopyDst(256, 144, 5, 0);
                GXCopyTex(cards[i], 1);
                GXPixModeSync();
            }
        }
        h[30]++;
    }
    GXSetCopyFilter(rm[25], rm + 26, 1, rm + 50);
    GXInvalidateTexAll();

    /* Restore: same as the globe player, plus the VCD/VAT7 shadow state of the button renderer. */
    *(u32 *)(gx + 0x14) = old_vcd_lo; *(u32 *)(gx + 0x18) = old_vcd_hi; *(u32 *)(gx + 0x524) = old_normal;
    *(u32 *)(gx + 0x38) = old_vat7[0]; *(u32 *)(gx + 0x58) = old_vat7[1]; *(u32 *)(gx + 0x78) = old_vat7[2];
    gx[0x5fb] |= 0x80; *(u32 *)(gx + 0x5fc) |= 0x18;
    GXInvalidateVtxCache();
    GXCallDisplayList((u8 *)h + h[31], 32);
    GXSetViewport(vp[0], vp[1], vp[2], vp[3], vp[4], vp[5]); GXSetScissor(sx, sy, sw, sh);
    GXSetProjectionv(pj);
    GXSetCurrentMtx(mat_idx & 63);
    { u32 f = (gen_mode >> 14) & 3; GXSetCullMode(((f & 1) << 1) | (f >> 1)); }
    GXSetZMode(1, 7, 1); GXSetAlphaUpdate(1); GXSetColorUpdate(1);
    h[23]++;
}

__attribute__((section(".text.entry")))
void setup_scene(void *scene) {
    ((void (*)(void *))FN_SETUP_ORIGINAL_DRAW)(scene);
    /* The menu draws each scene once per layer; any layer-1 pass this frame makes it visible
     * (cleared only at the frame end), so a later layer-0 pass cannot hide it again. */
    u8 *asset = find_texture(*(u32 *)((u8 *)scene + 0x5c), "it_BgSetUp_a.tpl", 16);
    if (!asset) return;
    u32 *h = setup_data(asset);
    if (!h) return;
    /* A reloaded archive brings a fresh blob (h[20] == 0): re-create its texture objects. */
    if (!h[20]) {
        if (!run_script(h, h[3], h[4])) { h[24]++; return; }
        ((void (*)(void *, u32))FN_DCFlush)(h, h[2]);
        h[20] = 1;
    }
    visible = 1;                                      /* the scene only exists while its menu is shown */
    h[29]++;                                          /* diagnostic: scene draw calls */
    /* h[30]: card renders */
    cur_asset = asset; cur_data = h;
}

/* Card TPL written by the build: one RGB5A3 256x200 image, data at +64. */
static u8 *card_texture(u32 resource, const char *name, u32 name_size) {
    u8 *t = find_texture(resource, name, name_size);
    if (!t || !readable((u32)t, 64) || word(t + 0x14) != ((200u << 16) | 256u) || word(t + 0x18) != 5 || (word(t + 0x1c) != 64 && word(t + 0x1c) != (u32)t + 64)) return 0;   /* the menu binds TPL offsets to absolute pointers */
    return t + 64;
}
void setup_frame(void *xfb, u32 clear, void *sel) {
    GXCopyDisp(xfb, clear);
    u8 *cards[NCARDS] = {0, 0, 0, 0, 0, 0};
    if (sel && readable((u32)sel, 0x74) && *(u32 *)sel == SEL_VTABLE) {
        u32 resource = *(u32 *)((u8 *)sel + 0x70);
        cards[0] = card_texture(resource, "it_Savedata_a.tpl", 18);
        cards[1] = card_texture(resource, "it_Channel_a.tpl", 17);
        cards[2] = card_texture(resource, "it_DataManage_a.tpl", 20);   /* Wii only: Settings top menu */
        cards[3] = card_texture(resource, "it_Setting_a.tpl", 17);
#ifndef NO_SAVE_CARDS          /* A/B test switch (build_live.py --no-save-cards) */
        cards[4] = card_texture(resource, "it_DataWii_a.tpl", 17);      /* Wii only: Save Data page */
        cards[5] = card_texture(resource, "it_DataCube_a.tpl", 18);
#endif
    }
    /* Selector state machine at +SEL_STATE (measured on Wii 4.3E and vWii 5.2.0E): per screen
     * appear / idle / leave = 1,2,3 (Settings top, Wii only), 4,5,6 (Data Management),
     * 7,8,9 (Save Data, Wii only). While the screen is torn down the menu frees and reuses the
     * archive holding the card textures (Wii Settings browser crash), so cards are written only in
     * the states below, and only the shown screen's pair. */
    {
        u32 keep = 99;
        if (sel && readable((u32)sel, SEL_STATE + 4)) {
            u32 s = *(u32 *)((u8 *)sel + SEL_STATE);
            /* Logged on Wii 4.3E: 1-9 = appear/idle/leave of Settings top, Data Management, Save Data;
             * 0xA / 0xB = coming back into Settings top / Data Management; coming back from an inner
             * menu recreates the selector and replays 1..8 (about 3 s). 0xC -> 0xD -> 0x11 tear the
             * screen down (the archive is then freed): never write there. Without writes during the
             * replay and the 0xA/0xB returns, the cards show their stored first frame, then jump. */
            keep = (s >= 1 && s <= 3) || s == 0xA ? 2 : (s >= 4 && s <= 6) || s == 0xB ? 0 : (s >= 7 && s <= 9) ? 4 : 99;
        }
        for (u32 i = 0; i < NCARDS; i++) if (i != keep && i != keep + 1) cards[i] = 0;
    }
    if (visible && cur_data) render(cur_data, cur_asset + 64, cards);
    visible = 0;
}

void *memcpy(void *d, const void *s, unsigned int n) { u8 *a = d; const u8 *b = s; while (n--) *a++ = *b++; return d; }
void *memset(void *d, int c, unsigned int n) { u8 *a = d; while (n--) *a++ = (u8)c; return d; }

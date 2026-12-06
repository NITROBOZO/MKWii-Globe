/* Comet Observatory test: GLBG header +44 = position matrix (3x4), +48 = 'OBSV',
 * +52 = params (x0, y0, scale, zscale, sin pitch, cos pitch, x aspect). Spin round the vertical axis. */
static f32 obs_sin(f32 x) {   /* |x| <= pi */
    f32 x2 = x * x;
    return x * (1.0f - x2 * (1.0f / 6) * (1.0f - x2 * (1.0f / 20) * (1.0f - x2 * (1.0f / 42) * (1.0f - x2 * (1.0f / 72)))));
}
static void obs_update(u8 *a, f32 turn) {
    u8 *h = a + TPL_BYTES;
    if (word(h + 48) != 0x4f425356u) return;
    f32 *M = (f32 *)(a + word(h + 44)); const f32 *k = (const f32 *)(a + word(h + 52));
    f32 ang = turn * 6.2831853f - 3.14159265f, ac = ang + 1.5707963f;
    if (ac > 3.14159265f) ac -= 6.2831853f;
    f32 s = obs_sin(ang), c = obs_sin(ac), S = k[2], Sx = k[2] * k[6], Z = k[3], sp = k[4], cp = k[5];
    M[0] = Sx * c;      M[1] = 0;       M[2] = Sx * s;      M[3] = k[0];
    M[4] = -S * sp * s; M[5] = -S * cp; M[6] = S * sp * c;  M[7] = k[1];
    M[8] = -Z * cp * s; M[9] = Z * sp;  M[10] = Z * cp * c; M[11] = 0;
}

/* One model per channel page, laid out as a carousel: model k sits k board widths to the right, and the row
 * slides with the channel grid. GLBG +56 = table (count, then per model: script offset, script bytes, params
 * offset), +60 = 'PAGE'. Channel-grid scene (vWii 6.1.0, chpage_watch.py): +0xCC page (0..3, updated when a
 * scroll ends), +0xC0 scroll state (1 idle, 12/14 scrolling right, 11/13 scrolling left). The grid itself moves
 * one page with smoothstep(frame/20) (measured with scroll_find.py), which is reproduced here frame by frame.
 * Regular Wii 4.3 (decomp ipl::scene::ChannelSelect, measured on v514 in Dolphin): the class has one int less
 * before mCurrentPage, so page = +0xC8 (+0xCC is mMaxPages there), thumb half-size = +0xD0/+0xD4, and the state enum
 * has one entry less, so every scroll state is 1 lower (next page 11/13, previous 10/12, drag 26/25).
 * build_live.py defines the Wii values; the defaults are the vWii ones. */
#ifndef OFF_CHANNEL_PAGE
#define OFF_CHANNEL_PAGE 0xCC
#endif
#define OFF_CHANNEL_SCROLL 0xC0
#ifndef CHANNEL_STATE_BIAS
#define CHANNEL_STATE_BIAS 0                          /* added to the state before comparing with the vWii codes */
#endif
#ifndef OFF_CHANNEL_THUMB
#define OFF_CHANNEL_THUMB 0xD4                        /* mChanThumbOff_X, _Y */
#endif
#define OBS_SPACING 512.0f
static u32 obs_init, obs_tick, obs_page, obs_from = 0xffffffffu;
static f32 obs_pos;
static void obs_write_m(f32 *M, const f32 *k, f32 turn, f32 dx) {
    f32 ang = turn * 6.2831853f - 3.14159265f, ac = ang + 1.5707963f;
    if (ac > 3.14159265f) ac -= 6.2831853f;
    f32 s = obs_sin(ang), c = obs_sin(ac), S = k[2], Sx = k[2] * k[6], Z = k[3], sp = k[4], cp = k[5];
    M[0] = Sx * c;      M[1] = 0;       M[2] = Sx * s;      M[3] = k[0] + dx;
    M[4] = -S * sp * s; M[5] = -S * cp; M[6] = S * sp * c;  M[7] = k[1];
    M[8] = -Z * cp * s; M[9] = Z * sp;  M[10] = Z * cp * c; M[11] = 0;
}
static void obs_write(u8 *a, const f32 *k, f32 turn, f32 dx) { obs_write_m((f32 *)(a + word(a + TPL_BYTES + 44)), k, turn, dx); }
static u32 obs_frame, obs_cur, obs_next, obs_rng;
static void obs_draw(u8 *a, const u32 *tab, u32 i, f32 turn, f32 off) {
    if (off <= -1.0f || off >= 1.0f) return;
    const u32 *e = tab + 1 + 3 * i;
    obs_write(a, (const f32 *)(a + e[2]), turn, off * OBS_SPACING);
    if (!run_script(a, (const u32 *)(a + e[0]), (const u32 *)(a + e[0] + e[1]))) ++stats.errors;
}
static u32 obs_random(u32 n, u32 avoid) {                               /* xorshift seeded by the timebase */
    u32 now; __asm__ volatile("mftb %0" : "=r"(now));
    obs_rng ^= now; if (!obs_rng) obs_rng = 0x9e3779b9u;
    for (u32 k = 0; k < 8; ++k) {
        obs_rng ^= obs_rng << 13; obs_rng ^= obs_rng >> 17; obs_rng ^= obs_rng << 5;
        u32 r = obs_rng % n;
        if (r != avoid || n < 2) return r;
    }
    return (avoid + 1) % n;
}
/* ---- Planet pool (GLBG +60 = 'POOL'): the planets live in the theme file after the U8 archive, at a fixed offset
 * (build_obs.build_pool), and are streamed into 3 RAM slots: on screen, next to the right, next to the left.
 * Hardware rules (from the menu's own nand::File::readBlock_ and our music reader, both proven on the console):
 * only the menu's ES wrappers (its single /dev/es handle), absolute seeks, synchronous, small reads; the content is
 * opened and closed around every read, so nothing stays open when the board is freed. The first model is preloaded before its first draw; subsequent reads wait for
 * the startup warm-up and do not run during a page scroll. Read-only: nothing is ever written to the NAND. */
GXF(ES_Open, int, (u32));
GXF(ES_Read, int, (int, void *, u32));
GXF(ES_Seek, int, (int, int, u32));
GXF(ES_Close, int, (int));
GXF(DCInvalidateRange, void, (void *, u32));
#define PL_SLOTS 3
#define PL_LAST_PAGE 3                                   /* channel pages 0..3 */
#define PL_NONE 0xffffu
#define PL_CONTENT_MAX 15
static const u32 *pl_idx;                             /* (offset in the pool, size) per planet, in the board asset */
static int pl_io_slot = -1;
static u32 pl_state, pl_n, pl_base, pl_chunk, pl_io_size, pl_io_off, pl_io_done, pl_frames, pl_fails, pl_dir;
static u32 pl_content = 1, pl_content_ok;             /* the theme is content index 1 on a console */
static u32 pl_planet[PL_SLOTS], pl_ok[PL_SLOTS], pl_drawn[PL_SLOTS], pl_hist[8], pl_hn;
static u32 pl_cur = 0, pl_right = 1, pl_left = 2;
static volatile u32 pl_diag[4];                       /* last step, last result, content index, reads (for Dolphin) */
/* A failed read is retried (same chunk) after a growing pause, never abandoned: on the console ES can refuse for a
 * while when the menu is busy with the NAND. HARDWARE DIAGNOSTIC: while the last read failed, the planet on screen is
 * drawn smaller: 40% = open failed, 60% = seek failed, 80% = read failed/short, 50% = wrong data. */
static u32 pl_err, pl_wait;
static u32 pl_boot_pending;
static volatile u32 pl_boot_diag[4]; /* selected entry, ready, slot, ready frame */
static void pl_fail(u32 why) {
    pl_err = why; ++pl_fails;
    u32 f = pl_fails < 5 ? pl_fails : 5; pl_wait = pl_frames + (15u << f);    /* 0.5 s .. 8 s */
}
/* The ES descriptor: on the console, opening and closing the content for every read ran out of handles after one
 * planet (STREAM3 test). So the content is opened once and kept, like the music reader does: preferably the music
 * reader's own descriptor (GLBS module, Reader at h + h[9]: ready, OSMutex, fd, file position), used under its mutex
 * and left marked "position unknown" so the music seeks again; otherwise our own, kept open. */
GXF(OSInitMutex, void, (void *));
GXF(OSLockMutex, void, (void *));
GXF(OSUnlockMutex, void, (void *));
struct pl_reader { u32 ready, mutex[6]; int fd; u32 physical; };
static int pl_fd = -1;
static u32 pl_step_size;
static struct pl_reader *pl_music(void) {
    u32 *h = *(u32 *volatile *)PREVIEW_MODULE_PTR;
    if (!h || !readable((u32)h, 128) || h[0] != 0x474c4253u || h[1] != 3 || h[9] < 128 || h[9] > 0x10000) return 0;
    struct pl_reader *r = (struct pl_reader *)((u8 *)h + h[9]);
    if (!readable((u32)r, sizeof *r) || r->ready != 1) return 0;
    return r;
}
static void pl_step(u8 *const *slot) {                /* one chunk of the current read */
    if (pl_frames < pl_wait) return;
    u8 *dst = slot[pl_io_slot] + pl_io_done;
    /* adaptive read size: the read blocks this frame, so keep it near 1.5-3 ms (timebase 60.75 MHz on Wii / vWii) */
    if (pl_step_size < 2048 || pl_step_size > pl_chunk) pl_step_size = 4096 < pl_chunk ? 4096 : pl_chunk;
    u32 n = pl_io_size - pl_io_done; if (n > pl_step_size) n = pl_step_size;
    u32 t0; __asm__ volatile("mftb %0" : "=r"(t0));
    struct pl_reader *mr = pl_music();
    if (mr) OSLockMutex(mr->mutex);
    int fd = mr ? mr->fd : pl_fd, opened = 0, r, why = 1;
    if (fd < 0) { fd = ES_Open(pl_content); opened = fd >= 0; }
    r = fd;
    if (fd >= 0) {
        r = ES_Seek(fd, (int)(pl_base + pl_io_off + pl_io_done), 0); why = 2;
        if (r >= 0) { r = ES_Read(fd, dst, n); why = 3; }
    }
    if (r == (int)n) DCInvalidateRange(dst, n);
    int bad = r == (int)n && !pl_io_done && (word(dst) != 0x504c4e54u || word(dst + 8) != pl_io_size);
    if (opened) {
        if (r == (int)n && !bad) { if (mr) mr->fd = fd; else pl_fd = fd; }   /* keep it */
        else ES_Close(fd);                            /* wrong content (Dolphin harness: theme is an extra one) */
    }
    if (mr) { mr->physical = ~0u; OSUnlockMutex(mr->mutex); }
    u32 t1; __asm__ volatile("mftb %0" : "=r"(t1));
    u32 us = (t1 - t0) / 61;
    if (us > 3000 && pl_step_size > 2048) pl_step_size >>= 1;
    else if (us < 1500 && pl_step_size < pl_chunk) pl_step_size <<= 1;
    pl_diag[0] = (u32)why; pl_diag[1] = (u32)r; pl_diag[2] = pl_content; ++pl_diag[3];
    if (!pl_content_ok && opened == 0 && fd >= 0 && (r != (int)n || bad)) { pl_fail(r != (int)n ? (u32)why : 4); return; }
    if (!pl_content_ok && (r != (int)n || bad)) {
        /* first read: not our theme file (the Dolphin harness installs the theme as an extra content): next index */
        if (++pl_content > PL_CONTENT_MAX) { pl_content = 1; pl_fail(r != (int)n ? (u32)why : 4); }
        return;
    }
    if (r != (int)n) { pl_fail((u32)why); return; }
    if (bad) { pl_fail(4); return; }
    pl_content_ok = 1; pl_err = 0; pl_fails = 0;
    if ((pl_io_done += n) < pl_io_size) return;
    pl_ok[pl_io_slot] = 1; pl_io_slot = -1; pl_diag[0] = 9; GXInvalidateTexAll();
}
static int pl_used(u32 p) {
    for (u32 s = 0; s < PL_SLOTS; ++s) if (pl_planet[s] == p) return 1;
    for (u32 i = 0; i < 8; ++i) if (pl_hist[i] == p) return 1;
    return 0;
}
static u32 pl_pick(void) {
    for (u32 k = 0; k < 24; ++k) { u32 r = obs_random(pl_n, PL_NONE); if (!pl_used(r)) return r; }
    for (u32 r = 0; r < pl_n; ++r) if (!pl_used(r)) return r;
    return obs_random(pl_n, pl_planet[pl_cur]);
}
static void pl_shown(u32 p) { pl_hist[pl_hn++ & 7] = p; }
/* Planet animations (build_obs.planet_blob): header +32 = table offset, +36 = count; entry = dst, src, words,
 * samples, loop frames, kind. Samples span one loop [0, loop] inclusive. kind 0: copy the nearest sample (colours,
 * show/hide display-list words in the script), 1: interpolated floats (texture matrices), 2: interpolated 3x4 joint
 * delta, multiplied by the planet's model matrix (moving parts). */
static void pl_animate(u8 *s, const f32 *M, const f32 *kp) {
    const u32 *h = (const u32 *)s, *e = (const u32 *)(s + h[8]);
    for (u32 k = h[9]; k--; e += 8) {
        u32 n = e[2], ns = e[3], total = e[4], kind = e[5];
        if (kind == 3) {          /* env map: uv = 0.5 + 0.5 * scale * (normal . screen right / down), live rotation */
            const f32 *sc = (const f32 *)(s + e[1]); f32 *d = (f32 *)(s + e[0]);
            f32 ix = 0.5f * sc[0] / (kp[2] * kp[6]), iy = 0.5f * sc[1] / kp[2];
            d[0] = M[0] * ix; d[1] = M[1] * ix; d[2] = M[2] * ix; d[3] = 0.5f;
            d[4] = M[4] * iy; d[5] = M[5] * iy; d[6] = M[6] * iy; d[7] = 0.5f;
            continue;
        }
        if (!total || ns < 2 || n > 12) continue;
        f32 pos = (f32)(pl_frames % total) * (f32)(ns - 1) / (f32)total;
        u32 i = (u32)pos; f32 fr = pos - (f32)i;
        if (i >= ns - 1) { i = ns - 2; fr = 1.0f; }
        if (kind == 0) {
            if (fr >= 0.5f) ++i;
            const u32 *a = (const u32 *)(s + e[1]) + i * n; u32 *d = (u32 *)(s + e[0]);
            for (u32 j = 0; j < n; ++j) d[j] = a[j];
            continue;
        }
        const f32 *a = (const f32 *)(s + e[1]) + i * n, *b = a + n; f32 t[12], *d = (f32 *)(s + e[0]);
        for (u32 j = 0; j < n; ++j) t[j] = a[j] + (b[j] - a[j]) * fr;
        if (kind == 1) { for (u32 j = 0; j < n; ++j) d[j] = t[j]; continue; }
        if (n != 12) continue;
        for (u32 r = 0; r < 3; ++r)
            for (u32 c = 0; c < 4; ++c)
                d[4 * r + c] = M[4 * r] * t[c] + M[4 * r + 1] * t[4 + c] + M[4 * r + 2] * t[8 + c] + (c == 3 ? M[4 * r + 3] : 0.0f);
    }
}
static void pl_draw(u8 *s, u32 slot, f32 turn, f32 off) {
    if (off <= -1.0f || off >= 1.0f || !pl_ok[slot]) return;
    const u32 *h = (const u32 *)s;
    obs_write_m((f32 *)(s + h[6]), (const f32 *)(s + h[5]), turn, off * OBS_SPACING);
    if (pl_err) {                                     /* hardware diagnostic, see pl_fail */
        static const f32 k[5] = {1.0f, 0.4f, 0.6f, 0.8f, 0.5f};
        f32 *m = (f32 *)(s + h[6]), q = k[pl_err < 5 ? pl_err : 4];
        for (u32 r = 0; r < 3; ++r) { m[4 * r] *= q; m[4 * r + 1] *= q; m[4 * r + 2] *= q; }
    }
    pl_animate(s, (const f32 *)(s + h[6]), (const f32 *)(s + h[5]));
    if (!run_script(s, (const u32 *)(s + h[3]), (const u32 *)(s + h[3] + h[4]))) ++stats.errors;
    pl_drawn[slot] = pl_frames;
}
static void pl_models(u8 *a, const u32 *tab, f32 turn, int dir, u32 pg) {
    u8 *slot[PL_SLOTS]; u32 bytes = tab[1];
    for (u32 i = 0; i < PL_SLOTS; ++i) slot[i] = a + tab[2 + i];
    ++pl_frames;
    if (!pl_state) {                                  /* slot 0 holds the start planet from the build */
        for (u32 i = 0; i < 8; ++i) pl_hist[i] = PL_NONE;
        pl_planet[0] = tab[2 + PL_SLOTS]; pl_ok[0] = word(slot[0]) == 0x504c4e54u;
        pl_planet[1] = pl_planet[2] = PL_NONE; pl_ok[1] = pl_ok[2] = 0;
        pl_shown(pl_planet[0]);
        pl_n = tab[3 + PL_SLOTS]; pl_base = tab[4 + PL_SLOTS]; pl_chunk = tab[5 + PL_SLOTS]; pl_idx = tab + 6 + PL_SLOTS;
        pl_state = (pl_n >= 4 && pl_chunk >= 32 && !(pl_chunk & 31) && !(pl_base & 31)) ? 1 : 2;  /* count 0: no ES calls */
        if (pl_state == 1) {
            /* Choose once per new menu instance. The embedded fallback is never
               shown while the random first model is loaded before its first draw. */
            u32 first=obs_random(pl_n,PL_NONE), size=pl_idx[2*first+1];
            if (size<=bytes && !(size&31) && !(pl_idx[2*first]&31)) {
                pl_planet[0]=first;pl_ok[0]=0;pl_io_slot=0;
                pl_io_off=pl_idx[2*first];pl_io_size=size;pl_io_done=0;
                pl_hist[0]=first;pl_boot_pending=1;
                pl_boot_diag[0]=first;pl_boot_diag[1]=0;pl_boot_diag[2]=0;
            }
        }
    }
    if (pl_boot_pending) {
        dir=0;
        /* Startup-only preload: complete the selected model before the first
           live background copy. Keep the existing chunk sizes, ES mutex and
           absolute seeks. Stop on failure/backoff; do not spin on an IOS error. */
        for (u32 reads=0; pl_io_slot>=0 && reads<bytes/2048+PL_CONTENT_MAX+2; ++reads) {
            if (pl_frames<pl_wait) break;
            pl_step(slot);
            if (pl_err) break;
        }
    } else if (pl_io_slot >= 0 && pl_state == 1 && !dir && pl_frames > 300) pl_step(slot); /* later models stream after warm-up */
    if (pl_boot_pending) {
        if (!pl_ok[pl_cur]) { obs_from=0xffffffffu; return; }
        pl_boot_pending=0;pl_boot_diag[1]=1;pl_boot_diag[2]=pl_cur;pl_boot_diag[3]=pl_frames;
    }
    if (pl_state != 1) dir = 0;                       /* no pool: the start planet just stays */
    if (!dir) {
        if (obs_from != 0xffffffffu && pl_state == 1) {   /* a scroll finished: rotate the slots */
            u32 c = pl_cur;
            if (pl_dir == 1) { pl_cur = pl_right; pl_right = pl_left; pl_left = c; }
            else             { pl_cur = pl_left; pl_left = pl_right; pl_right = c; }
            /* the planet just left behind is replaced too: only the one that slid in stays */
            if ((int)c != pl_io_slot) { pl_planet[c] = PL_NONE; pl_ok[c] = 0; }
            pl_shown(pl_planet[pl_cur]);
        }
        obs_from = 0xffffffffu;
        pl_draw(slot[pl_cur], pl_cur, turn, 0.0f);
    } else {
        if (obs_from == 0xffffffffu) {
            obs_from = pg; obs_frame = 0; pl_dir = dir > 0 ? 1 : 0;
            u32 opp = pl_dir ? pl_left : pl_right;        /* not seen during this scroll: refresh it right away */
            if (pl_state == 1 && (int)opp != pl_io_slot) { pl_planet[opp] = PL_NONE; pl_ok[opp] = 0; }
        }
        else ++obs_frame;
        f32 x = (f32)obs_frame * (1.0f / 20.0f);       /* menu: smoothstep over 20 frames */
        if (x > 1.0f) x = 1.0f;
        f32 sm = x * x * (3.0f - 2.0f * x), d = (f32)dir;
        u32 in = pl_dir ? pl_right : pl_left;
        pl_draw(slot[pl_cur], pl_cur, turn, -d * sm);
        pl_draw(slot[in], in, turn, d * (1.0f - sm));
    }
    /* refill: one planet at a time, never into a slot the GPU may still be reading (drawn in the last 3 frames) */
    if (pl_state == 1 && pl_io_slot < 0) {
        /* the page on screen first (after fast scrolls it can be empty), then the sides */
        for (u32 k = 0; k < 3; ++k) {
            u32 s = k == 0 ? pl_cur : k == 1 ? pl_right : pl_left;
            if (k == 1 && pg >= PL_LAST_PAGE) continue;          /* no page on that side: nothing can slide in */
            if (k == 2 && pg == 0) continue;
            if (pl_planet[s] != PL_NONE || pl_frames - pl_drawn[s] < 3) continue;
            u32 p = pl_pick(), off = pl_idx[2 * p], size = pl_idx[2 * p + 1];
            if (size > bytes || size & 31 || off & 31) { pl_state = 2; break; }   /* build error, never on a good file */
            pl_planet[s] = p; pl_ok[s] = 0;
            pl_io_slot = (int)s; pl_io_off = off; pl_io_size = size; pl_io_done = 0;
            break;
        }
    }
}

#ifdef OBS_THUMB_SCALE
/* Smaller channel thumbnails (layout: slots beside the planet). The menu draws a thumbnail at its slot pane's centre
   (ChannelObj::calcNormal sets the thumbnail layout's root translate) but at a fixed size: layout::Object::calc()
   resets the root scale to the aspect adjust every frame, and the clip/zoom half-size mChanThumbOff_X/Y (scene
   +0xD4/+0xD8, 64x48 or 85x48) is a constant. So: the half-size is scaled once per scene, and each thumbnail /
   cursor layout gets its own view matrix V0 * (scale s about its root position), applied at draw time
   (nw4r DrawInfo flag MultipleViewMtxOnDraw: Pane::LoadMtx multiplies the view in, CalculateMtx leaves it out). */
#define OBJ_DRAWINFO 0x298                             /* layout::Object.mDrawInfo: +4 view MTX34, +0x50 flags */
static f32 obs_view0[12]; static u32 obs_view0_ok;
#ifdef OBS_THUMB_PREDICT
/* Wii 4.3 (measured on v514 in Dolphin, lag_probe.py): this code runs ~1 ms BEFORE the menu moves the channel panes for
   the frame that is then drawn, so a view built from the root translate is one frame behind. While the grid moves (page
   scroll: up to 65 units/frame; channel menu <-> calendar) the scaled thumbnail then trails its frame and its clip by
   (1 - s) * speed, ~20 units. So the centre is predicted per ChannelObj from its last two moves (2nd order: the menu
   moves with a smoothstep, a cubic, so the error stays ~2 units at the start/end of a move). A jump (> 300 units, e.g.
   a page restore) is not predicted. */
#define PRED_N 72
static struct { u32 obj, tick; f32 x, y, dx, dy, px, py; } obs_pred[PRED_N];
static u32 obs_pred_tick;
static void obs_predict(u32 obj, f32 *px, f32 *py) {
    static const u16 l[2] = {0x30, 0x48};                          /* thumbnail, else cursor layout */
    u32 ref = 0;
    for (u32 k = 0; k < 2 && !ref; ++k) {
        u32 o = *(u32 *)(obj + l[k]), r;
        if (o && readable(o, 0x18) && (r = *(u32 *)(o + 0x14)) && readable(r, 0x38)) ref = r;
    }
    if (!ref) return;
    f32 x = *(f32 *)(ref + 0x2C), y = *(f32 *)(ref + 0x30);
    u32 j, freej = PRED_N;
    for (j = 0; j < PRED_N && obs_pred[j].obj != obj; ++j)
        if (freej == PRED_N && obs_pred_tick - obs_pred[j].tick > 1) freej = j;  /* not seen in the last frame */
    int known = j < PRED_N && obs_pred_tick - obs_pred[j].tick == 1;
    if (j == PRED_N) { if (freej == PRED_N) return; j = freej; }
    f32 dx = 0, dy = 0, p = 0, q = 0;
    if (known) {
        dx = x - obs_pred[j].x; dy = y - obs_pred[j].y;
        if (dx > 300.0f || dx < -300.0f || dy > 300.0f || dy < -300.0f) dx = dy = 0;   /* a jump, not a move */
        else { p = dx + (dx - obs_pred[j].dx); q = dy + (dy - obs_pred[j].dy); }
    }
    obs_pred[j].obj = obj; obs_pred[j].tick = obs_pred_tick; obs_pred[j].x = x; obs_pred[j].y = y;
    obs_pred[j].dx = dx; obs_pred[j].dy = dy; obs_pred[j].px = p; obs_pred[j].py = q;
    *px = p; *py = q;
}
/* Exact grid moves (measured on v514 in Dolphin, state_vs_move.py): the whole channel grid is moved by two panes of the
   scene layout (RootPane > N_Ch > N_ChAll), along a smoothstep curve sm(c/N) = 3x^2 - 2x^3:
   - page scroll: N_ChAll.translate.x 0 -> -+640 * sm(c/20), c = 1..19 (next page: negative), then back to 0 while the
     menu re-assigns the pages (the thumbnails reach the full 640 * global x scale and stay). It starts one frame after
     the state turns 13 (next) / 12 (previous); drag scroll 26 / 25 likewise.
   - calendar: N_Ch.translate.y -30 + 423 * sm(c/17) while opening (state 5, starts one frame after it), the reverse
     while closing (state 2, after ~5 frames at the top whose start is not known in advance).
   obs_grid_move gives the global move of the grid in the frame about to be drawn (pane value -> c on the curve ->
   next point), and 0 if the grid is not on one of these curves (then obs_predict's guess is used). */
static f32 obs_smooth(f32 x) { return x * x * (3.0f - 2.0f * x); }
/* The frame corners sample the board background at their actual screen positions.
   Reconstructing UVs from a cached rest pose plus page offsets applies an offset
   twice to neighbouring/reassigned pages and can retain an offset across scene
   recreation. The current global matrix already includes page and calendar motion.
   RootPane spans the 608 x 456 menu coordinate system (including aspect scaling). */
static void obs_frame_uv(u32 fr, f32 w, f32 h, u32 root) {
    if (!readable(fr, 0xEC) || !readable(root, 0xB4) || *(u8 *)(fr + 0xE5) < 2) return;
    u32 tc = *(u32 *)(fr + 0xE8);
    if (!tc || !readable(tc, 64) || w <= 0 || h <= 0) return;
    const f32 *M = (const f32 *)(fr + 0x84), *R = (const f32 *)(root + 0x84);
    f32 sx = 608.0f * R[0], sy = 456.0f * R[5];
    if (sx == 0 || sy == 0) return;
    f32 *uv = (f32 *)(tc + 32);
    for (u32 k = 0; k < 4; ++k) {
        f32 x = (k & 1 ? 0.5f : -0.5f) * w, y = (k & 2 ? -0.5f : 0.5f) * h;
        uv[2*k] = 0.5f + (M[0]*x + M[1]*y + M[3] - R[3]) / sx;
        uv[2*k+1] = 0.5f - (M[4]*x + M[5]*y + M[7] - R[7]) / sy;
    }
}
static u32 obs_child(u32 p, char c3, char c4) {                /* child "N_Ch" + c4 (0 = "N_Ch", 'A' = "N_ChAll") */
    if (!p || !readable(p, 0xC4)) return 0;
    u32 n = *(u32 *)(p + 0x14);
    for (u32 g = 0; g < 32 && n && n != p + 0x14 && readable(n - 4, 0xC4); ++g, n = *(u32 *)n) {
        const char *nm = (const char *)(n - 4 + 0xB4);
        if (nm[0] == 'N' && nm[1] == '_' && nm[2] == 'C' && nm[3] == c3 && nm[4] == c4) return n - 4;
    }
    return 0;
}
static int obs_on_curve(f32 a, f32 span, u32 steps, u32 *c) {   /* a = span * sm(c/steps) for some c (0..steps)? */
    for (u32 k = 0; k <= steps; ++k) {
        f32 d = span * obs_smooth((f32)k / (f32)steps) - a;
        if (d > -0.05f && d < 0.05f) { *c = k; return 1; }
    }
    return 0;
}
/* also gives the two panes' values for the coming frame (*pv: N_ChAll.x, *po: N_Ch.y + 30; the current ones when the
   move is unknown); N_ChAll snaps back to 0 at the end of a page scroll, the thumbnails do not (*gx). */
static int obs_grid_move(u32 scene, f32 *gx, f32 *gy, f32 *pv, f32 *po) {
    u32 ly = *(u32 *)(scene + 0x68), root = 0;
    *gx = *gy = *pv = *po = 0;
    if (ly && readable(ly, 0x18)) root = *(u32 *)(ly + 0x14);
    u32 nch = obs_child(root, 'h', 0), nall = obs_child(nch, 'h', 'A');
    if (!nch || !nall) return 0;
    u32 st = *(u32 *)(scene + OFF_CHANNEL_SCROLL), c;
    f32 sx = *(f32 *)(root + 0x84), sy = *(f32 *)(root + 0x84 + 20);
    f32 v = *(f32 *)(nall + 0x2C), a = v < 0 ? -v : v, o = *(f32 *)(nch + 0x30) + 30.0f;
    *pv = v; *po = o;
#ifdef OBS_THUMBS_IN_DRAW
    /* called from board_draw, i.e. after the menu's calc of the frame being drawn: everything is current, no move to
       predict (this also covers the first frame of a rebuilt scene and frames the menu waits before moving) */
    (void)st; (void)c; (void)sx; (void)sy; (void)a;
    return 1;
#endif
    if (a < 0.01f) {                                             /* pages at rest: a scroll starts now? */
        f32 d = 640.0f * obs_smooth(1.0f / 20);
        if (st == 13 || st == 26) { *gx = -d * sx; *pv = -d; }
        else if (st == 12 || st == 25) { *gx = d * sx; *pv = d; }
    } else {
        if (!obs_on_curve(a, 640.0f, 20, &c) || c >= 20) return 0;
        f32 n = 640.0f * obs_smooth((f32)(c + 1) / 20), sg = v < 0 ? -1.0f : 1.0f;
        *gx = (n - a) * sg * sx; *pv = c + 1 >= 20 ? 0.0f : n * sg;
    }
    if (o < 0.01f && o > -0.01f) {                               /* grid at its height: the calendar opens now? */
        if (st == 5) { *po = 423.0f * obs_smooth(1.0f / 17); *gy = *po * sy; }
    } else {
        if (!obs_on_curve(o, 423.0f, 17, &c)) return 0;
        f32 n = o;
        if (st == 5) { if (c < 17) n = 423.0f * obs_smooth((f32)(c + 1) / 17); }
        else if (c > 0 && c < 17) n = 423.0f * obs_smooth((f32)(c - 1) / 17);   /* closing */
        else if (c == 17) return 0;                              /* waiting at the top: start unknown */
        *gy = (n - o) * sy; *po = n;
    }
    return 1;
}
#endif
static void obs_thumbs(u32 scene) {
    const f32 s = OBS_THUMB_SCALE;
    if (!readable(scene, 0xF4)) return;
    f32 *off = (f32 *)(scene + OFF_CHANNEL_THUMB);
    /* stock half-size -> scaled, once per scene. setChannelScissor adds a fixed 1-pixel margin, which the stock frame
       overlay (Picture_0x, 1 unit taller than a cell per side) exactly covers; the per-slot frames are scaled, so the clip
       loses the unscaled part of that margin, otherwise banner parts just outside the visible area leak as lines. */
    /* (scissor edges are truncated to whole pixels plus that margin: up to ~2.3 px past the frame copy). The clip is
       kept 2.5 units inside the scaled frame on every side, as the stock clip is horizontally (85 vs 87.5). */
    if (off[1] == 48.0f) { off[0] = off[0] * s - 2.5f; off[1] = off[1] * s - 2.5f; }
    u32 obj = *(u32 *)(scene + 0x58); u32 link = *(u16 *)(scene + 0x62);   /* mChanList: head, link offset */
#ifdef OBS_THUMB_PREDICT
    ++obs_pred_tick;
    f32 gmx, gmy, gpv, gpo; int gmv = obs_grid_move(scene, &gmx, &gmy, &gpv, &gpo);   /* exact grid move, when known */
#endif
    for (u32 i = 0; i < 64 && obj && readable(obj, 0x4C); ++i) {
        static const u16 lyt[4] = {0x30, 0x38, 0x40, 0x48};             /* thumb, no-disk, disk, cursor layouts */
#ifdef OBS_THUMB_PREDICT
        f32 px = 0, py = 0; obs_predict(obj, &px, &py);
        if (gmv) { px = gmx; py = gmy; }
        for (u32 j = 0; j < PRED_N; ++j) if (obs_pred[j].obj == obj) { obs_pred[j].px = px; obs_pred[j].py = py; break; }
#endif
        for (u32 k = 0; k < 4; ++k) {
            u32 o = *(u32 *)(obj + lyt[k]);
            if (!o || !readable(o, OBJ_DRAWINFO + 0x54)) continue;
            u32 root = *(u32 *)(o + 0x14);                             /* Object.mLayout(+4).mpRootPane(+0x10) */
            if (!root || !readable(root, 0x38)) continue;
            f32 *v = (f32 *)(o + OBJ_DRAWINFO + 4); u8 *flag = (u8 *)(o + OBJ_DRAWINFO + 0x50);
            if (!(*flag & 0x80)) {                                     /* first time: keep the menu's view matrix */
                if (!obs_view0_ok) { for (u32 j = 0; j < 12; ++j) obs_view0[j] = v[j]; obs_view0_ok = 1; }
                *flag |= 0x80;
            }
            const f32 *V = obs_view0, *t = (const f32 *)(root + 0x2C);
#ifdef OBS_THUMB_PREDICT
            f32 tx = (t[0] + px) * (1.0f - s), ty = (t[1] + py) * (1.0f - s);
#else
            f32 tx = t[0] * (1.0f - s), ty = t[1] * (1.0f - s);        /* A = [s 0 0 tx; 0 s 0 ty; 0 0 1 0] */
#endif
            for (u32 r = 0; r < 3; ++r) {
                const f32 *a = V + 4 * r; f32 *d = v + 4 * r;
                d[0] = a[0] * s; d[1] = a[1] * s; d[2] = a[2];
                d[3] = a[0] * tx + a[1] * ty + a[3];
            }
        }
        if (!readable(obj + link, 8)) break;
        obj = *(u32 *)(obj + link + 4);
    }
#ifdef OBS_HIDE_EMPTY_FRAMES
    /* Empty-slot frames (owner report 2026-12-05, Wii v514): the per-slot frames Picture_0k_NN (channel_layout.py
       slot_frames, children of Picture_00..04 under N_Ch/N_ChAll of the scene layout) fill their corners with the page
       background, which lines up with the screen only while the grid is still, so an empty slot's frame is invisible at
       rest but shows as an outline while pages scroll or the calendar opens. Every slot has a ChannelObj; an empty one
       has no thumbnail file (+0x2C) and is not the disc channel (scene +0x90). Its frame is the Picture_0k_NN pane at
       the same global position as its base pane (+0x28). Empty -> size 0 (draws nothing), else the frame's size back.
       (The visible flag is no use: the menu sets it again every frame after this runs; the size it never touches.) */
    {
        static f32 fw, fh;                                   /* frame size, learnt from the layout as built */
        u32 lroot = 0, ly = *(u32 *)(scene + 0x68), disc = *(u32 *)(scene + 0x90);
        if (ly && readable(ly, 0x18)) lroot = *(u32 *)(ly + 0x14);
        /* pane: +0x14 child list (next at node+0, node = child+4, end = pane+0x14), +0x4C size, +0x84 global MTX34,
           +0xB4 name. Path: RootPane > N_Ch > N_ChAll > Picture_0k (k 0..4) > Picture_0k_NN */
        u32 p = lroot;
        for (u32 depth = 0; depth < 2 && p && readable(p, 0xC4); ++depth) {      /* RootPane -> N_Ch -> N_ChAll */
            u32 n = *(u32 *)(p + 0x14), q = 0;
            for (u32 g = 0; g < 32 && n && n != p + 0x14 && readable(n - 4, 0xC4); ++g, n = *(u32 *)n) {
                const char *nm = (const char *)(n - 4 + 0xB4);
                if (nm[0] == 'N' && nm[1] == '_' && nm[2] == 'C' && nm[3] == 'h' && (depth ? nm[4] == 'A' : nm[4] == 0)) { q = n - 4; break; }
            }
            p = q;
        }
        f32 fdx = 0, fdy = 0, tdx = 0, tdy = 0;     /* predicted moves this frame: frames (with the panes), thumbnails */
#ifdef OBS_THUMB_PREDICT
        {   /* frames move with N_ChAll / N_Ch (which snap back at the end of a page scroll), thumbnails do not */
            u32 nch = obs_child(lroot, 'h', 0), nall = obs_child(nch, 'h', 'A');
            if (nch && nall) {
                fdx = (gpv - *(f32 *)(nall + 0x2C)) * *(f32 *)(lroot + 0x84);
                fdy = (gpo - (*(f32 *)(nch + 0x30) + 30.0f)) * *(f32 *)(lroot + 0x84 + 20);
            }
            if (gmv) { tdx = gmx; tdy = gmy; } else { tdx = fdx; tdy = fdy; }
        }
#endif
        if (p) {
            u32 n = *(u32 *)(p + 0x14);
            for (u32 g = 0; g < 48 && n && n != p + 0x14 && readable(n - 4, 0xC4); ++g, n = *(u32 *)n) {
                u32 fp = n - 4; const char *nm = (const char *)(fp + 0xB4);
                if (nm[0] != 'P' || nm[7] != '_' || nm[8] != '0' || nm[9] < '0' || nm[9] > '4' || nm[10]) continue;
                u32 c = *(u32 *)(fp + 0x14);
                for (u32 h = 0; h < 16 && c && c != fp + 0x14 && readable(c - 4, 0xC4); ++h, c = *(u32 *)c) {
                    u32 fr = c - 4; f32 *sz = (f32 *)(fr + 0x4C);
                    if (!fw && sz[0] > 0 && sz[1] > 0) { fw = sz[0]; fh = sz[1]; }
                    /* where this frame and each thumbnail are drawn in the coming frame (the menu re-assigns the pages
                       when a page scroll ends, so matching on the current positions is one frame late there) */
                    f32 x = *(f32 *)(fr + 0x84 + 12) + fdx, y = *(f32 *)(fr + 0x84 + 28) + fdy;
                    /* no thumbnail there (yet: the first frames of a rebuilt scene, calendar closing) = nothing to frame */
                    u32 empty = 1, o2 = *(u32 *)(scene + 0x58);
                    for (u32 i = 0; i < 64 && o2 && readable(o2, 0x34); ++i, o2 = *(u32 *)(o2 + link + 4)) {
                        u32 tl = *(u32 *)(o2 + 0x30), b;
                        if (!tl || !readable(tl, 0x18) || !(b = *(u32 *)(tl + 0x14)) || !readable(b, 0x38)) continue;
                        f32 dx = *(f32 *)(b + 0x2C) + tdx - x, dy = *(f32 *)(b + 0x30) + tdy - y;
                        if (dx > -1.0f && dx < 1.0f && dy > -1.0f && dy < 1.0f) { empty = !*(u32 *)(o2 + 0x2C) && o2 != disc; break; }
                        if (!readable(o2 + link, 8)) break;
                    }
                    if (empty) { sz[0] = 0; sz[1] = 0; }
                    else if (fw && !sz[0]) { sz[0] = fw; sz[1] = fh; }
                    if (!empty) obs_frame_uv(fr, fw, fh, lroot);
                }
            }
        }
    }
#endif
#ifdef OFF_SCENE_DISK_EXTRA
#ifndef OBS_DISC_DX
    /* the clip is kept 2.5 units inside the scaled frame (x aspect 1.37) plus the 1-pixel scissor margin, so the scaled
       tile's edge sits a little further in than a plain scale: move the disc right so it just touches the tile
       (owner, 2026-12-05: 0 left a few pixels of gap, 4 overlapped the channel by a few pixels) */
#define OBS_DISC_DX 2.0f
#endif
    /* Wii 4.3: the inserted disc that peeks out of the Disc Channel tile belongs to scene layouts (mpNoDiskLayout +0x84,
       mpDiskInOutLyt +0x9C), not to the ChannelObj. The menu puts their root on the disc tile's centre (stock and SMG,
       measured on v514 in Dolphin), so they get the same treatment as the thumbnails: scaled about their own root, and
       the disc stays half under the tile's left edge as on the stock tile. */
    if (obs_view0_ok) {
        static const u16 extra[2] = OFF_SCENE_DISK_EXTRA;
        f32 px = 0, py = 0;                                  /* the disc ChannelObj's predicted move (see obs_predict) */
#ifdef OBS_THUMB_PREDICT
        for (u32 j = 0; j < PRED_N; ++j)
            if (obs_pred[j].obj == *(u32 *)(scene + 0x90) && obs_pred[j].tick == obs_pred_tick) { px = obs_pred[j].px; py = obs_pred[j].py; break; }
#endif
        for (u32 k = 0; k < 2; ++k) {
            u32 o = *(u32 *)(scene + extra[k]), root;
            if (!o || !readable(o, OBJ_DRAWINFO + 0x54)) continue;
            if (!(root = *(u32 *)(o + 0x14)) || !readable(root, 0x38)) continue;
            const f32 *t = (const f32 *)(root + 0x2C);
            f32 tx = (t[0] + px) * (1.0f - s), ty = (t[1] + py) * (1.0f - s);
            f32 *v = (f32 *)(o + OBJ_DRAWINFO + 4); u8 *flag = (u8 *)(o + OBJ_DRAWINFO + 0x50);
            *flag |= 0x80;
            for (u32 r = 0; r < 3; ++r) {
                const f32 *a = obs_view0 + 4 * r; f32 *d = v + 4 * r;
                d[0] = a[0] * s; d[1] = a[1] * s; d[2] = a[2];
                d[3] = a[0] * tx + a[1] * ty + a[3] + (r == 0 ? OBS_DISC_DX : 0.0f);
            }
        }
    }
#endif
}
#endif
/* Message board (calendar): day scrolls slide planets like channel pages. Found in Dolphin (v610 EUR): the board
   scene's +0x60 is 5 while a day is shown and 4 while a day scrolls (2: channel menu, 3: leaving); its day-arrows
   child scene (vtable BOARD_DAYS_VTABLE) has +0xF4 set while the next-day arrow is active and +0xF8 for previous. */
#ifndef BOARD_DAYS_VTABLE
#define BOARD_DAYS_VTABLE 0x8164f248u
#endif
/* Wii 4.3 (v514, board_watch.py 2026-12-05): the arrow flags are 8 bytes further, +0xFC next, +0x100 previous */
#ifndef BOARD_DAYS_NEXT
#define BOARD_DAYS_NEXT 0xF4
#define BOARD_DAYS_PREV 0xF8
#endif
static u32 obs_board; static int obs_bdir;               /* board scene (set in board_draw), direction of the scroll */
static int obs_board_dir(void) {
    u32 b = obs_board;
    if (!b || !readable(b, 0x64)) { obs_bdir = 0; return 0; }
    if (*(u32 *)(b + 0x60) != 4) { obs_bdir = 0; return 0; }
    if (!obs_bdir) {                                     /* a day scroll starts: next unless the previous arrow is on */
        obs_bdir = 1;
        u32 c = *(u32 *)(b + 8);
        for (u32 i = 0; i < 16 && c && readable(c, BOARD_DAYS_PREV + 4); ++i, c = *(u32 *)(c + 0xC))
            if (*(u32 *)c == BOARD_DAYS_VTABLE) { if (*(u32 *)(c + BOARD_DAYS_PREV) && !*(u32 *)(c + BOARD_DAYS_NEXT)) obs_bdir = -1; break; }
    }
    return obs_bdir;
}
static void obs_models(u8 *a, f32 turn) {
    u8 *h = a + TPL_BYTES;
    u32 mode = word(h + 60);
    if (word(h + 48) != 0x4f425356u || (mode != 0x50414745u && mode != 0x504f4f4cu)) return;   /* 'OBSV', 'PAGE'/'POOL' */
    const u32 *tab = (const u32 *)(a + word(h + 56)); u32 n = tab[0] & 0xffffu, random = tab[0] >> 31;
    if (!n) return;
    u32 scene = stats.scene;
    int dir = 0; u32 pg = obs_page;
#if defined(OBS_THUMB_SCALE) && !defined(OBS_THUMBS_IN_DRAW)
    if (scene) obs_thumbs(scene);
#endif
    if (scene && readable(scene, OFF_CHANNEL_PAGE + 4)) {
        u32 sc = *(u32 *)(scene + OFF_CHANNEL_SCROLL) + CHANNEL_STATE_BIAS; pg = *(u32 *)(scene + OFF_CHANNEL_PAGE);
        /* 11-14: page scroll (buttons / pointer at the edge); 27/28: page change while dragging a channel */
        dir = (sc == 12 || sc == 14 || sc == 28) ? 1 : (sc == 11 || sc == 13 || sc == 27) ? -1 : 0;
        if (pg > 63) { pg = obs_page; dir = 0; }
    }
    else if (!scene && obs_board) { dir = obs_board_dir(); pg = 1; }   /* calendar: days have both sides */
    if (mode == 0x504f4f4cu) { pl_models(a, tab, turn, dir, pg); obs_page = pg; return; }
    if (random) {
        /* random mode: the planet on screen stays; each page scroll slides in a random different one */
        if (!dir) {
            if (obs_from != 0xffffffffu) obs_cur = obs_next;               /* scroll finished */
            obs_from = 0xffffffffu;
            if (obs_cur >= n) obs_cur = 0;
            obs_draw(a, tab, obs_cur, turn, 0.0f);
        } else {
            if (obs_from == 0xffffffffu) { obs_from = pg; obs_frame = 0; obs_next = obs_random(n, obs_cur); }
            else ++obs_frame;
            f32 x = (f32)obs_frame * (1.0f / 20.0f);                       /* menu: smoothstep over 20 frames */
            if (x > 1.0f) x = 1.0f;
            f32 sm = x * x * (3.0f - 2.0f * x), d = (f32)dir;
            obs_draw(a, tab, obs_cur, turn, -d * sm);
            obs_draw(a, tab, obs_next, turn, d * (1.0f - sm));
        }
        obs_page = pg;
        return;
    }
    /* page mode: model k belongs to page k */
    if (pg < n) {
        if (!dir) { obs_from = 0xffffffffu; obs_pos = (f32)pg; }
        else {
            if (obs_from == 0xffffffffu) { obs_from = pg; obs_frame = 0; }
            else ++obs_frame;
            f32 x = (f32)obs_frame * (1.0f / 20.0f);
            if (x > 1.0f) x = 1.0f;
            int to = (int)obs_from + dir;
            if (to < 0 || to >= (int)n) to = (int)obs_from;
            obs_pos = (f32)obs_from + (f32)(to - (int)obs_from) * x * x * (3.0f - 2.0f * x);
        }
        obs_page = pg;
    }
    for (u32 i = 0; i < n; ++i) obs_draw(a, tab, i, turn, (f32)i - obs_pos);
}

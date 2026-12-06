/* Clock-area NW4R TextBox outline. No extra fonts or hooks across frames.
   Pane global matrix +0x84, TextBox text colours +0xD8/+0xDC, DrawSelf vtable
   slot +0x18. These match the menu's native TextBox on Wii and vWii. */
struct date_outline_scope { u32 n, pane[3], original[3]; };
static u32 date_outline_vtable[32], date_outline_native_vtable;
static void (*date_outline_native_draw)(void *, const void *);
static volatile u32 menu_title_outline_stats[2]; /* panes, draws */
static volatile u32 date_outline_stats[4]; /* scopes, panes, draws, restore errors */

static void date_outline_draw(void *object, const void *info) {
    u32 p = (u32)object;
    f32 *M = (f32 *)(p + 0x84);
    u32 *col = (u32 *)(p + 0xD8), top = col[0], bottom = col[1];
    f32 x = M[3], y = M[7];
    static const signed char offsets[8][2] = {
        {-1,-1},{0,-1},{1,-1},{-1,0},{1,0},{-1,1},{0,1},{1,1}
    };
    ++date_outline_stats[2];
    if (*(const char *)(p+0xB4+2)=='W') ++menu_title_outline_stats[1];
    col[0] = top & 255u; col[1] = bottom & 255u; /* black; retain native alpha */
    for (u32 i = 0; i < 8; ++i) {
        M[3] = x + 1.5f * (f32)offsets[i][0];
        M[7] = y + 1.5f * (f32)offsets[i][1];
        /* Native DrawSelf reloads this matrix and retains font, tags and fades. */
        date_outline_native_draw(object, info);
    }
    M[3] = x; M[7] = y; col[0] = top; col[1] = bottom;
    date_outline_native_draw(object, info);
}

static void date_outline_begin(u32 layout, struct date_outline_scope *scope) {
    scope->n = 0;
    if (!layout || !readable(layout, 0x18)) return;
    u32 root = *(u32 *)(layout + 0x14);
    if (!root || !readable(root, 0xD4)) return;
    ++date_outline_stats[0];
    u32 stack[128], count = 1; stack[0] = root;
    for (u32 visited = 0; count && visited < 2048; ++visited) {
        u32 p = stack[--count];
        if (!readable(p, 0xD4)) continue;
        const char *name = (const char *)(p + 0xB4);
        int date_name=name[0]=='T' && name[1]=='_' && name[2]=='D' &&
            name[3]=='a' && name[4]=='y' && name[5]=='_' && name[6]>='a' && name[6]<='c' && name[7]==0;
        int title_name=name[0]=='T' && name[1]=='_' && name[2]=='W' && name[3]=='i' && name[4]=='i' &&
            name[5]=='M' && name[6]=='e' && name[7]=='n' && name[8]=='u' && name[9]==0;
        if (scope->n < 3 && (date_name || title_name) && readable(p,0x100)) {
            u32 vt = *(u32 *)p;
            if (!date_outline_native_vtable && readable(vt, sizeof date_outline_vtable)) {
                for (u32 i=0;i<32;++i) date_outline_vtable[i]=((const u32 *)vt)[i];
                date_outline_native_draw=(void (*)(void *,const void *))date_outline_vtable[6];
                date_outline_vtable[6]=(u32)date_outline_draw;
                date_outline_native_vtable=vt;
            }
            if (vt == date_outline_native_vtable) {
                u32 i=scope->n++;
                scope->pane[i]=p;scope->original[i]=vt;
                *(u32 *)p=(u32)date_outline_vtable;
                ++date_outline_stats[1];
                if (title_name) ++menu_title_outline_stats[0];
            }
        }
        u32 node=*(u32 *)(p+0x14);
        for (u32 i=0;i<100 && node && node!=p+0x14 && count<128;++i) {
            if (!readable(node-4,0xD4)) break;
            stack[count++]=node-4; node=*(u32 *)node;
        }
    }
}

static void date_outline_end(struct date_outline_scope *scope) {
    for (u32 i=0;i<scope->n;++i) {
        u32 *pane=(u32 *)scope->pane[i];
        if (*pane!=(u32)date_outline_vtable) ++date_outline_stats[3];
        *pane=scope->original[i];
    }
    /* Restored at the end of the draw scope or frame, before Settings/calendar
       teardown can free either the layout or this module. */
}

/* ChannelSelect draws its clock after board_draw returns. Keep its title hook
   only until the existing frame-end hook, which runs before scene teardown. */
static struct date_outline_scope menu_title_scope;
static void menu_title_outline_end(void) {
    date_outline_end(&menu_title_scope);
    menu_title_scope.n=0;
}
static void menu_title_outline_begin(u32 channel) {
    menu_title_outline_end();
    if (readable(channel,OFF_MENU_TITLE_LAYOUT+4))
        date_outline_begin(*(u32 *)(channel+OFF_MENU_TITLE_LAYOUT),&menu_title_scope);
}

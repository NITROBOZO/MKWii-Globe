GXF(GXDrawDone,void,(void));
/* Live button drawing module. Resources and mutable state belong to the board asset. */
GXF(GXCallDisplayList,void,(const void*,u32));
GXF(GXInvalidateVtxCache,void,(void));
GXF(GXSetTevKAlphaSel,void,(u32,u32));
GXF(GXLoadPosMtxImm,void,(const f32*,u32));
GXF(GXLoadNrmMtxImm,void,(const f32*,u32));
GXF(GXSetProjection,void,(const f32*,u32));
GXF(GXSetCurrentMtx,void,(u32));
GXF(GXClearVtxDesc,void,(void));
GXF(GXSetVtxDesc,void,(u32,u32));
GXF(GXSetVtxAttrFmt,void,(u32,u32,u32,u32,u32));
GXF(GXSetNumTexGens,void,(u32));
GXF(GXSetNumChans,void,(u32));
GXF(GXSetNumIndStages,void,(u32));
GXF(GXSetNumTevStages,void,(u32));
GXF(GXSetTevDirect,void,(u32));
GXF(GXSetTevSwapMode,void,(u32,u32,u32));
GXF(GXSetTevOrder,void,(u32,u32,u32,u32));
GXF(GXSetTevColorIn,void,(u32,u32,u32,u32,u32));
GXF(GXSetTevAlphaIn,void,(u32,u32,u32,u32,u32));
GXF(GXSetTevColorOp,void,(u32,u32,u32,u32,u32,u32));
GXF(GXSetTevAlphaOp,void,(u32,u32,u32,u32,u32,u32));
GXF(GXSetBlendMode,void,(u32,u32,u32,u32));
GXF(GXSetAlphaCompare,void,(u32,u32,u32,u32,u32));
GXF(GXInitTexObjLOD,void,(TexObj*,u32,u32,f32,f32,f32,u32,u32,u32));
static u32 *button_config(u8 *asset) {
    u32 *module=(u32*)(asset+word(asset+TPL_BYTES+40));
    u32 off=module[9];
    if(!off || off>MAX_ASSET-512)return 0;
    u32 *h=(u32*)(asset+off);
    return h[0]==0x4242544e && h[1]==1 && h[2]<0x100000 ? h : 0;
}
static int button_script(u32 *h,u32 offset,u32 bytes) {
    if(offset>h[2] || bytes>h[2]-offset)return 0;
    const u32 *p=(const u32*)((u8*)h+offset),*end=(const u32*)((u8*)p+bytes);
    typedef void(*Call)(u32,u32,u32,u32,u32,u32,u32,u32,f32,f32,f32);
    while(p<end) {
        if(end-p<2)return 0;
        u32 count=*p++,fn=*p++,v[8];
        if(count>8 || end-p<count || fn<0x81300000 || fn>=0x81700000 || (fn&3))return 0;
        for(u32 i=0;i<8;i++) {
            u32 value=i<count?p[i]:0;
            if((value>>28)==0xa) {
                value&=0x0fffffff;
                if(value>=h[2])return 0;
                value+=(u32)h;
            }
            v[i]=value;
        }
        ((Call)fn)(v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],0,0,0);
        p+=count;
    }
    return 1;
}
static u32 find_button_scene(u32 scene,u32 depth) {
    if(!depth || !readable(scene,0x38))return 0;
    u32 child=*(u32*)(scene+OFF_SCENE_CHILD);
    for(u32 i=0;i<24 && readable(child,0x38);i++) {
        if(*(u32*)(child+OFF_SCENE_ID)==5 && !(*(u32*)(child+OFF_SCENE_FLAGS)&2))return child;
        u32 found=find_button_scene(child,depth-1);
        if(found)return found;
        child=*(u32*)(child+OFF_SCENE_SIBLING);
    }
    return 0;
}
/* Models in this asset: 6, or 7 on regular Wii (h[29], written by the build). */
static u32 button_count(u32 *h) { return h[29]>7?7:h[29]; }
static u32 model_image(u32 *h,u32 which) {
    return which<2?h[9+which]:((u32*)((u8*)h+h[28]))[(which-2)*3];
}
static void buttons_bind(void *scene,u8 *asset) {
    u32 *h=button_config(asset);
    if(!h)return;
    if(!h[20]) {
        if(!button_script(h,h[3],h[4])) { h[21]++;return; }
        ((void(*)(void*,u32))FN_DCFlush)(h,h[2]);
        h[20]=1;
    }
    u32 button=find_button_scene((u32)scene,4);
    h[14]=button;
    if(!button)return;
    if(h[16]==button && h[15]) {
        u32 valid=1;
        for(u32 i=0;i<h[15];i++) {
            u32 *obj=(u32*)h[32+i*2],which=h[33+i*2];
            u32 key=(((u32)h+model_image(h,which))&0x3fffffff)>>5;
            if(!readable((u32)obj,32) || (obj[3]&0xffffff)!=key)valid=0;
        }
        if(valid)return;
    }
    h[15]=0;
    u32 heap=*(u32*)(button+0x24);
    if(!readable(heap,0x14))return;
    u32 head=*(u32*)(heap+0x10);
    if(!readable(head,0x20) || (*(u32*)head!=0x45585048 && *(u32*)head!=0x46524d48))return;
    u32 begin=*(u32*)(head+0x18),end=*(u32*)(head+0x1c);
    h[17]=begin;h[18]=end;
    if(end<begin || end-begin>0x200000 || !readable(begin,end-begin))return;
    u32 resource=0;
    for(u32 off=0x40;off<0x200 && !resource;off+=4) {
        u32 candidate=*(u32*)(button+off);
        if(find_texture(candidate,"my_TopBtn_c.tpl",15,0))resource=candidate;
    }
    if(!resource)return;
    /* 7th (regular Wii only): message board Create-message button, SMG ? Block. */
    const char *names[7]={"my_TopBtn_c.tpl","my_TopBtn_a.tpl","my_TopBtn_b.tpl","my_TopBtn_d.tpl","my_arw_b.tpl","my_arw_a.tpl","my_TopBtn_e.tpl"};
    for(u32 which=0;which<button_count(h);which++) {
        u8 *tpl=find_texture(resource,names[which],(which==4||which==5)?13:15,0);
        if(!tpl)continue;
        u32 image=word(tpl+28);
        if(image<0x100000)image+=(u32)tpl;
        u32 key=(image&0x3fffffff)>>5;
        TexObj fresh;GXInitTexObj(&fresh,(u8*)h+model_image(h,which),96,96,6,0,0,0);
        GXInitTexObjLOD(&fresh,1,1,0,0,0,0,0,0);
        for(u32 address=begin;address+32<=end;address+=4) {
            u32 *obj=(u32*)address;
            if((obj[3]&0xffffff)!=key || obj[5]!=word(tpl+24))continue;
            obj[0]=fresh.w[0];obj[1]=fresh.w[1];obj[2]=fresh.w[2];obj[3]=fresh.w[3];obj[5]=fresh.w[5];obj[7]=fresh.w[7];
            if(h[15]<32) { h[32+h[15]*2]=address;h[33+h[15]*2]=which;h[15]++; }
            h[12]++;
        }
    }
    h[16]=button;
}

/* Source records never change. The output lists and sorting scratch are board-owned.
 * Full 16-bit phase interpolates the trig table instead of selecting saved poses. */
typedef struct { f32 depth;u32 triangle; } ButtonSort;
static void button_sort(ButtonSort *v,int lo,int hi) {
    int i=lo,j=hi;f32 pivot=v[(lo+hi)/2].depth;
    while(i<=j) {
        while(v[i].depth<pivot)i++;
        while(v[j].depth>pivot)j--;
        if(i<=j) { ButtonSort t=v[i];v[i++]=v[j];v[j--]=t; }
    }
    if(lo<j)button_sort(v,lo,j);
    if(i<hi)button_sort(v,i,hi);
}
static short button_short(f32 value) {
    if(value>32767)return 32767;
    if(value< -32768)return -32768;
    return (short)value;
}
static void button_putshort(u8 *out,short value) {
    out[0]=(u32)(unsigned short)value>>8;out[1]=(u8)value;
}
static short button_clamp(int value) {
    return value>32767?32767:value< -32768?-32768:(short)value;
}
/* Integer (Q14) projection: Broadway int<->float conversions stall on
 * load-hit-store, so the per-vertex path uses no floating point at all. */
static void button_project(u32 *h,u32 which,f32 sine,f32 cosine,int s14,int c14) {
    u8 *base=(u8*)h;
    u32 *model=(u32*)(base+h[22])+which*2;
    for(u32 m=0;m<model[1];m++) {
        u32 *desc=(u32*)(base+model[0])+m*32;
        u8 *source=base+desc[0],*output=base+desc[2];
        u32 nv=desc[1],nt=nv/3;u16 *indices=(u16*)(base+desc[8]);
        ButtonSort *sort=(ButtonSort*)(base+desc[4]);
        f32 *centres=(f32*)(base+desc[22]);
        /* desc[30] (build: SOLID): 1 = fixed 20-degree tilt after the spin (top face shows),
         * 2 = drop triangles centred behind the model centre (relief on the far side would be
         * painted over the near body: no depth buffer), 4 = Lambert shade the vertex colour. */
        u32 solid=desc[30];
        for(u32 t=0;t<nt;t++) {
            f32 x=centres[t*3],y=centres[t*3+1],z=centres[t*3+2];
            sort[t].depth=(which==4||which==5) ? ((which==4?-sine:sine)*y+cosine*z) : (-sine*x+cosine*z);
            if(solid&1)sort[t].depth=0.3420f*y+0.9397f*sort[t].depth;
            sort[t].triangle=t;
        }
        if(nt>1)button_sort(sort,0,(int)nt-1);
        u8 *cache=base+desc[23];
        f32 *coeff=(f32*)(desc+9);
        int k[12];u32 env=0;
        for(u32 t=0;t<3;t++) if(desc[5+t]) {
            env|=1u<<t;
            for(u32 j=0;j<4;j++)k[t*4+j]=(int)(coeff[t*4+j]*8192.0f);
        }
        int sn=which==4?-s14:s14;
        for(u32 v=0;v<desc[21];v++) {
            short *p=(short*)(source+v*20),*q=(short*)(cache+v*20);
            int x=p[0],y=p[1],z=p[2],nx=p[3],ny=p[4],nz=p[5];
            if(which==4||which==5) { y=(c14*y-sn*z)>>14;ny=(c14*ny-sn*nz)>>14; }
            else {
                int z2=(c14*z-s14*x)>>14,nz2=(c14*nz-s14*nx)>>14;
                x=(c14*x+s14*z)>>14;nx=(c14*nx+s14*nz)>>14;z=z2;nz=nz2;
            }
            if(solid&1) {   /* sin/cos 20 degrees, Q14 */
                int y2=(15396*y-5604*z)>>14,ny2=(15396*ny-5604*nz)>>14;
                z=(5604*y+15396*z)>>14;nz=(5604*ny+15396*nz)>>14;y=y2;ny=ny2;
            }
            q[0]=button_clamp(768+((744*x)>>14));
            q[1]=button_clamp(768-((744*y)>>14));
            ((u32*)q)[1]=((u32*)p)[3];
            if(solid&4) {   /* light from upper left, in front: (-0.35,0.55,0.76) */
                int d=(-5734*nx+9011*ny+12452*nz)>>14;if(d<0)d=0;
                int f=9011+((7373*d)>>14);   /* 0.55 ambient + 0.45 diffuse, Q14 */
                u8 *c=(u8*)(q+2);
                for(u32 j=0;j<3;j++) { int v=(c[j]*f)>>14;c[j]=(u8)(v>255?255:v); }
            }
            int u0=button_clamp(p[8]*2),w0=button_clamp(p[9]*2);
            for(u32 t=0;t<3;t++) {
                if(env&(1u<<t)) {
                    q[4+t*2]=button_clamp(((nx*k[t*4])>>14)+k[t*4+2]);
                    q[5+t*2]=button_clamp(((ny*k[t*4+1])>>14)+k[t*4+3]);
                } else { q[4+t*2]=(short)u0;q[5+t*2]=(short)w0; }
            }
        }
        for(u32 t=0;t<nt;t++) {
            u16 *tri=indices+sort[t].triangle*3;
            short *a=(short*)(cache+tri[0]*20),*b=(short*)(cache+tri[1]*20),*c=(short*)(cache+tri[2]*20);
            int area=((int)b[0]-a[0])*((int)c[1]-a[1])-((int)c[0]-a[0])*((int)b[1]-a[1]);
            /* Match the source renderer's screen-space winding convention. */
            if((desc[26]==2 && area<0) || (desc[26]==1 && area>0) || desc[26]==3 || ((solid&2) && sort[t].depth<0)) {
                u32 *dst=(u32*)(output+32+t*60);
                for(u32 j=0;j<15;j++)dst[j]=0;
                continue;
            }
            for(u32 j=0;j<3;j++) {
                u32 *src=(u32*)(cache+tri[j]*20);
                u32 *dst=(u32*)(output+32+(t*3+j)*20);
                dst[0]=src[0];dst[1]=src[1];dst[2]=src[2];dst[3]=src[3];dst[4]=src[4];
            }
        }
        /* Output lists can be shared by models never active on the same screen (build: OUTPUT_POOL),
         * so rewrite the fixed parts every time: 29 NOPs + DRAW_TRIANGLES|VAT7 + count, and zero the
         * padding after the vertices (the GPU parses the whole rounded length as commands). */
        for(u32 j=0;j<29;j++)output[j]=0;
        output[29]=0x97;output[30]=(u8)(nv>>8);output[31]=(u8)nv;
        for(u32 o=32+nv*20;o<desc[3];o++)output[o]=0;
        ((void(*)(void*,u32))FN_DCFlush)(output,desc[3]);
    }
}

static int button_draw_model(u32 *h,u32 which,f32 sine,f32 cosine) {
    u8 *base=(u8*)h;u32 *model=(u32*)(base+h[22])+which*2;
    if(model[1]>8)return 0;
    ButtonSort parts[8];
    for(u32 m=0;m<model[1];m++) {
        u32 *desc=(u32*)(base+model[0])+m*32;f32 *centre=(f32*)(desc+27);
        parts[m].depth=(which==4||which==5) ? ((which==4?-sine:sine)*centre[1]+cosine*centre[2]) : (-sine*centre[0]+cosine*centre[2]);
        if(desc[30]&1)parts[m].depth=0.3420f*centre[1]+0.9397f*parts[m].depth;
        parts[m].triangle=m;
    }
    if(which==3 && model[1]==6) {
        /* Two-sided closed coin: a face's centre depth cannot determine whether
         * its wide disk should cover a smaller relief at oblique angles.
         * Source split order is body back/front, rim back/front, relief back/front.
         * Draw the far relief behind its disk and the near relief over its disk. */
        const u32 front[6]={4,0,2,3,1,5},back[6]={5,1,3,2,0,4};
        const u32 *order=cosine>=0?front:back;
        for(u32 m=0;m<6;m++) {
            u32 *desc=(u32*)(base+model[0])+order[m]*32;
            if(!button_script(h,desc[24],desc[25]))return 0;
        }
        return 1;
    }
    /* Stable insertion order avoids material flicker at equal depths. */
    for(u32 m=1;m<model[1];m++) {
        ButtonSort item=parts[m];int j=(int)m-1;
        while(j>=0 && parts[j].depth>item.depth) { parts[j+1]=parts[j];j--; }
        parts[j+1]=item;
    }
    for(u32 m=0;m<model[1];m++) {
        u32 *desc=(u32*)(base+model[0])+parts[m].triangle*32;
        if(!button_script(h,desc[24],desc[25]))return 0;
    }
    return 1;
}
static void buttons_render(u8 *asset,u32 phase) {
    u32 *h=button_config(asset);if(!h)return;
    u32 manager=*(u32*)SCENE_MANAGER_PTR;
    u32 layer=readable(manager,OFF_MANAGER_LAYER+4)?*(u32*)(manager+OFF_MANAGER_LAYER):0;
    u32 mask=stats.scene?0x33u:0x7cu;   /* message board: + bit 6, the Wii-only Create-message model */
    mask&=(1u<<button_count(h))-1;
    h[24]=1; /* Diagnostic: do not infer hardware visibility from Dolphin layer values. */
    if(!h[24]) { h[23]++;return; }
    u32 index=phase&65535;
    /* Zero in normal use; RAM-only validation can hold exact quarter-turn poses. */
    u32 exact=h[96]&0x80000000u;
    if(exact) { index=h[96]&65535;if(h[98])mask=h[98]&127&((1u<<button_count(h))-1); }
    if(exact && h[26] && h[25]==index && h[30]==mask) { h[27]++;return; }
    /* Normal use: alternate halves of the active models each frame (each model
     * still updates 30 times per second, 0.8 degrees per update). */
    u32 draw=mask;
    if(!exact) {
        u32 parity=(h[97]^=1),n=0;draw=0;
        for(u32 i=0;i<button_count(h);i++) if(mask&(1u<<i)) { if((n&1)==parity)draw|=1u<<i;n++; }
    }
    if(!h[20]) {
        if(!button_script(h,h[3],h[4])) { h[21]++;return; }
        ((void(*)(void*,u32))FN_DCFlush)(h,h[2]);
        h[20]=1;
    }
    u8 *gx=*(u8**)GXDATA_PTR;
    u32 old_vcd_lo=*(u32*)(gx+0x14),old_vcd_hi=*(u32*)(gx+0x18);
    u32 old_normal=*(u32*)(gx+0x524);
    u32 old_vat7[3]={*(u32*)(gx+0x38),*(u32*)(gx+0x58),*(u32*)(gx+0x78)};
    /* No GXDrawDone here: the menu's frame loop (v610 0x8133e4c0, called after
     * every frame-end copy) already waits for the GPU before the next frame, so
     * last frame's button lists are consumed. Waiting here only serialised the
     * menu's CPU work with the GPU. */
    u32 trig_index=index>>8,next=(trig_index+1)&255;
    f32 fraction=(index&255)/256.0f,*trig=(f32*)((u8*)h+h[11]);
    f32 sine=trig[trig_index*2]+fraction*(trig[next*2]-trig[trig_index*2]);
    f32 cosine=trig[trig_index*2+1]+fraction*(trig[next*2+1]-trig[trig_index*2+1]);
    int s14=(int)(sine*16384.0f),c14=(int)(cosine*16384.0f);
    GXInvalidateVtxCache();
    for(u32 which=0;which<button_count(h);which++) {
        if(!(draw&(1u<<which)))continue;
        GXSetViewport(0,0,96,96,0,1);
        button_project(h,which,sine,cosine,s14,c14);
        if(!button_draw_model(h,which,sine,cosine))h[21]++;
        GXSetTexCopySrc(0,0,96,96);GXSetTexCopyDst(96,96,6,0);
        GXCopyTex((u8*)h+model_image(h,which),1);GXPixModeSync();
    }
    GXInvalidateTexAll();
    /* Restore SDK shadow state, mark VCD/VAT7 dirty, then commit it with a
     * no-op display list. Offsets verified in this v610 SDK's setters. */
    *(u32*)(gx+0x14)=old_vcd_lo;*(u32*)(gx+0x18)=old_vcd_hi;
    *(u32*)(gx+0x524)=old_normal;
    *(u32*)(gx+0x38)=old_vat7[0];*(u32*)(gx+0x58)=old_vat7[1];*(u32*)(gx+0x78)=old_vat7[2];
    gx[0x5fb]|=0x80;*(u32*)(gx+0x5fc)|=0x18;
    GXInvalidateVtxCache();
    GXCallDisplayList((u8*)h+h[31],32);
    if(*(u32*)(gx+0x14)!=old_vcd_lo || *(u32*)(gx+0x18)!=old_vcd_hi
       || *(u32*)(gx+0x524)!=old_normal || *(u32*)(gx+0x38)!=old_vat7[0]
       || *(u32*)(gx+0x58)!=old_vat7[1] || *(u32*)(gx+0x78)!=old_vat7[2])h[19]++;
    h[25]=index;h[26]=1;h[30]=mask;
    h[13]++;
}
void *memcpy(void *destination,const void *source,unsigned int bytes) {
    unsigned char *d=destination;const unsigned char*s=source;
    for(unsigned int i=0;i<bytes;i++)d[i]=s[i];
    return destination;
}

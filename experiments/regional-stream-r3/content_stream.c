/* v610: bounded stream over a dedicated ES title-content descriptor.
 * Position-independent code is kept in the old, unused BGM RSEQ slot.
 * No writable globals, GOT, heap allocations, file writes or shared descriptors.
 */
#include "stream_native.h"
typedef unsigned int u32;typedef int s32;typedef unsigned char u8;
typedef struct {u32 *vt;u32 native[4];s32 fd;u32 length,pos,base;volatile u32 *cfg;} Stream;
#define OPEN ((s32(*)(u32))FN_ES_Open)
#define READ ((s32(*)(s32,void*,u32))FN_ES_Read)
#define SEEK ((s32(*)(s32,s32,u32))FN_ES_Seek)
#define CLOSE ((s32(*)(s32))FN_ES_Close)
#define MEM_OPEN ((void*(*)(const void*,void*,int,u32,u32))FN_MemoryOpen)
/* State is stored after the PIC code in the original unused RSEQ slot.
 * OSMutex serializes all access to this descriptor, never the menu's own FD. */
typedef struct {u32 ready,mutex[6];s32 fd;u32 physical;} Reader;
#define INIT ((void(*)(void*))FN_OSInitMutex)
#define LOCK ((void(*)(void*))FN_OSLockMutex)
#define UNLOCK ((void(*)(void*))FN_OSUnlockMutex)
static Reader* reader(volatile u32*h){return (Reader*)((u8*)h+h[9]);}
static void discard(Reader*r,volatile u32*h){
 if(r->fd>=0){CLOSE(r->fd);h[28]++;}r->fd=-1;r->physical=~0u;
}
static int acquire(Reader*r,volatile u32*h){
 if(r->fd>=0)return 1;
 u32 probe[8] __attribute__((aligned(32)));
 for(u32 attempt=0;attempt<(RELOCATED_CONTENT ? 2 : 1);attempt++){
  u32 index=(RELOCATED_CONTENT&&!attempt)?9:1;
  s32 fd=OPEN(index);h[29]=(u32)fd;h[31]=1;
  if(fd<0)continue;h[27]++;
  s32 at=SEEK(fd,h[4],0);h[30]++;h[29]=(u32)at;h[31]=2;
  int valid=at==(s32)h[4];
  if(valid){s32 got=READ(fd,probe,32);h[29]=(u32)got;h[31]=3;valid=got==32;}
  for(u32 j=0;j<8&&valid;j++)if(probe[j]!=h[10+j])valid=0;
  if(valid){r->fd=fd;r->physical=h[4]+32;h[24]=index;h[31]=0;return 1;}
  CLOSE(fd);h[28]++;
 }
 return 0;
}
/* NW4R closes the short-lived FileStream after each block. Keep our independent
 * descriptor until title exit instead of opening/probing/closing it every time. */
void stream_close(Stream*s){if(s->fd>=0){s->fd=-1;s->cfg[23]++;}}
s32 stream_read(Stream*s,void*dst,u32 n){
 if(s->fd<0||s->pos>s->length)return -1;
 if(n>s->length-s->pos)n=s->length-s->pos;
 if(!n)return 0;
 volatile u32*h=s->cfg;Reader*r=reader(h);s32 got=-1;
 LOCK(r->mutex);
 for(u32 retry=0;retry<2;retry++){
  if(!acquire(r,h))break;
  u32 target=s->base+s->pos;
  if(r->physical!=target){
   s32 at=SEEK(r->fd,target,0);h[30]++;h[29]=(u32)at;h[31]=2;
   if(at!=(s32)target){discard(r,h);continue;}r->physical=target;
  }
  got=READ(r->fd,dst,n);h[29]=(u32)got;h[31]=3;
  if(got<0||(u32)got>n){discard(r,h);got=-1;continue;}
  r->physical+=(u32)got;s->pos+=(u32)got;h[21]++;
  if((u32)got!=n)h[22]++;else h[31]=0;
  break;
 }
 if(got<0)h[22]++;
 UNLOCK(r->mutex);
 return got;
}
void stream_seek(Stream*s,s32 offset,u32 origin){
 long long p=offset;
 if(origin==1)p+=(s32)s->pos;else if(origin==2)p=(long long)s->length-offset;else if(origin!=0)return;
 if(p<0)p=0;if(p>s->length)p=s->length;s->pos=(u32)p;
}
__attribute__((section(".text.entry")))
void* stream_open(const void*arc,void*buffer,int bytes,const char*path,u32 offset,u32 length){
 (void)path;(void)offset;(void)length;
 u8 *data=*(u8**)((u8*)arc+0x108);volatile u32 *h=(volatile u32*)(data+MODULE_SLOT);
 if(bytes<0xa0||!buffer||h[0]!=0x474c4253||h[1]!=3)return 0;
 Stream*s=MEM_OPEN(arc,buffer,bytes,0,0);if(!s)return 0;
 u32*vt=(u32*)((u8*)s+0x40);for(u32 i=0;i<23;i++)vt[i]=s->vt[i];
 vt[3]=vt[4]=(u32)data+MODULE_SLOT+h[8];
 vt[5]=(u32)data+MODULE_SLOT+h[6];vt[17]=(u32)data+MODULE_SLOT+h[7];
 s->vt=vt;s->length=h[5];s->base=h[4];s->pos=0;s->fd=-1;s->cfg=h;
 Reader*r=reader(h);
 /* OpenFileStream is protected by NW4R's archive mutex during initialization. */
 if(!r->ready){INIT(r->mutex);r->fd=-1;r->physical=~0u;r->ready=1;}
 LOCK(r->mutex);int valid=acquire(r,h);UNLOCK(r->mutex);
 if(valid){s->fd=r->fd;h[20]++;return s;}
 h[25]++;return 0;
}


/* Pause only the BGM handle, leaving channel banner audio and effects alone. */
void stream_preview(void *system,u32 arg){
 (void)system;
 u32 *handle=*(u32**)BGM_HANDLE_GLOBAL;
 if(handle&&*handle){
  void *sound=(void*)*handle;u32 *vt=*(u32**)sound;
  ((void(*)(void*,u32,u32))vt[7])(sound,arg==5,5);
 }
}

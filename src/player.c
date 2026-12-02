/* MKWii Globe: lossless CMPR keyframe/delta player.
 * Executable-specific values come from the generated profile.h; nothing here
 * may hard-code a System Menu address. Asset-format constants are shared. */
#include "profile.h"
typedef unsigned int u32;
typedef unsigned char u8;
struct Stats {u32 magic,calls,updates,asset,frame,tick,remainder,errors,mode,board,heap,scene;};
__attribute__((section(".data"))) volatile struct Stats stats={.magic=0x474c4f42,.mode=11};
struct BoardStats {u32 magic,calls,background,full,child,layer,syncs;};
__attribute__((section(".data"))) volatile struct BoardStats board_stats={.magic=0x424f5244};
#define FRAME_BYTES 34048
#define TPL_BYTES 98368
#define INDEX_OFFSET 98432
#define SCRATCH_OFFSET 101312
#define BANK_OFFSET 135360
#define MAX_ASSET 4184160

static int readable(u32 a,u32 n){
 if(a>=0x80000000 && a<0x81800000)return n<=0x81800000-a;
 if(a>=0x90000000 && a<0x93400000)return n<=0x93400000-a;
 return 0;
}
static u32 word(const u8 *p){return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
static u8 *find_texture(u32 resource,const char *name,u32 name_size,u32 expected,u32 *out_size){
 if(!readable(resource,0xb0))return 0;
 u32 size=*(u32 *)(resource+OFF_RESOURCE_SIZE);u8 *archive=*(u8 **)(resource+OFF_RESOURCE_ARCHIVE);
 if(size<32||size>0x1000000||!readable((u32)archive,size)||word(archive)!=0x55aa382d)return 0;
 u32 nodes=word(archive+4);if(nodes>size-12)return 0;
 u32 count=word(archive+nodes+8);if(!count||count>1024||count>(size-nodes)/12)return 0;
 u32 strings=nodes+count*12;
 for(u32 i=1;i<count;++i){
  u8 *node=archive+nodes+i*12;u32 type=word(node);if(type>>24)continue;
  u32 no=type&0xffffff;if(no>size-strings||name_size>size-strings-no)continue;
  u32 j=0;while(j<name_size&&archive[strings+no+j]==(u8)name[j])++j;if(j!=name_size)continue;
  u32 offset=word(node+4),length=word(node+8);
  if(offset>size||length>size-offset||(expected&&length!=expected))return 0;
  if(word(archive+offset)!=0x0020af30)return 0;
  if(out_size)*out_size=length;return archive+offset;
 }
 return 0;
}
static u8 *find_asset(void *scene){
 if(!readable((u32)scene,OFF_BOARD_RESOURCE+4)||*(u32 *)scene!=BOARD_VTABLE)return 0;
 u32 length=0;u8 *a=find_texture(*(u32 *)((u8 *)scene+OFF_BOARD_RESOURCE),"my_BackPic_a.tpl",16,0,&length);
 if(!a||length<BANK_OFFSET||length>MAX_ASSET)return 0;
 /* TPL unpacking relocates image offsets to absolute pointers. */
 if(word(a+20)!=0x01800200||word(a+24)!=14||(word(a+28)!=64&&word(a+28)!=(u32)(a+64)))return 0;
 u8 *h=a+TPL_BYTES;
 if(word(h)!=0x474c4244||word(h+4)!=0x30303031||word(h+8)!=1||word(h+12)!=240||word(h+16)!=30||word(h+20)!=FRAME_BYTES)return 0;
 if(word(h+24)!=INDEX_OFFSET||word(h+28)!=SCRATCH_OFFSET||word(h+32)!=BANK_OFFSET||word(h+36)!=length-BANK_OFFSET)return 0;
 return a;
}
static u8 *find_channel(u32 scene){
 if(!readable(scene,OFF_CHANNEL_RESOURCE+4)||*(u32 *)scene!=CHANNEL_VTABLE)return 0;
 return find_texture(*(u32 *)(scene+OFF_CHANNEL_RESOURCE),"my_TV_c_p3.tpl",14,TPL_BYTES,0);
}
static int decode_frame(u8 *asset,u32 frame){
 const u8 *index=asset+INDEX_OFFSET+frame*12;u32 key=word(index),delta=word(index+4),length=word(index+8);
 u32 bank_size=word(asset+TPL_BYTES+36);
 if(bank_size<FRAME_BYTES||key>bank_size-FRAME_BYTES||(key&3))return 0;
 u32 *target=(u32 *)(asset+SCRATCH_OFFSET);const u32 *reference=(const u32 *)(asset+BANK_OFFSET+key);
 for(u32 i=0;i<FRAME_BYTES/4;++i)target[i]=reference[i];
 if(delta==0xffffffff)return length==0;
 if((delta&3)||(length&3)||delta>bank_size||length>bank_size-delta)return 0;
 const u8 *p=asset+BANK_OFFSET+delta,*end=p+length;u32 position=0;
 while(position<FRAME_BYTES/4){
  if((u32)(end-p)<4)return 0;
  u32 skip=((u32)p[0]<<8)|p[1],run=((u32)p[2]<<8)|p[3];p+=4;
  if(!skip&&!run)return 0;
  if(skip>FRAME_BYTES/4-position)return 0;position+=skip;
  if(run>FRAME_BYTES/4-position||run>(u32)(end-p)/4)return 0;
  const u32 *source=(const u32 *)p;
  for(u32 i=0;i<run;++i)target[position+i]=source[i];
  position+=run;p+=run*4;
 }
 return p==end;
}
static void advance_frame(u8 *asset,u8 *channel){
 u32 sync_channel=channel&&stats.board!=(u32)channel;
 ++stats.calls;stats.board=(u32)channel;
 if(asset){
  u32 now;__asm__ volatile("mftb %0":"=r"(now));
  if(stats.asset!=(u32)asset){stats.asset=(u32)asset;stats.tick=now;stats.remainder=0;stats.frame=0;}
  u32 elapsed=now-stats.tick;stats.tick=now;u32 period=(*(volatile u32 *)0x800000f8)/4/30;
  if(period&&elapsed<period*600){
   u32 total=stats.remainder+elapsed,advance=total/period;stats.remainder=total%period;
   /* A newly-created channel texture must join the current globe phase
    * immediately, even between two scheduled 30 FPS ticks. */
   if(advance||sync_channel){
    stats.frame=(stats.frame+advance)%240;
    if(decode_frame(asset,stats.frame)){
     for(u32 layer=0;layer<2;++layer){
      u8 *destination=layer?channel:asset;if(!destination)continue;
      const u32 *source=(const u32 *)(asset+SCRATCH_OFFSET);
      for(u32 row=0;row<38;++row){
       u32 *target=(u32 *)(destination+64+((row+5)*64+18)*32);
       for(u32 column=0;column<224;++column)target[column]=*source++;
       for(u32 line=0;line<896;line+=32){u8 *p=(u8 *)target+line;__asm__ volatile("dcbst 0,%0"::"r"(p):"memory");}
      }
     }
     __asm__ volatile("sync":::"memory");((void (*)(void))FN_TEX_INVALIDATE)();++stats.updates;
     if(sync_channel)++board_stats.syncs;
    }else ++stats.errors;
   }
  }
 }else{stats.asset=0;++stats.errors;}
}
__attribute__((section(".text.entry")))
void globe_draw(void *scene){
 ((void (*)(void *))FN_CHANNEL_DRAW)(scene);
}
void *create_scene_heap(u32 size,void *parent,u32 flags,u32 scene_id){
 /* The persistent board owns the only frame bank. ChannelSelect returns
  * to its stock scene pool and allocation, reclaiming more APP memory. */
 if(scene_id==SCENE_BOARD){parent=*(void **)MEM2APP_HEAP_PTR;size=BOARD_HEAP_SIZE;}
 void *heap=((void *(*)(u32,void *,u32))FN_HEAP_CREATE)(size,parent,flags);
 if(scene_id==SCENE_BOARD)stats.heap=(u32)heap;return heap;
}

/* Board remains the parent scene behind ChannelSelect. The stock opaque
 * channel background covered its messages; our transparent empty channels
 * reveal them. Draw only the board background while ChannelSelect exists.
 * Leave the real message board's renderer and all message data unchanged. */
void board_draw(void *scene){
 u32 board=(u32)scene; ++board_stats.calls;
 u32 channel=0;
 if(readable(board,OFF_BOARD_LAYOUT+4)&&*(u32 *)board==BOARD_VTABLE){
  u32 child=*(u32 *)(board+OFF_SCENE_CHILD);
  for(u32 i=0;i<16&&readable(child,OFF_SCENE_ID+4);++i){
   if(*(u32 *)(child+OFF_SCENE_ID)==SCENE_CHANNEL&&*(u32 *)child==CHANNEL_VTABLE&&!( *(u32 *)(child+OFF_SCENE_FLAGS)&2)){
    channel=child;break;
   }
   child=*(u32 *)(child+OFF_SCENE_SIBLING);
  }
  stats.scene=channel;board_stats.child=channel;
  advance_frame(find_asset(scene),find_channel(channel));
  if(channel){
    u32 manager=*(u32 *)SCENE_MANAGER_PTR;
    if(readable(manager,OFF_MANAGER_LAYER+4)){
     u32 layer=*(u32 *)(manager+OFF_MANAGER_LAYER);board_stats.layer=layer;
     if(layer==1&&*(u32 *)(board+OFF_BOARD_ACTIVE)){
      void *layout=*(void **)(board+OFF_BOARD_LAYOUT);
      if(readable((u32)layout,0x18)){
       ((void (*)(u32))FN_GX_SETUP)(0);
       ((void (*)(void *))FN_LAYOUT_DRAW)(layout);
       ++board_stats.background;
      }
     }
     return;
    }
  }
 }
 board_stats.child=0;++board_stats.full;
 ((void (*)(void *))FN_BOARD_DRAW)(scene);
}

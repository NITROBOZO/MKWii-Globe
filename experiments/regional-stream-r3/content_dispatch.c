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

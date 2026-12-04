import struct
from PIL import Image
BS={0:(8,8,4),1:(8,4,8),2:(8,4,8),3:(4,4,16),4:(4,4,16),5:(4,4,16),6:(4,4,32),14:(8,8,4)}
def c565(v):return ((v>>11&31)*255//31,(v>>5&63)*255//63,(v&31)*255//31)
def c5a3(v):
    if v&0x8000:return ((v>>10&31)*255//31,(v>>5&31)*255//31,(v&31)*255//31,255)
    return ((v>>8&15)*17,(v>>4&15)*17,(v&15)*17,(v>>12&7)*255//7)
def decode(d,o,w,h,f):
    bw,bh,bpp=BS[f];im=Image.new('RGBA',(w,h));px=im.load();p=o
    for by in range(0,h,bh):
        for bx in range(0,w,bw):
            if f==6:
                blk=d[p:p+64];p+=64
                for i in range(16):
                    x,y=bx+i%4,by+i//4
                    if x<w and y<h:px[x,y]=(blk[2*i+1],blk[32+2*i],blk[33+2*i],blk[2*i])
                continue
            if f==14:
                for sb in range(4):
                    c0,c1,bits=struct.unpack('>HHI',d[p:p+8]);p+=8
                    a,b=c565(c0),c565(c1)
                    if c0>c1:pal=[a+(255,),b+(255,),tuple((2*a[k]+b[k])//3 for k in range(3))+(255,),tuple((a[k]+2*b[k])//3 for k in range(3))+(255,)]
                    else:pal=[a+(255,),b+(255,),tuple((a[k]+b[k])//2 for k in range(3))+(255,),(0,0,0,0)]
                    for i in range(16):
                        x,y=bx+(sb&1)*4+i%4,by+(sb>>1)*4+i//4
                        if x<w and y<h:px[x,y]=pal[bits>>(30-2*i)&3]
                continue
            n=bw*bh*bpp//8;blk=d[p:p+n];p+=n
            for i in range(bw*bh):
                x,y=bx+i%bw,by+i//bw
                if f==0:v=(blk[i//2]>>(4*(1-i%2))&15)*17;c=(v,v,v,v)
                elif f==1:v=blk[i];c=(v,v,v,v)
                elif f==2:v=(blk[i]&15)*17;c=(v,v,v,(blk[i]>>4)*17)
                elif f==3:c=(blk[2*i+1],)*3+(blk[2*i],)
                elif f==4:c=c565(struct.unpack('>H',blk[2*i:2*i+2])[0])+(255,)
                elif f==5:c=c5a3(struct.unpack('>H',blk[2*i:2*i+2])[0])
                if x<w and y<h:px[x,y]=c
    return im
def read(d):
    n,to=struct.unpack('>II',d[4:12]);out=[]
    for i in range(n):
        io,po=struct.unpack('>II',d[to+8*i:to+8*i+8])
        h,w,f,o=struct.unpack('>HHII',d[io:io+12]);out.append((w,h,f,decode(d,o,w,h,f)))
    return out

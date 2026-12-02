#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <vector>
#include <algorithm>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
struct RGB { int r,g,b; };
static int distance(RGB a,RGB b) { int r=a.r-b.r,g=a.g-b.g,z=a.b-b.b;return 3*r*r+6*g*g+z*z; }
static uint16_t pack(RGB c) { return ((c.r*31+127)/255<<11)|((c.g*63+127)/255<<5)|((c.b*31+127)/255); }
static RGB unpack(uint16_t c) { return {int((c>>11)*255/31),int(((c>>5)&63)*255/63),int((c&31)*255/31)}; }

static int score(RGB *p,uint16_t c0,uint16_t c1,uint32_t &bits,int *assignment=nullptr){
 if(c0<c1)std::swap(c0,c1);
 if(c0==c1){if(c0<65535)++c0;else --c1;}
 RGB q[4]={unpack(c0),unpack(c1),{}, {}};
 q[2]={(2*q[0].r+q[1].r)/3,(2*q[0].g+q[1].g)/3,(2*q[0].b+q[1].b)/3};
 q[3]={(q[0].r+2*q[1].r)/3,(q[0].g+2*q[1].g)/3,(q[0].b+2*q[1].b)/3};
 bits=0;int error=0;
 for(int i=0;i<16;++i){int best=0;for(int j=1;j<4;++j)if(distance(p[i],q[j])<distance(p[i],q[best]))best=j;error+=distance(p[i],q[best]);bits=(bits<<2)|best;if(assignment)assignment[i]=best;}
 return error;
}
static void block(RGB *p,unsigned char *out){
 int a=0,b=0;
 for(int i=1;i<16;++i)if(distance(p[i],p[0])>distance(p[a],p[0]))a=i;
 for(int i=0;i<16;++i)if(distance(p[i],p[a])>distance(p[b],p[a]))b=i;
 RGB low=p[0],high=p[0];int lumlo=0,lumhi=0;
 for(int i=1;i<16;++i){low={std::min(low.r,p[i].r),std::min(low.g,p[i].g),std::min(low.b,p[i].b)};high={std::max(high.r,p[i].r),std::max(high.g,p[i].g),std::max(high.b,p[i].b)};int lum=p[i].r*3+p[i].g*6+p[i].b;if(lum<p[lumlo].r*3+p[lumlo].g*6+p[lumlo].b)lumlo=i;if(lum>p[lumhi].r*3+p[lumhi].g*6+p[lumhi].b)lumhi=i;}
 RGB ends[3][2]={{p[a],p[b]},{high,low},{p[lumhi],p[lumlo]}};
 int bestError=0x7fffffff;uint16_t best0=0,best1=0;uint32_t bestBits=0;
 for(int seed=0;seed<3;++seed){uint16_t c0=pack(ends[seed][0]),c1=pack(ends[seed][1]);
  for(int iteration=0;iteration<5;++iteration){
   if(c0<c1)std::swap(c0,c1);if(c0==c1){if(c0<65535)++c0;else --c1;}
   int index[16];uint32_t bits;int error=score(p,c0,c1,bits,index);
   if(error<bestError){bestError=error;best0=c0;best1=c1;bestBits=bits;}
   const double aw[4]={1,0,2.0/3,1.0/3},bw[4]={0,1,1.0/3,2.0/3};
   double aa=0,ab=0,bb=0,ar[3]={},br[3]={};
   for(int i=0;i<16;++i){double x=aw[index[i]],y=bw[index[i]];aa+=x*x;ab+=x*y;bb+=y*y;int color[3]={p[i].r,p[i].g,p[i].b};for(int c=0;c<3;++c){ar[c]+=x*color[c];br[c]+=y*color[c];}}
   double determinant=aa*bb-ab*ab;if(determinant<1e-8)break;
   int v0[3],v1[3];for(int c=0;c<3;++c){v0[c]=std::clamp(int((ar[c]*bb-br[c]*ab)/determinant+.5),0,255);v1[c]=std::clamp(int((br[c]*aa-ar[c]*ab)/determinant+.5),0,255);}
   uint16_t n0=pack({v0[0],v0[1],v0[2]}),n1=pack({v1[0],v1[1],v1[2]});if(n0==c0&&n1==c1)break;c0=n0;c1=n1;
  }
 }
 out[0]=best0>>8;out[1]=best0;out[2]=best1>>8;out[3]=best1;for(int i=0;i<4;++i)out[4+i]=bestBits>>(24-8*i);
}

int main(int argc,char **argv) {
    if(argc!=4)return 2;
    int w=std::atoi(argv[1]),h=std::atoi(argv[2]),n=std::atoi(argv[3]);
    if(w<8||w>1024||h<8||h>1024||w%8||h%8||n<1||n>1000)return 2;
#ifdef _WIN32
    _setmode(_fileno(stdin),_O_BINARY);_setmode(_fileno(stdout),_O_BINARY);
#endif
    std::vector<unsigned char> frame(w*h*4),encoded(w*h/2);
    for(int f=0;f<n;++f){
        if(fread(frame.data(),1,frame.size(),stdin)!=frame.size())return 3;
        size_t k=0;
        for(int y=0;y<h;y+=8)for(int x=0;x<w;x+=8)for(int s=0;s<4;++s){
            RGB p[16];int sx=x+(s&1)*4,sy=y+(s>>1)*4;
            for(int i=0;i<16;++i){size_t q=((sy+i/4)*w+sx+i%4)*4;p[i]={frame[q],frame[q+1],frame[q+2]};}
            block(p,encoded.data()+k);k+=8;
        }
        if(fwrite(encoded.data(),1,encoded.size(),stdout)!=encoded.size())return 4;
        fflush(stdout);
    }
    return 0;
}

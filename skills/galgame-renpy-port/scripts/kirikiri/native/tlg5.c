/* TLG5 decoder -> RGBA8. Build: gcc -O2 -shared -fPIC -o libtlg5.so tlg5.c */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
static uint32_t rd32(const uint8_t *p){return p[0]|p[1]<<8|p[2]<<16|(uint32_t)p[3]<<24;}
/* returns 0 ok; fills w,h; out must hold w*h*4 (call with out=NULL to query size) */
int tlg5_decode(const uint8_t *d, size_t n, uint8_t *out, int *pw, int *ph){
    if(n<24||memcmp(d,"TLG5.0\0raw\x1a",11)) return -1;
    int colors=d[11]; uint32_t w=rd32(d+12), h=rd32(d+16), bh=rd32(d+20);
    *pw=w; *ph=h; if(!out) return 0;
    if(colors!=3&&colors!=4) return -2;
    uint32_t nblk=(h+bh-1)/bh; size_t p=24+4*(size_t)nblk;
    uint8_t text[4096]; memset(text,0,sizeof text); int r=0;
    uint8_t *ch[4]; for(int c=0;c<4;c++) ch[c]=malloc((size_t)w*bh+16);
    uint8_t *prev=NULL;
    for(uint32_t by=0;by<h;by+=bh){
        uint32_t rows = (by+bh<h)?bh:h-by; size_t need=(size_t)w*rows;
        for(int c=0;c<colors;c++){
            if(p+5>n) return -3;
            int mark=d[p]; uint32_t sz=rd32(d+p+1); p+=5;
            if(p+sz>n) return -3;
            const uint8_t *s=d+p, *e=d+p+sz; uint8_t *o=ch[c]; size_t oi=0;
            if(mark==0){
                unsigned flags=0;
                while(s<e && oi<need){
                    flags>>=1; if(!(flags&0x100)){ flags=*s++|0xff00; if(s>e) break; }
                    if(flags&1){
                        if(s+2>e) break;
                        int lo=s[0], hi=s[1]; s+=2; int pos=lo|((hi&0x0f)<<8); int len=(hi>>4)+3;
                        if(len==18){ if(s>=e) break; len+=*s++; }
                        while(len-- && oi<need){ uint8_t v=text[pos]; o[oi++]=v; text[r]=v; r=(r+1)&0xfff; pos=(pos+1)&0xfff; }
                    } else { uint8_t v=*s++; o[oi++]=v; text[r]=v; r=(r+1)&0xfff; }
                }
            } else { memcpy(o,s,sz<need?sz:need); }
            p+=sz;
        }
        for(uint32_t y=0;y<rows;y++){
            uint8_t *row=out+((size_t)(by+y)*w)*4;
            int pb=0,pg=0,pr=0,pa=0;
            for(uint32_t x=0;x<w;x++){
                size_t i=(size_t)y*w+x;
                pb+=ch[0][i]; pg+=ch[1][i]; pr+=ch[2][i]; if(colors==4) pa+=ch[3][i];
                uint8_t B=(uint8_t)(pb+pg), G=(uint8_t)pg, R=(uint8_t)(pr+pg), A=(uint8_t)pa;
                if(prev){ B+=prev[x*4+2]; G+=prev[x*4+1]; R+=prev[x*4+0]; A+=prev[x*4+3]; }
                row[x*4+0]=R; row[x*4+1]=G; row[x*4+2]=B; row[x*4+3]=(colors==4)?A:255;
            }
            prev=row;
        }
    }
    for(int c=0;c<4;c++) free(ch[c]);
    return 0;
}

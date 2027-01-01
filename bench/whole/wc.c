#include "wcwidth.h"
#include "runner.h"
static void workload(void) {
    for(char32_t ch=0;ch<=0x10ffff;++ch) {
        observe(mk_wcwidth(ch));
        observe(mk_wcwidth_cjk(ch));
    }
    char32_t s[65]={0};
    const char32_t sample[]={65,0x2026,0x3042,0x301,0x1f389,0xa1,0x20,0x4e00};
    for(int k=0;k<64;++k) {
        for(int j=0;j<64;++j) s[j]=sample[(j+k)%8];
        if(k%3==0) s[k]=0;
        if(k%3==1) s[k]=7;
        for(int n=0;n<=65;++n) {
            observe(mk_wcswidth(s,n));
            observe(mk_wcswidth_cjk(s,n));
        }
    }
}

// ABI harness for two independently compiled shared libraries.
#include <algorithm>
#include <climits>
#include <cstring>
#include <ctime>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <random>
#include <vector>

static void require(bool ok, const char *msg) {
    if (!ok) { std::fprintf(stderr, "%s\n", msg); std::exit(1); }
}

template<class Fn> Fn lookup(void* h, const char *name) {
    auto p = dlsym(h, name);
    require(p != nullptr, name);
    return reinterpret_cast<Fn>(p);
}
using Batch = void (*)(double*,const double*,const double*,int);
using FloatBatch = void (*)(float*,const float*,const float*,int);
using Dot = double (*)(const double*,const double*,size_t);
using Blend = double (*)(double,double,double);
using Median = int (*)(const int*,int);
struct Library {
    FloatBatch fmul;
    Batch dmul, batch;
    Dot dot;
    Blend blend;
    Median median;
    explicit Library(const char *file) {
        auto h = dlopen(file, RTLD_NOW | RTLD_LOCAL);
        if (!h) { std::fprintf(stderr, "%s\n", dlerror()); std::exit(1); }
        fmul = lookup<FloatBatch>(h, "vector_fmul_c");
        dmul = lookup<Batch>(h, "vector_dmul_c");
        batch = lookup<Batch>(h, "blend_batch");
        dot = lookup<Dot>(h, "ff_scalarproduct_double_c");
        blend = lookup<Blend>(h, "blend");
        median = lookup<Median>(h, "median_copy");
    }
};
constexpr int N = 4096;
double a[N], b[N], out[N], ref[N];
float x[N], y[N], fo[N], fr[N];
int integers[N];
volatile double sink;
static bool near(double u, double v) {
    return std::abs(u-v) <= 1e-12 * (1 + std::abs(u));
}
// Compare the original forward loop with the block path and scalar fallback.
template<class T, class Fn> void check_overlap(Fn orig, Fn replacement) {
    alignas(64) T expected[256], actual[256], factors[128];
    for (int i=0;i<128;++i) factors[i]=T(0.75+i/512.0);
    for (int offset : {-32,-4,-1,0,1,2,4,8,16,32}) {
        for (int skew : {0,1}) {
            for(int i=0;i<256;++i) actual[i]=expected[i]=T((i%17-8)/16.0);
            int src=48+skew;
            orig(expected+src+offset,expected+src,factors,111);
            replacement(actual+src+offset,actual+src,factors,111);
            require(!std::memcmp(actual,expected,sizeof(actual)), "overlap, tail or alignment mismatch");
        }
    }
}
static void validate(Library& c, Library& blood) {
    check_overlap<float>(c.fmul,blood.fmul);
    check_overlap<double>(c.dmul,blood.dmul);
    check_overlap<double>(c.batch,blood.batch);
    int extreme[] = {INT_MIN,0,INT_MAX,-1,-1,INT_MIN,INT_MAX,0,0};
    for(int n=1;n<=9;++n)
        require(c.median(extreme,n)==blood.median(extreme,n),"signed rank mismatch");
    alignas(64) double terms[97], ones[97];
    for(int i=0;i<97;++i) {
        terms[i]=i%3==0 ? 1e25 : i%3==1 ? -1e25 : 1;
        ones[i]=1;
    }
    for(int n=1;n<=97;++n)
        require(c.dot(terms,ones,n)==blood.dot(terms,ones,n),"dot addition order changed");
    std::mt19937 rng(732);
    std::uniform_real_distribution<double> sample(-2, 2);
    for (int i=0; i<N; ++i) {
        x[i] = a[i] = sample(rng);
        y[i] = b[i] = sample(rng);
        double t = sample(rng);
        integers[i] = static_cast<int>(a[i]*10000);
        require(near(c.blend(a[i],b[i],t),blood.blend(a[i],b[i],t)), "blend mismatch");
    }
    for (int n : {0,1,3,8,15,16,17,31,32,33,64,127,511,1024,4095,N}) {
        require(c.median(integers,n) == blood.median(integers,n), "STL median mismatch");
        std::fill_n(fr,N,-10); std::fill_n(fo,N,-10);
        c.fmul(fr,x,y,n); blood.fmul(fo,x,y,n);
        require(std::equal(fr,fr+N,fo), "fmul mismatch");
        std::fill_n(ref,N,-11); std::fill_n(out,N,-11);
        c.dmul(ref,a,b,n); blood.dmul(out,a,b,n);
        require(std::equal(ref,ref+N,out), "dmul mismatch");
        require(near(c.dot(a,b,n),blood.dot(a,b,n)), "dot mismatch");
        std::fill_n(ref,N,-12); std::fill_n(out,N,-12);
        c.batch(ref,a,b,n); blood.batch(out,a,b,n);
        for (int i=0;i<N;++i) require(near(ref[i],out[i]), "batch mismatch");
    }
    std::puts("Correctness passed");
}
static double cpu_ns() {
    timespec t{};
    require(clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) == 0, "thread clock");
    return t.tv_sec * 1e9 + t.tv_nsec;
}
static Library* baseline = nullptr;
template<class Fn> void measure(const char *name, int count, Library& c, Library& blood, Fn op) {
    auto time = [&](Library& lib) {
        double start = cpu_ns();
        for (int i=0;i<count;++i) op(lib,i);
        return (cpu_ns()-start)/count;
    };
    Library *libs[] = {&c,&blood,baseline};
    const int size = baseline ? 3 : 2;
    std::vector<double> ns[3];
    for(int j=0;j<size;++j) time(*libs[j]);
    // Every implementation appears equally often in every position.
    int order[] = {0,1,2};
    for(int k=0;k<12;++k) {
        for(int i=0;i<size;++i) {
            int j = order[i];
            ns[j].push_back(time(*libs[j]));
        }
        std::next_permutation(order,order+size);
    }
    double med[3];
    for(int j=0;j<size;++j) {
        std::sort(ns[j].begin(),ns[j].end());
        med[j]=(ns[j][5]+ns[j][6])*0.5;
    }
    std::printf("%-28s %10.2f %10.2f %8.3f",name,med[0],med[1],med[1]/med[0]);
    if(baseline) std::printf(" %10.2f %7.2fx",med[2],med[2]/med[1]);
    for(int j=0;j<size;++j)
        std::printf(" [%8.2f,%8.2f]",(ns[j][2]+ns[j][3])*0.5,(ns[j][8]+ns[j][9])*0.5);
    std::puts("");
}
int main(int argc, char **argv) {
    Library c("bin/real/original.dylib"), blood(argc>1 ? argv[1] : "bin/real/native.dylib");
    if(argc>2) {
        static Library old(argv[2]);
        baseline = &old;
        validate(c,old);
    }
    validate(c,blood);
    std::puts(baseline
        ? "Thread CPU ns/call                Clang      Blood    B/C      Before  Speedup       Clang IQR           Blood IQR          Before IQR"
        : "Thread CPU ns/call                Clang      Blood    B/C       Clang IQR            Blood IQR");
    measure("FFmpeg vector_fmul_c",30000,c,blood,[](Library& l,int){l.fmul(fo,x,y,N);});
    measure("FFmpeg vector_dmul_c",20000,c,blood,[](Library& l,int){l.dmul(out,a,b,N);});
    measure("FFmpeg dot double",6000,c,blood,[](Library& l,int){sink=l.dot(a,b,N);});
    measure("Imath lerp+clamp scalar",1000000,c,blood,[](Library& l,int i){sink=l.blend(a[i%N],b[i%N],0.375);});
    measure("Imath lerp+clamp batch",8000,c,blood,[](Library& l,int){l.batch(out,a,b,N);});
    measure("libc++ vector+sort",100,c,blood,[](Library& l,int){sink=l.median(integers,N);});
}

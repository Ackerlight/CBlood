// Compile once against the upstream library, then run with each implementation.
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>

static volatile double consume;
static int verify;
static size_t calls;
static double total;

static inline void observe(double result) {
    if (verify && fwrite(&result, sizeof result, 1, stdout)!=1) abort();
    total += result;
    ++calls;
}
static void workload(void);
static double now(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t)) abort();
    return t.tv_sec * 1e9 + t.tv_nsec;
}
int main(int argc, char **argv) {
    verify = argc == 1;
    workload();
    if (verify) return 0;
    int repeat = atoi(argv[1]);
    calls = 0;
    double start = now();
    for(int i=0;i<repeat;++i) workload();
    double elapsed = now()-start;
    consume = total;
    printf("%.9f\n",elapsed / calls);
}

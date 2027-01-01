// Independent scalar oracle for the generated double-precision kernels.
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>

extern double cb_sin(double);
extern double cb_cos(double);
extern double cb_exp2(double);

static unsigned comparisons;
static double peak;

static void check(double actual, double expected) {
    ++comparisons;
    if (isnan(expected)) {
        assert(isnan(actual));
    } else if (!isfinite(expected) || expected == 0) {
        assert(actual == expected && signbit(actual) == signbit(expected));
    } else {
        double ulp = nextafter(fabs(expected), INFINITY) - fabs(expected);
        double error = fabs(actual - expected) / ulp;
        assert(error <= 4);
        peak = fmax(error, peak);
    }
}

static void test(double x) {
    check(cb_sin(x), sin(x));
    check(cb_cos(x), cos(x));
    check(cb_exp2(x), exp2(x));
}

int main(void) {
    double values[] = {0., -0., NAN, INFINITY, -INFINITY, 0x1p-1074, -0x1p-1074,
                       256., -256., 512., -512., 1024., -1075., 1e30, -1e30};
    for (unsigned i=0; i<sizeof values/sizeof *values; ++i) {
        test(values[i]);
        test(nextafter(values[i], INFINITY));
        test(nextafter(values[i], -INFINITY));
    }
    // Exercise nodes, rounding boundaries, negative indices and wraparound.
    for (int i=-2048; i<=2048; ++i) {
        test(i * (0x1.921fb54442d18p+1 / 512.));
        test(i / 1024.);
    }
    uint32_t rng = 93;
    for (unsigned i=0; i<100000; ++i) {
        rng = 1664525u*rng + 1013904223u;
        test(rng * 0x1p-22 - 512.);
    }
    printf("%u math checks, maximum %.1f ULP\n", comparisons, peak);
}

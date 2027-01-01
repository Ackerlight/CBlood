#!/bin/sh
# Check that recognition depends on the operations and preserves scalar cases.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/loops.c" <<'C'
void pair_sum(float *a, const float *b, const float *c, int count) {
    for(int j=0; j<count; ++j) a[j] = b[j]+c[j];
}
void shifted(double *a, const double *b, int count) {
    for(int j=0; j<count; ++j) a[j] = b[j+1]*0.5;
}
void stride(double *a, const double *b, int count) {
    for(int j=0; j<count; j+=2) a[j] = b[j]*0.5;
}
C
./cblood --emit-blood "$tmp/loops.c" > "$tmp/opt"
./cblood --no-optimize --emit-blood "$tmp/loops.c" > "$tmp/base"
grep -q 'simd<f32, 4>' "$tmp/opt"
if grep -q 'simd<f64' "$tmp/opt" || grep -q 'simd<' "$tmp/base"; then
    echo "unexpected SIMD lowering" >&2
    exit 1
fi

# A known full-table search can use a bitmap. Reordered rows, partial
# searches, or different endpoint semantics must stay on the original path.
cat > "$tmp/ranges.c" <<'C'
struct span { int low, high; };
static int contains(unsigned x, const struct span *data, int stop) {
    int start = 0;
    int pos;
    if (x < data[0].low || x > data[stop].high) return 0;
    while (stop >= start) {
        pos = (start + stop) / 2;
        if (x > data[pos].high) start = pos + 1;
        else if (x < data[pos].low) stop = pos - 1;
        else return 1;
    }
    return 0;
}
int member(unsigned x) {
    static const struct span intervals[] = {
        {0,1}, {3,4}, {9,9}, {62,66}, {72,76}, {111,113}, {170,171}, {210,232},
        {255,260}, {500,511}, {701,717}, {731,731}, {751,760}, {911,939}, {970,980}, {990,1023}
    };
    return contains(x, intervals, sizeof(intervals)/sizeof(struct span) - 1);
}
C
./cblood --emit-blood "$tmp/ranges.c" > "$tmp/opt"
grep -q 'priv fn lookup_TABLE_' "$tmp/opt"
./cblood --no-optimize --emit-blood "$tmp/ranges.c" > "$tmp/base"
if grep -q 'lookup_TABLE_' "$tmp/base"; then exit 1; fi
for change in 's/{9,9}/{4,9}/' 's/span) - 1/span) - 2/' 's/x > data\[pos\]/x >= data[pos]/'; do
    sed "$change" "$tmp/ranges.c" > "$tmp/other.c"
    ./cblood --emit-blood "$tmp/other.c" > "$tmp/other"
    if grep -q 'lookup_TABLE_' "$tmp/other"; then exit 1; fi
done

if test "$(uname -s)" = Darwin; then
    cat > "$tmp/math.c" <<'C'
#include <math.h>
static double curve(double t) { return sin(t) * pow(2.0, -t); }
double wave(double t) { if (t == 0 || t == 1) return t; return curve(t) + cos(t); }
float single(float t) { return sinf(t) + powf(3.f, t); }
C
    ./cblood --shared --save-blood "$tmp/math.blood" "$tmp/math.c" -o "$tmp/libmathcheck.dylib"
    grep -q 'NativeMath.exp2(' "$tmp/math.blood"
    grep -q 'NativeMath.powf(' "$tmp/math.blood"
    grep -q '@c_fn("cblood_leaf_.*_wave"' "$tmp/math.blood"
    cat > "$tmp/use.c" <<'C'
#include <math.h>
#include <assert.h>
extern double wave(double);
extern float single(float);
int main(void) {
    for (int i = -128; i <= 128; ++i) {
        double t = i / 32.;
        double expected = t == 0 || t == 1 ? t : sin(t)*exp2(-t) + cos(t);
        assert(fabs(wave(t) - expected) < 1e-12);
        assert(fabsf(single(t) - (sinf(t) + powf(3.f, t))) < 1e-5f);
    }
}
C
    clang "$tmp/use.c" "$tmp/libmathcheck.dylib" -Wl,-rpath,@loader_path -o "$tmp/use"
    "$tmp/use"
fi

if test "$(uname -s)" = Darwin; then
    cat > "$tmp/kernels.c" <<'C'
#include <math.h>
double cb_sin(double x) { return sin(x); }
double cb_cos(double x) { return cos(x); }
double cb_exp2(double x) { return pow(2.0, x); }
C
    ./cblood --shared --fast-math --save-blood "$tmp/kernels.blood" "$tmp/kernels.c" -o "$tmp/libkernels.dylib"
    grep -q 'return fast_exp2(' "$tmp/kernels.blood"
    grep -q 'return fast_trig(' "$tmp/kernels.blood"
    clang -O3 tests/fast_math.c "$tmp/libkernels.dylib" -Wl,-rpath,@loader_path -o "$tmp/check-math"
    "$tmp/check-math"
fi

if test "$(uname -s)" = Darwin; then
    # The two contraction choices round different products. Only fast math
    # may prefer the deeper right-hand term, and only when contraction is on.
    cat > "$tmp/weights.cpp" <<'CPP'
struct Weights {
    float base, gain, scale;
    float blend(float x);
    float balanced(float x);
};
float Weights::blend(float x) {
    return base * gain + (x - base) * scale;
}
float Weights::balanced(float x) {
    return base * gain + x * scale;
}
CPP
    for mode in default fast off; do
        case $mode in
            default) set -- --fp-contract on ;;
            fast) set -- --fast-math --fp-contract on ;;
            off) set -- --fast-math --fp-contract off ;;
        esac
        ./cblood --shared "$@" --save-blood "$tmp/$mode.blood" "$tmp/weights.cpp" -o "$tmp/$mode.dylib"
    done
    grep -Fq 'std.f32.fma((v0_x - obj.m_base), obj.m_scale, (obj.m_base * obj.m_gain))' "$tmp/fast.blood"
    grep -Fq 'std.f32.fma(obj.m_base, obj.m_gain, (v0_x * obj.m_scale))' "$tmp/fast.blood"
    grep -Fq 'std.f32.fma(obj.m_base, obj.m_gain, ((v0_x - obj.m_base) * obj.m_scale))' "$tmp/default.blood"
    if grep -q 'std.f32.fma' "$tmp/off.blood"; then exit 1; fi
fi

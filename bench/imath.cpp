#include <Imath/ImathFun.h>

// Give both compilers the same exported boundary around header-only code.
extern "C" double blend(double x, double y, double t) {
    return Imath::clamp(Imath::lerp(x, y, t), 0.0, 1.0);
}
extern "C" void blend_batch(double *out, const double *x, const double *y, int n) {
    for (int i = 0; i < n; ++i)
        out[i] = Imath::clamp(Imath::lerp(x[i], y[i], 0.375), 0.0, 1.0);
}

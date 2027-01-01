#include "easing.h"
#include "runner.h"
#define GROUP(name) name##EaseIn, name##EaseOut, name##EaseInOut
static AHEasingFunction curves[] = {
    LinearInterpolation, GROUP(Quadratic), GROUP(Cubic), GROUP(Quartic),
    GROUP(Quintic), GROUP(Sine), GROUP(Circular), GROUP(Exponential),
    GROUP(Elastic), GROUP(Back), GROUP(Bounce)
};
static void workload(void) {
    for (size_t k=0;k<sizeof curves/sizeof *curves;++k)
        for(int i=0;i<=4096;++i) observe(curves[k](i/4096.0));
}

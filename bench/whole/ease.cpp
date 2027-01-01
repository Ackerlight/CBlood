#include "easing.h"
#include "runner.h"

// The original header declares the registry. All 30 callback targets also
// have external C++ linkage, so check their addresses through the linker.
#define EACH(F) F(Sine) F(Quad) F(Cubic) F(Quart) F(Quint) F(Expo) F(Circ) F(Back) F(Elastic) F(Bounce)
#define DECL(T) double easeIn##T(double); double easeOut##T(double); double easeInOut##T(double);
EACH(DECL)
#define SET(T) easeIn##T, easeOut##T, easeInOut##T,
static easingFunction functions[] = { EACH(SET) };
static void workload() {
    for(int i=0;i<30;++i) {
        auto f = getEasingFunction(static_cast<easing_functions>(i));
        ++calls;
        if(!f || f!=functions[i]) abort();
        for(int j=0;j<=4096;++j) observe(f(j/4096.0));
    }
    // The enum's representable range includes 30 and 31.
    if(getEasingFunction(static_cast<easing_functions>(30)) ||
       getEasingFunction(static_cast<easing_functions>(31))) abort();
    calls+=2;
}

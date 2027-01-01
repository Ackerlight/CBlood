#include "SimpleKalmanFilter.h"
#include "runner.h"
#include <cassert>
// Exercise the base-object constructor as well as direct construction.
struct Filter : SimpleKalmanFilter {
    Filter(): SimpleKalmanFilter(0.125f, 2.0f, 0.02f) {}
};
static void workload() {
    Filter second;
    SimpleKalmanFilter first(0.5f,1.25f,0.1f);
    uint32_t rng = 17;
    for(int i=0;i<65536;++i) {
        rng = 1664525u * rng + 1013904223u;
        auto& f = i%2 ? first : static_cast<SimpleKalmanFilter&>(second);
        if (i%113==0) {
            f.setMeasurementError(0.25f+(i%11)/16.0f);
            f.setProcessNoise(0.01f+(i%7)/32.0f);
            f.setEstimateError(0.5f+(i%13)/8.0f);
            calls += 3;
        }
        observe(f.updateEstimate((int(rng>>16)-32768)/8192.0f));
        observe(f.getKalmanGain());
        observe(f.getEstimateError());
    }
    calls += 2;
}

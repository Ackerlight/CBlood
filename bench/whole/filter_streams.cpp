// Additional untimed measurements from an unchanged C++ consumer.
#include "SimpleKalmanFilter.h"
#include <cstdio>
#include <cstdint>

int main() {
    uint32_t state = 17;
    for (int stream = 0; stream < 32; ++stream) {
        SimpleKalmanFilter filter(0.125f + stream/32.f, 1.f, 0.01f + stream/256.f);
        for (int i = 0; i < 4096; ++i) {
            state = 1664525u * state + 1013904223u;
            float x = (int(state >> 16) - 32768) / 4096.f;
            if (stream % 4 == 0) x = (i / 128) % 2 ? 2.f : -2.f;
            if (stream % 4 == 1) x = i / 512.f;
            if (stream % 4 == 2 && i % 17) x = 0.f;
            if (i == 2048) {
                filter.setEstimateError(2.f);
                filter.setMeasurementError(0.375f);
                filter.setProcessNoise(0.03f);
            }
            const double values[] = {filter.updateEstimate(x), filter.getKalmanGain(),
                                     filter.getEstimateError()};
            if (std::fwrite(values, sizeof(double), 3, stdout) != 3) return 1;
        }
    }
}

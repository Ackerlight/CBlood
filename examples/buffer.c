#include "ops.h"

static int plus(int a, int b) { return a + b; }

int sum(const int *data, size_t count) {
    if (!data) return 0;
    int total = 0;
    for (size_t i = 0; i < count; ++i) {
        if (data[i] == 0) continue;
        total = plus(total, data[i]);
    }
    return total;
}

void offset(int *data, size_t count, int delta) {
    size_t i = 0;
    while (i < count) {
        data[i] += delta;
        ++i;
    }
}

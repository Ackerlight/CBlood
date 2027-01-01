#pragma once
#include <stddef.h>
#ifdef __cplusplus
namespace ops {
    int scale(int value, int factor);
    double scale(double value, double factor);
}
extern "C" {
#endif
int sum(const int *data, size_t count);
void offset(int *data, size_t count, int delta);
#ifdef __cplusplus
}
#endif

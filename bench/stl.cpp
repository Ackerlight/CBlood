#include <algorithm>
#include <vector>

// Include vector construction and destruction in both timings.
extern "C" int median_copy(const int *values, int n) {
    if (n <= 0) return 0;
    std::vector<int> items;
    for (int i = 0; i < n; ++i)
        items.push_back(values[i]);
    std::sort(items.begin(), items.end());
    return items[n / 2];
}

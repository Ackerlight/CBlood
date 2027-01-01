#include "features.hpp"
#include <algorithm>
#include <numeric>
#include <stdexcept>
#include <vector>

Counter::Counter(int initial, int stride) : count(initial), step(stride) {}
void Counter::add(int x) { count += step * x; }
int Counter::get() const { return count; }

template<class T> T square(T v) { return v * v; }
template<class T> class Box {
    T value;
public:
    Box(T n) : value(n) {}
    T get() const { return value; }
};

static int checked(int n) {
    if (n < 0) throw std::invalid_argument("negative");
    return square(n);
}

int evaluate(int n) {
    Counter c(n, 2);
    std::vector<int> values{1, 2, n};
    values.push_back(n);
    for (int item : values) c.add(item);
    try {
        return std::max(c.get(), checked(values[2])) + (int)values.size();
    } catch (const std::invalid_argument&) {
        return -1;
    }
}

int recover(int n) {
    Box<int> box(n);
    try {
        if (n < 0) throw box.get();
        return std::clamp(box.get(), 0, 20);
    } catch (int code) {
        return -code;
    }
}

int ordered(int n) {
    std::vector<int> items{n, 7, 2};
    items.push_back(4);
    std::sort(items.begin(), items.end());
    return items[0] + std::accumulate(items.begin(), items.end(), 3);
}

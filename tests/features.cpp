#include "features.hpp"
#include <cassert>
#include <algorithm>
int main() {
    Counter c(6, 3);
    assert(c.get() == 6);
    c.add(4);
    c.add(-1);
    assert(c.get() == 15);
    for (int n=-100; n<=100; ++n) {
        assert(evaluate(n) == (n < 0 ? -1 : std::max(5*n+6,n*n)+4));
        assert(recover(n) == (n < 0 ? -n : std::min(n,20)));
        assert(ordered(n) == std::min(n, 2) + n + 16);
    }
}

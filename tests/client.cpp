#include "ops.h"
#include <cassert>
int main() {
    int data[] = {2, 0, -1, 5};
    assert(sum(nullptr, 0) == 0);
    assert(sum(data, 4) == 6);
    offset(data, 4, 3);
    assert(data[1] == 3 && sum(data, 4) == 18);
    assert(ops::scale(7, 3) == 21);
    assert(ops::scale(1.25, 2.0) == 2.5);
}

#include <stdio.h>

int factorial(int n) {
    return n < 2 ? 1 : n * factorial(n - 1);
}

int main(void) {
    printf("6! = %d\n", factorial(6));
    return 0;
}

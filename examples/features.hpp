#pragma once
class Counter {
    int count;
    int step;
public:
    Counter(int initial, int stride);
    void add(int x);
    int get() const;
};
int evaluate(int n);
int recover(int n);
int ordered(int n);

#include "Back.h"
#include "Bounce.h"
#include "Circ.h"
#include "Cubic.h"
#include "Elastic.h"
#include "Expo.h"
#include "Linear.h"
#include "Quad.h"
#include "Quart.h"
#include "Quint.h"
#include "Sine.h"
#include "runner.h"
#define GROUP(T) T::easeIn,T::easeOut,T::easeInOut
static float (*curves[])(float,float,float,float) = {
    GROUP(Back), GROUP(Bounce), GROUP(Circ), GROUP(Cubic), GROUP(Elastic),
    GROUP(Expo), GROUP(Linear), Linear::easeNone, GROUP(Quad), GROUP(Quart),
    GROUP(Quint), GROUP(Sine)
};
static void workload() {
    for(auto curve : curves)
        for(int i=0;i<=4096;++i) {
            observe(curve(i/4096.0f,0,1,1));
            observe(curve(i/1024.0f,3.5f,-2,4));
        }
}

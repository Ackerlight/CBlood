# Native Blood math on Apple Silicon

See the [latest preview comparison](SCHEDULED.md) for the Kalman scheduling change.

In the earlier build, the three easing libraries beat Clang -O3 in all three consecutive groups of
24 pairs. The smallest advantage was Penner's. Kalman had a lower overall
median but lost its first group. Its update and getter instructions are
essentially the same as Clang's, with an additional Blood receiver null
check. The new math kernels do not participate in that workload.

## Timing

Each entry is the median thread CPU time in ns per library call across 72
pairs. Ratios divide the Blood median by the Clang median. A ratio below one
favors Blood. The groups preserve the original trial order.

| Library | Clang -O3 | Blood | Ratio | Group ratios | Faster pairs | 95% interval |
|---|---:|---:|---:|---|---:|---|
| AHEasing | 6.505 | 5.482 | 0.843 | 0.860, 0.843, 0.857 | 69/72 | 0.818–0.888 |
| easing-functions | 7.915 | 6.750 | 0.853 | 0.859, 0.847, 0.874 | 72/72 | 0.840–0.870 |
| ofPennerEasing | 6.646 | 6.455 | 0.971 | 0.983, 0.928, 0.945 | 53/72 | 0.917–0.999 |
| SimpleKalmanFilter | 4.121 | 4.004 | 0.972 | 1.120, 0.972, 0.997 | 36/72 | 0.967–1.024 |
| Blender wcwidth | 25.128 | 9.931 | 0.395 | 0.387, 0.400, 0.397 | 72/72 | 0.388–0.402 |

The [sample files](results/fast-math/) include every pair. The
[interval calculation](compare.py) resamples adjacent AB/BA blocks 10,000
times and recomputes the ratio of medians. These pointwise intervals
describe a single heavily loaded host. The groups share a build and are
not independent replications on different machines. Penner's upper bound
is very close to 1, so its margin deserves particular caution.

## What changed

The optional [Blood math implementation](../../fast_math.blood) reduces
double angles to the nearest multiple of π/256 and evaluates low-degree
sine and cosine polynomials on the residual. A phase offset reuses the
same table for cosine. Powers of two use steps of 1/512, a preadjusted
exponent table and a fourth-degree polynomial. CBlood generates the two
tables once per translation. Each library still computes its curves from
the original source expressions. No curve samples are cached.

The fast path requires round-to-nearest. Larger magnitudes and nonfinite
arguments fall back to libSystem. The option leaves general powers and
single-precision math calls alone. The [default configuration](README.md)
retains platform math. The extra rounding can matter when expressions
cancel or callers observe floating-point flags.

## Verification

The [same pinned sources and clients](README.md#compatibility-checks)
were used with the original tolerances. Every client was linked once against
Clang and its digest checked after the swaps. All 108 original exports
were imported, install names matched and libSystem was the only dependency
of each replacement. The checks include callback identity and the filter's
base and complete constructors. The existing unsequenced C++ expression
and Arduino host-header caveats still apply.

All 2,961,793 [client observations](results/fast-math/m4.txt) passed.
AHEasing had 11,260 numerical differences, easing-functions had 10,522 and
Penner had 6,393. Maximum absolute errors were 4.44e-16, 2.22e-16 and
2.38e-7 respectively. Kalman and wcwidth matched exactly.
All 397,318 [additional comparisons](results/fast-math/offgrid.txt) passed
on randomized easing inputs, varied Penner parameters and width arguments
beyond the Unicode range.

The [kernel regression test](../../tests/fast_math.c) checked 324,717
results against the platform functions, including signed zero, subnormals,
NaNs, infinities, table boundaries and fallback thresholds. The largest
observed difference was three units in the last place (ULP). This sample
does not establish a global error bound.

## Historical setup

From CBlood on arm64 macOS with Apple Clang 21 and Blood 0.0.29, follow
the [checkout instructions](README.md#reproduce). The following commands
use the current translator. The original run predates the new contraction order.

```sh
./tests/check.sh
export CBLOOD_ARTIFACTS=bin/whole/fast-math
CBLOOD_FAST_MATH=1 CBLOOD_PAIRS=72 python3 bench/whole/run.py pen ah ease kalman wc
python3 bench/whole/offgrid.py
python3 bench/whole/compare.py "$CBLOOD_ARTIFACTS"/*/times.csv
```

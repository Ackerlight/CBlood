# Whole-library comparison for the 0.1.0 preview

All five replacements took less median thread CPU time per call than Clang
-O3 in each consecutive group of 24 pairs on one Apple Silicon Mac.
SimpleKalmanFilter had the smallest margin. It won 47 of 72 pairs and
took 1.0% less time overall. These measurements include caller overhead.

![Median CPU time in nanoseconds per call for the five library swaps](../../docs/libraries.svg)

| Library | Clang ns | Blood ns | Blood / Clang | Group ratios | Faster pairs | 95% interval |
|---|---:|---:|---:|---|---:|---|
| SimpleKalmanFilter | 4.201 | 4.161 | 0.990 | 0.984, 0.987, 0.992 | 47/72 | 0.982–0.996 |
| ofPennerEasing | 7.923 | 7.242 | 0.914 | 0.908, 0.913, 0.929 | 54/72 | 0.900–0.949 |
| AHEasing | 6.518 | 5.545 | 0.851 | 0.845, 0.879, 0.858 | 69/72 | 0.834–0.876 |
| easing-functions | 6.426 | 5.332 | 0.830 | 0.829, 0.786, 0.849 | 71/72 | 0.792–0.859 |
| Blender wcwidth | 21.840 | 9.147 | 0.419 | 0.438, 0.406, 0.408 | 72/72 | 0.402–0.434 |

[Raw pairs](results/scheduled/) · [Run log](results/scheduled/m4.txt) ·
[Interval estimates](results/scheduled/intervals.txt) · [Earlier run](FAST_MATH.md)

## What changed

With both `--fast-math` and `--fp-contract on`, CBlood can choose the
deeper product for a fused multiply-add inside a numeric C++ method.
Kalman's error update computes the first product while the estimate
difference becomes available. The final instruction fuses the absolute
difference times process noise with that first product. This shortens the
dependency chain and changes which product rounds separately. The ABI,
object layout and receiver null check remain intact.

## Compatibility and accuracy

The [pinned sources, client workloads and tolerances](README.md#compatibility-checks)
were unchanged. Five unchanged clients imported all 108 original symbols
and passed 2,961,793 comparisons. The replacements linked only to libSystem.
The 196,608 Kalman observations included 90,041 numerical differences.
Maximum absolute error was 8.35e-7 or less. The original tolerance was
1e-5 times one plus the magnitude of the reference.

[Additional checks](results/scheduled/offgrid.txt) passed 397,318 comparisons.
A separate [C++ client](filter_streams.cpp) tested steps, ramps, impulses
and pseudorandom measurements with parameter changes across 32 filter
streams. All [393,216 observations](results/scheduled/streams.txt) passed,
with peak absolute error below 1.70e-6. For applications requiring the
previous rounding order leave `--fast-math` off.

## Reproduce

On arm64 macOS with Apple Clang 21, Python 3.9+ and Blood 0.0.29,
set `BLENDER_SRC` to a clean Blender checkout at
`b7eecff4f6e3cec86c355b08c2606477440f3d35`. Run `./scripts/benchmark`
from the project root. This downloads the four smaller pinned repositories,
builds and executes their code and writes to `bin/whole/scheduled`.
To review the sources first, run `python3 bench/whole/run.py --prepare`
to fetch and check the pinned revisions without compiling or executing them.
Read the [dependency notes](../../docs/DEPENDENCIES.md) before use.

The [runner](run.py) alternates order within each pair and times warmed
calls in fresh processes. [Analysis](compare.py) uses 10,000 bootstrap
resamples of adjacent AB/BA blocks for each interval. The machine was
under load. These are pointwise estimates from a single session. The
three groups share the same binaries and do not establish a speedup on
other systems. The earlier run used a different schedule and system load,
so cross-run changes cannot be attributed solely to the optimizer.

# Whole-library replacements on Apple Silicon

See the [latest preview comparison](SCHEDULED.md) for the Kalman scheduling change.

CBlood translated 15 complete implementation files from five small libraries.
The original macOS clients imported all 108 upstream symbols and ran with
each replacement without recompilation or relinking. All 2,961,793 numeric
observations passed the checks below. Each replacement linked only to
libSystem. The tests cover these revisions and workloads on arm64 macOS.
Three projects implement easing curves, so the sample has limited breadth.

## Optional fast math

The [fast-math comparison](FAST_MATH.md) repeats the five swaps with
native Blood kernels for double sine, cosine and powers of two. The
measurements below use platform math and remain the default-mode baseline.

## Default results

Medians of 48 alternating pairs in thread CPU nanoseconds per library call.
The ratio is Blood time divided by Clang time. Lower is better.

| Library | Language | Units | Symbols | Clang -O3 | Blood | Ratio | 95% interval |
|---|---|---:|---:|---:|---:|---:|---:|
| [SimpleKalmanFilter](https://github.com/denyssene/SimpleKalmanFilter/tree/fc29b517874b40f9bd8f802f3cb2579ccc651855/src) | C++ | 1 | 8 | 4.038 | 3.741 | 0.927 | 0.923–1.020 |
| [Blender extern_wcwidth](https://github.com/blender/blender/tree/b7eecff4f6e3cec86c355b08c2606477440f3d35/extern/wcwidth) | C | 1 | 4 | 24.360 | 9.285 | 0.381 | 0.366–0.405 |
| [ofPennerEasing](https://github.com/jesusgollonet/ofpennereasing/tree/f8100c29dc9ab7e91ad8c007a6f10edeaeadd082/PennerEasing) | C++ | 11 | 34 | 7.046 | 7.169 | 1.018 | 0.958–1.060 |
| [easing-functions](https://github.com/nicolausYes/easing-functions/tree/3649275f03fba58ef5ed63aa1db215c72a308b7c/src) | C++ | 1 | 31 | 7.730 | 7.759 | 1.004 | 0.960–1.033 |
| [AHEasing C library](https://github.com/warrenm/AHEasing/tree/82d85f7183e207bf4405d427a723a8a85406ddf4/AHEasing) | C | 1 | 31 | 7.126 | 7.176 | 1.007 | 0.966–1.046 |

[Final log](results/optimized/m4.txt), [raw pairs](results/optimized/),
[before linker stripping](results/direct/) and [earlier guarded builds](results/m4.txt).
The [intervals](results/optimized/intervals.txt) use 10,000 bootstrap resamples
of adjacent AB/BA blocks, recomputing the ratio of medians. This preserves
short-term pairing and order balance. Other work ran on the machine, so
these estimates cannot rule out sustained load or core scheduling effects.
An interval spanning 1 leaves the direction of a small difference unresolved.

## Compatibility checks

[run.py](run.py) builds complete upstream sources without editing them. Each
library has its own Clang-built client, linked against the original dylib once.
The script checks the install name, compares the original and replacement
exports, checks every original name against the client imports and switches a
relative symlink between fresh launches. It checks the client digest after the
timed trials. Blood also exports its runtime status and thread helpers.

| Client | Compared outputs | Maximum absolute difference | Test |
|---|---:|---:|---|
| [Kalman](kalman.cpp) | 196,608 | 0 | 65,536 deterministic measurements over two independent filters, parameter changes, direct and derived construction, estimates and both getters |
| [wcwidth](wc.c) | 2,236,672 | 0 | Both width functions over all code points from 0 through 0x10FFFF, both string functions on bounded strings with controls, combining marks, CJK and early terminators |
| [Penner](pen.cpp) | 278,596 | 2.38e-7 | All 34 static methods on two parameter sets and 4,097 time samples each |
| [easing-functions](ease.cpp) | 122,910 | 2.22e-16 | All 30 callbacks over 4,097 inputs, address identity against linked functions, null for two unmapped enum values |
| [AHEasing](ah.c) | 127,007 | 0 | All 31 functions over 4,097 points including endpoints |

The runner rejects nonfinite errors and checks absolute error against
tolerance times one plus the absolute reference. Tolerances were zero for
wcwidth, 1e-5 for the float filter, 2e-6 for Penner and 1e-12 for double
easing. Kalman, wcwidth and AHEasing were numerically identical. Penner
had 6,393 differences within tolerance and easing-functions had 549.

[Additional untimed checks](offgrid.py) loaded both dylibs by absolute path,
verified distinct function addresses and tested randomized times, Penner
parameters and unsigned values beyond the Unicode range. All 397,318
[additional comparisons](results/optimized/offgrid.txt) passed the same
thresholds. These checks are separate from the unchanged client workloads.

**Scope and caveats.** Clang warned about unsequenced reads and writes in
both C++ easing projects. CBlood snapshots earlier operands to reproduce
this Clang build's observed evaluation order. Those inputs have undefined
behavior in C++ and the results cannot establish portability. The filter
includes Arduino.h without using any Arduino declarations. Both builds use
the same empty host header. No Arduino device, complete Blender application
or Objective-C Core Animation extension was tested. The AHEasing target is
the project's standalone C library. These are direct dynamic swaps on
macOS, not a guarantee for arbitrary C++ ABIs.

## Translation changes

- Imported typedefs, read-only struct tables, array length expressions,
  scalar first writes, advancing pointers and short-circuited postfix tests.
- C++ class defaults, constructor-body assignments, complete and base
  constructors, out-of-line static methods and scalar assignment expressions.
- Blood math operations, C++ overload promotion, optional fused multiply-add
  and direct entry points for eligible arithmetic methods. Matching Clang's
  contraction eliminated the filter's previous 1.07e-6 maximum error.
- A narrow static enum-to-callback registry pattern. CBlood validates the
  literal pair inserts and lookup shape, then emits a Blood match with typed
  function addresses and a null fallback. General mutable std::map usage
  remains unsupported.

### Performance changes

- Blood calls the same libSystem sine, cosine and exp2 functions as the
  original easing libraries. Square roots, absolute values and fused
  operations remain Blood intrinsics. Matching the platform math removed
  all previously observed AHEasing differences.
- Direct C callbacks now cover checked numeric helper calls and endpoint
  tests. The linker drops unreachable code after aliasing. For example,
  AHEasing shrank from 354,008 to 120,248 bytes. Direct entries leave
  the previous thread trap status unchanged. See the [ABI notes](../../README.md).
- The two constant range searches in wcwidth became bounded two-level
  bitmap lookups. The two scalar classifiers use direct callbacks.
  The string functions still guard pointer access. In exploratory 12-pair
  trials the bitmap with guarded calls took 31.10 ns against Clang's 23.84.
  With direct scalar calls the times were 8.66 and 22.79 ns respectively.
  Those trials are separate from the 48-pair results above.

## Reproduce

From CBlood on macOS with Apple Clang 21, Blood 0.0.29 and Python 3.9+:

```sh
./tests/check.sh
CBLOOD_PAIRS=48 python3 bench/whole/run.py
python3 bench/whole/offgrid.py
python3 bench/whole/compare.py bin/whole/artifacts/*/times.csv
```

Use `python3 bench/whole/run.py --prepare` for checkout and revision checks alone.
The runner fetches the four small GitHub checkouts at pinned commits into
bin/whole when absent. For wcwidth it uses the local Blender upstream
checkout. Set BLENDER_SRC to a clean checkout at the revision linked above.
The build uses Clang -O3 with its default contraction, C11 or C++17, and
CBlood --shared --fp-contract on with Blood --release. The [timer](runner.h)
warms each process once before measuring. The run alternates order across
48 pairs for this report (12 by default). Timing includes the caller loop, argument preparation, result
consumption and dynamic calls. Loading, compilation, verification output and
warming are excluded. Timing ratios compare identical workloads within a row.

Each bin/whole/artifacts/KEY directory contains both dylibs, native.blood,
the original linked client, symbol listings, dependencies, build diagnostics
and paired timings. The active library symlink is left pointing to Blood.

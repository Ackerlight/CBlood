# CBlood performance on Apple M4

The optimized translations ran **1.39× to 9.33× faster** than CBlood with
specialized lowering disabled. Five cases measured within 3.6% of Apple
Clang -O3. The sixth, an integer median lookup, took 33.4% of Clang's time.
Both Blood builds passed all six correctness comparisons.

## Three-way rerun

Median thread CPU nanoseconds per call, lower is better. A batch contains
4,096 elements. The scalar Imath call handles one value. Speedup compares
the two Blood builds. The final column compares optimized Blood to Clang.

| Operation | Clang -O3 | Blood before | Blood optimized | Speedup | Blood / Clang |
|---|---:|---:|---:|---:|---:|
| FFmpeg vector_fmul_c | 715.70 | 6,917.82 | 741.51 | 9.33× | 1.036 |
| FFmpeg vector_dmul_c | 2,266.94 | 7,204.29 | 2,339.29 | 3.08× | 1.032 |
| FFmpeg ff_scalarproduct_double_c | 4,717.25 | 6,556.41 | 4,717.81 | 1.39× | 1.000 |
| Imath lerp and clamp, scalar | 1.90 | 11.88 | 1.91 | 6.21× | 1.008 |
| Imath lerp and clamp, batch | 2,800.75 | 8,615.30 | 2,798.30 | 3.08× | 0.999 |
| libc++ vector, sort and median lookup | 88,980.62 | 148,638.12 | 29,709.58 | 5.00× | 0.334 |

[Recorded output with interquartile ranges](m4-optimized.txt) and
[earlier two-way measurements](m4.txt). The table uses the same-session
rerun for all columns. Ratios use unrounded times. All five floating-point
cases had overlapping interquartile ranges. Small differences can change
direction across runs. The two vector multiplies still had higher Blood
medians. Other builds were active during measurement. Per-thread CPU timing
excludes descheduling but cannot control core placement, clocks or cache
pressure. These numbers apply to the tested functions, inputs and host.

## What changed

- **Pointer checks and vectorization.** In the old float multiply loop,
  otool showed three checked address additions, three null tests and one
  scalar fmul per element. Clang grouped 16 floats per iteration. CBlood now
  recognizes contiguous unit-stride arithmetic loops and emits 128-bit
  Blood SIMD. Simple products process eight vectors per block. The generated
  code checks the address range, alignment and forward overlap before
  entering the block loop. It keeps a scalar loop for the tail and for
  buffers that fail these checks. Some per-block null tests remain.
- **Addition order.** The dot product computes independent vector products,
  extracts the lanes, then adds in the source order. The serial dependency
  limits speedup. No fast-math or reassociation is required.
- **Exports and inlining.** The original scalar blend wrapper reserved
  368 stack bytes, accessed thread-local state and called setjmp. The
  optimizer inlines pure floating-point expressions. For macOS shared builds,
  the linker publishes a Blood signal-safe C callback under the requested
  name. The scalar blend and Clang produced the same 11 ARM64 instructions,
  including ret. Such callbacks leave a previous Blood trap status unchanged.
  Use --no-optimize when the application requires a reset on every entry.
- **Avoiding work.** When the only observation after sorting a local int
  vector is a single indexed return, four byte histograms select that rank
  in linear time. Both sides still construct and destroy the vector. The
  original libc++ function performs a full sort. The advantage applies to
  the returned order statistic and does not measure general sorting speed.

## Sources and scope

- FFmpeg commit `8249ce40aa4a43c993ae5176b6b5acf0e17387c1`. The script
  extracts three complete portable C definitions from libavutil/float_dsp.c,
  removes static linkage for two private functions and supplies stddef.h.
  Both compilers use the same file. Assembly dispatch and the rest of FFmpeg
  are outside this test.
- Imath 3.2.3 from Homebrew. [imath.cpp](imath.cpp) exposes the same scalar
  and batch interfaces for both builds. CBlood translates double specializations
  from ImathFun.h.
- Apple libc++ from Clang 21. [stl.cpp](stl.cpp) uses std::vector and
  std::sort and returns the upper median. Only this result is compared.
  CBlood implements the operations in Blood.

The generated shared library imports only libSystem.B.dylib according to
otool -L. It includes no original C or C++ implementations.

## Reproduce

Run from CBlood on macOS. Set FFMPEG_SRC to an FFmpeg checkout. Set
IMATH_INCLUDE to the directory containing Imath/ImathFun.h to override
automatic discovery via `brew --prefix imath`.

```sh
./tests/check.sh
./bench/build.sh
bin/real/compare bin/real/native.dylib bin/real/before.dylib
otool -tvV bin/real/native.dylib
otool -L bin/real/native.dylib
```

The build writes artifacts under bin/real, including native.blood, the actual
Blood compiler input. The original uses Apple Clang 21.0.0 with -O3 and
-ffp-contract=off. Both Blood builds use Blood 0.0.29 --release. The
before build adds CBlood --no-optimize. The [harness](compare.cpp) loads
each library with dlopen and resolves the same symbols separately. It
excludes builds, loading, input generation, validation and one warmup per
implementation. The 12 timed trials cover every ordering twice.

Validation uses seed 732, 4,096 scalar triples and 16 lengths from 0 to
4,096. It checks array tails, overlapping writes in both directions,
misalignment relative to SIMD boundaries, repeated signed integer extremes
and cancellation-sensitive dot products. Products, overlap outputs, integer
medians and the cancellation cases require exact agreement. Other
floating-point comparisons allow 1e-12 times one plus the absolute
reference value. NaNs, infinities and floating-point exception flags are
outside these tests.

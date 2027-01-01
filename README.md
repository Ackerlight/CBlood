# CBlood

**v0.1.0 · Experimental source preview** · [MIT](LICENSE) ·
[Compatibility](#compatibility-limits) · [Benchmarks](bench/whole/SCHEDULED.md) ·
[Dependencies](docs/DEPENDENCIES.md) · [Changelog](CHANGELOG.md)

CBlood translates a subset of C11 and C++17 into native Blood. It can run a
program, evaluate expressions, emit editable Blood, or build a replacement
library that uses the original C or C++ header.

The build frontend uses Python 3.9+ and Clang's typed JSON syntax tree. Clang
resolves macros, types, namespaces and overloads. Blood compiles the generated
functions, pointer helpers and ABI wrappers. The resulting libraries contain
the Blood runtime and run without Python, Clang or the original implementations.

## Release targets

The same source ZIP runs on all three targets. Install 64-bit Python 3.9+,
Clang and Clang++ on PATH and [Blood 0.0.29](docs/DEPENDENCIES.md).
Set `BLOOD` to the compiler executable if needed.

| Target | Toolchain | Test coverage |
|---|---|---|
| Linux x86-64 | Ubuntu 24.04, Clang | Native CLI, executable and shared library swap |
| macOS ARM64 | Apple Silicon, Xcode Command Line Tools | Same tests plus the extended macOS regression suite |
| Windows x86-64 | LLVM Clang and lld-link, Visual Studio C++ Build Tools and Windows SDK | Native CLI, executable and DLL swap, experimental |

Run `python tests/portable.py` on Windows or `python3 tests/portable.py`
on Linux and macOS. The test builds a C function and a C++ function
exported with `extern "C"`, links a client against Clang's library and
runs that same client after replacing the library with Blood's build.
Windows uses 32-bit `long` and 64-bit pointers. MSVC-decorated C++ exports
are outside the preview. Use C linkage for DLL boundaries.
The five-library timing and compatibility claims below apply to macOS ARM64.

On Windows, use `python cblood` in place of `./cblood`, and use
`.exe` and `.dll` output extensions. Run from the extracted CBlood directory.

## Quick start

Windows PowerShell

```powershell
python cblood --version
python cblood -c "6 * 7"
python tests/portable.py
```

Linux and macOS

```sh
./cblood --version
./cblood -c '6 * 7'
./cblood --emit-blood examples/demo.c
python3 tests/portable.py
# Extended suite on macOS
./scripts/test
```

The expression prints `42`. Only run trusted code. See [Security](SECURITY.md)
and [Contributing](CONTRIBUTING.md).

## Five library swaps on Apple Silicon

Five unchanged clients imported all 108 original symbols. With optional
fast math and contraction enabled, each replacement had lower median CPU
time than Clang -O3 in each of three groups of 24 pairs on this machine.
The smallest advantage was 1.0% for SimpleKalmanFilter. Results vary
with load, processor and workload. Fast math changes some numerical results.

![Measured CPU time per call for five library replacements](docs/libraries.svg)

[Measurements, accuracy and reproduction](bench/whole/SCHEDULED.md)

## Commands and programs

```sh
./cblood -c '6 * 7'
./cblood examples/ops.cpp -c 'ops::scale(1.25, 2.0)'
./cblood examples/ops.cpp -i
# Enter ops::scale(7, 3), then :quit or EOF
./cblood examples/demo.c
mkdir -p bin
./cblood --build examples/demo.c -o bin/factorial
./cblood --emit-blood examples/demo.c -o bin/factorial.blood
./cblood examples/features.cpp -c 'evaluate(-3)'
./cblood --shared examples/features.cpp -o bin/features.dylib
```

The command interpreter compiles each expression to a fresh native executable
and prints its scalar result. Commands can call functions from one source file.
Each line in interactive mode starts with the same definitions and fresh state.
Use -x c for standalone C expressions. Files ending in .c default to C and
other files default to C++. Use -I and -D for include paths and macro definitions.

Only run trusted inputs. Commands and programs execute native code with your
permissions. Loops have no step limit. C buffer lengths, lifetimes, indices and
alignment remain the caller's responsibility.

## Replace a library

Keep the existing declarations in [ops.h](examples/ops.h). Translate both
implementation files in one invocation so calls can resolve across files.

```sh
mkdir -p bin
./cblood --emit-blood examples/buffer.c examples/ops.cpp > bin/ops.blood
./cblood --shared examples/buffer.c examples/ops.cpp -o bin/libops.dylib
./cblood --static examples/buffer.c examples/ops.cpp -o bin/libops.a
clang++ -std=c++17 -Iexamples tests/client.cpp bin/libops.dylib \
    -Wl,-rpath,@loader_path -o bin/client
bin/client
./tests/check.sh
```

The test links two C++ clients against a Clang-built library, runs them, replaces
the library with the Blood build, then runs the unchanged binaries. It checks
overloaded functions, a nullable input pointer, array reads and in-place writes.
The second client constructs a class through its original header and checks
templates, STL operations and exception handling across 201 inputs. The suite
also links a separate static client and tests command and executable modes.

Read the [upstream terms](docs/DEPENDENCIES.md) before running optional benchmarks.
Run `./bench/build.sh` to compare against the local FFmpeg, Imath and libc++
sources. See [benchmark results and setup](bench/RESULTS.md).

Set `BLENDER_SRC` as described in the report before running
`python3 bench/whole/run.py` for the five default-mode library replacements.
The [whole-library report](bench/whole/README.md) covers the pinned sources,
unchanged clients, 108 original exports and timings against Clang -O3.

CBlood uses Clang's linker names for Blood exports, stripping the extra Mach-O
prefix on macOS. Static functions stay private. Match the original architecture,
ABI, library filename and loader path. Blood emits additional runtime symbols.
Verify the exports and run the original library's tests before deployment.
For guarded exports, check Blood's blood_last_trap_code() immediately after a
call to distinguish a trapped export from a normal zero return. See the
exception for direct callbacks below.

## Optimization

[The optimizer](optimize.py) recognizes typed expressions, loops and lowered
search bodies, independent of source filenames and function names. It runs by default.
Use `--no-optimize` to select the original lowering, including the normal
Blood trap boundary on every export.

- A zero-based unit-stride loop over homogeneous float or double arrays can
  use 128-bit SIMD. The generated code checks alignment, address ranges and
  write dependencies, then runs the original scalar loop for leftover elements
  or unsupported buffers. Reductions add lanes in source order. As with
  ordinary C, pass valid storage for the whole requested range. SIMD evaluates
  both branches of supported arithmetic selects. Use the scalar lowering if
  observing floating-point exception flags.
- For a local int vector sorted only to return one element, CBlood selects
  the requested rank with four byte histograms. An observed sorted vector
  still uses the ordinary sort.
- `--fp-contract on` enables scalar fused multiply-add for eligible expressions,
  with one rounding instead of two. This mode conservatively skips SIMD loop
  specialization. The default is `off`.
- For recognized binary searches over a complete, sorted, disjoint table of
  constant integer ranges, CBlood builds a page index and deduplicated
  256-bit masks at translation time. This requires the exact supported
  inclusive search body, nonnegative endpoints below 2²¹, at least 16
  ranges and at most 256 distinct pages. Otherwise the search stays intact.
- On macOS, optimized `--shared` builds use [typed platform math](math.blood)
  for recognized sine, cosine and power calls. Powers of two use exp2.
  The Blood algorithms call libSystem directly, just as Clang can.
- Add `--fast-math` to an optimized macOS shared build to opt into
  [Blood approximations](fast_math.blood) for double sine and cosine
  through ±256 radians and for recognized powers of two with exponents
  through ±512. Larger arguments and nonfinite inputs use platform math.
  Single-precision math calls and general powers keep their existing lowering.
  With `--fp-contract on`, fast math can also fuse the deeper product in a
  sum of two products in numeric C++ methods, including float methods.
  The kernels assume round-to-nearest, use explicit fused operations
  internally and can change rounding, errno and floating-point flags.
  Leave this option off when exact platform behavior matters. The
  [kernel tests](tests/fast_math.c) check individual functions within four
  ULP on sampled inputs. Composed expressions can amplify errors.
- The Darwin linker aliases eligible Blood C callbacks to the original names
  and strips unreachable code. Direct entries include floating-point methods,
  calls through checked numeric helpers and scalar classifiers whose table
  accesses have been replaced by bounded lookups. Constructors, raw pointer
  operations and unrecognized bodies keep the usual guarded exports.
  **Direct calls leave the thread's previous Blood trap status unchanged.**
  Supply valid C++ receivers. Blood's `signal_safe` annotation selects the
  bare callback ABI here. No asynchronous signal-handler use is intended.
  Use `--no-optimize` if every entry must reset the trap status.

Use `--save-blood bin/build.blood` alongside a build to inspect the compiler
input, including any callbacks that require CBlood's linker aliases. For manual
compilation, `--emit-blood` emits self-contained exports with standard guards.

For manual builds put the emitted source in main.blood in a fresh directory
with this package.blood manifest and run `blood build translated --release
--emit cdylib -o libops.dylib`. Use `translated.main` and omit the emit flag
for a program. The CLI creates this package in a temporary directory.

```blood
Package { name: "translated", ffi: Ffi { symbols: ["*"] } }
```

## C++ translation

[features.cpp](examples/features.cpp) exercises the following subset. All
these operations compile to Blood. No C++ exception or STL runtime is linked
into the replacement by CBlood.

| Feature | Supported cases |
|---|---|
| Classes | Plain numeric fields, member defaults, initializer lists, leading field assignments in constructors, local objects, field access, static, const and mutating methods, out-of-line definitions with a header. The generated record uses C layout. Simple classes can emit both complete and base constructor symbols. |
| Templates | Concrete instantiations selected by Clang, including scalar function templates, simple local class templates with type arguments, and reachable inline functions from headers. Instantiate the desired types in the input. |
| STL | Local numeric vectors with default or list construction, push_back, size, empty, indexing, by-value range loops, full-vector sort, int accumulate with an int seed, two-argument min/max and three-argument clamp on supported ordered values. |
| Exceptions | Integer throws with payloads, exact catches, catch-all, and propagation from private helpers using Blood failures. Literal-message invalid_argument, out_of_range, logic_error and runtime_error carry their type only. An exception that can leave an exported function is rejected. |

Clang's JSON dump for STL headers can take hundreds of MB of temporary disk
space. The frontend memory-maps the dump and decodes selected declarations.

CBlood also recognizes a static map from consecutive enum keys to unary
double callbacks, populated by literal pair inserts and queried by find
with a null fallback. It emits a typed Blood callback lookup. C translation
supports read-only tables of numeric records, sizeof-based table lengths,
forward pointer increments and selected scalar assignments in expressions.
Supported math calls include sin, cos, sqrt, fabs and pow.

## Compatibility limits

- Targets LP64 and Windows LLP64 free functions with basic integer, bool, float and double
  types, common fixed-width aliases and single-level numeric pointers.
  Supports C linkage, namespaces, overloads, direct calls and recursion.
- Supports initialized scalar locals, C-style indices assigned in the following
  for loop, arithmetic and bitwise operations,
  comparisons, conditional expressions, assignments, statement increments,
  if/else, for, while, break, continue, pointer dereferences and nonnegative
  subscripts. A zero-argument main can use standalone puts and printf calls
  with ASCII literals and simple decimal integer formats.
- There is no general C++ ABI implementation. Inheritance, virtual dispatch,
  custom destruction, nontrivial ownership, arbitrary template expansion,
  STL objects crossing the ABI, custom allocators, general iterators,
  exception hierarchies, rethrow, stack unwinding through C++ frames and
  exception messages are outside this subset. Also excluded are globals,
  general callbacks, general external calls, unrestricted pointer arithmetic and arbitrary structs
  passed or returned by value. Check class layout and symbols for each target.
- The translation is a subset. Unsupported syntax can fail in Clang, CBlood
  or the Blood compiler. Source emission alone does not type-check the result.
  Integer operations use Blood wrapping arithmetic. Floating conversions,
  undefined behavior, evaluation order, ABI edge cases and traps can differ
  from the original compiler. Passing the sample test establishes compatibility
  only for the tested interface.

# Dependencies and attribution

The source preview includes the CBlood translator, Blood helpers, example
inputs, test clients and measurements. Python 3.9+ runs the frontend using
the standard library. Install Clang and Clang++ for parsing and linking.
Install [Blood 0.0.29](https://github.com/anomalyco/blood/releases/tag/v0.0.29)
for native builds and expression evaluation. Set `BLOOD` to its executable
if it is outside PATH and `~/.blood/bin`. CI verifies SHA-256 digests of the pinned Linux x86-64, macOS ARM64
and Windows x86-64 Blood archives. On Windows use 64-bit Python, LLVM
with lld-link, Visual Studio C++ Build Tools and the Windows SDK.

No toolchain, compiled library or upstream benchmark checkout is bundled.
CBlood's MIT license covers its own source. Generated libraries can
contain translated input, included header code and Blood runtime components.
The Blood 0.0.29 distribution includes LICENSE (MIT, © 2026 Anomaly),
THIRD-PARTY-NOTICES.md and UNICODE-LICENSE.txt. Inspect those files and
preserve applicable notices when redistributing binaries. Review the
applicable toolchain, runtime, input and dependency terms before distributing
generated code or binaries.

The optional [whole-library fixtures](../bench/whole/README.md) use
SimpleKalmanFilter, AHEasing, ofPennerEasing, easing-functions and Blender's
wcwidth. The separate [kernel tests](../bench/RESULTS.md) use FFmpeg,
Imath and libc++. The FFmpeg harness extracts functions from a user-supplied
checkout into the ignored build directory. Each upstream project retains
its own license and notices.

## Benchmark source review

The optional benchmarks download or read external implementations. Their
source, generated translations and binaries are excluded from this preview.
These references describe the pinned revisions used for the measurements.

| Project | Upstream notice |
|---|---|
| SimpleKalmanFilter | [MIT, © 2017 Denys Sene](https://github.com/denyssene/SimpleKalmanFilter/blob/fc29b517874b40f9bd8f802f3cb2579ccc651855/LICENSE) |
| AHEasing | [Unlicense](https://github.com/warrenm/AHEasing/blob/82d85f7183e207bf4405d427a723a8a85406ddf4/UNLICENSE) |
| ofPennerEasing | [Robert Penner’s BSD terms for the equations](https://github.com/jesusgollonet/ofpennereasing/blob/f8100c29dc9ab7e91ad8c007a6f10edeaeadd082/easing_terms_of_use.html). Review the port separately. |
| easing-functions | No license notice found in [the tested revision](https://github.com/nicolausYes/easing-functions/tree/3649275f03fba58ef5ed63aa1db215c72a308b7c). Confirm permissions before reusing or distributing its code or translations. |
| Blender wcwidth | [Markus Kuhn’s permission notice](https://github.com/blender/blender/blob/b7eecff4f6e3cec86c355b08c2606477440f3d35/extern/wcwidth/wcwidth.c) and [Blender’s data provenance notes](https://github.com/blender/blender/blob/b7eecff4f6e3cec86c355b08c2606477440f3d35/extern/wcwidth/README.blender). CBlood recognizes the inclusive interval search pattern in this implementation. |

The [FFmpeg licensing page](https://ffmpeg.org/legal.html) describes
configuration-dependent terms. Review the actual source notices in your
FFmpeg, Imath and libc++ checkouts before sharing generated artifacts.
To test just CBlood with the included examples, run `./scripts/test`.
That suite does not fetch the optional benchmark projects.

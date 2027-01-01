# Dependencies and attribution

The source preview includes the CBlood translator, Blood helpers, example
inputs, test clients and measurements. Python 3.9+ runs the frontend using
the standard library. Install Clang and Clang++ for parsing and linking.
Install [Blood 0.0.29](https://github.com/anomalyco/blood/releases/tag/v0.0.29)
for native builds and expression evaluation. Set `BLOOD` to its executable
if it is outside PATH and `~/.blood/bin`. The macOS workflow uses a pinned
Blood toolchain archive and checks its SHA-256 digest.

No toolchain, compiled library or upstream benchmark checkout is bundled.
Generated native libraries include Blood runtime components. Review the
applicable toolchain, runtime, input and dependency terms before distributing
generated code or binaries.

The optional [whole-library fixtures](../bench/whole/README.md) use
SimpleKalmanFilter, AHEasing, ofPennerEasing, easing-functions and Blender's
wcwidth. The separate [kernel tests](../bench/RESULTS.md) use FFmpeg,
Imath and libc++. The FFmpeg harness extracts functions from a user-supplied
checkout into the ignored build directory. Each upstream project retains
its own license and notices.

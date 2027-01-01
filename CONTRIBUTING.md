# Contributing

Start with a small C or C++ example and the expected result. Describe the
host, Clang and Blood versions. Add a regression test covering both the
translation and the native result. For ABI changes, link a client once
against the original library and swap the implementation without relinking.

Use Blood for generated runtime code. The Clang frontend and optimizer use
Python's standard library. Run `./scripts/test` before submitting. Include
paired timings for performance changes and report any rounding differences.
Do not submit third-party source trees, local paths, binaries or secrets.

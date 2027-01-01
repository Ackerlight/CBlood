# Security

Use CBlood only with trusted input, including expressions, headers, build
flags, local toolchains and fetched benchmark sources. Native code runs
with the caller's permissions. The interactive command is not a sandbox.
Review [benchmark dependencies](docs/DEPENDENCIES.md) and use the optional
`--prepare` checkout step before running their code. Use disposable working directories and keep credentials out of test inputs.
C pointer validity, counts and lifetimes remain caller obligations.

Review generated source, symbols and numerical behavior before deployment.
Test with a copy of the original library in an isolated directory. Keep the
original available for rollback.

For a vulnerability, contact the maintainer privately or use private
vulnerability reporting if enabled. Include versions and a minimal sanitized
reproduction. Avoid disclosing sensitive details in public issues.

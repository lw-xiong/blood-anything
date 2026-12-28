### fix: doctor exits non-zero for unsupported Blood compilers

- `doctor` now returns status 1 and prints the unsupported compiler diagnostic instead of reporting success.
- Coverage verifies the failure path with a fake old compiler.

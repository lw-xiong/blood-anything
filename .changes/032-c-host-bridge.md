### feat: verified C host bridge example

- Added a C host compile-and-run test using the generated `bridge.h` and `libbridge.so` for scalar and string exports.
- Added `examples/cbridge` with `app.py`, hand-written `blood/port.blood`, `host.c` and `build.sh` that prints `c-host-ok`.
- Ignored generated bridge artifacts in examples and documented C/C++ host usage.

### feat: bridge unit filter and scalar coverage

- `bridge --unit module:func` exports a single ported function instead of all eligible units.
- Added end-to-end coverage for `i64`, `f64` and `bool` bridge exports through generated ctypes wrappers.

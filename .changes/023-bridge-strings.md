### feat: bridge string arguments and string returns

- `bridge` exports ported `str` arguments as C `[u8]` slices decoded via `std.text.from_utf8_slice` and returns strings through a caller-supplied `mut out: [u8]` buffer with length-or-negative-needed protocol.
- Generated Python ctypes wrappers encode UTF-8 inputs, grow the output buffer when needed and decode returned bytes.
- Covered mixed `str` plus `i64` parameters, empty strings and long returns in tests.

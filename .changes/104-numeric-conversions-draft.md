### improvement: draft Python int() and float() numeric conversions

- Python drafts translate `int(x)` on floats to `.to_i64()` (truncation toward zero, saturating outside the i64 range) and `float(n)` on integers to `.to_f64()`; `float` on floats passes through.
- Covered by drafted and gated `truncate` and `widen` functions.

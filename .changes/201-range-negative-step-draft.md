### feat: draft Python range loops with negative constant steps

- `for i in range(start, stop, step)` with a negative constant step now drafts as a `while i > range_stop` loop adding the signed step (`-1i64`, `-2i64`, ...); step 0 stays rejected and step 1 keeps the range loop.
- Covered by drafted and gated `countdown` and `down_even` functions.

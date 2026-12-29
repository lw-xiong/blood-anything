### feat: draft Python range loops with positive constant steps

- `for i in range(start, stop, step)` with a constant `step > 1` now drafts as `let i = start`, a saved `range_stop`, and a `while i < range_stop` loop incrementing by `step`; step 1 keeps the existing `start..stop` loop and other steps stay skipped.
- Covered by drafted and gated `evens` and `skip_three` functions.

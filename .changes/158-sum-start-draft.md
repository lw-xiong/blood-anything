### improvement: draft Python sum() with a start value

- Returned `sum(xs, start)` and `sum(xs, start=...)` now initialise the accumulator with `start` instead of zero when its type matches the list element type, positioning the `sum` case with an arbitrary base.
- Covered by drafted and gated `total` and `offset` functions.

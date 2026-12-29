### fix: convert integer literals in mixed float comparisons

- Python drafts emitted `x < 0` for a `float` parameter, which Blood rejected with `type_mismatch: expected f64, found u64`; comparisons with one `i64` and one `f64` side now render integer literals as floats (`0.0`, `-1.0`) or convert the integer expression with `.to_f64()`.
- Covered by drafted and gated `positive` and chained `bounded` functions.

### improvement: draft Python float power expressions

- `x ** y` where at least one operand is `f64` now drafts as `std.f64.pow(x, y)`, promoting integer literals (`** 2` becomes `2.0`) and integer operands with `.to_f64()`; integer-only powers stay unsupported to avoid floor-division differences.
- Covered by drafted and gated `square` and `cube` functions.

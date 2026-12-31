### feat: draft Go math.Round/IsNaN/IsInf, math.MaxInt64 and arithmetic constants
- Extend `GoConstEval` with multiplicative, division (Go truncation), modulo, shift and bitwise operators, so package constants such as `var maxBytes = 256 << 10` resolve.
- Draft `math.Round(x)` as Blood `f64.round()` (half away from zero, matching Go), `math.IsNaN(x)` as a `x != x` guard block, and `math.IsInf(x, sign)` as max-f64 comparisons switched by `sign`.
- Map `math.MaxInt64`/`MinInt64`/`MaxInt32`/`MinInt32`/`MaxUint32` selectors to integer constants.
- Emit `float(<int constant>)` as `((Ni64).to_f64())` so the literal is typed instead of rejected as `untyped_literal` in comparisons.

### feat: draft Go bitwise not, compound /= and %=, and typed literal ranges
- Translate unary `^x` into Blood bitwise not for integers and zero-initialize fixed arrays through existing `make_vec_len` support.
- Parse compound `%=` and `/=` (including split-token forms) and emit modulo/division assignments for integer locals.
- Type integer literal range bounds as `i64` so `for i := range 6` loop variables match the translator's `i64` tracking.
- Verified with Go snippet gates and the Go feature test suite.

### fix: coerce integer tuple return constants to float targets
- Apply numeric return coercion per element for Go tuple returns, so `return 0, false` matches a `(float64, bool)` result type.
- Unlocks strict float parsing helpers returning `(float64, bool)`.


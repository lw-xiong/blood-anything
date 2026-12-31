### feat: draft Go make, zero declarations, shifts and rune loops
- Translate `make([]T, 0[, cap])` and `make(map[string]T[, size])` to `Vec.new<T>()`/`Map.new<str, T>()`.
- Draft zero-value `var` declarations (string, bool, integer, float, slice and map types) and `& | ^ << >>` bitwise/shift expressions on `i64` pairs.
- Support descending `for i := n; i >= 0; i--` loops, `for { }` infinite loops (emitted as Blood `loop { }`) and Go rune iteration `for _, r := range s` over strings (`s.chars()` with `u32`→`i64` conversion).
- Fix `PyTranslator.block` to return its accumulated lines after a trailing loop statement.

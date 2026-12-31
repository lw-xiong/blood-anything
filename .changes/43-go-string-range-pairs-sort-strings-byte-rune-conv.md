### feat: draft Go string index/rune range loops, sort.Strings/Ints and byte/rune conversions
- Lower `for i, r := range s` over strings to `char_indices()` pairs: `i` is the byte offset, `r` the rune codepoint (both i64), matching Go.
- Map `sort.Strings(xs)` and `sort.Ints(xs)` statements to in-place Vec `.sort()` (ascending order).
- Add `byte(x)` and `rune(x)` conversions: `__go_byte` keeps the low 8 bits (`& 255i64`), `__go_rune` wraps to signed int32 via a low-32-bit mask and sign adjustment, matching Go conversion wrapping.
